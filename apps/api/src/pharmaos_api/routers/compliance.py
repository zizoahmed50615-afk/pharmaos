"""Egyptian compliance endpoints (P2-M10 ETA e-receipt; P2-M11 EDA T&T).

Read the outbox queues and trigger the drain worker on demand. Permissions:
  compliance.ereceipt  -> super_admin, branch_manager
  compliance.tt_report -> super_admin, branch_manager, pharmacist
Drains are CSRF-protected. The drain endpoints stand in for the background
worker in this environment (production also runs a scheduled Celery drain).
"""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import (
    get_current_user,
    require_any_permission,
    require_permission,
)
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import Invoice, User
from pharmaos_api.responses import CsvResponse
from pharmaos_api.security import password_attempts
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.security.passwords import verify_password
from pharmaos_api.services import operational_health
from pharmaos_api.services.compliance import ereceipt_service, eta_adapter, tt_service
from pharmaos_api.timeutil import pharmacy_today

router = APIRouter(prefix="/api/v1/compliance", tags=["compliance"])

_ereceipt = Depends(require_permission("compliance.ereceipt"))
# The two repairs of a refused e-receipt get their own refusal, in words a pharmacist can act on.
# "Permission denied." is the same sentence for a wrong screen, a wrong user and a missing grant,
# and the person holding it at the counter has no way to tell which one they are looking at. The
# route is still one require_permission in the dependency tree, so the permission audit sees it.
_ereceipt_repair = Depends(
    require_permission(
        "compliance.ereceipt",
        code=ErrorCode.ERECEIPT_PERMISSION_DENIED,
        message=(
            "Issuing a replacement for an e-receipt needs the compliance permission "
            "(compliance.ereceipt). Ask a manager or the account owner to do it, or to give your "
            "role that permission."
        ),
    )
)
_tt = Depends(require_permission("compliance.tt_report"))
# Either compliance permission opens the services screen, so this is a real
# guard dependency (any one suffices) rather than a check inside the handler:
# the permission audit walks the dependency tree, and an inline check would
# leave the route looking unguarded.
_any_compliance = Depends(require_any_permission("compliance.ereceipt", "compliance.tt_report"))


class DrainIn(BaseModel):
    branch_id: uuid.UUID


class TtImportRow(BaseModel):
    gtin: str = Field(min_length=1, max_length=14)
    serial_number: str = Field(min_length=1, max_length=64)
    batch_number: str | None = Field(default=None, max_length=50)
    expiry_date: str | None = None


class TtImportIn(BaseModel):
    branch_id: uuid.UUID
    rows: list[TtImportRow] = Field(min_length=1, max_length=1000)


class LicenceStateData(BaseModel):
    """Where the device identity came from, and any diagnostic the licence carries.

    `hwid_source` is `licence_fallback` when the hardware collector failed and the
    device is running on the identity its verified licence binds. It keeps selling,
    which is the point, and it must not look identical to a healthy device here.
    """

    hwid_source: str
    diagnostic: str | None


class ServiceEntryData(BaseModel):
    """One external service, in the four fields the screen and readiness report read."""

    mode: str
    state: str
    fail_closed_active: bool
    detail: str


class EreceiptBacklogData(BaseModel):
    """The e-receipt queue as the compliance screen reads it.

    `stalled` is the field that matters: receipts waiting while the oldest has outlived
    the drain cadence means the scheduled drain is not running, which is the failure
    this whole endpoint exists to make visible.
    """

    pending: int
    failed: int
    accepted: int
    last_error: str | None
    needs_attention: int
    oldest_pending_at: str | None
    pending_age_seconds: int | None
    stalled: bool
    stall_threshold_seconds: int


class EreceiptBacklogUnavailableData(BaseModel):
    """The same block when the backlog query itself failed: no totals to report."""

    pending: int
    failed: int
    accepted: int
    last_error: str | None
    needs_attention: int
    oldest_pending_at: str | None
    pending_age_seconds: int | None
    stalled: bool


class TtBacklogData(BaseModel):
    pending: int
    failed: int
    reported: int
    last_error: str | None


class DispenseBacklogData(BaseModel):
    """The dispense queue: lines waiting, complete, and needing no pack serial.

    It was added to the payload (operational_health, tonight) and not to this model, so the
    field was dropped on the way out and the dashboard could not count the queue it renders.
    """

    pending: int
    complete: int
    not_required: int


