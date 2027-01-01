"""A purchase return may not take units the pharmacist has held for inspection.

THE DEFECT THIS COVERS. `purchase_return_service.post` read `held_quantity` from the batch and
never compared it with anything: the cap was `if quantity > on_hand`, where `on_hand` was the
lot's whole `quantity`. `held_quantity` is a slice of that same quantity - a customer return
waiting for a pharmacist's decision - and every other downward movement of a batch refuses to cut
into it:

  * a sale takes `quantity - held_quantity` per lot (`sales_service`, FEFO slices);
  * a manual adjustment refuses when `new_quantity < held_quantity` ("held pending inspection;
    release or write them off before adjusting the batch below that", `inventory_service`);
  * a write-off takes the units out of the hold as well, because they were inside it.

So a return of 9 against a lot of 10 that holds 2 for inspection was accepted: the units the
pharmacist had set aside went back to the distributor on paper, the payable fell by their cost,
and the lot's sellable figure (`quantity - held_quantity`) went to -1. Nothing in the product
lets a return take held stock, and no test named held stock in a purchase return.

WHAT IS ASSERTED: the return is refused with the stock code and says how many units the lot can
actually give, nothing leaves the shelf, nothing moves in the ledger, and a line of exactly the
sellable quantity still posts - the boundary is the rule, not a smaller number.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import inventory_service, return_service, sales_service
from pharmaos_api.services import purchase_return_service as svc
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer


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


async def _lot_with_held_units(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    supplier_id: uuid.UUID,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A lot of 10 that came from `supplier_id`, with 2 units held for inspection.

    The hold is made the way the product makes one: a customer brings 2 damaged units back, and
    `return_service` puts them inside the lot's count and inside `held_quantity` so they are not
    sellable until somebody inspects them.
    """
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(
        trade_name=f"مرتجع {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("25.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"629{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()

    batch = await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"PR-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("10"),
        purchase_price=Decimal("5.00"),
    )
    # A purchase return names the distributor the lot came from.
    await db_session.execute(
        text("UPDATE medication_batches SET supplier_id = :s WHERE id = :b").bindparams(
            s=supplier_id, b=batch.id
        )
    )
    await db_session.commit()

    # A sale is recorded inside a shift, and so is the cash refund that follows it.
    await open_drawer(db_session, actor, branch.id)

    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal("2"))],
        cashier=actor,
    )
    await db_session.commit()
    item = (
        (
            await db_session.execute(
                text(
                    "SELECT id FROM invoice_items WHERE invoice_id = :i ORDER BY line_no LIMIT 1"
                ).bindparams(i=sale.id)
            )
        )
        .scalars()
        .first()
    )
    assert item is not None, "the sale produced no line to return"
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=sale.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item, quantity=Decimal("2"), condition="damaged"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()

    lot = (
        (
            await db_session.execute(
                text(
                    "SELECT quantity, held_quantity FROM medication_batches WHERE id = :b"
                ).bindparams(b=batch.id)
            )
        )
        .mappings()
        .one()
    )
    assert Decimal(str(lot["quantity"])) == Decimal("10"), "fixture: the lot should hold 10"
    assert Decimal(str(lot["held_quantity"])) == Decimal("2"), "fixture: 2 units should be held"
    return med.id, batch.id


async def _lot_state(db_session: AsyncSession, batch_id: uuid.UUID) -> tuple[Decimal, Decimal]:
    row = (
        (
            await db_session.execute(
                text(
                    "SELECT quantity, held_quantity FROM medication_batches WHERE id = :b"
                ).bindparams(b=batch_id)
            )
        )
        .mappings()
        .one()
    )
    return Decimal(str(row["quantity"])), Decimal(str(row["held_quantity"]))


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


async def test_a_purchase_return_cannot_take_units_held_for_inspection(
    db_session: AsyncSession, actor: User, branch: Branch, supplier_id: uuid.UUID
) -> None:
    _, batch_id = await _lot_with_held_units(db_session, actor, branch, supplier_id)
    await db_session.execute(
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, note, business_day)"
            " VALUES (:b, :s, 'opening_balance', 50.00, 'the delivery', CURRENT_DATE)"
        ).bindparams(b=branch.id, s=supplier_id)
    )
    await db_session.commit()

    # 9 of the 10 units the lot carries, but only 8 of them are the pharmacy's to give back:
    # 2 are held for inspection.
    draft = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("9"))],
        return_date=pharmacy_today(),
        reason="expired",
    )

    with pytest.raises(ApiError) as refused:
        await svc.post(db_session, actor=actor, return_id=uuid.UUID(draft["id"]))
    await db_session.rollback()

    detail = f"a return of 9 took a lot of 10 that holds 2 for inspection: {refused.value.code}"
    assert refused.value.code == ErrorCode.STOCK_INSUFFICIENT, detail
    assert "2" in refused.value.message and "8" in refused.value.message, (
        "the refusal must name the held units and what the lot can actually give, "
        f"and it said: {refused.value.message}"
    )

    quantity, held = await _lot_state(db_session, batch_id)
    assert (quantity, held) == (
        Decimal("10.000"),
        Decimal("2.000"),
    ), f"the refused return moved the lot: quantity {quantity}, held {held}"
    payable = await _payable(db_session, supplier_id)
    detail = "the refused return moved the payable"
    assert payable == Decimal("50.00"), detail
    movements = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM stock_movements"
                " WHERE batch_id = :b AND movement_type = 'return_out'"
            ),
            {"b": batch_id},
        )
    ).scalar_one()
    assert movements == 0, f"the refused return wrote {movements} return_out movement(s)"


async def test_a_purchase_return_may_take_exactly_the_sellable_units(
    db_session: AsyncSession, actor: User, branch: Branch, supplier_id: uuid.UUID
) -> None:
    """The boundary is the rule: 8 of 10 with 2 held is the most the lot can give."""
    _, batch_id = await _lot_with_held_units(db_session, actor, branch, supplier_id)
    draft = await svc.create_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        supplier_id=supplier_id,
        lines=[svc.PurchaseReturnLine(batch_id=batch_id, quantity=Decimal("8"))],
        return_date=pharmacy_today(),
        reason="expired",
    )

    posted = await svc.post(db_session, actor=actor, return_id=uuid.UUID(draft["id"]))

    assert posted["status"] == "posted"
    quantity, held = await _lot_state(db_session, batch_id)
    assert (quantity, held) == (
        Decimal("2.000"),
        Decimal("2.000"),
    ), f"a return of the sellable 8 should leave the held 2 alone, and left {quantity} / {held}"
