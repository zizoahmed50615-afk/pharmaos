"""Workbook import as a durable job, so it can be started from the app.

The importer (``catalog_workbook_import.import_workbook``) already has the
guarantees that matter and keeps them here unchanged — it is called as-is:

* idempotent: the same accepted rows hash to the same source checksum, and a
  second run reports "already imported" instead of writing anything;
* resumable: an attempt that died mid-pipeline left a parked batch, and the next
  run abandons that twin before importing (so quarantine rows are not counted
  twice);
* quarantine rather than silent acceptance: a row with no nameable licence
  holder never enters the active catalog, and the counts say how many.

What this module adds is only durability around it. A 33,000-row workbook takes
minutes; a browser request cannot hold that, and a till that restarts in the
middle must not leave a screen spinning forever. So:

* the uploaded bytes are written to the device first (``<data>/imports/…``), so
  a retry reads the same file — and therefore the same checksum — without
  asking the owner to find it again;
* one job row per attempt carries the status the screen shows and the counts the
  CLI would have printed;
* a job that was running when the API stopped is marked failed at boot, with a
  reason the screen can act on, instead of staying "running" forever;
* one import at a time (a partial unique index enforces it): two concurrent
  releases of overlapping products would fight over the same catalog rows.

Nothing here invents catalog data, and nothing here decides what a row means —
that stays in the importer.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.catalog_workbook_import import import_workbook
from pharmaos_api.config import default_data_dir
from pharmaos_api.db import commit_request_now, get_session_factory
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import CatalogImportJob, MedicationBatch, StockMovement, User
from pharmaos_api.services import audit_service
from pharmaos_api.services.inventory_service import recompute_cached_quantity

logger = logging.getLogger(__name__)

#: Same ceiling as the pipeline's upload endpoint: a bigger file is not a
#: pharmacy catalog, it is a mistake (or not a workbook at all).
MAX_WORKBOOK_BYTES = 32 * 1024 * 1024

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_ALREADY_IMPORTED = "already_imported"
STATUS_FAILED = "failed"

ACTIVE_STATUSES = (STATUS_QUEUED, STATUS_RUNNING)
# A job that says it is running but has not moved for this long is not running.
# A real workbook takes about a hundred seconds; twenty minutes is long enough
# that a slow file is never called interrupted, and short enough that a pharmacy
# is not left staring at a spinner for an afternoon.
INTERRUPTED_AFTER = dt.timedelta(minutes=20)
DONE_STATUSES = (STATUS_SUCCEEDED, STATUS_ALREADY_IMPORTED)

#: Coarse stage labels. They are progress for a waiting human, not a log.
STAGE_SAVED = "saved"
STAGE_READING = "reading"
STAGE_IMPORTING = "importing"
STAGE_DONE = "done"

#: Background tasks are kept referenced: asyncio only holds a weak reference to
#: a task, and a garbage-collected import would stop mid-pipeline.
_running: set[asyncio.Task[None]] = set()
# Job ids this process is actually running. A row that says "running" and is not
# in here has nothing behind it, whatever the row says.
_live: set[uuid.UUID] = set()


def imports_dir() -> Path:
    return default_data_dir() / "imports"


def _stored_path(job_id: uuid.UUID) -> Path:
    return imports_dir() / f"{job_id}.xlsx"


def checksum(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def is_interrupted(job: CatalogImportJob, *, now: dt.datetime | None = None) -> bool:
    """Active on paper, dead in fact.

    Two things can leave a row saying "running" when nothing is running: the
    process died mid-import, or the task died inside a live process. The boot
    path clears the first at startup; the second is only visible by asking
    whether the row has moved. A job this process is genuinely running is never
    interrupted, however long it takes.
    """

    if job.status not in ACTIVE_STATUSES:
        return False
    if job.id in _live:
        return False
    moment = now or dt.datetime.now(dt.UTC)
    started = job.started_at or job.created_at
    if started is None:
        return False
    if started.tzinfo is None:
        started = started.replace(tzinfo=dt.UTC)
    return moment - started > INTERRUPTED_AFTER


def view(job: CatalogImportJob) -> dict[str, Any]:
    """The job as the screen reads it. No file paths: the owner never sees one."""
    interrupted = is_interrupted(job)
    return {
        "id": str(job.id),
        "file_name": job.file_name,
        "status": job.status,
        "stage": job.stage,
        "counts": job.counts or {},
        "batch_code": job.batch_code,
        "error_code": job.error_code,
        # THE DETAIL WAS WRITTEN AND THROWN AWAY AT THE BOUNDARY. `error_detail` is a column on the
        # model, populated by `_fail` on every failure path and by the CLI's crash handler, and this
        # function did not emit it - so the screen could name a cause and never a place, and said
        # «هذا الصف» instead. It is prose, not a structured row: whatever the importer records is
        # what a reader gets, which is why the screen labels it as the import's own detail rather
        # than as a location it cannot guarantee.
        "error_detail": job.error_detail,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "retryable": job.status == STATUS_FAILED and bool(job.stored_path),
        # Three states, not two: running, interrupted, finished. A screen that
        # showed an interrupted import as running would spin for ever, and one
        # that showed it as failed would hide that it can simply be started
        # again from the file the device kept.
        "interrupted": interrupted,
        "recoverable": interrupted and bool(job.stored_path),
    }


async def get(
    session: AsyncSession, job_id: uuid.UUID, *, for_update: bool = False
) -> CatalogImportJob | None:
    query = select(CatalogImportJob).where(
        CatalogImportJob.id == job_id, CatalogImportJob.is_deleted.is_(False)
    )
    if for_update:
        query = query.with_for_update()
    return (await session.execute(query)).scalar_one_or_none()


async def list_recent(session: AsyncSession, *, limit: int = 20) -> list[CatalogImportJob]:
    return list(
        (
            await session.execute(
                select(CatalogImportJob)
                .where(CatalogImportJob.is_deleted.is_(False))
                .order_by(CatalogImportJob.created_at.desc(), CatalogImportJob.id)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )


async def _active_job(session: AsyncSession) -> CatalogImportJob | None:
    return (
        await session.execute(
            select(CatalogImportJob).where(
                CatalogImportJob.status.in_(ACTIVE_STATUSES),
                CatalogImportJob.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()


async def start(
    session: AsyncSession, *, actor: User, file_name: str, raw: bytes
) -> tuple[CatalogImportJob, bool]:
    """Accept an upload. Returns (job, started_now).

    ``started_now`` is False when this exact file was already imported: the
    screen then says so plainly instead of pretending to work.
    """
    if not raw:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="The file is empty.")
    if len(raw) > MAX_WORKBOOK_BYTES:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 413, message="The workbook is too large to import."
        )

    digest = checksum(raw)
    already = (
        await session.execute(
            select(CatalogImportJob)
            .where(
                CatalogImportJob.file_sha256 == digest,
                CatalogImportJob.status.in_(DONE_STATUSES),
                CatalogImportJob.is_deleted.is_(False),
            )
            .order_by(CatalogImportJob.created_at.desc(), CatalogImportJob.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if already is not None:
        return already, False

    if await _active_job(session) is not None:
        raise ApiError(
            ErrorCode.CATALOG_IMPORT_BUSY,
            409,
            message="Another import is still running on this device.",
        )

    job = CatalogImportJob(
        file_name=(file_name or "workbook.xlsx")[:255],
        stored_path="",
        file_sha256=digest,
        status=STATUS_QUEUED,
        stage=STAGE_SAVED,
        counts={},
    )
    job.created_by = actor.id
    job.updated_by = actor.id
    session.add(job)
    await session.flush()

    path = _stored_path(job.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written before the row is committed: a job that points at a file that is
    # not there yet is a retry that cannot work.
    path.write_bytes(raw)
    job.stored_path = str(path)

    await audit_service.record(
        session,
        AuditAction.CATALOG_IMPORT_JOB_STARTED,
        actor=actor,
        entity_type="catalog_import_job",
        entity_id=job.id,
        metadata={"file_name": job.file_name, "bytes": len(raw), "sha256": digest},
    )
    # The worker is scheduled the moment this returns (schedule() starts an asyncio
    # task), and it reads the job in its OWN session — so the row has to be durable
    # before the hand-over, not at the end of the request.
    await commit_request_now(
        session,
        why=(
            "the import worker is scheduled before the response and reads the job in "
            "its own session: a job row still uncommitted would be a worker looking "
            "for work that does not exist"
        ),
    )
    await session.refresh(job)
    return job, True


async def _update(job_id: uuid.UUID, **values: Any) -> None:
    """Write job state in its own session.

    Its own session on purpose: the import commits internally (each pipeline
    stage is its own advance), so the job row cannot share its transaction.
    """
    async with get_session_factory()() as session:
        job = await session.get(CatalogImportJob, job_id)
        if job is None:
            return
        for key, value in values.items():
            setattr(job, key, value)
        await session.commit()


async def run(job_id: uuid.UUID) -> None:
    """Execute one queued job. Safe to call directly (tests do) or in a task."""
    async with get_session_factory()() as session:
        job = await session.get(CatalogImportJob, job_id)
        if job is None or job.status not in ACTIVE_STATUSES:
            return
        actor_id = job.created_by
        stored = Path(job.stored_path)
        source_name = job.file_name
        job.status = STATUS_RUNNING
        job.stage = STAGE_READING
        job.started_at = job.started_at or dt.datetime.now(dt.UTC)
        job.error_code = None
        job.error_detail = None
        await session.commit()

    if actor_id is None:
        await _fail(job_id, ErrorCode.CATALOG_IMPORT_INTERRUPTED, "the owner account is gone")
        return
    if not await asyncio.to_thread(stored.exists):
        # The device lost the stored file (a restore from before the import, a
        # manual wipe). Saying so lets the screen ask for the file again.
        await _fail(job_id, ErrorCode.CATALOG_IMPORT_RETRY_NOT_ALLOWED, "the stored file is gone")
        return

    await _update(job_id, stage=STAGE_IMPORTING)
    try:
        async with get_session_factory()() as session:
            actor = await session.get(User, actor_id)
            if actor is None:
                await _fail(
                    job_id, ErrorCode.CATALOG_IMPORT_INTERRUPTED, "the owner account is gone"
                )
                return
            counts = await import_workbook(
                session,
                actor=actor,
                path=stored,
                source_ref=source_name,
                checkpoint=_checkpoint(job_id),
                resume=True,
            )
    except ApiError as error:
        logger.warning("workbook import job %s failed: %s", job_id, error.code)
        await _fail(job_id, error.code, error.message or "")
        return
    except Exception as exc:  # noqa: BLE001 - any failure is the job's outcome
        logger.exception("workbook import job %s crashed", job_id)
        await _fail(job_id, ErrorCode.CATALOG_IMPORT_FAILED, str(exc)[:500])
        return

    status = STATUS_ALREADY_IMPORTED if counts.already_imported else STATUS_SUCCEEDED
    await _update(
        job_id,
        status=status,
        stage=STAGE_DONE,
        counts=counts.as_dict(),
        batch_code=(counts.batches[0] if counts.batches else None),
        finished_at=dt.datetime.now(dt.UTC),
    )


def _checkpoint(job_id: uuid.UUID) -> Any:
    """What the import calls after each committed chunk, so the job says where it got to.

    Its own session and its own commit, because the import's session is the one being committed
    between chunks; writing the progress inside it would make the record of a chunk and the chunk
    itself the same transaction, which is exactly the coupling the checkpoint exists to break.
    """

    async def _record(batch_id: uuid.UUID, staged_rows: int) -> None:
        await _update(job_id, staging_batch_id=batch_id, staged_rows=staged_rows)

    return _record


async def _fail(job_id: uuid.UUID, code: str, detail: str) -> None:
    await _update(
        job_id,
        status=STATUS_FAILED,
        error_code=code,
        error_detail=detail[:500],
        finished_at=dt.datetime.now(dt.UTC),
    )


def schedule(job_id: uuid.UUID) -> None:
    """Run the job in the background, keeping a reference to the task."""
    _live.add(job_id)
    task = asyncio.create_task(run(job_id))
    _running.add(task)
    task.add_done_callback(_running.discard)
    task.add_done_callback(lambda _t: _live.discard(job_id))


async def retry(
    session: AsyncSession, *, job_id: uuid.UUID, actor: User
) -> tuple[CatalogImportJob, bool]:
    """Queue a failed job again from the file the device kept.

    Refuses when the file is gone or the job never failed: a retry has to have
    something to retry. The importer's own resume rules then apply (a parked
    twin is abandoned, a released checksum reports "already imported").
    """
    job = await get(session, job_id)
    if job is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="That import does not exist.")
    if job.status != STATUS_FAILED:
        raise ApiError(
            ErrorCode.CATALOG_IMPORT_RETRY_NOT_ALLOWED,
            409,
            message="This import did not fail, so there is nothing to retry.",
        )
    stored = Path(job.stored_path) if job.stored_path else None
    if stored is None or not await asyncio.to_thread(stored.exists):
        raise ApiError(
            ErrorCode.CATALOG_IMPORT_RETRY_NOT_ALLOWED,
            409,
            message="The stored workbook is gone; upload it again.",
        )
    if await _active_job(session) is not None:
        raise ApiError(
            ErrorCode.CATALOG_IMPORT_BUSY,
            409,
            message="Another import is still running on this device.",
        )
    job.status = STATUS_QUEUED
    job.stage = STAGE_SAVED
    job.error_code = None
    job.error_detail = None
    job.started_at = None
    job.finished_at = None
    job.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.CATALOG_IMPORT_JOB_STARTED,
        actor=actor,
        entity_type="catalog_import_job",
        entity_id=job.id,
        metadata={"file_name": job.file_name, "retry": True},
    )
    await commit_request_now(
        session,
        why=(
            "a retry is handed to the same worker as a fresh import: the queued row "
            "must exist before schedule() runs"
        ),
    )
    await session.refresh(job)
    return job, True


async def recover(
    session: AsyncSession, *, job_id: uuid.UUID, actor: User
) -> tuple[CatalogImportJob, bool]:
    """Start an interrupted import again, from the file the device kept.

    The screen offers this instead of telling the owner to restart the app. The
    row is first closed as interrupted - so the one-at-a-time rule stops
    refusing - and then queued through the ordinary retry path, which keeps the
    importer's resume rules (a parked twin is abandoned, a released checksum
    reports "already imported").
    """

    job = await get(session, job_id)
    if job is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="That import does not exist.")
    if not is_interrupted(job):
        raise ApiError(
            ErrorCode.CATALOG_IMPORT_RETRY_NOT_ALLOWED,
            409,
            message="This import is not interrupted, so there is nothing to resume.",
        )
    if not job.stored_path:
        raise ApiError(
            ErrorCode.CATALOG_IMPORT_RETRY_NOT_ALLOWED,
            409,
            message="The file for this import is no longer on this device.",
        )
    job.status = STATUS_FAILED
    job.error_code = ErrorCode.CATALOG_IMPORT_INTERRUPTED
    job.error_detail = "the import stopped before it finished"
    job.finished_at = dt.datetime.now(dt.UTC)
    # Flush only: retry() below is what makes the queued row durable, with the
    # reason written at that call.
    await session.flush()
    return await retry(session, job_id=job_id, actor=actor)


async def mark_interrupted(session: AsyncSession) -> int:
    """Close jobs a stopped API left mid-flight (called once at boot).

    A 'running' job whose process is gone is not running. Leaving the row there
    would show a spinner forever and block every later import through the
    one-at-a-time rule, so the boot path fails it with a reason the owner can
    act on ("start it again").
    """
    rows = (
        await session.execute(
            select(CatalogImportJob).where(CatalogImportJob.status.in_(ACTIVE_STATUSES))
        )
    ).scalars()
    count = 0
    for job in rows:
        job.status = STATUS_FAILED
        job.error_code = ErrorCode.CATALOG_IMPORT_INTERRUPTED
        job.error_detail = "the app stopped before the import finished"
        job.finished_at = dt.datetime.now(dt.UTC)
        count += 1
    if count:
        await session.commit()
    return count


async def reverse_import(
    session: AsyncSession, *, actor: User, job: CatalogImportJob, reason: str
) -> dict[str, Any]:
    """Undo an import, while nothing it brought in has moved.

    THE CONDITION IS THE DESIGN. An import that is wrong and untouched is a typo: the batches exist,
    nothing has been sold from them, and the whole thing can go back out. An import that is wrong
    and
    has been sold from is a different fact about the business - the stock has moved - and pretending
    it is a typo is how a correction becomes a silent rewrite of history. So this refuses with the
    real reason and points at the stocktake path, which records a reason and a name.

    THE ROWS STAY. The movements are reversed by new movements (stock_movements is append-only, so
    there is no other way and no other way is wanted), the batches go to zero rather than being
    deleted, and the job records who reversed it, when, and why.

    ONE TRANSACTION: the check, the movements, the quantities, the cache and the mark either all
    happen or none of them do. The caller commits.
    """
    if job.reversed_at is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="That import has already been reversed.",
        )
    if not reason.strip():
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "A reversal needs a reason: it is the only thing that explains the missing stock."
            ),
        )

    openings = (
        (
            await session.execute(
                select(StockMovement).where(
                    StockMovement.reference_id == job.id,
                    StockMovement.reference_type.in_(("catalog_import", "pilot_import")),
                    StockMovement.movement_type == "opening_in",
                    StockMovement.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    if not openings:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "That import has no stock to reverse: either it imported only catalogue fields, or "
                "it "
                "was written before the import's movements named their job."
            ),
        )

    consumed: list[str] = []
    cache_pairs: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for movement in openings:
        batch = await session.get(MedicationBatch, movement.batch_id)
        if batch is None:
            continue
        later = (
            await session.execute(
                select(StockMovement.id).where(
                    StockMovement.batch_id == batch.id,
                    StockMovement.id != movement.id,
                    StockMovement.is_deleted.is_(False),
                )
            )
        ).first()
        if (
            later is not None
            or batch.is_deleted
            or batch.status != "active"
            or batch.quantity != movement.quantity_delta
        ):
            consumed.append(str(batch.batch_number))
        continue
        # (the pair is collected below, only for batches that pass the check)
    if consumed:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "This import cannot be reversed: stock from it has moved since "
                f"({len(consumed)} batch(es), starting {consumed[0]}). This is no longer a "
                "correction "
                "of a typo - record it as an inventory adjustment in the stocktake path, where it "
                "carries a reason and a name."
            ),
        )

    for movement in openings:
        batch = await session.get(MedicationBatch, movement.batch_id)
        if batch is None:
            continue
        # The reversing row is the same type with the opposite sign, which is the ledger's own
        # correction idiom and leaves the bucket's net at zero rather than inventing an
        # "opening_out" that means the same thing from the other side.
        session.add(
            StockMovement(
                branch_id=movement.branch_id,
                batch_id=movement.batch_id,
                movement_type="opening_in",
                # THE REVERSAL CARRIES THE COST IT IS REVERSING. Copying the original movement's
                # unit_cost keeps the pair symmetric: reversing a lot that was never priced leaves
                # no cost behind, and reversing a priced one takes that price back out.
                unit_cost=movement.unit_cost,
                quantity_delta=-movement.quantity_delta,
                reference_type=movement.reference_type,
                reference_id=job.id,
                reason=reason.strip(),
                created_by=actor.id,
                updated_by=actor.id,
            )
        )
        batch.quantity = batch.quantity - movement.quantity_delta
        batch.updated_by = actor.id
        cache_pairs.add((movement.branch_id, batch.medication_id))

    await session.flush()
    # THE CACHE IS DERIVED, SO IT IS RECOMPUTED AND NOT DECREMENTED. cached_quantity must equal the
    # sum of the branch's active batches; a hand-applied delta is how it drifts, and the drift is
    # invisible until a shelf count disagrees with the screen.
    for branch_id, medication_id in sorted(cache_pairs):
        await recompute_cached_quantity(session, branch_id, medication_id)

    job.reversed_at = dt.datetime.now(dt.UTC)
    job.reversed_by = actor.id
    job.reversed_reason = reason.strip()
    job.updated_by = actor.id

    await audit_service.record(
        session,
        AuditAction.CATALOG_IMPORT_REVERSED,
        actor=actor,
        entity_type="catalog_import_job",
        entity_id=job.id,
        metadata={
            "reason": reason.strip(),
            "batches": len(openings),
            "file_name": job.file_name,
        },
    )
    await session.flush()
    return {
        "job_id": str(job.id),
        "reversed_at": job.reversed_at.isoformat(),
        "batches": len(openings),
        "reason": job.reversed_reason,
    }
