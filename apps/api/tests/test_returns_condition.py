"""The owner's rule on returned goods (app chat, 2026-12-15 18:11 EET).

    "المرتجع: بيرجّع الفلوس والكمية بترجع للمخزون.
     إذا كانت بنفس حالتها (حالة سليمة)"

A return refunds the money either way. The quantity goes back to stock only if the
item came back sound. A damaged unit never becomes sellable, and the one path a
held unit has back to the shelf (inventory_service.release_hold) refuses it.

Everything here is asserted against rows in a real PostgreSQL, because that is
where the money and the stock live: the credit note's total, the batch's quantity,
held and damaged counters, the sum of the batch's stock movements, and the derived
cache the POS reads.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    ReturnItem,
    User,
)
from pharmaos_api.routers.returns import ReturnLineIn
from pharmaos_api.services import inventory_service, return_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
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


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, actor, branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id)


async def _make_med(db_session: AsyncSession, *, price: str = "20.00") -> tuple[str, str]:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(
        trade_name=f"Cond {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal(price),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"627{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    return str(med.id), barcode


async def _receive(db_session, actor, branch, med_id, *, qty):  # type: ignore[no-untyped-def]
    return await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(qty),
        purchase_price=Decimal("1.00"),
    )


async def _sell(db_session, actor, branch, barcode, qty):  # type: ignore[no-untyped-def]
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(qty), barcode=barcode)],
        cashier=actor,
    )


async def _first_item(db_session: AsyncSession, invoice_id: uuid.UUID) -> InvoiceItem:
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice_id)))
        .scalars()
        .first()
    )
    assert item is not None
    return item


async def _cached(db_session: AsyncSession, branch: Branch, med_id: str) -> Decimal:
    return Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT cached_quantity FROM branch_inventory "
                    "WHERE branch_id = :b AND medication_id = CAST(:m AS uuid)"
                ).bindparams(b=branch.id, m=med_id)
            )
        ).scalar_one()
    )


async def _movement_sum(db_session: AsyncSession, batch_id: uuid.UUID) -> Decimal:
    """Every stock movement on the batch, added up. It must equal batch.quantity."""
    return Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT COALESCE(SUM(quantity_delta), 0) FROM stock_movements "
                    "WHERE batch_id = CAST(:b AS uuid)"
                ).bindparams(b=str(batch_id))
            )
        ).scalar_one()
    )


async def _return_line(db_session: AsyncSession, return_id: uuid.UUID) -> ReturnItem:
    return (
        await db_session.execute(select(ReturnItem).where(ReturnItem.return_id == return_id))
    ).scalar_one()


# --------------------------------------------------------------------------- #
# 1. A sound return restocks, and the unit sells again.
# --------------------------------------------------------------------------- #


async def test_sound_return_restocks_and_the_unit_sells_again(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="10")
    invoice = await _sell(db_session, actor, branch, barcode, "3")
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("7")

    item = await _first_item(db_session, invoice.id)
    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("2"), condition="sound"
            )
        ],
        reason="سليم",
        refund_method="cash",
    )

    # The refund happened.
    assert credit.total == Decimal("40.00")

    # The units are back in the lot AND sellable: nothing holds them.
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("9")
    assert batch.held_quantity == Decimal("0")
    assert batch.damaged_quantity == Decimal("0")
    assert await _cached(db_session, branch, med_id) == Decimal("9")

    # The ledger line says which way it came back.
    line = await _return_line(db_session, credit.id)
    assert line.condition == "sound"
    assert line.stock_disposition == "restocked"

    # And they can actually be sold: one of them leaves the shelf again.
    await _sell(db_session, actor, branch, barcode, "1")
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("8")
    assert await _cached(db_session, branch, med_id) == Decimal("8")

    # The count agrees with its movements, and the drift check has nothing to say.
    assert await _movement_sum(db_session, batch.id) == batch.quantity
    assert await inventory_service.drift_check(db_session, branch.id) == []


# --------------------------------------------------------------------------- #
# 2. A damaged return refunds the same money and never becomes sellable.
# --------------------------------------------------------------------------- #


async def test_damaged_return_refunds_the_same_money_and_never_sells(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="10")

    sound_invoice = await _sell(db_session, actor, branch, barcode, "2")
    damaged_invoice = await _sell(db_session, actor, branch, barcode, "2")
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("6")

    sound_credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=sound_invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, sound_invoice.id)).id,
                quantity=Decimal("2"),
                condition="sound",
            )
        ],
        refund_method="cash",
    )
    damaged_credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=damaged_invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, damaged_invoice.id)).id,
                quantity=Decimal("2"),
                condition="damaged",
            )
        ],
        refund_method="cash",
    )

    # The customer's money is not the punishment for a damaged box.
    assert sound_credit.total == Decimal("40.00")
    assert damaged_credit.total == sound_credit.total

    # The damaged units are inside the lot's count and inside the hold, so the
    # sellable figure excludes them: 6 + 2 sound + 2 damaged = 10 in the lot,
    # 2 of them held.
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("10")
    assert batch.held_quantity == Decimal("2")
    assert batch.damaged_quantity == Decimal("2")
    assert await _cached(db_session, branch, med_id) == Decimal("8")

    line = await _return_line(db_session, damaged_credit.id)
    assert line.condition == "damaged"
    assert line.stock_disposition == "damaged_not_sellable"

    # Selling the damaged units is impossible: the shelf is 8, and an order for 9
    # is refused by the server.
    with pytest.raises(ApiError) as exc:
        await _sell(db_session, actor, branch, barcode, "9")
    assert exc.value.code == ErrorCode.STOCK_INSUFFICIENT

    # Nothing was written by the refused sale, and the count still agrees with its movements.
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("10")
    assert await _movement_sum(db_session, batch.id) == batch.quantity
    assert await inventory_service.drift_check(db_session, branch.id) == []


async def test_release_hold_cannot_put_a_damaged_unit_on_the_shelf(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="3")
    invoice = await _sell(db_session, actor, branch, barcode, "1")

    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, invoice.id)).id,
                quantity=Decimal("1"),
                condition="damaged",
            )
        ],
        refund_method="cash",
    )
    await db_session.refresh(batch)
    assert batch.held_quantity == Decimal("1") and batch.damaged_quantity == Decimal("1")

    with pytest.raises(ApiError) as exc:
        await inventory_service.release_hold(
            db_session, actor=actor, batch=batch, quantity=Decimal("1"), reason="inspected"
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    assert "damaged" in str(exc.value)

    await db_session.refresh(batch)
    assert batch.held_quantity == Decimal("1")
    assert await _cached(db_session, branch, med_id) == Decimal("2")


# --------------------------------------------------------------------------- #
# 3. One sale line can come back in two conditions.
# --------------------------------------------------------------------------- #


async def test_one_line_can_come_back_sound_and_damaged(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="5")
    invoice = await _sell(db_session, actor, branch, barcode, "3")
    item = await _first_item(db_session, invoice.id)

    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("2"), condition="sound"
            ),
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("1"), condition="damaged"
            ),
        ],
        refund_method="cash",
    )

    # All three units were charged back at the same price; only their destination differs.
    assert credit.total == Decimal("60.00")
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("5")
    assert batch.held_quantity == Decimal("1")
    assert batch.damaged_quantity == Decimal("1")
    assert await _cached(db_session, branch, med_id) == Decimal("4")

    rows = (
        await db_session.execute(
            select(ReturnItem.condition, ReturnItem.stock_disposition).where(
                ReturnItem.return_id == credit.id
            )
        )
    ).all()
    assert sorted(rows) == [("damaged", "damaged_not_sellable"), ("sound", "restocked")]
    assert await _movement_sum(db_session, batch.id) == batch.quantity

    # The same line returned again is refused: all three sold units are accounted
    # for, whichever condition they came back in.
    with pytest.raises(ApiError) as exc:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice.id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
                )
            ],
            refund_method="cash",
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED


# --------------------------------------------------------------------------- #
# 4. The condition is required at the API boundary, and only two values exist.
# --------------------------------------------------------------------------- #


async def test_unrecorded_return_is_held_and_releasable(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A caller that cannot say which way an item came back records 'unrecorded'.

    The exchange panel used to be that caller, and its route filled the value in on
    the pharmacist's behalf; since 2026-12-22 it asks, so 'unrecorded' is what a
    caller states when it genuinely cannot - and it still holds the units for
    inspection rather than guessing."""
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="2")
    invoice = await _sell(db_session, actor, branch, barcode, "2")
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("0")

    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, invoice.id)).id,
                quantity=Decimal("1"),
                condition="unrecorded",
            )
        ],
        refund_method="cash",
    )
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("1")
    assert batch.held_quantity == Decimal("1")
    assert batch.damaged_quantity == Decimal("0")
    assert await _cached(db_session, branch, med_id) == Decimal("0")
    assert (await _return_line(db_session, credit.id)).stock_disposition == ("held_for_inspection")

    # Not sellable while it waits.
    with pytest.raises(ApiError) as exc:
        await _sell(db_session, actor, branch, barcode, "1")
    assert exc.value.code == ErrorCode.STOCK_INSUFFICIENT

    # The pharmacist inspects it and it becomes sellable: the only state a release
    # may lift.
    await inventory_service.release_hold(
        db_session, actor=actor, batch=batch, quantity=Decimal("1"), reason="inspected"
    )
    await db_session.refresh(batch)
    assert batch.held_quantity == Decimal("0")
    assert await _cached(db_session, branch, med_id) == Decimal("1")
    await _sell(db_session, actor, branch, barcode, "1")


