"""EDA dispense reporting (EPTTS): the dispense log, the flag, the site code and
the daily reconciliation.

What these tests exist to prevent, in the order the failure would hurt:

1. a dispense that cannot be reported is LOST — nothing pending, nothing failed,
   nothing to reconcile, because no row was ever written;
2. a pack that cannot be believed is dispensed anyway;
3. a pending dispense dies with the process;
4. production reports "success" without credentials;
5. the default path submits something to EDA before a pharmacy is registered;
6. the daily file quietly covers the wrong rows, or claims to be an EDA file.

No real EDA acceptance is claimed anywhere here: the adapter is the local
simulator, and the production path refuses it (fail-closed).
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import Settings as AppSettings
from pharmaos_api.config import get_settings
from pharmaos_api.errors import ApiError
from pharmaos_api.gs1 import normalize_gln
from pharmaos_api.models import (
    Branch,
    Invoice,
    Medication,
    MedicationPackaging,
    TtDispenseLog,
    TtEvent,
    User,
)
from pharmaos_api.services import config_service, inventory_service, sales_service
from pharmaos_api.services.compliance import fail_closed, tt_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests import drawer_support

FUTURE = pharmacy_today() + dt.timedelta(days=400)


def _code() -> str:
    """A 13-digit location code nobody else in the suite is using.

    The code is unique per site (uq_settings_eda_location_code), so tests that
    share one code would be sharing one site.
    """
    return f"{uuid.uuid4().int % 10**13:013d}"


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------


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
    """Reporting switched on, and the branch registered with a location code.

    The flag is OFF by default in the product; a test that exercises the
    reporting path has to opt in, exactly as a pharmacy would.
    """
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
    """A medication with one saleable box level and a scannable barcode."""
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
    quantity: int = 10,
) -> None:
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=FUTURE,
        quantity=Decimal(quantity),
        purchase_price=Decimal("1.00"),
        gtin=gtin,
        serials=serials,
    )


async def _sell(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    barcode: str,
    *,
    serials: list[str] | None,
) -> Invoice:
    # A SALE NOW NEEDS AN OPEN SHIFT, and this test file was written before that rule existed: on
    # dca011f create_sale ran without a session, and on this tree it answers 409
    # SESSION_REQUIRED_FOR_SALE
    # ("No shift is open, so the sale cannot be recorded"). Opening one here is the test catching up
    # with a product rule, not the rule being worked around - the alternative would be to weaken the
    # rule for tests, which is the one thing this register does not do.
    from sqlalchemy import select as _select

    from pharmaos_api.models import CashSession

    open_session = (
        (
            await db_session.execute(
                _select(CashSession).where(
                    CashSession.branch_id == branch.id,
                    CashSession.status == "open",
                    CashSession.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .first()
    )
    if open_session is None:
        # The tree's own helper: check-sale-session.py reads these files, and a drawer opened
        # through drawer_support is the one it recognises as a test that rings a real sale.
        await drawer_support.open_drawer(db_session, actor, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        serials=serials,
    )
    # A DIRECT SERVICE CALL HAS NO REQUEST BOUNDARY, so nothing commits the sale or the dispense
    # event it enqueued: db.py gives the transaction to the request (commit() is refused inside
    # one), and pos.py commits when the request ends. A test that calls create_sale directly is
    # therefore holding an uncommitted sale, and closing the session discards it - which is not
    # "a restart", it is "a sale that never happened". Committing here reproduces what the boundary
    # does, so the restart test measures the queue instead of measuring a rollback.
    await db_session.commit()
    return invoice


async def _log_rows(db_session: AsyncSession, branch: Branch) -> list[TtDispenseLog]:
    return list(
        (
            await db_session.execute(
                select(TtDispenseLog)
                .where(TtDispenseLog.branch_id == branch.id)
                .order_by(TtDispenseLog.created_at)
            )
        )
        .scalars()
        .all()
    )


# --------------------------------------------------------------------------
# 1. what was scanned, and what was not
# --------------------------------------------------------------------------


async def test_scanned_dispense_is_logged_complete(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"S-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])

    invoice = await _sell(db_session, actor, branch, barcode, serials=[serial])

    rows = await _log_rows(db_session, branch)
    assert len(rows) == 1
    row = rows[0]
    assert row.invoice_id == invoice.id
    assert row.quantity_dispensed == 1
    assert row.quantity_scanned == 1
    assert row.requires_serial is True
    assert row.status == tt_service.DISPENSE_COMPLETE
    assert row.reason is None


async def test_serialized_line_dispensed_without_a_scan_is_visible_not_lost(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The failure this whole table exists for.

    A serialized pack sold with nothing scanned produces no dispense event: a
    pack serial is the identity of the event, so there is nothing to send. Before
    the dispense log, that sale left NO row anywhere — not pending, not failed,
    not reconcilable. It is now a visible `unscanned` line with a reason.
    """
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    await _receive(
        db_session, actor, branch, med_id, gtin=g, serials=[f"U1-{uuid.uuid4().hex[:8]}"]
    )

    await _sell(db_session, actor, branch, barcode, serials=None)

    rows = await _log_rows(db_session, branch)
    assert len(rows) == 1, "the dispense must be recorded even though nothing was scanned"
    assert rows[0].status == tt_service.DISPENSE_UNSCANNED
    assert rows[0].quantity_scanned == 0
    assert rows[0].requires_serial is True
    assert rows[0].reason is not None and "no pack serial" in rows[0].reason

    # And the honest counterpart: no DISPENSE event was enqueued, because a
    # dispense event without a pack serial cannot exist. (The receive event for
    # the batch is there, and is reported separately.)
    dispense_events = (
        await db_session.execute(
            select(func.count(TtEvent.id)).where(
                TtEvent.branch_id == branch.id, TtEvent.event_type == "dispense"
            )
        )
    ).scalar_one()
    assert dispense_events == 0


