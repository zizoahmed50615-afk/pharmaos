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

import datetime as dt
import logging
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.models import PackSerial, Settings, TtEvent, User
from pharmaos_api.services import audit_service
from pharmaos_api.services.compliance import eda_tt_adapter, fail_closed

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100
_NEEDS_WORK = ("pending", "failed")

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
    reported = failed = skipped = blocked = 0
    for event in events:
        try:
            processed = await process_one(session, event=event, actor=actor)
        except fail_closed.ComplianceFailClosedError:
            skipped += 1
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
    return {
        "processed": len(events),
        "reported": reported,
        "failed": failed,
        "skipped_fail_closed": skipped,
        "blocked_location_code": blocked,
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