async def test_condition_is_required_at_the_api_boundary() -> None:
    with pytest.raises(ValidationError):
        ReturnLineIn(invoice_item_id=uuid.uuid4(), quantity=Decimal("1"))
    with pytest.raises(ValidationError):
        ReturnLineIn(invoice_item_id=uuid.uuid4(), quantity=Decimal("1"), condition="probably-fine")
    line = ReturnLineIn(invoice_item_id=uuid.uuid4(), quantity=Decimal("1"), condition="damaged")
    assert line.condition == "damaged"


async def test_service_refuses_an_unknown_condition(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The service does not trust its caller: an unknown value is a 422, not a
    silent restock."""
    med_id, barcode = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id, qty="2")
    invoice = await _sell(db_session, actor, branch, barcode, "1")
    item = await _first_item(db_session, invoice.id)

    with pytest.raises(ApiError) as exc:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice.id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id, quantity=Decimal("1"), condition="maybe"
                )
            ],
            refund_method="cash",
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED


async def test_a_damaged_unit_can_be_written_off_and_leaves_all_three_figures(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The exit a damaged return needs.

    Without it the units are stuck: release_hold refuses them (correctly) and an
    adjustment may not cut the lot below the hold (also correctly), so `quantity`
    keeps them for ever and the pharmacy's stock is overstated by everything it has
    thrown away. The write-off moves quantity, held and damaged together, so the
    sellable figure does not change - these units were never sellable.
    """
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="10")
    damaged_invoice = await _sell(db_session, actor, branch, barcode, "2")
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=damaged_invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, damaged_invoice.id)).id,
                quantity=Decimal("2"),
                condition="damaged",
            )
        ],
        refund_method="cash",
    )
    await db_session.refresh(batch)
    assert (batch.quantity, batch.held_quantity, batch.damaged_quantity) == (
        Decimal("10"),
        Decimal("2"),
        Decimal("2"),
    )
    sellable_before = await _cached(db_session, branch, med_id)

    result = await inventory_service.write_off_damaged(
        db_session,
        actor=actor,
        batch_id=batch.id,
        quantity=Decimal("2"),
        reason="destroyed at the counter, witnessed by the pharmacist",
    )
    await db_session.refresh(batch)
    assert batch.quantity == Decimal("8")
    assert batch.held_quantity == Decimal("0")
    assert batch.damaged_quantity == Decimal("0")
    # The shelf never changed: 8 - 0 = 8, and it was 10 - 2 = 8 before the write-off.
    assert result["sellable"] == "8.000"
    # The cause is a field, not a prefix in the reason: a report groups by it and
    # nobody can type over it.
    cause = (
        await db_session.execute(
            text(
                "SELECT writeoff_cause FROM stock_movements"
                " WHERE batch_id = CAST(:b AS uuid) AND movement_type = 'expiry_writeoff'"
                "   AND quantity_delta < 0"
            ).bindparams(b=str(batch.id))
        )
    ).scalar_one()
    assert cause == "damaged"
    assert await _cached(db_session, branch, med_id) == sellable_before
    # And the count still agrees with its movements.
    assert await _movement_sum(db_session, batch.id) == batch.quantity


