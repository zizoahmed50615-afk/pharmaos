"""Catalog workbook import from the app (not the command line).

The importer and its guarantees live in ``catalog_workbook_import``; the durable
job lives in ``services.catalog_import_jobs``. This router is the surface the
first-run screen and the catalog screen talk to, and it exists because the CLI
was the only way in:

    pharmaos-api catalog-workbook --file <path>

A pharmacy owner does not run that. They pick their workbook in the app, watch
it import, and read a report in Arabic: how many rows were accepted, how many
went to quarantine and why, how many were duplicates, and — when the same file
is picked again — that it was already imported rather than importing it twice.

Upload, then poll. The import takes minutes on a real workbook, so the POST
answers as soon as the file is safely stored (202) and the screen polls the job.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from pydantic import BaseModel, Field, StrictStr
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import CatalogImportJob, User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import catalog_import_jobs
from pharmaos_api.uploads import read_capped

router = APIRouter(prefix="/api/v1/catalog/workbook-imports", tags=["catalog-import"])

#: Reading the import history is reading the catalog (the same permission the
#: catalog screen needs); starting one is a catalog import, exactly like the CLI
#: command was.
_view = Depends(require_permission("inventory.view"))


class CatalogImportJobData(BaseModel):
    """One import attempt as the screen reads it.

    `counts` is the importer's own counts blob, and it is declared as an open mapping on
    purpose rather than field by field: the keys come from
    `catalog_workbook_import.ImportCounts.as_dict`, and the column is `{}` until the job
    has actually run, so every one of those keys would have to be optional - a model that
    says "maybe present" eighteen times is the shape lie this work exists to remove. It is
    the one field here that a client cannot read without knowing the importer.

    `interrupted` is its own state rather than a status value: a screen that showed an
    interrupted import as running would spin for ever, and one that showed it as failed
    would hide that it can be started again from the file the device kept.
    """

    id: str
    file_name: str
    status: str
    stage: str
    counts: dict[str, object]
    batch_code: str | None
    error_code: str | None
    # The importer's own words about where it stopped. The column and `catalog_import_jobs.view`
    # both carried it; this schema did not, and a response model that omits a field deletes it
    # from the answer - so the screen could name a cause and never a place. Prose, not a
    # structured location: it is labelled as the import's detail, not as a row the API guarantees.
    error_detail: str | None = None
    started_at: str | None
    finished_at: str | None
    created_at: str | None
    retryable: bool
    interrupted: bool
    recoverable: bool


class CatalogImportStartedData(CatalogImportJobData):
    """The job plus whether this call started anything.

    `started` is False when the same file was already imported, so the screen says so
    instead of drawing a progress bar that will never move.
    """

    started: bool


class ImportTotalsData(BaseModel):
    """The numbers the switch-day gate compares with the pharmacy's own.

    Read back from what the run stored, not recomputed: a pharmacy that has been selling
    since the import has a stock figure that has moved, and comparing their opening sheet
    against it would show a difference the import did not create.
    """

    rows: int
    created: int
    linked: int
    rejected: int
    without_barcode: int
    stock_at_cost: str
    barcode_conflicts: int
    shelf_dropped: int
    expired_rows: int
    expired_stock_at_cost: str
    items: int
    reject_reasons: dict[str, int]


class ReconciliationLineData(BaseModel):
    """One line: ours, theirs and the difference.

    `theirs` is null when the pharmacy has not supplied that figure, never zero. "They
    told us nothing" and "they told us nothing is owed" are different facts, and rendering
    them the same makes the difference column lie.
    """

    key: str
    label: str
    ours: str | None
    theirs: str | None
    difference: str | None
    supplied: bool
    unreadable: bool
    balanced: bool | None
    declaration_status: str
    required: bool


class ReconciliationData(BaseModel):
    job_id: str
    lines: list[ReconciliationLineData]
    unanswered: list[str]
    acknowledged_unanswered: list[str]
    snapshot_revision: str | None
    opening_figures_missing: list[str]
    signed_off_at: str | None
    signed_off_by: str | None
    totals: ImportTotalsData


class CatalogImportJobOut(BaseModel):
    success: Literal[True]
    data: CatalogImportJobData


class CatalogImportListOut(BaseModel):
    success: Literal[True]
    data: list[CatalogImportJobData]


class CatalogImportStartedOut(BaseModel):
    success: Literal[True]
    data: CatalogImportStartedData


class ReconciliationOut(BaseModel):
    success: Literal[True]
    data: ReconciliationData


_import = Depends(require_permission("catalog.import"))


@router.post("", status_code=202, response_model=CatalogImportStartedOut)
async def start_import(
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _import,
) -> dict[str, Any]:
    """Accept a workbook and start importing it in the background."""
    enforce_csrf(request)
    raw = await read_capped(request, file, catalog_import_jobs.MAX_WORKBOOK_BYTES)
    job, started = await catalog_import_jobs.start(
        session, actor=user, file_name=file.filename or "workbook.xlsx", raw=raw
    )
    if started:
        catalog_import_jobs.schedule(job.id)
    return success_envelope(
        {
            **catalog_import_jobs.view(job),
            # False means this exact file was already imported: the screen says
            # so instead of showing a progress bar that will never move.
            "started": started,
        }
    )


@router.get("", dependencies=[_view], response_model=CatalogImportListOut)
async def list_imports(
    session: AsyncSession = Depends(get_session, scope="function"),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    jobs = await catalog_import_jobs.list_recent(session, limit=limit)
    return success_envelope([catalog_import_jobs.view(job) for job in jobs])


@router.get("/{job_id}", dependencies=[_view], response_model=CatalogImportJobOut)
async def get_import(
    job_id: str, session: AsyncSession = Depends(get_session, scope="function")
) -> dict[str, Any]:
    job = await catalog_import_jobs.get(session, _job_uuid(job_id))
    if job is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="That import does not exist.")
    return success_envelope(catalog_import_jobs.view(job))


@router.post("/{job_id}/retry", status_code=202, response_model=CatalogImportStartedOut)
async def retry_import(
    job_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _import,
) -> dict[str, Any]:
    """Retry a failed import from the file the device kept.

    The importer's resume rules apply unchanged: a parked twin batch is
    abandoned and a released checksum reports "already imported".
    """
    enforce_csrf(request)
    job, started = await catalog_import_jobs.retry(session, job_id=_job_uuid(job_id), actor=user)
    if started:
        catalog_import_jobs.schedule(job.id)
    return success_envelope({**catalog_import_jobs.view(job), "started": started})


@router.get("/{job_id}/reconciliation", dependencies=[_view], response_model=ReconciliationOut)
async def get_reconciliation(
    job_id: str, session: AsyncSession = Depends(get_session, scope="function")
) -> dict[str, Any]:
    """The switch-day comparison for one import, as it stands.

    Our side comes from the totals the run stored, not from today's database:
    a pharmacy that has been selling since the import has a stock figure that
    has moved, and comparing their opening sheet against it would show a
    difference the import did not create.
    """
    job = await catalog_import_jobs.get(session, _job_uuid(job_id))
    if job is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="That import does not exist.")
    return success_envelope(_reconciliation_payload(job))


class ReconciliationIn(BaseModel):
    """The pharmacy's own figures as exact decimal strings, one per line."""

    theirs: dict[str, StrictStr | None] = Field(default_factory=dict)
    acknowledged_unanswered: list[str] = Field(default_factory=list)
    preview: bool = False
    snapshot_revision: str | None = None