class QueueBacklogData(BaseModel):
    ereceipt: EreceiptBacklogData
    tt_events: TtBacklogData
    dispense_log: DispenseBacklogData
    total_pending: int
    total_failed: int
    available: Literal[True]


class QueueBacklogUnavailableData(BaseModel):
    """What the queue section answers when its own query failed.

    A different document, not the same one with holes: there is no `total_failed` to
    report and `detail` says why. Declared as its own model so the dashboard can still
    render while the database is unreachable, which is when somebody is looking at it.
    """

    ereceipt: EreceiptBacklogUnavailableData
    tt_events: TtBacklogData
    total_pending: int
    available: Literal[False]
    detail: str


class ServiceStateData(BaseModel):
    """Whether this device talks to a simulator or to real credentials, and what is queued.

    One place, because a queue that silently fills is the failure mode: the sale never
    waits for ETA, so a blocked queue has no other symptom.
    """

    licence: LicenceStateData
    eta: ServiceEntryData
    eda: ServiceEntryData
    queues: QueueBacklogData | QueueBacklogUnavailableData


class EreceiptQueueRowData(BaseModel):
    """One e-receipt as the queue shows it: the state, the attempts, and the reason.

    `next_attempt_at` is the credential-fault hold as an instant a screen can format, so
    a failed receipt reads as waiting rather than stuck.
    """

    id: str
    invoice_id: str
    invoice_number: str | None
    document_type: str
    return_id: str | None
    original_eta_uuid: str | None
    payload_version: int
    status: str
    eta_uuid: str | None
    qr_data: str | None
    submission_attempts: int
    last_error: str | None
    #: Why the row needs a human, as a code plus its facts (compliance/ereceipt_reasons.py).
    #: The screen renders its own sentence from this; `last_error` is the English rendering, kept
    #: for the API's own readers and for rows written before 2026-12-27, which have no code.
    last_error_code: str | None = None
    last_error_params: dict[str, object] | None = None
    submitted_at: str | None
    validated_at: str | None
    invalid_reasons: dict[str, object] | None
    next_attempt_at: str | None
    created_at: str


class TtEventData(BaseModel):
    """One track-and-trace event: a pack serial and where it went."""

    id: str
    event_type: str
    gtin: str
    serial_number: str
    invoice_id: str | None
    status: str
    report_attempts: int
    last_error: str | None
    reported_at: str | None
    #: A return event names the dispense it undoes, so the two can be paired. Null on every other
    #: event type, and null on a return that could not resolve its dispense - which is a fact the
    #: review set reports rather than a value this model may invent.
    reverses_event_id: str | None = None
    created_at: str


class EreceiptDrainData(BaseModel):
    """One drain pass. `skipped_fail_closed` is the production gate refusing a simulator."""

    processed: int
    accepted: int
    failed: int
    skipped_fail_closed: int


class TtDrainData(BaseModel):
    processed: int
    reported: int
    failed: int
    skipped_fail_closed: int
    #: Left pending because the branch has no EPTTS location code. Its own count rather than folded
    #: into `failed`: nothing was attempted, nothing will change by retrying, and the repair is a
    #: settings value — the same distinction the fail-closed count already makes.
    blocked_location_code: int
    #: The lane's name for the same count; both keys are returned so neither reader is wrong.
    skipped_missing_location_code: int
    #: Left pending because EDA dispense reporting is switched off for this pharmacy.
    skipped_disabled: int
    #: Whether reporting is on, so a screen can say "switched off" rather than "nothing to do".
    enabled: bool


class TtImportData(BaseModel):
    imported: int


class ServiceStateOut(BaseModel):
    success: Literal[True]
    data: ServiceStateData


class EreceiptQueueOut(BaseModel):
    success: Literal[True]
    data: list[EreceiptQueueRowData]
    meta: dict[str, int]


class EreceiptQueueRowOut(BaseModel):
    success: Literal[True]
    data: EreceiptQueueRowData


class EreceiptReissueData(EreceiptQueueRowData):
    """The NEW queue row, plus the two facts the caller has to be told.

    A re-issue is not an edit: it is a second document that names the first, and the row the
    authority rejected is left exactly as it is because it is the evidence of what was rejected.
    `old_row_kept` says so in the response rather than only in a commit message, so the screen
    can tell the pharmacist at the moment they take the action.
    """

    replaces_uuid: str
    old_row_kept: bool


class ReissueIn(BaseModel):
    """What a re-issue needs beyond the row id: the person's own password, and why.

    The password is not ceremony. A re-issue does not edit the rejected document, it adds a
    second one that names it, and the authority keeps both - so the person who does it should be
    the person who can prove they meant to.
    """

    password: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=3, max_length=300)


