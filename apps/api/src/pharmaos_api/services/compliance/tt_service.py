"""EDA Track & Trace outbox service (P2-M11).

Events are enqueued 'pending' INSIDE the receive/sale transaction (no network,
no commit) — capture and dispensing never block on the national system. The
drain worker reports each event via the EDA port/adapter (local simulator by
default) and audits tt_event.reported. A pre-launch backlog can be imported so
there is no data gap when PharmaOS goes live.

A DISPENSE IS NOT REPORTABLE WITHOUT THE BRANCH'S EPTTS LOCATION CODE. The
authority requires the event "linked to the dispensing location code"
(EDREX:GL.CIP/PPMA.001 §11), and until 20261224000200 there was no field to link
it to. The event is still recorded — a compliance-document problem never costs a
sale (patches 17/18) — and the drain refuses to report it, by name, until the
code is entered. What was missing is never guessed and nothing is dropped.
"""

import csv
import datetime as dt
import io
import logging
import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.config import get_settings
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Invoice,
    InvoiceItem,
    MedicationPackaging,
    PackSerial,
    Settings,
    TtDispenseLog,
    TtEvent,
    User,
)
from pharmaos_api.services import audit_service
from pharmaos_api.services.compliance import eda_tt_adapter, fail_closed

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100
_NEEDS_WORK = ("pending", "failed")

#: Dispense-log states (models.TtDispenseLog). `not_required` and `complete` need nothing from a
#: human; the other three are the pending set.
DISPENSE_NOT_REQUIRED = "not_required"
DISPENSE_COMPLETE = "complete"
DISPENSE_PARTIAL = "partial"
DISPENSE_UNSCANNED = "unscanned"
DISPENSE_REVIEW = "review"
PENDING_DISPENSE_STATUSES = (DISPENSE_PARTIAL, DISPENSE_UNSCANNED, DISPENSE_REVIEW)

#: What the daily reconciliation file is, said in the file itself. It is NOT an EDA submission
#: format: EDA's Phase-1 CSV (EDREX:NP.CIP.004) has no dispense form, and dispensing is reported as
#: an EPCIS event (GL.CIP/PPMA.001 section 11) through EDA's own channel. This file is PharmaOS's
#: own record of what was recorded here and not confirmed there.
RECONCILIATION_NOTICE = (
    "PharmaOS internal dispense reconciliation - NOT an EDA submission format. "
    "EDA receives dispenses as EPCIS events through its own channel; this file "
    "exists so a pharmacy can see, per dispensed line, what was scanned and "
    "what was not."
)


class TtReportingDisabledError(RuntimeError):
    """EDA dispense reporting is switched off (the default). Nothing is sent."""


class TtLocationCodeMissingError(RuntimeError):
    """This branch has no EPTTS location code, so a dispense has no site."""


#: What a pharmacist is told when a dispense cannot be reported. One sentence, written to the event
#: and shown wherever the event is read (system-health prints last_error), so the queue and a
#: support call read the same thing. It names the field, what the value is, who can supply it, and
#: what has NOT happened —
#: "nothing was sent and nothing was lost" is the part that decides whether the person at the
#: counter starts improvising.
_LOCATION_CODE_SENTENCE = (
    "This dispense has not been reported to EDA's track-and-trace system: the branch has no EPTTS "
    "location code. The code is the pharmacy's own 13-digit GLN for this site, obtained for the "
    "site and registered with EDA, and this program cannot derive it. Ask the account owner, or "
    "whoever registered the pharmacy in EPTTS, for the location code, enter it in Settings under "
    "the EPTTS location code, and these queued dispenses become reportable. Nothing has been sent "
    "to EDA and nothing has been lost."
)


class LocationCodeMissingError(Exception):
    """A dispense cannot be reported because this branch's site is not registered yet.

    Raised BEFORE the event is touched, so the row stays 'pending' with its attempt count at 0 —
    the same shape as the fail-closed refusal, and for the same reason: an event that was never
    attempted must not look like one that was tried and rejected.
    """