async def test_non_serialized_line_is_not_required(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[])

    await _sell(db_session, actor, branch, barcode, serials=None)

    rows = await _log_rows(db_session, branch)
    assert len(rows) == 1
    assert rows[0].status == tt_service.DISPENSE_NOT_REQUIRED
    assert rows[0].requires_serial is False
    assert rows[0].reason is None


# --------------------------------------------------------------------------
# 2. a pack that cannot be believed is refused, with a reason
# --------------------------------------------------------------------------


async def test_unscannable_pack_is_refused_with_a_stated_reason(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[f"R-{uuid.uuid4().hex[:8]}"])

    ghost = f"GHOST-{uuid.uuid4().hex[:6]}"
    with pytest.raises(ApiError) as raised:
        await _sell(db_session, actor, branch, barcode, serials=[ghost])

    # The sentence names the pack and the reason, so a cashier can act on it.
    assert ghost in raised.value.message
    assert "was ever received in this branch" in raised.value.message

    # And the refusal is total: no sale, no dispense row. The API layer rolls
    # the request transaction back; checking from a fresh session proves nothing
    # was committed, rather than nothing was left in this session's memory.
    from pharmaos_api.db import get_session_factory

    await db_session.close()
    async with get_session_factory()() as fresh:
        invoices = (
            await fresh.execute(
                select(func.count(Invoice.id)).where(Invoice.branch_id == branch.id)
            )
        ).scalar_one()
        assert invoices == 0
        assert await _log_rows(fresh, branch) == []


# --------------------------------------------------------------------------
# 3. a pending dispense survives a restart
# --------------------------------------------------------------------------


async def test_pending_dispense_survives_a_restart(
    db_session: AsyncSession, actor: User, branch: Branch, reporting_on: str
) -> None:
    """The queue is the database, so a restart is a new session over the same rows."""
    from pharmaos_api.db import get_session_factory

    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"P-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])
    await _sell(db_session, actor, branch, barcode, serials=[serial])

    event = (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "dispense")
        )
    ).scalar_one()
    event_id, attempts_before = event.id, event.report_attempts
    assert event.status == "pending" and attempts_before == 0

    # Simulate the process ending: close this session and everything with it.
    await db_session.close()

    async with get_session_factory()() as fresh:
        result = await tt_service.drain(fresh, branch_id=branch.id, actor=None)
        # drain() submits and sets each event's status, but it does not commit: the caller owns the
        # transaction. Both real callers commit - the request boundary in routers/compliance.py, and
        # unit_of_work() in cli.py, which commits on a clean exit (db.py:340-351). A test that
        # closes the session without committing is simulating a crash in the middle of the drain,
        # which is a different question from the one this test asks.
        await fresh.commit()

    assert result["reported"] == 2  # the receive event and the dispense event
    async with get_session_factory()() as again:
        survived = await again.get(TtEvent, event_id)
        assert survived is not None, "the pending event must still be there after a restart"
        assert survived.status == "reported"
        assert survived.report_attempts == attempts_before + 1