async def test_a_write_off_cannot_exceed_what_is_recorded_damaged(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="10")
    invoice = await _sell(db_session, actor, branch, barcode, "2")
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, invoice.id)).id,
                quantity=Decimal("2"),
                condition="damaged",
            )
        ],
        refund_method="cash",
    )
    await db_session.refresh(batch)

    with pytest.raises(ApiError) as exc:
        await inventory_service.write_off_damaged(
            db_session, actor=actor, batch_id=batch.id, quantity=Decimal("3"), reason="too many"
        )
    assert exc.value.code == ErrorCode.VALIDATION_FAILED
    assert exc.value.details["damaged_quantity"] == "2.000"
    await db_session.refresh(batch)
    assert batch.damaged_quantity == Decimal("2")

    with pytest.raises(ApiError):
        await inventory_service.write_off_damaged(
            db_session, actor=actor, batch_id=batch.id, quantity=Decimal("1"), reason="  "
        )


async def test_the_two_causes_of_destruction_group_without_reading_anyones_prose(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Expired and damaged are different causes and both destroy stock.

    The distinction lives in a column, not in the text a person typed: a report can
    group by it, and the first caller who writes a reason without the convention
    cannot break it.
    """
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="10")
    # An expired lot the sweep marks: cause 'expired', delta 0 (status only).
    expired = await _receive(db_session, actor, branch, med_id, qty="3")
    expired.expiry_date = pharmacy_today() - dt.timedelta(days=1)
    await db_session.commit()
    await inventory_service.expiry_sweep(db_session)

    invoice = await _sell(db_session, actor, branch, barcode, "2")
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, invoice.id)).id,
                quantity=Decimal("2"),
                condition="damaged",
            )
        ],
        refund_method="cash",
    )
    await db_session.refresh(batch)
    await inventory_service.write_off_damaged(
        db_session,
        actor=actor,
        batch_id=batch.id,
        quantity=Decimal("2"),
        reason="no prefix here at all, just a sentence",
    )

    grouped = (
        await db_session.execute(
            text(
                "SELECT writeoff_cause, count(*), COALESCE(SUM(quantity_delta), 0)"
                " FROM stock_movements"
                " WHERE branch_id = :b AND movement_type = 'expiry_writeoff'"
                " GROUP BY writeoff_cause ORDER BY writeoff_cause"
            ).bindparams(b=branch.id)
        )
    ).all()
    by_cause = {row[0]: (row[1], Decimal(str(row[2]))) for row in grouped}
    assert by_cause["damaged"] == (1, Decimal("-2.000"))
    assert by_cause["expired"] == (1, Decimal("0.000"))


async def test_an_expired_lot_can_be_written_off_by_a_person_and_leaves_the_count(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The sweep marks and leaves; a person writes off and removes.

    Before this, the only writer of an expiry_writeoff movement was expiry_sweep,
    which writes quantity_delta 0 because it runs unattended and cannot know whether
    the box is still on the shelf. So a pharmacist holding an expired box had no act
    in the product that took it out of stock, and the shelf never cleared.
    """
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="5")
    batch.expiry_date = pharmacy_today() - dt.timedelta(days=3)
    await db_session.commit()

    result = await inventory_service.write_off_expired(
        db_session,
        actor=actor,
        batch_id=batch.id,
        quantity=Decimal("2"),
        reason="expired on the shelf, destroyed at the counter",
    )

    await db_session.refresh(batch)
    assert result["quantity"] == "3.000"
    assert batch.quantity == Decimal("3")
    # Expired units are not held: they leave the count, the hold does not move.
    assert batch.held_quantity == Decimal("0")
    # The count still agrees with its movements, which is what makes the write-off
    # auditable rather than a number somebody typed.
    assert await _movement_sum(db_session, batch.id) == batch.quantity

    movement = (
        await db_session.execute(
            text(
                "SELECT quantity_delta, reference_type, writeoff_cause"
                " FROM stock_movements WHERE batch_id = CAST(:b AS uuid)"
                "   AND movement_type = 'expiry_writeoff'"
            ).bindparams(b=str(batch.id))
        )
    ).all()
    assert len(movement) == 1
    delta, reference_type, cause = movement[0]
    assert Decimal(str(delta)) == Decimal("-2.000")
    assert reference_type == "manual"
    assert cause == "expired"

    # A written-off unit can never come back, and neither can the rest of the lot:
    # the batch is past its date, so the sale is refused on the lot's state before
    # quantity is even consulted. 3 units remain and none of them is sellable.
    with pytest.raises(ApiError) as exc:
        await _sell(db_session, actor, branch, barcode, "1")
    assert exc.value.code == ErrorCode.BATCH_EXPIRED