@router.post("/{job_id}/reconciliation", response_model=ReconciliationOut)
async def post_reconciliation(
    job_id: str,
    body: ReconciliationIn,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _import,
) -> dict[str, Any]:
    """Preview without writes, or sign off only against the locked snapshot."""
    from pharmaos_api.services import pilot_import

    enforce_csrf(request)
    job = await catalog_import_jobs.get(session, _job_uuid(job_id), for_update=not body.preview)
    if job is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="That import does not exist.")
    if body.preview:
        return success_envelope(_reconciliation_payload(job, figures=body.theirs))
    try:
        await pilot_import.record_sign_off(
            session,
            job=job,
            actor=user,
            their_figures=body.theirs,
            snapshot_revision=body.snapshot_revision,
            acknowledged_unanswered=body.acknowledged_unanswered,
        )
    except pilot_import.ReconciliationIncompleteError as exc:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="Reconciliation cannot be signed off.",
            details={"reason": exc.reason, "categories": exc.keys, "lines": exc.lines},
        ) from exc
    await session.flush()
    return success_envelope(_reconciliation_payload(job))


def _reconciliation_payload(
    job: CatalogImportJob, *, figures: dict[str, Any] | None = None
) -> dict[str, Any]:
    from pharmaos_api.services import pilot_import

    revision, missing, _ = pilot_import.reconciliation_snapshot(job)
    recorded = job.their_figures or {}
    valid_signature = bool(
        revision and not missing and recorded.get("_signed_snapshot_revision") == revision
    )
    lines = pilot_import.reconcile_job(job, recorded if figures is None else figures)
    return {
        "job_id": str(job.id),
        "lines": [line.as_dict() for line in lines],
        "unanswered": [line.key for line in lines if not line.supplied],
        "acknowledged_unanswered": (
            recorded.get("_acknowledged_unanswered", []) if valid_signature else []
        ),
        "snapshot_revision": revision,
        "opening_figures_missing": missing,
        "signed_off_at": (
            job.signed_off_at.isoformat() if valid_signature and job.signed_off_at else None
        ),
        "signed_off_by": str(job.signed_off_by) if valid_signature and job.signed_off_by else None,
        "totals": pilot_import.ImportTotals.from_dict(job.import_totals).as_dict(),
    }


@router.post("/{job_id}/recover", status_code=202, response_model=CatalogImportStartedOut)
async def recover_import(
    job_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _import,
) -> dict[str, Any]:
    """Start an interrupted import again, from the file the device kept.

    Offered on the screen so a pharmacy whose app stopped mid-import does not
    have to restart it to find out what happened, and does not meet an import
    button that silently refuses because a dead row is holding the slot.
    """
    enforce_csrf(request)
    job, started = await catalog_import_jobs.recover(session, job_id=_job_uuid(job_id), actor=user)
    if started:
        catalog_import_jobs.schedule(job.id)
    return success_envelope({**catalog_import_jobs.view(job), "started": started})


def _job_uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 404, message="That import does not exist."
        ) from exc