# --------------------------------------------------------------------------
# 4. production refuses a simulator; no credentials, no "success"
# --------------------------------------------------------------------------


async def test_production_without_credentials_reports_nothing(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    reporting_on: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"C-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])
    await _sell(db_session, actor, branch, barcode, serials=[serial])

    production = AppSettings(pharmaos_env="production")
    assert production.is_production
    monkeypatch.setattr(fail_closed, "get_settings", lambda: production)

    result = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)

    assert result["reported"] == 0
    assert result["skipped_fail_closed"] == 2  # the receive event and the dispense event
    event = (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "dispense")
        )
    ).scalar_one()
    assert event.status == "pending", "production must not mark a simulated report as done"
    assert event.report_attempts == 0, "a refusal is not an attempt"
    assert event.reported_at is None


# --------------------------------------------------------------------------
# 5. the simulator path, end to end, carrying the site
# --------------------------------------------------------------------------


async def test_simulator_reports_end_to_end_with_the_location_code(
    db_session: AsyncSession, actor: User, branch: Branch, reporting_on: str
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"E-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])
    await _sell(db_session, actor, branch, barcode, serials=[serial])

    result = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)
    assert result["reported"] == 2  # the receive event and the dispense event

    event = (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "dispense")
        )
    ).scalar_one()
    assert event.status == "reported"
    assert event.payload is not None
    # A dispense with no site is not a dispense event EDA can use.
    assert event.payload["location_code"] == reporting_on
    assert event.payload["serial_number"] == serial

    audited = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM audit_logs WHERE action = 'tt_event.reported' "
                "AND branch_id = :b"
            ).bindparams(b=branch.id)
        )
    ).scalar_one()
    assert audited == 2


# --------------------------------------------------------------------------
# 6. the default is off, and off reports nothing
# --------------------------------------------------------------------------


async def test_reporting_is_off_by_default_and_off_reports_nothing(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    assert AppSettings().eda_tt_reporting_enabled is False, "the flag must default to OFF"

    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"D-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])
    await _sell(db_session, actor, branch, barcode, serials=[serial])

    result = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)

    assert result["enabled"] is False
    assert result["reported"] == 0
    assert result["skipped_disabled"] == 2
    events = (
        (await db_session.execute(select(TtEvent).where(TtEvent.branch_id == branch.id)))
        .scalars()
        .all()
    )
    assert {e.status for e in events} == {"pending"}
    assert {e.report_attempts for e in events} == {0}

    # The local record is written regardless — a pharmacy that registers later
    # still has its own history.
    assert len(await _log_rows(db_session, branch)) == 1


# --------------------------------------------------------------------------
# 7. an unregistered branch: pending, actionable, and it heals
# --------------------------------------------------------------------------


async def test_missing_location_code_leaves_events_pending_then_heals(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "eda_tt_reporting_enabled", True)

    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"H-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])
    await _sell(db_session, actor, branch, barcode, serials=[serial])

    result = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)
    assert result["reported"] == 0
    assert result["skipped_missing_location_code"] == 2

    event = (
        await db_session.execute(
            select(TtEvent).where(TtEvent.branch_id == branch.id, TtEvent.event_type == "dispense")
        )
    ).scalar_one()
    assert event.status == "pending"
    assert event.report_attempts == 0
    assert event.last_error is not None and "location code" in event.last_error

    # Register the branch: the backlog reports itself with the code it now has,
    # instead of carrying a permanent gap for everything sold before.
    code = _code()
    await config_service.upsert_settings(
        db_session,
        actor=actor,
        branch_id=branch.id,
        values={"pharmacy_name": "صيدلية", "eda_location_code": code},
    )
    healed = await tt_service.drain(db_session, branch_id=branch.id, actor=actor)
    assert healed["reported"] == 2
    await db_session.refresh(event)
    assert event.status == "reported"
    assert event.payload is not None and event.payload["location_code"] == code


# --------------------------------------------------------------------------
# 8. one pharmacy day, one reconciliation file
# --------------------------------------------------------------------------