async def test_an_expired_write_off_cannot_strand_a_hold_or_touch_a_live_lot(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Two refusals, both about not destroying the wrong thing.

    A hold is a physical fact about units that are still in the shop, so a write-off
    may not cut the count below it. And a lot that has not expired is not an expired
    write-off: it is an adjustment or a damaged write-off, and saying so is how the
    cause field stays true.
    """
    med_id, _ = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="4")
    batch.expiry_date = pharmacy_today() - dt.timedelta(days=1)
    batch.held_quantity = Decimal("2")
    await db_session.commit()

    with pytest.raises(ApiError) as held_exc:
        await inventory_service.write_off_expired(
            db_session, actor=actor, batch_id=batch.id, quantity=Decimal("3"), reason="bin"
        )
    assert held_exc.value.code == ErrorCode.VALIDATION_FAILED
    assert "held" in str(held_exc.value.message).lower()

    live_id, _ = await _make_med(db_session)
    live = await _receive(db_session, actor, branch, live_id, qty="4")
    with pytest.raises(ApiError) as live_exc:
        await inventory_service.write_off_expired(
            db_session, actor=actor, batch_id=live.id, quantity=Decimal("1"), reason="bin"
        )
    assert live_exc.value.code == ErrorCode.VALIDATION_FAILED
    assert "not expired" in str(live_exc.value.message).lower()

    with pytest.raises(ApiError):
        await inventory_service.write_off_expired(
            db_session, actor=actor, batch_id=batch.id, quantity=Decimal("1"), reason="   "
        )


# --------------------------------------------------------------------------- #
# 6. THE RECORD ANSWERS THE FIVE QUESTIONS A REFUND DISPUTE STARTS WITH.
# --------------------------------------------------------------------------- #
#
# Every one of these facts was already in the database and none of them was in the response: the
# product
# recorded them and threw them away at the boundary. The ETA reference is the one that matters
# legally - a
# credit note is a fiscal document in Egypt - so its test reads the value back out of the compliance
# table
# rather than asserting a fixture: a field that is exposed and empty is worse than one that is
# absent.


async def test_the_return_response_carries_who_what_drawer_and_the_eta_reference(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, barcode = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id, qty="10")
    invoice = await _sell(db_session, actor, branch, barcode, "3")
    item = await _first_item(db_session, invoice.id)
    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
            )
        ],
        reason="سليم",
        refund_method="cash",
    )

    # THE CREDIT NOTE IS ALREADY QUEUED BY THE RETURN ITSELF - `uq_ereceipt_credit_return` refused a
    # second
    # row for this return, which is the strongest possible evidence that the credit-note path is
    # wired at
    # creation rather than only in principle. So the test sets the authority's answer on the row
    # that
    # exists and reads it back through the response, which is the join the screen depends on.
    queued = (
        await db_session.execute(
            text("SELECT id, document_type FROM ereceipt_queue WHERE return_id = :r"),
            {"r": credit.id},
        )
    ).all()
    assert len(queued) == 1, "a return queues exactly one credit note"
    assert queued[0].document_type == "credit_note"
    await db_session.execute(
        text(
            "UPDATE ereceipt_queue SET eta_uuid = :u, original_eta_uuid = :ou WHERE return_id = :r"
        ),
        {"u": "ETA-CREDIT-0001", "ou": "ETA-SALE-0001", "r": credit.id},
    )
    await db_session.commit()

    detail = await return_service.get_return(db_session, credit.id)
    assert detail["eta_uuid"] == "ETA-CREDIT-0001", "the credit note's own authority reference"
    assert detail["original_eta_uuid"] == "ETA-SALE-0001", "the invoice it was issued against"
    assert detail["created_by"] == str(credit.created_by), "who recorded the return"
    assert detail["cash_session_id"] == (
        str(credit.cash_session_id) if credit.cash_session_id else None
    ), "which drawer paid it"

    # And the list endpoint answers the same way, because a pharmacist reads the list.
    rows, _total = await return_service.list_returns(db_session, branch_id=branch.id)
    listed = next(r for r in rows if r["id"] == str(credit.id))
    assert listed["eta_uuid"] == "ETA-CREDIT-0001"
    assert listed["created_by"] == str(credit.created_by)

    # A return with no submission yet says null, not empty string and not zero: "not answered" is a
    # fact.
    await db_session.execute(
        text("DELETE FROM ereceipt_queue WHERE return_id = :r"), {"r": credit.id}
    )
    await db_session.commit()
    after = await return_service.get_return(db_session, credit.id)
    assert after["eta_uuid"] is None
    assert after["original_eta_uuid"] is None


async def test_a_restocked_line_names_its_lot_and_a_line_with_no_batch_says_so(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The FEFO hole: `restocked` recorded without the lot it restored.

    Null here means NO BATCH EXISTED - a returned slice from an oversold line - and never "we did
    not look". The two are different facts and the record keeps them apart.
    """
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="10")
    invoice = await _sell(db_session, actor, branch, barcode, "2")
    item = await _first_item(db_session, invoice.id)
    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
            )
        ],
        reason="سليم",
        refund_method="cash",
    )

    detail = await return_service.get_return(db_session, credit.id)
    line = detail["items"][0]
    assert line["stock_disposition"] == "restocked"
    assert line["batch_id"] == str(batch.id), "the lot the unit went back into"
    assert line["lot"] == batch.batch_number
    assert line["expiry"] == batch.expiry_date.isoformat()

    # And the lot a line names can no longer be rewritten to fabricate the unbatched case
    # (plan ٣.٦): which lot a unit went back into is part of the money trail, and a return line
    # that could be re-pointed at another lot is a return line whose cost can be re-pointed too.
    # The real unbatched case - a slice from an oversold sale - is written by the product at
    # insert time; what the guard removes is the ability to reach it afterwards by UPDATE.
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text("UPDATE return_items SET batch_id = NULL WHERE return_id = :r"),
                {"r": credit.id},
            )
    assert "append-only" in str(refused.value)


