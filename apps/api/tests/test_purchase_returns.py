"""A return to the distributor reduces what we owe, once, and takes the stock with it.

The defect this covers: supplier_ledger_entries could hold a purchase_invoice, a
supplier_payment and an opening_balance, so the payable could only grow and only a
payment could bring it down. A pharmacy that handed a crate back carried a debt it
did not have.

Each test answers one question a pharmacy would ask:
  - does a draft move anything? (no)
  - does posting take the units and the money together? (yes, exactly)
  - can the same document post twice? (no)
  - can a line take more than the lot holds? (no, and it says how much there is)
  - what if the return is worth more than we owe? (the supplier is in credit, and
    that is storable)
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, Medication, User
from pharmaos_api.services import inventory_service
from pharmaos_api.services import purchase_return_service as svc
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def supplier_id(db_session: AsyncSession) -> uuid.UUID:
    return (
        await db_session.execute(
            text("INSERT INTO suppliers (name) VALUES (:n) RETURNING id").bindparams(
                n=f"مورد {uuid.uuid4().hex[:6]}"
            )
        )
    ).scalar_one()


async def _stock(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    quantity: str,
    price: str,
    supplier_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    med = Medication(trade_name=f"دوا {uuid.uuid4().hex[:6]}", trade_name_ar=None)
    db_session.add(med)
    await db_session.flush()
    batch = await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"PR-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(quantity),
        purchase_price=Decimal(price),
    )
    if supplier_id is not None:
        # A purchase return names the distributor the lot came from, so the lot has
        # to carry that provenance (purchase_return_service.create_draft refuses a
        # return against a supplier the batch did not come from).
        await db_session.execute(
            text("UPDATE medication_batches SET supplier_id = :s WHERE id = :b").bindparams(
                s=supplier_id, b=batch.id
            )
        )
    await db_session.commit()
    return med.id, batch.id


async def _payable(db_session: AsyncSession, supplier_id: uuid.UUID) -> Decimal:
    return Decimal(
        str(
            (
                await db_session.execute(
                    text(
                        "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                        " WHERE supplier_id = :s AND NOT is_deleted"
                    ).bindparams(s=supplier_id)
                )
            ).scalar_one()
        )
    )


async def _batch_quantity(db_session: AsyncSession, batch_id: uuid.UUID) -> Decimal:
    return Decimal(
        str(
            (
                await db_session.execute(
                    text("SELECT quantity FROM medication_batches WHERE id = :b").bindparams(
                        b=batch_id
                    )
                )
            ).scalar_one()
        )
    )


async def test_a_draft_moves_nothing_and_posting_moves_both_books(
    db_session: AsyncSession, actor: User, branch: Branch, supplier_id: uuid.UUID
) -> None:
    med_id, batch_id = await _stock(
        db_session, actor, branch, "10", "5.00", supplier_id=supplier_id
    )
    # What the pharmacy owes for that delivery, written the way receiving writes it.
    await db_session.execute(
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, purchase_order_id, note,"
            "  business_day)"
            " VALUES (:b, :s, 'opening_balance', 50.00, NULL, 'the delivery', CURRENT_DATE)"
        ).bindparams(b=branch.id, s=supplier_id)
    )
    await db_session.commit()
    assert await _payable(db_session, supplier_id) == Decimal("50.00")

    draft = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("4"))],
        return_date=pharmacy_today(),
        reason="expired",
    )
    assert draft["status"] == "draft"
    # A draft is a claim: the shelf and the ledger are untouched.
    assert await _batch_quantity(db_session, batch_id) == Decimal("10.000")
    assert await _payable(db_session, supplier_id) == Decimal("50.00")

    posted = await svc.post(db_session, actor=actor, return_id=uuid.UUID(draft["id"]))
    assert posted["status"] == "posted"
    assert posted["total_amount"] == "20.00"
    assert await _batch_quantity(db_session, batch_id) == Decimal("6.000")
    # 50 owed less the 4 units at their own cost = 30. Once, not twice.
    assert await _payable(db_session, supplier_id) == Decimal("30.00")

    movement = (
        await db_session.execute(
            text(
                "SELECT quantity_delta, movement_type FROM stock_movements"
                " WHERE batch_id = :b AND movement_type = 'return_out'"
            ).bindparams(b=batch_id)
        )
    ).one()
    assert Decimal(str(movement[0])) == Decimal("-4.000")
    # The count still agrees with its movements.
    total = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(quantity_delta), 0) FROM stock_movements WHERE batch_id = :b"
            ).bindparams(b=batch_id)
        )
    ).scalar_one()
    assert Decimal(str(total)) == await _batch_quantity(db_session, batch_id)


async def test_posting_the_same_return_twice_is_refused(
    db_session: AsyncSession, actor: User, branch: Branch, supplier_id: uuid.UUID
) -> None:
    _, batch_id = await _stock(db_session, actor, branch, "10", "5.00", supplier_id=supplier_id)
    draft = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("2"))],
        return_date=pharmacy_today(),
    )
    await svc.post(db_session, actor=actor, return_id=uuid.UUID(draft["id"]))
    payable_once = await _payable(db_session, supplier_id)

    with pytest.raises(ApiError) as exc:
        await svc.post(db_session, actor=actor, return_id=uuid.UUID(draft["id"]))
    assert exc.value.code == "E-VAL-001"
    # THE RETRY IS TOLD THE POST STANDS, not that it did something wrong: a lost response is the
    # ordinary way a caller arrives here, and "only a draft can be posted" cannot tell it whether
    # the units left the batch. The old sentence is gone, and this asserts the new one by name.
    assert "was posted already" in exc.value.message
    assert "There is nothing to retry." in exc.value.message
    assert "Only a draft can be posted" not in exc.value.message
    assert await _payable(db_session, supplier_id) == payable_once
    assert await _batch_quantity(db_session, batch_id) == Decimal("8.000")

    # THE POSITIVE CONTROL, in the same test: the refusal above is about the document that was
    # already posted, not about posting having broken. A second, still-draft return posts and moves
    # both books, so the guard refuses a retry and not the next real return.
    second = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("1"))],
        return_date=pharmacy_today(),
    )
    await svc.post(db_session, actor=actor, return_id=uuid.UUID(second["id"]))
    assert await _batch_quantity(db_session, batch_id) == Decimal("7.000")
    assert await _payable(db_session, supplier_id) < payable_once


async def test_a_line_cannot_take_more_than_the_lot_holds(
    db_session: AsyncSession, actor: User, branch: Branch, supplier_id: uuid.UUID
) -> None:
    _, batch_id = await _stock(db_session, actor, branch, "3", "5.00", supplier_id=supplier_id)
    draft = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("5"))],
        return_date=pharmacy_today(),
    )
    with pytest.raises(ApiError) as exc:
        await svc.post(db_session, actor=actor, return_id=uuid.UUID(draft["id"]))
    assert exc.value.code == "E-STK-001"
    assert exc.value.details["on_hand"] == "3.000"
    # Nothing moved, and the document is still a draft to be corrected.
    assert await _batch_quantity(db_session, batch_id) == Decimal("3.000")
    assert await _payable(db_session, supplier_id) == Decimal("0.00")


async def test_a_return_worth_more_than_we_owe_leaves_the_supplier_in_credit(
    db_session: AsyncSession, actor: User, branch: Branch, supplier_id: uuid.UUID
) -> None:
    """Real, and storable: they owe the pharmacy. Refusing it would push the
    pharmacy to record a payment it never made."""
    _, batch_id = await _stock(db_session, actor, branch, "10", "5.00", supplier_id=supplier_id)
    draft = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("6"))],
        return_date=pharmacy_today(),
    )
    await svc.post(db_session, actor=actor, return_id=uuid.UUID(draft["id"]))
    assert await _payable(db_session, supplier_id) == Decimal("-30.00")


async def test_a_cancelled_draft_leaves_no_trace_in_either_book(
    db_session: AsyncSession, actor: User, branch: Branch, supplier_id: uuid.UUID
) -> None:
    _, batch_id = await _stock(db_session, actor, branch, "10", "5.00", supplier_id=supplier_id)
    draft = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("2"))],
        return_date=pharmacy_today(),
    )
    cancelled = await svc.cancel(
        db_session, actor=actor, return_id=uuid.UUID(draft["id"]), reason="wrong batch"
    )
    assert cancelled["status"] == "cancelled"
    assert await _batch_quantity(db_session, batch_id) == Decimal("10.000")
    assert await _payable(db_session, supplier_id) == Decimal("0.00")


async def test_a_retried_post_with_the_same_key_answers_with_the_document(
    db_session: AsyncSession, actor: User, branch: Branch, supplier_id: uuid.UUID
) -> None:
    """THE KEY THE CLIENT SENDS IS ANSWERED, NOT DISCARDED.

    Every mutating request from the app carries an Idempotency-Key and this route read none of it,
    so a retry after a lost response was told "posted already ... there is nothing to retry" - an
    error for an operation that succeeded, and the next move after a failed post is to stage the
    return again by hand. With the key on the row, the SAME attempt gets the same document back.
    A DIFFERENT key on a posted return is a different attempt and is still refused.
    """
    _, batch_id = await _stock(db_session, actor, branch, "10", "5.00", supplier_id=supplier_id)
    draft = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("2"))],
        return_date=pharmacy_today(),
    )
    return_id = uuid.UUID(draft["id"])
    key = "retry-key-0001"

    first = await svc.post(db_session, actor=actor, return_id=return_id, idempotency_key=key)
    payable_once = await _payable(db_session, supplier_id)
    assert await _batch_quantity(db_session, batch_id) == Decimal("8.000")

    second = await svc.post(db_session, actor=actor, return_id=return_id, idempotency_key=key)
    assert second["id"] == first["id"]
    assert await _payable(db_session, supplier_id) == payable_once
    assert await _batch_quantity(db_session, batch_id) == Decimal("8.000")

    with pytest.raises(ApiError) as exc:
        await svc.post(
            db_session, actor=actor, return_id=return_id, idempotency_key="another-key-0002"
        )
    assert "was posted already" in exc.value.message
    assert await _payable(db_session, supplier_id) == payable_once