async def test_day_boundary_produces_the_daily_reconciliation(
    db_session: AsyncSession, actor: User, branch: Branch, reporting_on: str
) -> None:
    g = _gtin()
    med_id, barcode = await _make_med(db_session, gtin=g)
    serial = f"L-{uuid.uuid4().hex[:8]}"
    await _receive(db_session, actor, branch, med_id, gtin=g, serials=[serial])

    # Today: one scanned dispense (complete) and one unscanned (unscanned).
    today_invoice = await _sell(db_session, actor, branch, barcode, serials=[serial])
    yesterday_invoice = await _sell(db_session, actor, branch, barcode, serials=None)

    # Move the second sale's record back a day: the file must not include it.
    await db_session.execute(
        text(
            "UPDATE tt_dispense_log SET created_at = created_at - interval '1 day' "
            "WHERE invoice_id = :i"
        ).bindparams(i=yesterday_invoice.id)
    )
    await db_session.commit()

    today = pharmacy_today()
    result = await tt_service.dispense_reconciliation(db_session, branch_id=branch.id, day=today)

    rows = result["rows"]
    population = result["population"]
    assert len(rows) == 1, "only today's dispensed line belongs in today's file"
    assert rows[0]["invoice_number"] == today_invoice.invoice_number
    assert rows[0]["status"] == tt_service.DISPENSE_COMPLETE
    assert rows[0]["serials"] == [serial]

    # The population is stated, not implied.
    assert population["dispense_lines"] == 1
    assert population["by_status"] == {tt_service.DISPENSE_COMPLETE: 1}
    assert population["pending_lines"] == 0
    assert population["location_code"] == reporting_on
    # Neither event has been drained in this test: one receive, one dispense.
    assert population["tt_events_pending"] == 2
    assert population["day"] == today.isoformat()

    csv_text = str(result["csv"])
    first_line = csv_text.splitlines()[0]
    # The file must never be mistaken for an EDA submission format.
    assert "NOT an EDA submission format" in first_line
    assert "dispense_lines=1" in csv_text
    assert today_invoice.invoice_number in csv_text
    assert serial in csv_text
    assert yesterday_invoice.invoice_number not in csv_text

    # Yesterday's own file has yesterday's row, and says so.
    yesterday = await tt_service.dispense_reconciliation(
        db_session, branch_id=branch.id, day=today - dt.timedelta(days=1)
    )
    assert len(yesterday["rows"]) == 1
    assert yesterday["rows"][0]["invoice_number"] == yesterday_invoice.invoice_number
    assert yesterday["rows"][0]["status"] == tt_service.DISPENSE_UNSCANNED
    assert yesterday["population"]["pending_lines"] == 1


# --------------------------------------------------------------------------
# 9. the location code: shape only, check digit deliberately not enforced
# --------------------------------------------------------------------------


def _gs1_check_digit(first12: str) -> int:
    total = 0
    for i, ch in enumerate(reversed(first12)):
        total += int(ch) * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10


async def test_location_code_shape_is_enforced_and_the_check_digit_is_not(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    # 13 digits whose GS1 check digit is WRONG: EDA's own worked example in
    # EDREX.NP.CIP.006 fails the GS1 check digit, so enforcing it would refuse
    # the authority's own example. Shape only.
    first12 = f"{uuid.uuid4().int % 10**12:012d}"
    correct = _gs1_check_digit(first12)
    wrong = (correct + 1) % 10
    bad_check_digit_code = f"{first12}{wrong}"
    assert normalize_gln(bad_check_digit_code) == bad_check_digit_code

    # Spaces and hyphens come off a code copied from a registration letter.
    spaced = f"{uuid.uuid4().int % 10**13:013d}"
    assert normalize_gln(f" {spaced[:3]} {spaced[3:7]}-{spaced[7:]} ") == spaced

    settings = await config_service.upsert_settings(
        db_session,
        actor=actor,
        branch_id=branch.id,
        values={"pharmacy_name": "صيدلية", "eda_location_code": bad_check_digit_code},
    )
    assert settings.eda_location_code == bad_check_digit_code

    for bad in ("100123456789", "10012345678901", "10012345678ab"):
        with pytest.raises(ApiError):
            await config_service.upsert_settings(
                db_session,
                actor=actor,
                branch_id=branch.id,
                values={"pharmacy_name": "صيدلية", "eda_location_code": bad},
            )