async def test_a_write_off_exactly_at_the_damaged_count_succeeds(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """S9. The existing test refuses 3 against 2 damaged and checks the count survived. It
    never proves the write-off that SHOULD go through, so a rule refusing every write-off
    would pass it."""
    med_id, barcode = await _make_med(db_session)
    batch = await _receive(db_session, actor, branch, med_id, qty="10")
    invoice = await _sell(db_session, actor, branch, barcode, "2")
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, invoice.id)).id,
                quantity=Decimal("2"),
                condition="damaged",
            )
        ],
        refund_method="cash",
    )
    await db_session.refresh(batch)
    assert batch.damaged_quantity == Decimal("2")

    await inventory_service.write_off_damaged(
        db_session, actor=actor, batch_id=batch.id, quantity=Decimal("2"), reason="تالف"
    )
    await db_session.refresh(batch)
    assert batch.damaged_quantity == Decimal(
        "0"
    ), "writing off exactly what was damaged did not clear the damaged count"


# --------------------------------------------------------------------------- #
# 8. THE DATABASE SAYS THE RULE IN A SENTENCE (20261222160000).
# --------------------------------------------------------------------------- #


async def test_a_disposition_with_no_condition_is_refused_in_words(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The service's rule, held where a service cannot be bypassed.

    A restock with no condition behind it is the one state that lets damaged stock
    become sellable: the condition is the only thing that decides it, so a row that
    records what happened to the units and not what the pharmacist said is a restock
    nobody can defend. The refusal names the rule and the line rather than reporting a
    constraint name, which is what a person at the counter needs to find the pack.
    """
    med_id, barcode = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id, qty="5")
    invoice = await _sell(db_session, actor, branch, barcode, "2")
    credit = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=(await _first_item(db_session, invoice.id)).id,
                quantity=Decimal("1"),
                condition="sound",
            )
        ],
        refund_method="cash",
    )
    line = await _return_line(db_session, credit.id)
    assert (line.condition, line.stock_disposition) == ("sound", "restocked")

    # The return is COMMITTED before the refused statement, or the rollback that ends the
    # refusal takes the return with it and there is nothing left to inspect - which is the
    # second reason the old last step could not work.
    line_id = line.id
    await db_session.commit()

    # The restock stays, the statement behind it is erased: refused, in words.
    with pytest.raises(DBAPIError) as exc:
        await db_session.execute(
            text("UPDATE return_items SET condition = NULL WHERE id = :i"), {"i": line.id}
        )
        await db_session.commit()
    message = str(exc.value).lower()
    assert "no condition" in message, message
    assert "pharmacist" in message, message
    await db_session.rollback()

    # The sentence is the DATABASE's, not one the service invented: it names the line and the
    # disposition, which only the trigger produces. A refactor that replaces the trigger with a
    # hand-written message fails here rather than passing on a sentence that reads correctly and
    # no longer comes from the rule.
    assert str(line_id) in str(exc.value), "the refusal does not name the line"
    assert "restocked" in str(exc.value), "the refusal does not name the disposition"
    assert "what the pharmacist said" in str(exc.value)

    # And nothing was written by the refused statement. A refresh is not the way to ask: the
    # instance belongs to a transaction the refusal ended, and refreshing it is what turned this
    # precise sentence into "Could not refresh instance" (2026-12-22). Read the row again.
    db_session.expunge_all()
    again = (
        await db_session.execute(select(ReturnItem).where(ReturnItem.id == line_id))
    ).scalar_one()
    assert (again.condition, again.stock_disposition) == ("sound", "restocked")


async def test_the_databases_sentence_reaches_the_caller_through_the_api(
    client, db_session: AsyncSession, actor: User, branch: Branch, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """The rule's sentence has to survive the whole path, not merely be produced.

    A rule enforced in the database is a rule whose message never reaches the person it is for
    unless something carries it. This is the carrier's test: the service writes a disposition
    without a condition (a code path that does not exist today and is exactly what the trigger
    guards against), the trigger refuses it, and the caller reads the trigger's own words in the
    response body - status, error code, and the sentence naming the line and the disposition.

    Without the translation the same fault surfaces as `InvalidRequestError: Could not refresh
    instance`, which is worse than no message: it names an ORM object to a pharmacist.
    """
    from tests.test_alerts_m6 import _login, _seed_role_user

    med_id, barcode = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id, qty="5")
    invoice = await _sell(db_session, actor, branch, barcode, "2")
    item = await _first_item(db_session, invoice.id)

    # The class itself stays usable for queries; only the construction is made to omit the
    # condition, which is the fault the trigger exists to catch.
    real_init = ReturnItem.__init__

    def _without_a_condition(self: object, **kwargs: object) -> None:
        kwargs["condition"] = None
        real_init(self, **kwargs)  # type: ignore[misc]

    monkeypatch.setattr(ReturnItem, "__init__", _without_a_condition)

    csrf = await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    refused = await client.post(
        "/api/v1/returns",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"cond-{uuid.uuid4().hex}"},
        json={
            "original_invoice_id": str(invoice.id),
            "lines": [
                {
                    "invoice_item_id": str(item.id),
                    "quantity": "1",
                    "condition": "sound",
                }
            ],
            "reason": "اختبار الجملة",
            "refund_method": "cash",
        },
    )
    assert refused.status_code == 422, refused.text
    body = refused.json()["error"]
    assert body["code"] == "E-VAL-001"
    assert "records a stock disposition" in body["message"], body["message"]
    assert "restocked" in body["message"], body["message"]
    assert "what the pharmacist said" in body["message"], body["message"]
