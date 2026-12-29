"""EDA dispense REVERSAL: a returned pack must undo its dispense, or say why not.

A dispense event is the record of what the patient received. A return that takes
the pack back leaves that record false unless it is reversed, so:

1. a return that NAMES a pack serial reverses exactly that dispense event;
2. a return that names no serial reverses nothing and records that plainly,
   because the dispense is still standing;
3. a pack that was not dispensed in that sale cannot be reversed at all;
4. the reversal travels through the same outbox, under the same flag, and is
   never marked reported without the reporting path enabled.

No real EDA acceptance is claimed: the adapter is the local simulator.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import get_settings
from pharmaos_api.errors import ApiError
from pharmaos_api.models import (
    Branch,
    CashSession,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationPackaging,
    PackSerial,
    TtDispenseLog,
    TtEvent,
    User,
)
from pharmaos_api.services import config_service, inventory_service, return_service, sales_service
from pharmaos_api.services.compliance import tt_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests import drawer_support

FUTURE = pharmacy_today() + dt.timedelta(days=400)


def _code() -> str:
    return f"{uuid.uuid4().int % 10**13:013d}"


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
async def reporting_on(
    monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession, branch: Branch, actor: User
) -> str:
    code = _code()
    monkeypatch.setattr(get_settings(), "eda_tt_reporting_enabled", True)
    await config_service.upsert_settings(
        db_session,
        actor=actor,
        branch_id=branch.id,
        values={"pharmacy_name": "صيدلية الاختبار", "eda_location_code": code},
    )
    return code


def _gtin() -> str:
    return f"{uuid.uuid4().int % 10**14:014d}"


async def _make_med(db_session: AsyncSession, *, gtin: str) -> tuple[str, str]:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"T {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", gtin=gtin)
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("50.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    from pharmaos_api.models import MedicationBarcode

    barcode = f"625{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    return str(med.id), barcode


async def _receive(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    med_id: str,
    *,
    gtin: str,
    serials: list[str],
) -> None:
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=FUTURE,
        quantity=Decimal(max(len(serials), 10)),
        purchase_price=Decimal("1.00"),
        gtin=gtin,
        serials=serials,
    )


async def _ensure_shift_open(db_session: AsyncSession, actor: User, branch: Branch) -> None:
    # A SALE NOW NEEDS AN OPEN SHIFT (409 SESSION_REQUIRED_FOR_SALE, "No shift is open, so the sale
    # cannot be recorded"). This file was written against dca011f, where create_sale ran without a
    # session. Opening one here is the test catching up with the product rule; the alternative would
    # be to weaken the rule for tests, which this register does not do.
    existing = (
        (
            await db_session.execute(
                select(CashSession).where(
                    CashSession.branch_id == branch.id,
                    CashSession.status == "open",
                    CashSession.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .first()
    )
    if existing is None:
        # THE TREE'S OWN HELPER, not a hand-built row: check-sale-session.py reads these files and
        # a sale that opens its drawer through drawer_support is what it recognises.
        await drawer_support.open_drawer(db_session, actor, branch.id)


async def _sell_with_scan(
    db_session: AsyncSession, actor: User, branch: Branch, barcode: str, serial: str
) -> Invoice:
    await _ensure_shift_open(db_session, actor, branch)
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        serials=[serial],
    )


async def _item(db_session: AsyncSession, invoice_id: uuid.UUID) -> InvoiceItem:
    return (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice_id)))
        .scalars()
        .first()
    )


async def _dispense_event(db_session: AsyncSession, branch: Branch) -> TtEvent:
    return (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "dispense")
        )
    ).scalar_one()


async def _log_row(db_session: AsyncSession, invoice_item_id: uuid.UUID) -> TtDispenseLog:
    return (
        await db_session.execute(
            select(TtDispenseLog).where(TtDispenseLog.invoice_item_id == invoice_item_id)
        )
    ).scalar_one()


# --------------------------------------------------------------------------
# 1. a named pack reverses its dispense
# --------------------------------------------------------------------------


async def test_return_naming_a_pack_reverses_its_dispense(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"RV-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])

    invoice = await _sell_with_scan(db_session, actor, branch, barcode, serial)
    dispense = await _dispense_event(db_session, branch)
    item = await _item(db_session, invoice.id)

    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        serials=[serial],
    )

    reversal = (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "return")
        )
    ).scalar_one()
    assert (
        reversal.reverses_event_id == dispense.id
    ), "the return event must name the dispense event it undoes"
    assert reversal.serial_number == serial
    assert reversal.status == "pending"

    pack = (
        await db_session.execute(select(PackSerial).where(PackSerial.serial_number == serial))
    ).scalar_one()
    assert pack.status == "returned"

    log = await _log_row(db_session, item.id)
    assert log.reversal_status == tt_service.REVERSAL_REVERSED
    assert log.quantity_returned == 1
    assert log.reversal_reason is None


# --------------------------------------------------------------------------
# 2. a return with no serial says what it cannot reverse
# --------------------------------------------------------------------------


async def test_return_without_a_serial_says_it_cannot_reverse(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The false record this lane exists to prevent.

    The pack came back, the dispense event says it went out to a patient. With no
    serial named we cannot know WHICH pack came back, so nothing is reversed — and
    that is recorded, not left looking clean.
    """
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"NS-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])

    invoice = await _sell_with_scan(db_session, actor, branch, barcode, serial)
    dispense = await _dispense_event(db_session, branch)
    item = await _item(db_session, invoice.id)

    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        # no serials named
    )

    reversals = (
        await db_session.execute(
            select(func.count(TtEvent.id)).where(
                TtEvent.branch_id == branch.id, TtEvent.event_type == "return"
            )
        )
    ).scalar_one()
    assert reversals == 0, "nothing may be reversed when no pack was named"

    log = await _log_row(db_session, item.id)
    assert log.reversal_status == tt_service.REVERSAL_UNREVERSIBLE
    assert log.quantity_returned == 1
    assert log.reversal_reason is not None
    assert "no pack serial named" in log.reversal_reason
    assert "still stands" in log.reversal_reason

    # The dispense event is untouched: it is still the record of what went out.
    await db_session.refresh(dispense)
    assert dispense.status in ("pending", "reported")
    assert dispense.is_deleted is False