class EreceiptReissueOut(BaseModel):
    success: Literal[True]
    data: EreceiptReissueData


class EreceiptRepairData(EreceiptQueueRowData):
    """The corrected queue row, and the two facts the caller has to be told.

    A resubmission is not the same repair as a re-issue: the authority never accepted the refused
    document, so the corrected one takes the refused one's position in the device chain instead of
    being appended after it. `supersedes_uuid` is the document this one replaces (the refused
    uuid, kept in the audit entry), and `requeued_in_place` says the row the screen is showing is
    the one that changed state rather than a second row appearing beside it.
    """

    supersedes_uuid: str
    requeued_in_place: bool


class EreceiptRepairOut(BaseModel):
    success: Literal[True]
    data: EreceiptRepairData


class EreceiptDrainOut(BaseModel):
    success: Literal[True]
    data: EreceiptDrainData


class TtEventsOut(BaseModel):
    success: Literal[True]
    data: list[TtEventData]
    meta: dict[str, int]


class TtDrainOut(BaseModel):
    success: Literal[True]
    data: TtDrainData


class TtImportOut(BaseModel):
    success: Literal[True]
    data: TtImportData


@router.get("/services", response_model=ServiceStateOut)
async def compliance_services(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _any_compliance,
) -> dict[str, object]:
    """ETA/EDA service state for the compliance screen.

    Wave 1 §1: a queue that silently fills is the failure mode this endpoint
    exists to prevent. It says, in one place, whether the device is talking to
    a simulator or real credentials, whether the fail-closed production gate is
    active, and how much work is waiting on each queue.

    Visible to either compliance permission (e-receipt reader or T&T reporter)
    so a pharmacist is not blind to a blocked ETA queue.
    """
    state = operational_health.service_state()
    state["queues"] = await operational_health._external_operations_section(session)
    return success_envelope(state)


class EreceiptExcludedData(BaseModel):
    """What the count does not cover, named rather than left to be assumed."""

    unenrolled_branch: str
    issued_outside_the_product: str


class EreceiptBacklogInvoice(BaseModel):
    invoice_number: str
    created_at: str
    total: str
    #: The invoice's own currency. A money value carries its unit: without it the screen
    #: printed a bare «50.00» on the page that says what the pharmacy is owed.
    currency_code: str


class EreceiptUnenrolledBacklogData(BaseModel):
    """Sales issued before the branch was enrolled - a record, not a defect count.

    Nothing is owed until enrolment, so these sales are excluded from `total` above. They are
    listed here because the day the pharmacy enrols it needs to see what it issued beforehand.
    """

    count: int
    #: The date of the branch's earliest sale with no e-invoice - the "since when" of the record.
    since: str | None
    invoices: list[EreceiptBacklogInvoice]
    #: True when the count is larger than the list. The count is always the whole population.
    list_truncated: bool


class EreceiptMissingData(BaseModel):
    """Sales whose e-receipt the product owes and does not have.

    `owed_no_row` is the case the backlog cannot show: a sale in an enrolled branch with no
    queue row at all. `not_landed` is a row that exists and never reached the authority.
    `excluded` says the two populations this number cannot see, so a pharmacist reading it once
    knows what it means rather than assuming it is the whole truth.
    """

    owed_no_row: int
    not_landed: int
    total: int
    branch_id: str | None
    since: str | None
    #: The period the counts cover, and where it came from: an explicit `since`, the branch's
    #: first queue row, or nothing at all (no row yet, so no window).
    window_from: str | None
    window_source: str
    excluded: EreceiptExcludedData
    #: Present only for a branch that is not enrolled on ETA; None once it is.
    unenrolled_backlog: EreceiptUnenrolledBacklogData | None = None


class EreceiptMissingOut(BaseModel):
    success: Literal[True]
    data: EreceiptMissingData


@router.get("/ereceipts/missing", response_model=EreceiptMissingOut)
async def missing_ereceipts(
    branch_id: uuid.UUID | None = Query(default=None),
    since: dt.date | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _ereceipt,
) -> dict[str, object]:
    """Sales whose e-receipt was owed and is not there - the count the backlog cannot show."""
    return success_envelope(
        await ereceipt_service.missing_receipts(session, branch_id=branch_id, since=since)
    )