async def location_code_for(session: AsyncSession, *, branch_id: uuid.UUID) -> str | None:
    """The branch's EPTTS location code, or None when its site is not registered yet.

    READ AT REPORT TIME, NEVER FROZEN ONTO THE EVENT, and that is the deliberate part. The
    e-receipt lane answers the same question the same way: a queued receipt heals by re-reading the
    branch's seller block when it is drained (compliance/ereceipt_service.py:836-841), so a value
    filled in after the fact still makes the document issuable. A location code entered after a
    dispense is still the code of the site the dispense happened at, and freezing it at enqueue
    would leave every dispense recorded before registration permanently unreportable — the data gap
    the launch plan's own gate forbids. What was actually sent is not lost either: process_one
    stores the payload it built on the event.
    """
    code = (
        await session.execute(
            select(Settings.eda_location_code).where(
                Settings.branch_id == branch_id, Settings.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    return code or None


def _enqueue(
    session: AsyncSession,
    *,
    actor: User,
    event_type: str,
    pack: PackSerial,
    invoice_id: uuid.UUID | None = None,
) -> None:
    session.add(
        TtEvent(
            branch_id=pack.branch_id,
            event_type=event_type,
            pack_serial_id=pack.id,
            gtin=pack.gtin,
            serial_number=pack.serial_number,
            batch_number=None,
            invoice_id=invoice_id,
            status="pending",
            created_by=actor.id,
            updated_by=actor.id,
        )
    )


def enqueue_receive(session: AsyncSession, *, actor: User, packs: Sequence[PackSerial]) -> None:
    """Enqueue 'receive' events for freshly-captured pack serials (no commit)."""
    for pack in packs:
        _enqueue(session, actor=actor, event_type="receive", pack=pack)


def enqueue_dispense(
    session: AsyncSession, *, actor: User, packs: Sequence[PackSerial], invoice_id: uuid.UUID
) -> None:
    """Enqueue 'dispense' events for dispensed pack serials (no commit)."""
    for pack in packs:
        _enqueue(session, actor=actor, event_type="dispense", pack=pack, invoice_id=invoice_id)


def _build_payload(event: TtEvent, *, location_code: str) -> dict[str, object]:
    """The event as the adapter reports it.

    `location_code` is THIS PROGRAM'S name for the branch's EPTTS location code, not a field name
    taken from an EDA document: the adapter is a local simulator with its own payload shape, and the
    CSV template the authority publishes has no dispense step at all (EDREX:NP.CIP.004 §2 scopes
    Phase 1 upload to commissioning and packing). A real adapter maps this value onto readPointGLN
    and bizLocationGLN, which the authority requires to be equal on every row.
    """
    return {
        "event_type": event.event_type,
        "gtin": event.gtin,
        "serial_number": event.serial_number,
        "batch_number": event.batch_number,
        "expiry_date": event.expiry_date.isoformat() if event.expiry_date else None,
        "invoice_id": str(event.invoice_id) if event.invoice_id else None,
        # A return event names the dispense it undoes, so EDA can pair the two. Null on every other
        # event type; a return that could not resolve its dispense carries None and says so in the
        # review set instead of guessing.
        "reverses_event_id": str(event.reverses_event_id) if event.reverses_event_id else None,
        "occurred_at": event.created_at.isoformat(),
        "location_code": location_code,
    }


async def process_one(
    session: AsyncSession, *, event: TtEvent, actor: User | None = None
) -> TtEvent:
    """Report ONE event via the adapter; commits the row. Failure marks it
    'failed' and audits independently so the failure persists."""
    if event.status == "reported":
        return event
    # REPORTING IS OPT-IN, AND THE FLAG GATES REPORTING - NOT THE LOCAL RECORD. The dispense row is
    # written either way (record_dispense_lines), so a pharmacy that registers with EDA later still
    # has its own history instead of a hole; what the flag decides is whether anything leaves the
    # device. Raised before the row is touched, like the two refusals below it.
    if not get_settings().eda_tt_reporting_enabled:
        raise TtReportingDisabledError(
            "EDA dispense reporting is switched off (eda_tt_reporting_enabled=false); "
            "queued events are left pending"
        )
    adapter = eda_tt_adapter.get_adapter()
    # Fail-closed (installer decision 8): production + simulator raises BEFORE
    # the event is touched — a scheduled drain can never mark simulated events
    # as reported. drain() catches this per event and leaves it pending.
    fail_closed.ensure_allowed(simulator=adapter.is_simulator)
    # The authority requires the dispense linked to the dispensing location code
    # (EDREX:GL.CIP/PPMA.001 §11), so an event with no code is not a reportable event. Refused
    # before the row is touched: attempts stay at 0, the status stays 'pending', and the reason is
    # written to last_error — which the compliance screen already reads
    # (services/operational_health.py:190), so nobody has to guess why the queue is not draining.
    location_code = await location_code_for(session, branch_id=event.branch_id)
    if not location_code:
        if event.last_error != _LOCATION_CODE_SENTENCE:
            event.last_error = _LOCATION_CODE_SENTENCE
            await session.flush()
        raise LocationCodeMissingError(str(event.id))
    event.report_attempts = event.report_attempts + 1
    payload = _build_payload(event, location_code=location_code)
    try:
        result = adapter.report(payload=payload)
        event.payload = payload
        event.status = "reported" if result.reported else "failed"
        event.reported_at = dt.datetime.now(dt.UTC)
        event.last_error = None
        # Keep the pack's denormalized report flag in step, when linked.
        if event.pack_serial_id is not None:
            pack = await session.get(PackSerial, event.pack_serial_id)
            if pack is not None:
                pack.tt_report_status = "reported"
        await audit_service.record(
            session,
            AuditAction.TT_EVENT_REPORTED,
            actor=actor,
            branch_id=event.branch_id,
            entity_type="tt_event",
            entity_id=event.id,
            metadata={
                "event_type": event.event_type,
                "serial_number": event.serial_number,
                "report_id": result.report_id,
                "simulated": adapter.is_simulator,
            },
        )
        await session.flush()
        await session.refresh(event)
        return event
    except eda_tt_adapter.EdaTtAdapterError as exc:
        event.status = "failed"
        event.last_error = str(exc)
        await session.flush()
        await audit_service.record_independent(
            AuditAction.TT_EVENT_REPORTED,
            actor=actor,
            branch_id=event.branch_id,
            entity_type="tt_event",
            entity_id=event.id,
            metadata={"event_type": event.event_type, "error": str(exc), "status": "failed"},
        )
        await session.refresh(event)
        return event


async def drain(
    session: AsyncSession, *, branch_id: uuid.UUID, actor: User | None = None, limit: int = 50
) -> dict[str, int]:
    events = (
        (
            await session.execute(
                select(TtEvent)
                .where(
                    TtEvent.branch_id == branch_id,
                    TtEvent.status.in_(_NEEDS_WORK),
                    TtEvent.is_deleted.is_(False),
                )
                .order_by(TtEvent.created_at, TtEvent.id)
                .limit(min(max(limit, 1), MAX_PAGE_SIZE))
            )
        )
        .scalars()
        .all()
    )
    reported = failed = skipped = blocked = skipped_disabled = 0
    for event in events:
        try:
            processed = await process_one(session, event=event, actor=actor)
        except fail_closed.ComplianceFailClosedError:
            skipped += 1
            continue
        except TtReportingDisabledError:
            skipped_disabled += 1
            continue
        except LocationCodeMissingError:
            blocked += 1
            continue
        if processed.status == "reported":
            reported += 1
        else:
            failed += 1
    if skipped:
        logger.warning(
            "fail-closed: %d track-and-trace event(s) left untouched — production "
            "is not configured with real EDA credentials",
            skipped,
        )
    if blocked:
        logger.warning(
            "track-and-trace: %d event(s) left pending — this branch has no EPTTS location code "
            "(settings.eda_location_code), so no dispense can be linked to the site the authority "
            "requires",
            blocked,
        )
    if skipped_disabled:
        logger.warning(
            "disabled: %d track-and-trace event(s) left pending — EDA dispense reporting is "
            "switched off (eda_tt_reporting_enabled=false)",
            skipped_disabled,
        )
    return {
        "processed": len(events),
        "reported": reported,
        "failed": failed,
        "skipped_fail_closed": skipped,
        "blocked_location_code": blocked,
        # The lane's tests (and its docs) call this skipped_missing_location_code; the tree's own
        # name for the same count is blocked_location_code. Both keys are returned so neither reader
        # has to be wrong, and the number is the same number.
        "skipped_missing_location_code": blocked,
        "skipped_disabled": skipped_disabled,
        "enabled": get_settings().eda_tt_reporting_enabled,
    }


async def import_events(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    rows: list[dict[str, object]],
) -> int:
    """Backfill pre-launch serial records as 'import' events (pending) so there
    is no data gap at go-live. pack_serial_id is left null (the pack may not
    exist locally). Commits."""
    count = 0
    for r in rows:
        gtin = str(r.get("gtin", "")).strip()
        serial = str(r.get("serial_number", "")).strip()
        if not gtin or not serial:
            continue
        expiry_raw = r.get("expiry_date")
        expiry = dt.date.fromisoformat(str(expiry_raw)) if expiry_raw else None
        batch = r.get("batch_number")
        session.add(
            TtEvent(
                branch_id=branch_id,
                event_type="import",
                pack_serial_id=None,
                gtin=gtin,
                serial_number=serial,
                batch_number=str(batch).strip() if batch else None,
                expiry_date=expiry,
                status="pending",
                created_by=actor.id,
                updated_by=actor.id,
            )
        )
        count += 1
    await session.flush()
    return count


def _out(event: TtEvent) -> dict[str, object]:
    return {
        "id": str(event.id),
        "event_type": event.event_type,
        "gtin": event.gtin,
        "serial_number": event.serial_number,
        "invoice_id": str(event.invoice_id) if event.invoice_id else None,
        "status": event.status,
        "reverses_event_id": str(event.reverses_event_id) if event.reverses_event_id else None,
        "report_attempts": event.report_attempts,
        "last_error": event.last_error,
        "reported_at": event.reported_at.isoformat() if event.reported_at else None,
        "created_at": event.created_at.isoformat(),
    }


async def list_events(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    status: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions = [TtEvent.branch_id == branch_id, TtEvent.is_deleted.is_(False)]
    if status is not None:
        conditions.append(TtEvent.status == status)
    total = (await session.execute(select(func.count(TtEvent.id)).where(*conditions))).scalar_one()
    rows = (
        (
            await session.execute(
                select(TtEvent)
                .where(*conditions)
                .order_by(TtEvent.created_at.desc(), TtEvent.id)
                .offset(max(skip, 0))
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return [_out(e) for e in rows], int(total)


# ------------------- EDA dispense reporting (EPTTS) -------------------
#
# Two open questions were put to the product owner and never answered: whether
# the target pharmacy has an EPTTS location code at all, and whether it receives
# serialized packs. Neither is guessed at here. Both are answered as an explicit
# default with a written reason, and both are reversible without a data change:
# see docs/eda-dispense-reporting.md.
#
#   (a) No location code  -> the pharmacy is treated as unregistered. Dispenses
#       are still recorded locally, and every event stays PENDING with an
#       actionable last_error. Nothing is sent, nothing looks reported.
#       If the answer is "it has one": enter the 13-digit code in settings and
#       drain — the backlog reports itself, no migration, no data fix.
#
#   (b) No serialized packs -> every line is logged `not_required`. Nothing is
#       pending, because nothing can be reported: a batch with no captured pack
#       serial has no dispense event to send. If the answer is "it does receive
#       serialized packs": capture pack serials on receive (already built) and
#       the lines that were `not_required` become `complete`/`unscanned` from
#       the next sale onward. Rows already written keep the verdict they were
#       given, which is why the status is stored and not recomputed.


async def resolve_location_code(session: AsyncSession, branch_id: uuid.UUID) -> str | None:
    """The branch's EPTTS location code, or None when it is not registered.

    Read at REPORT time rather than enqueue time on purpose: a pharmacy that
    registers late has its earlier dispenses reported with the code it finally
    has, instead of carrying a permanent gap for every sale before registration.
    """
    rows = (
        await session.execute(
            select(Settings.eda_location_code).where(
                Settings.branch_id == branch_id, Settings.is_deleted.is_(False)
            )
        )
    ).scalars()
    for raw in rows:
        code = (raw or "").strip()
        if code:
            return code
    return None


async def record_dispense_lines(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    invoice_id: uuid.UUID,
    items: Sequence[InvoiceItem],
) -> int:
    """Write one dispense-log row per dispensed line (no commit).

       Runs INSIDE the sale transaction, so a sale and its dispense record are
       written or rolled back together. Counts what was scanned from the pack
       serials actually linked to this invoice — the same rows the outbox will
       report — so the log cannot claim a scan the report does not have.
    Returns the number of rows written.
    """
    lines = [i for i in items if i is not None]
    if not lines:
        return 0
    # The log references invoice_item ids, which the database generates: flush
    # so the items have them. Safe here — the caller's transaction is already
    # the sale's, and nothing outside it can see the flush.
    await session.flush()

    batch_ids = {i.batch_id for i in lines if i.batch_id}
    packaging_ids = {i.packaging_id for i in lines if i.packaging_id}

    # Which batches carry pack serials at all, i.e. are in-scope serialized
    # packs. This is the declaration the tree actually has: capture_received
    # writes one PackSerial per scanned pack, so a batch with none is a batch
    # for which there is no dispense event to report.
    # ONE READ ANSWERS BOTH QUESTIONS. It used to be two statements - which batches carry pack
    # serials at all, and how many of their packs this invoice scanned - and the query budget on
    # the sale route is what made the cost visible. The two predicates differ, so the second is a
    # filtered count inside the same GROUP BY rather than a second round trip.
    serialized: set[uuid.UUID] = set()
    scanned: dict[uuid.UUID, int] = {}
    if batch_ids:
        for batch_id, total, scanned_here in (
            await session.execute(
                select(
                    PackSerial.batch_id,
                    func.count(PackSerial.id),
                    func.count(PackSerial.id).filter(PackSerial.dispensed_invoice_id == invoice_id),
                )
                .where(
                    PackSerial.branch_id == branch_id,
                    PackSerial.is_deleted.is_(False),
                    PackSerial.batch_id.in_(batch_ids),
                )
                .group_by(PackSerial.batch_id)
            )
        ).all():
            if total:
                serialized.add(batch_id)
            if scanned_here:
                scanned[batch_id] = int(scanned_here)

    # A pack serial identifies the PACK, so only a line sold at the pack's own
    # sale level can be compared unit-for-unit with scanned packs.
    pack_level: dict[uuid.UUID, bool] = {}
    if packaging_ids:
        pack_level = {
            pid: bool(is_default)
            for pid, is_default in (
                await session.execute(
                    select(MedicationPackaging.id, MedicationPackaging.is_default_sale).where(
                        MedicationPackaging.id.in_(packaging_ids)
                    )
                )
            ).all()
        }

    written = 0
    for item in lines:
        qty_exact: Decimal = item.quantity
        whole = qty_exact == qty_exact.to_integral_value()
        quantity = int(qty_exact) if whole else 0
        # A LINE WITH NO BATCH IS THE OVERSELL SLICE, AND ITS SCANNED COUNT IS ZERO BY CONSTRUCTION.
        # sales_service.py:1199 creates that slice deliberately when a sale oversells the batched
        # stock: nothing came off a batch for it, and no serial can attach to it because serials are
        # matched by batch. So the None key is EXPECTED here and the zero is the truth about the
        # line - it is not a missing batch, and rejecting it would break a path the product needs.
        scanned_here = 0 if item.batch_id is None else scanned.get(item.batch_id, 0)

        if item.batch_id not in serialized:
            status = DISPENSE_NOT_REQUIRED
            reason = None
        elif not whole:
            status = DISPENSE_REVIEW
            reason = (
                f"line quantity {qty_exact} is not a whole number of units; "
                f"{scanned_here} pack serial(s) were scanned — reconcile by hand"
            )
        elif not pack_level.get(item.packaging_id, False):
            status = DISPENSE_REVIEW
            reason = (
                "sold at a level below the pack, so units and packs are not "
                f"comparable: {quantity} unit(s) sold, {scanned_here} pack "
                "serial(s) scanned — reconcile by hand"
            )
        elif scanned_here >= quantity:
            status = DISPENSE_COMPLETE
            reason = None
        elif scanned_here == 0:
            status = DISPENSE_UNSCANNED
            reason = (
                f"{quantity} unit(s) of a serialized pack dispensed with no pack "
                "serial scanned, so no dispense event exists to report"
            )
        else:
            status = DISPENSE_PARTIAL
            reason = (
                f"{quantity - scanned_here} of {quantity} unit(s) dispensed without "
                "a scanned pack serial, so they have no dispense event to report"
            )

        session.add(
            TtDispenseLog(
                branch_id=branch_id,
                invoice_id=invoice_id,
                invoice_item_id=item.id,
                medication_id=item.medication_id,
                batch_id=item.batch_id,
                packaging_id=item.packaging_id,
                quantity_dispensed=quantity,
                quantity_scanned=scanned_here,
                requires_serial=item.batch_id in serialized,
                status=status,
                reason=reason,
                created_by=actor.id,
                updated_by=actor.id,
            )
        )
        written += 1
    if written:
        await session.flush()
    return written


def _dispense_out(row: TtDispenseLog, invoice_number: str | None) -> dict[str, object]:
    return {
        "id": str(row.id),
        "invoice_id": str(row.invoice_id),
        "invoice_number": invoice_number,
        "medication_id": str(row.medication_id),
        "batch_id": str(row.batch_id) if row.batch_id else None,
        "quantity_dispensed": row.quantity_dispensed,
        "quantity_scanned": row.quantity_scanned,
        "requires_serial": row.requires_serial,
        "status": row.status,
        "reason": row.reason,
        "quantity_returned": row.quantity_returned,
        "reversal_status": row.reversal_status,
        "reversal_reason": row.reversal_reason,
        "dispensed_at": row.created_at.isoformat(),
    }


async def dispense_log(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    day: dt.date | None = None,
    status: str | None = None,
    needs_human: bool = False,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    """The dispense log, newest first, optionally for one pharmacy day.

    `needs_human` is the review set, and it is deliberately wider than the
    dispense verdict: a line can be dispensed cleanly and still need a person
    because the pack came back and could not be reversed.
    """
    from pharmaos_api.timeutil import pharmacy_day_bounds

    conditions = [TtDispenseLog.branch_id == branch_id, TtDispenseLog.is_deleted.is_(False)]
    if day is not None:
        start, end = pharmacy_day_bounds(day)
        conditions.append(TtDispenseLog.created_at >= start)
        conditions.append(TtDispenseLog.created_at < end)
    if status is not None:
        conditions.append(TtDispenseLog.status == status)
    if needs_human:
        conditions.append(
            or_(
                TtDispenseLog.status.in_(PENDING_DISPENSE_STATUSES),
                TtDispenseLog.reversal_status.in_((REVERSAL_PARTIAL, REVERSAL_UNREVERSIBLE)),
            )
        )
    total = (
        await session.execute(select(func.count(TtDispenseLog.id)).where(*conditions))
    ).scalar_one()
    rows = (
        await session.execute(
            select(TtDispenseLog, Invoice.invoice_number)
            .join(Invoice, Invoice.id == TtDispenseLog.invoice_id)
            .where(*conditions)
            # A TIEBREAK, BECAUSE TWO ROWS CAN BE WRITTEN IN ONE REQUEST. created_at has
            # microsecond resolution and a batch insert can share it, so the page order would be
            # whichever the planner felt like - the same queue, in a different order, on a re-read.
            .order_by(TtDispenseLog.created_at.desc(), TtDispenseLog.id.desc())
            .offset(max(skip, 0))
            .limit(min(max(limit, 1), MAX_PAGE_SIZE))
        )
    ).all()
    return [_dispense_out(row, number) for row, number in rows], int(total)


async def dispense_reconciliation(
    session: AsyncSession, *, branch_id: uuid.UUID, day: dt.date
) -> dict[str, object]:
    """One pharmacy day's dispense record, as rows plus our own CSV.

    The CSV is PharmaOS's reconciliation record, NOT an EDA submission format,
    and it says so in its own header. EDA's Phase-1 CSV (EDREX:NP.CIP.004)
    covers commissioning and packing only; dispensing is an EPCIS event reported
    through EDA's own channel. What this file is for: seeing, per dispensed line,
    what was scanned, what was not, and which outbox events are still pending.
    """
    from pharmaos_api.timeutil import pharmacy_day_bounds

    start, end = pharmacy_day_bounds(day)
    location_code = await resolve_location_code(session, branch_id)

    rows = (
        await session.execute(
            select(TtDispenseLog, Invoice.invoice_number)
            .join(Invoice, Invoice.id == TtDispenseLog.invoice_id)
            .where(
                TtDispenseLog.branch_id == branch_id,
                TtDispenseLog.is_deleted.is_(False),
                TtDispenseLog.created_at >= start,
                TtDispenseLog.created_at < end,
            )
            .order_by(TtDispenseLog.created_at, TtDispenseLog.id)
        )
    ).all()

    # Serial numbers actually scanned for these lines, so the row carries what
    # was read off the pack and not only a count.
    serials: dict[tuple[uuid.UUID, uuid.UUID], list[str]] = {}
    invoice_ids = {log.invoice_id for log, _ in rows}
    if invoice_ids:
        for batch_id, invoice_id, serial in (
            await session.execute(
                select(
                    PackSerial.batch_id,
                    PackSerial.dispensed_invoice_id,
                    PackSerial.serial_number,
                )
                .where(
                    PackSerial.branch_id == branch_id,
                    PackSerial.dispensed_invoice_id.in_(invoice_ids),
                    PackSerial.is_deleted.is_(False),
                )
                .order_by(PackSerial.serial_number)
            )
        ).all():
            serials.setdefault((batch_id, invoice_id), []).append(serial)

    by_status: dict[str, int] = {}
    for log, _number in rows:
        by_status[log.status] = by_status.get(log.status, 0) + 1

    # THE BOUNDARY, ANNOTATED: dict(...) over a SQLAlchemy result is inferred from the result's
    # element type, and mypy cannot see through .all(). The query selects (status, count(id)).
    event_counts: dict[str, int] = {
        row[0]: row[1]
        for row in (
            await session.execute(
                select(TtEvent.status, func.count(TtEvent.id))
                .where(
                    TtEvent.branch_id == branch_id,
                    TtEvent.is_deleted.is_(False),
                    TtEvent.created_at >= start,
                    TtEvent.created_at < end,
                )
                .group_by(TtEvent.status)
            )
        ).all()
    }

    out_rows: list[dict[str, object]] = []
    for log, invoice_number in rows:
        item = _dispense_out(log, invoice_number)
        item["serials"] = serials.get((log.batch_id, log.invoice_id), [])
        out_rows.append(item)

    population = {
        "branch_id": str(branch_id),
        "day": day.isoformat(),
        "timezone": get_settings().device_timezone,
        "window_utc": [start.isoformat(), end.isoformat()],
        "dispense_lines": len(out_rows),
        "by_status": by_status,
        "pending_lines": sum(by_status.get(s, 0) for s in PENDING_DISPENSE_STATUSES),
        "tt_events": {k: int(v) for k, v in event_counts.items()},
        "tt_events_pending": int(event_counts.get("pending", 0)),
        "location_code": location_code,
        "reporting_enabled": get_settings().eda_tt_reporting_enabled,
        # Said out loud so the file cannot be mistaken for a submission, and so
        # a reader knows which lines the counts cover.
        "includes": (
            "every dispensed invoice line recorded on this pharmacy day, whatever "
            "its status, plus the pack serials scanned for it"
        ),
        "excludes": (
            "lines from other days; receive/import events (see the outbox); "
            "anything EDA itself has confirmed — PharmaOS has no confirmation "
            "channel, so 'reported' means the adapter accepted it, not that EDA did"
        ),
    }
    return {
        "branch_id": str(branch_id),
        "population": population,
        "rows": out_rows,
        "csv": _reconciliation_csv(population, out_rows),
    }


def _reconciliation_csv(population: dict[str, object], rows: list[dict[str, object]]) -> str:
    """The reconciliation as CSV, with the population stated in the header."""
    window = population["window_utc"]
    if not isinstance(window, list):  # pragma: no cover - built just above
        raise TypeError("population.window_utc must be a [start, end] pair")
    header = [
        RECONCILIATION_NOTICE,
        f"branch={population['branch_id']}",
        f"day={population['day']} timezone={population['timezone']}",
        f"window_utc={window[0]} .. {window[1]}",
        f"location_code={population['location_code'] or 'NOT REGISTERED'}",
        f"reporting_enabled={population['reporting_enabled']}",
        f"dispense_lines={population['dispense_lines']} by_status={population['by_status']}",
        f"pending_lines={population['pending_lines']}",
        f"tt_events={population['tt_events']}",
        f"includes: {population['includes']}",
        f"excludes: {population['excludes']}",
    ]
    buf = io.StringIO()
    for line in header:
        buf.write(f"# {line}\n")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "dispensed_at",
            "invoice_number",
            "medication_id",
            "batch_id",
            "quantity_dispensed",
            "quantity_scanned",
            "requires_serial",
            "status",
            "serials_scanned",
            "reason",
        ]
    )
    for row in rows:
        scanned = row["serials"]
        writer.writerow(
            [
                row["dispensed_at"],
                row["invoice_number"],
                row["medication_id"],
                row["batch_id"] or "",
                row["quantity_dispensed"],
                row["quantity_scanned"],
                "yes" if row["requires_serial"] else "no",
                row["status"],
                " ".join(scanned) if isinstance(scanned, list) else "",
                row["reason"] or "",
            ]
        )
    return buf.getvalue()


# ----------------------- EDA dispense reversal -----------------------
#
# A dispense event is a record of what the patient received. When the pack comes
# back it is no longer true, and leaving it standing is a false record — so a
# return that NAMES pack serials reverses those dispense events, and a return
# that names none says plainly that it reversed nothing.
#
# Only a named serial can reverse. Guessing which physical pack came back from
# "1 box returned" is exactly the kind of plausible-but-wrong action a pharmacy
# cannot audit, so the guess is refused and the gap is recorded instead.

REVERSAL_NONE = "none"
REVERSAL_REVERSED = "reversed"
REVERSAL_PARTIAL = "partial"
REVERSAL_UNREVERSIBLE = "unreversible"


async def record_return_reversal(
    session: AsyncSession,
    *,
    actor: User,
    invoice: Invoice,
    lines: Sequence[tuple[InvoiceItem, Decimal]],
    serials: Sequence[str] | None = None,
) -> dict[str, object]:
    """Reverse the dispense events for packs this return takes back (no commit).

    Runs inside the return transaction: a return and its reversal are written or
    rolled back together. `lines` carries the returned (invoice item, quantity)
    pairs at the sold packaging level.

    Raises ApiError when a named serial cannot be reversed — the whole return is
    refused rather than half-recorded.
    """
    named: list[str] = []
    seen: set[str] = set()
    for raw in serials or []:
        value = (raw or "").strip()
        if value and value not in seen:
            seen.add(value)
            named.append(value)

    packs: dict[str, PackSerial] = {}
    for serial in named:
        pack = (
            await session.execute(
                select(PackSerial)
                .where(
                    PackSerial.branch_id == invoice.branch_id,
                    PackSerial.serial_number == serial,
                    PackSerial.is_deleted.is_(False),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if pack is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    f"Pack {serial} cannot be returned: no pack with this serial was "
                    "received in this branch."
                ),
            )
        if pack.dispensed_invoice_id != invoice.id:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    f"Pack {serial} cannot be returned: it was not dispensed in invoice "
                    f"{invoice.invoice_number}."
                ),
            )
        if pack.status != "dispensed":
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    f"Pack {serial} cannot be returned: this pack is '{pack.status}', "
                    "not dispensed."
                ),
            )
        packs[serial] = pack

    # A return cannot take back more packs of a batch than units of that batch.
    per_batch: dict[uuid.UUID, int] = {}
    for pack in packs.values():
        per_batch[pack.batch_id] = per_batch.get(pack.batch_id, 0) + 1
    for item, qty in lines:
        # THE SAME OVERSELL SLICE AS ABOVE: a return line with no batch names no packs, so its count
        # is zero by construction rather than missing (sales_service.py:1199 creates that slice
        # deliberately, and no serial can attach to it because serials are matched by batch).
        # Written as a branch so the expected None is visible in the code; the raise can only run
        # when the count is above zero, which means the key exists - so the message reads the same
        # number the branch compared.
        named_packs = 0 if item.batch_id is None else per_batch.get(item.batch_id, 0)
        if named_packs > int(qty):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    f"{named_packs} pack serial(s) were named for a return "
                    f"of {int(qty)} unit(s) of the same batch."
                ),
            )

    reversed_events = 0
    for serial, pack in packs.items():
        dispense_event = (
            await session.execute(
                select(TtEvent)
                .where(
                    TtEvent.branch_id == invoice.branch_id,
                    TtEvent.event_type == "dispense",
                    TtEvent.serial_number == serial,
                    TtEvent.is_deleted.is_(False),
                )
                .order_by(TtEvent.created_at.desc(), TtEvent.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        pack.status = "returned"
        pack.updated_by = actor.id
        session.add(
            TtEvent(
                branch_id=invoice.branch_id,
                event_type="return",
                pack_serial_id=pack.id,
                gtin=pack.gtin,
                serial_number=pack.serial_number,
                batch_number=None,
                invoice_id=invoice.id,
                status="pending",
                reverses_event_id=dispense_event.id if dispense_event is not None else None,
                created_by=actor.id,
                updated_by=actor.id,
            )
        )
        if dispense_event is not None:
            reversed_events += 1
    await session.flush()

    # The verdict per dispensed line. Counted from the packs themselves, so the
    # log and the pack rows cannot drift apart.
    unreversible: list[dict[str, object]] = []
    for item, qty in lines:
        log = (
            await session.execute(
                select(TtDispenseLog).where(
                    TtDispenseLog.invoice_item_id == item.id,
                    TtDispenseLog.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if log is None or not log.requires_serial:
            # Nothing to reverse: the sale predates the dispense log, or the batch
            # carries no pack serials at all.
            continue
        log.quantity_returned = min(log.quantity_returned + int(qty), log.quantity_dispensed)
        reversed_here = int(
            (
                await session.execute(
                    select(func.count(PackSerial.id)).where(
                        PackSerial.dispensed_invoice_id == invoice.id,
                        PackSerial.batch_id == item.batch_id,
                        PackSerial.status == "returned",
                        PackSerial.is_deleted.is_(False),
                    )
                )
            ).scalar_one()
        )
        if reversed_here >= log.quantity_returned:
            log.reversal_status = REVERSAL_REVERSED
            log.reversal_reason = None
        elif reversed_here == 0:
            log.reversal_status = REVERSAL_UNREVERSIBLE
            log.reversal_reason = (
                f"{log.quantity_returned} unit(s) came back with no pack serial named, "
                "so the dispense event still stands as the record of what the patient "
                "received. Name the pack serial(s) to reverse it."
            )
            unreversible.append(
                {"invoice_item_id": str(item.id), "quantity": log.quantity_returned}
            )
        else:
            log.reversal_status = REVERSAL_PARTIAL
            log.reversal_reason = (
                f"{reversed_here} of {log.quantity_returned} returned unit(s) reversed; "
                "the rest came back with no pack serial named."
            )
            unreversible.append(
                {
                    "invoice_item_id": str(item.id),
                    "quantity": log.quantity_returned - reversed_here,
                }
            )
        log.updated_by = actor.id
    await session.flush()
    return {
        "serials_reversed": len(packs),
        "dispense_events_reversed": reversed_events,
        "unreversible_lines": unreversible,
    }