# --------------------------------------------------------------------------
# 3. a pack that was not dispensed here cannot be reversed
# --------------------------------------------------------------------------


async def test_return_of_a_pack_not_dispensed_in_that_sale_is_refused(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    mine = f"A-{uuid.uuid4().hex[:8]}"
    theirs = f"B-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[mine, theirs])

    first = await _sell_with_scan(db_session, actor, branch, barcode, mine)
    await _sell_with_scan(db_session, actor, branch, barcode, theirs)
    item = await _item(db_session, first.id)

    with pytest.raises(ApiError) as raised:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=first.id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
                )
            ],
            serials=[theirs],  # dispensed in the OTHER sale
        )
    assert theirs in raised.value.message
    # The sentence names the invoice the return was opened against, which is the
    # one that does not contain this pack.
    assert first.invoice_number in raised.value.message

    # Nothing persisted: the refusal is total. The service wrote through THIS session and left a
    # row in it before raising, so a read inside the same transaction sees the refusal's own debris
    # and reports it as persistence - which is what the first version of this line measured. The
    # rollback is what makes the question answerable: after it the session sees only committed
    # rows, and there must be none. One session, no second transaction to own.
    # The id is read BEFORE the rollback: the rollback expires every ORM object in the session, and
    # touching one afterwards is a lazy refresh from a non-greenlet context.
    branch_id = branch.id
    await db_session.rollback()
    returns = (
        await db_session.execute(
            text("SELECT count(*) FROM returns WHERE branch_id = :b").bindparams(b=branch_id)
        )
    ).scalar_one()
    assert returns == 0
    reversals = (
        await db_session.execute(
            select(func.count(TtEvent.id)).where(
                TtEvent.branch_id == branch_id, TtEvent.event_type == "return"
            )
        )
    ).scalar_one()
    assert reversals == 0


async def test_return_cannot_take_back_more_packs_than_units(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    one = f"C1-{uuid.uuid4().hex[:8]}"
    two = f"C2-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[one, two])

    # Two packs dispensed in one sale; a return of ONE unit that names both.
    await _ensure_shift_open(db_session, actor, branch)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        serials=[one, two],
    )
    item = await _item(db_session, invoice.id)

    with pytest.raises(ApiError) as raised:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice.id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
                )
            ],
            serials=[one, two],
        )
    assert "2 pack serial(s)" in raised.value.message
    assert "1 unit(s)" in raised.value.message


# --------------------------------------------------------------------------
# 4. the reversal travels through the same outbox, under the same flag
# --------------------------------------------------------------------------


async def test_reversal_is_reported_through_the_outbox(
    db_session: AsyncSession, actor: User, branch: Branch, reporting_on: str
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"OB-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])

    invoice = await _sell_with_scan(db_session, actor, branch, barcode, serial)
    item = await _item(db_session, invoice.id)
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        serials=[serial],
    )

    result = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)
    # receive + dispense + return
    assert result["reported"] == 3

    reversal = (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "return")
        )
    ).scalar_one()
    assert reversal.status == "reported"
    assert reversal.payload is not None
    assert reversal.payload["location_code"] == reporting_on
    assert reversal.payload["reverses_event_id"] == str(reversal.reverses_event_id)
    assert reversal.payload["event_type"] == "return"


async def test_reversal_stays_pending_when_reporting_is_off(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"OF-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])

    invoice = await _sell_with_scan(db_session, actor, branch, barcode, serial)
    item = await _item(db_session, invoice.id)
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        serials=[serial],
    )

    result = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)
    assert result["enabled"] is False
    assert result["reported"] == 0
    reversal = (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "return")
        )
    ).scalar_one()
    assert reversal.status == "pending"
    assert reversal.report_attempts == 0


# --------------------------------------------------------------------------
# 5. the review set: a clean dispense can still need a human
# --------------------------------------------------------------------------


async def test_review_set_catches_a_return_that_could_not_be_reversed(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The dispense itself was clean; the RETURN is what needs a person.

    A review list filtered only on the dispense verdict would miss this row
    entirely, which is the same "nothing to see" failure in a new place.
    """
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    clean = f"OK-{uuid.uuid4().hex[:8]}"
    returned = f"RT-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[clean, returned])

    # One sale dispensed and scanned cleanly; a second one comes back unnamed.
    first = await _sell_with_scan(db_session, actor, branch, barcode, clean)
    second = await _sell_with_scan(db_session, actor, branch, barcode, returned)
    item = await _item(db_session, second.id)
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=second.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        # no serial named: nothing can be reversed
    )

    review, total = await tt_service.dispense_log(
        db_session, branch_id=branch.id, needs_human=True, limit=50
    )
    assert total == 1
    assert review[0]["invoice_number"] == second.invoice_number
    assert review[0]["status"] == tt_service.DISPENSE_COMPLETE
    assert review[0]["reversal_status"] == tt_service.REVERSAL_UNREVERSIBLE
    assert review[0]["reversal_reason"] is not None

    # The clean line is not in the review set, but it is still in the day's log.
    everything, day_total = await tt_service.dispense_log(db_session, branch_id=branch.id, limit=50)
    assert day_total == 2
    assert {row["invoice_number"] for row in everything} == {
        first.invoice_number,
        second.invoice_number,
    }