@router.get("/ereceipts", response_model=EreceiptQueueOut)
async def list_ereceipts(
    branch_id: uuid.UUID = Query(),
    status: str | None = Query(
        default=None,
        max_length=20,
        description=(
            "A stored queue status, or `not_accepted` for everything the authority has not "
            "accepted yet (every status except `validated`, which is the only one that means "
            "the authority took the document)."
        ),
    ),
    document_type: str | None = Query(
        default=None,
        pattern="^(receipt|credit_note)$",
        description="receipt = a sale, credit_note = a return (slice A).",
    ),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=ereceipt_service.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _ereceipt,
) -> dict[str, object]:
    rows, total = await ereceipt_service.list_queue(
        session,
        branch_id=branch_id,
        status=status,
        document_type=document_type,
        skip=skip,
        limit=limit,
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


@router.get("/ereceipts/by-invoice/{invoice_id}", response_model=EreceiptQueueRowOut)
async def ereceipt_for_invoice(
    invoice_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _ereceipt,
) -> dict[str, object]:
    row = await ereceipt_service.get_for_invoice(session, invoice_id)
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="No e-receipt for this invoice.")
    return success_envelope(row)


def _reauth(actor: User, password: str) -> None:
    """The person's own password, throttled on failures only.

    Failures are counted, never successes: a manager confirming several receipts in a row is doing
    the right thing, while a stream of wrong passwords is a credential surface. Shared by the two
    repairs so one of them cannot drift into checking less than the other.
    """
    if password_attempts.too_many_failures(actor.id):
        raise ApiError(ErrorCode.ERECEIPT_REAUTH_THROTTLED, 429)
    if not verify_password(actor.password_hash, password):
        password_attempts.record_failure(actor.id)
        raise ApiError(ErrorCode.ERECEIPT_REAUTH_FAILED, 401)
    password_attempts.clear(actor.id)


async def _invoice_number(session: AsyncSession, invoice_id: uuid.UUID) -> str | None:
    return (
        await session.execute(select(Invoice.invoice_number).where(Invoice.id == invoice_id))
    ).scalar_one_or_none()


@router.post("/ereceipts/{row_id}/reissue", response_model=EreceiptReissueOut)
async def reissue_ereceipt(
    row_id: uuid.UUID,
    body: ReissueIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _ereceipt_repair,
) -> dict[str, object]:
    """Replace a receipt the authority marked Invalid with a new document naming it.

    The service refuses anything that is not Invalid, and its refusal is the sentence the caller
    needs - a receipt the authority refused at submission is repaired by correcting it and
    sending it again, which is the other repair, at /repair - so it is answered as a conflict
    with that sentence rather than as a 500.
    """
    enforce_csrf(request)
    row = await ereceipt_service.get_row(session, row_id)
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="E-receipt not found.")
    _reauth(actor, body.password)
    try:
        reissued = await ereceipt_service.reissue(session, row=row, actor=actor, reason=body.reason)
    except eta_adapter.EtaAdapterError as exc:
        raise ApiError(ErrorCode.ERECEIPT_NOT_REISSUABLE, 409, message=str(exc)) from exc
    invoice_number = (
        await session.execute(
            select(Invoice.invoice_number).where(Invoice.id == reissued.invoice_id)
        )
    ).scalar_one_or_none()
    data = ereceipt_service._out(reissued, invoice_number)
    data["replaces_uuid"] = row.eta_uuid or ""
    data["old_row_kept"] = True
    return success_envelope(data)


@router.post("/ereceipts/{row_id}/repair", response_model=EreceiptRepairOut)
async def repair_rejected_ereceipt(
    row_id: uuid.UUID,
    body: ReissueIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _ereceipt_repair,
) -> dict[str, object]:
    """Send a receipt the authority refused at submission again, from the sale as it stands now.

    The other repair, and the reason it is a second route rather than a mode of the first: a
    refusal at submission means the authority holds nothing that refers to the document, so there
    is nothing to name and the document itself has to change. The service rebuilds it from the
    invoice and refuses when nothing changed; either way its sentence is what the caller needs, so
    it is answered as a conflict with that sentence rather than as a 500.
    """
    enforce_csrf(request)
    row = await ereceipt_service.get_row(session, row_id)
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="E-receipt not found.")
    _reauth(actor, body.password)
    refused_uuid = row.eta_uuid or ""
    try:
        repaired = await ereceipt_service.repair_rejected(
            session, row=row, actor=actor, reason=body.reason
        )
    except eta_adapter.EtaAdapterError as exc:
        raise ApiError(ErrorCode.ERECEIPT_NOT_REISSUABLE, 409, message=str(exc)) from exc
    data = ereceipt_service._out(repaired, await _invoice_number(session, repaired.invoice_id))
    data["supersedes_uuid"] = refused_uuid
    data["requeued_in_place"] = True
    return success_envelope(data)


@router.post("/ereceipts/drain", response_model=EreceiptDrainOut)
async def drain_ereceipts(
    body: DrainIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _ereceipt,
) -> dict[str, object]:
    enforce_csrf(request)
    result = await ereceipt_service.drain(session, branch_id=body.branch_id, actor=actor)
    return success_envelope(result)


# --------------------------- EDA track & trace (P2-M11) ---------------------------


@router.get("/tt-events", response_model=TtEventsOut)
async def list_tt_events(
    branch_id: uuid.UUID = Query(),
    status: str | None = Query(default=None, max_length=20),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=tt_service.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _tt,
) -> dict[str, object]:
    rows, total = await tt_service.list_events(
        session, branch_id=branch_id, status=status, skip=skip, limit=limit
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


@router.post("/tt-events/drain", response_model=TtDrainOut)
async def drain_tt_events(
    body: DrainIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _tt,
) -> dict[str, object]:
    enforce_csrf(request)
    result = await tt_service.drain(session, branch_id=body.branch_id, actor=actor)
    return success_envelope(result)


@router.post("/tt-events/import", response_model=TtImportOut)
async def import_tt_events(
    body: TtImportIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _tt,
) -> dict[str, object]:
    """Backfill pre-launch serial records (no data gap at go-live)."""
    enforce_csrf(request)
    count = await tt_service.import_events(
        session,
        actor=actor,
        branch_id=body.branch_id,
        rows=[r.model_dump() for r in body.rows],
    )
    return success_envelope({"imported": count})


# ------------------- EDA dispense reporting (EPTTS) -------------------


class DispenseLogRowData(BaseModel):
    """One dispensed line, as the review screen reads it."""

    id: str
    invoice_id: str
    invoice_number: str | None
    medication_id: str
    batch_id: str | None
    quantity_dispensed: int
    quantity_scanned: int
    requires_serial: bool
    status: str
    reason: str | None
    quantity_returned: int
    reversal_status: str
    reversal_reason: str | None
    dispensed_at: str


class DispenseLogOut(BaseModel):
    success: Literal[True]
    data: list[DispenseLogRowData]
    meta: dict[str, int]


@router.get("/dispense-log", response_model=DispenseLogOut)
async def list_dispense_log(
    branch_id: uuid.UUID = Query(),
    day: dt.date | None = Query(default=None, alias="date"),
    status: str | None = Query(default=None, max_length=20),
    needs_human: bool = Query(
        default=False,
        description="Only the rows a person must act on: unreportable dispenses, "
        "and dispenses whose reversal could not be recorded.",
    ),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=tt_service.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session),
    _: None = _tt,
) -> dict[str, object]:
    """What was dispensed, and how much of it carried a scanned pack serial.

    This is the view that makes an unreportable dispense visible: a line whose
    status is `partial`, `unscanned` or `review` is dispensed stock that has no
    dispense event to report. Omitting `date` means today in the pharmacy's own
    timezone.
    """
    rows, total = await tt_service.dispense_log(
        session,
        branch_id=branch_id,
        day=day or pharmacy_today(),
        status=status,
        needs_human=needs_human,
        skip=skip,
        limit=limit,
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


@router.get("/dispense-reconciliation.csv", response_class=CsvResponse, response_model=None)
async def dispense_reconciliation_csv(
    branch_id: uuid.UUID = Query(),
    day: dt.date | None = Query(default=None, alias="date"),
    session: AsyncSession = Depends(get_session),
    _: None = _tt,
) -> Response:
    """One pharmacy day's dispense reconciliation, as our own CSV.

    NOT an EDA submission format, and the file says so in its first line: EDA's
    Phase-1 CSV (EDREX:NP.CIP.004) covers commissioning and packing only, and
    dispensing is an EPCIS event reported through EDA's own channel. This file
    exists so a pharmacist can see, per dispensed line, what was scanned and
    what was not, and which outbox events are still pending.
    """
    day = day or pharmacy_today()
    result = await tt_service.dispense_reconciliation(session, branch_id=branch_id, day=day)
    filename = f"dispense_reconciliation_{day.isoformat()}.csv"
    return Response(
        content=str(result["csv"]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
