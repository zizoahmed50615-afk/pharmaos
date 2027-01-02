"""Owner-only manual backup and restore controls.

The scheduled task and CLI remain the operational baseline. These endpoints
reuse the same service and maintenance lock so the UI cannot create a second,
less-safe backup implementation.
"""

import asyncio
import hashlib
import logging
import os
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.config import default_data_dir, get_settings
from pharmaos_api.db import get_session, reset_engine
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.maintenance import MaintenanceBusyError, maintenance_lock
from pharmaos_api.maintenance_state import maintenance_operation
from pharmaos_api.models import User
from pharmaos_api.security import keystore
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import audit_service, auth_service, backup_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/system/backup", tags=["backup"])

_MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
_RESTORE_CONFIRMATION = "RESTORE_BACKUP"


class ExportBackupKeyIn(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


async def _verify_owner_password(session: AsyncSession, current_user: User, password: str) -> None:
    try:
        verified_user = await auth_service.authenticate(session, current_user.username, password)
    except ApiError as exc:
        raise ApiError(ErrorCode.BACKUP_RESTORE_REAUTH, 401) from exc
    if verified_user.id != current_user.id:
        raise ApiError(ErrorCode.BACKUP_RESTORE_REAUTH, 401)


def _backup_dir() -> Path:
    return backup_service.default_backup_dir()


def _run_manual_backup() -> dict[str, object]:
    try:
        with maintenance_lock(), maintenance_operation("backup.create"):
            return backup_service.create_backup_job(_backup_dir(), cloud=True)
    except MaintenanceBusyError as exc:
        raise ApiError(ErrorCode.BACKUP_BUSY, 409) from exc


def _save_upload(upload: UploadFile, destination: Path) -> tuple[int, str]:
    """Copy an uploaded file without buffering it all in memory."""

    total = 0
    digest = hashlib.sha256()
    with destination.open("wb") as output:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_UPLOAD_BYTES:
                raise ApiError(ErrorCode.BACKUP_INVALID, 413)
            output.write(chunk)
            digest.update(chunk)
    os.chmod(destination, 0o600)
    return total, digest.hexdigest()


def _run_restore(backup_file: Path) -> dict[str, object]:
    try:
        with maintenance_lock(), maintenance_operation("backup.restore"):
            # No drain, by the owner's decision (see maintenance_state). Waiting for requests
            # already in flight would only turn a truthful 500 into a 200 whose work this restore
            # discards: every connection they hold points at the cluster being moved aside. They
            # end with an error and are re-entered afterwards - which is why a restore belongs
            # outside trading hours, and why the launch gate says so.
            return backup_service.restore_to_cluster(
                backup_file,
                pgdata_dir=default_data_dir() / "pgdata",
                live_port=get_settings().db_port,
                # This IS the API: the guard against restoring under a running server is for the
                # operator's CLI, and this route disposes its pool before the swap and rebuilds it
                # after. Saying so here is what keeps the two paths honest about who they are.
                api_is_caller=True,
            )
    except MaintenanceBusyError as exc:
        raise ApiError(ErrorCode.BACKUP_BUSY, 409) from exc
    except backup_service.RestoreRolledBackError as exc:
        # The backup was valid and the restore ran; a post-restore migration
        # exceeded its deadline and the device was put back. Not a 422.
        logger.error("owner restore rolled back: %s", exc)
        raise ApiError(ErrorCode.BACKUP_RESTORE_ROLLED_BACK, 500, message=str(exc)) from exc
    except backup_service.BackupError as exc:
        logger.warning("owner restore rejected: %s", exc)
        raise ApiError(ErrorCode.BACKUP_INVALID, 422) from exc


async def _record_audit(
    action: str,
    actor: User,
    *,
    metadata: dict[str, object],
) -> None:
    try:
        await audit_service.record_independent(action, actor=actor, metadata=metadata)
    except Exception:
        # The operation result is still truthful, but the failure is loud in
        # the device log. A restored database may not contain the exact actor
        # row from the pre-restore database, so retry as a system event rather
        # than losing the audit record to a foreign-key failure.
        logger.exception("could not record %s audit event", action)
        try:
            await audit_service.record_independent(
                action,
                metadata={**metadata, "actor_username": actor.username},
            )
        except Exception:
            logger.exception("could not record fallback %s audit event", action)


class BackupCreatedData(BaseModel):
    """One finished backup job.

    `secondary_verified` is NULL when no second destination is configured, FALSE when one is
    configured and its copy did not verify, TRUE when it did. The service has always sent null for
    the first case and this model said `bool`, so FastAPI raised ResponseValidationError while
    serialising a SUCCESSFUL backup and the route answered 500 "Unexpected error." - telling a
    person their backup failed when the file was on disk, checksummed and 1.1 MB. A record about a
    backup must never say something worse than the truth.

    `pruned_count` and `secondary_pruned_count` are how many older files this job removed on each
    destination."""

    file_name: str
    size_bytes: int
    sha256: str
    secondary_file_name: str | None
    secondary_verified: bool | None
    cloud_uploaded: bool
    pruned_count: int
    secondary_pruned_count: int


class BackupCreatedOut(BaseModel):
    success: Literal[True]
    data: BackupCreatedData


class BackupRestoredData(BaseModel):
    """`report` is the restore service's own account of what it did, passed through rather than
    restated: it is the record the owner keeps after a restore, and a second description of it
    here would be a copy that can disagree."""

    file_name: str
    report: dict[str, object]


class BackupRestoredOut(BaseModel):
    success: Literal[True]
    data: BackupRestoredData


class BackupKeyData(BaseModel):
    """The 64-hex offline backup key, returned once per export after the owner re-authenticated.
    Whoever holds this can decrypt every backup on the device, which is why the route asks for the
    password again rather than trusting the session."""

    backup_key: str


class BackupKeyOut(BaseModel):
    success: Literal[True]
    data: BackupKeyData


@router.post("/create", response_model=BackupCreatedOut)
async def create_manual_backup(
    request: Request,
    current_user: User = Depends(get_current_user),
    _: None = Depends(require_permission("settings.backup")),
) -> dict[str, object]:
    enforce_csrf(request)
    try:
        result = await asyncio.to_thread(_run_manual_backup)
    except ApiError:
        raise
    except Exception as exc:
        logger.exception("manual backup failed")
        raise ApiError(ErrorCode.BACKUP_FAILED, 500) from exc

    await _record_audit(
        AuditAction.BACKUP_CREATED,
        current_user,
        metadata={"file_name": result["file_name"], "size_bytes": result["size_bytes"]},
    )
    return success_envelope(result)


@router.post("/restore", response_model=BackupRestoredOut)
async def restore_backup(
    request: Request,
    response: Response,
    password: str = Form(..., min_length=1, max_length=128),
    confirmation: str = Form(..., min_length=1, max_length=64),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("settings.backup")),
) -> dict[str, object]:
    enforce_csrf(request)
    if confirmation != _RESTORE_CONFIRMATION:
        raise ApiError(ErrorCode.BACKUP_INVALID, 422)
    filename = Path(file.filename or "").name
    if not filename.lower().endswith(backup_service.BACKUP_SUFFIX):
        raise ApiError(ErrorCode.BACKUP_INVALID, 422)

    await _verify_owner_password(session, current_user, password)

    # Release the request session and pooled DB connections before the cluster swap.
    await session.close()
    await reset_engine()
    fd, temp_name = tempfile.mkstemp(
        prefix="pharmaos-restore-", suffix=backup_service.BACKUP_SUFFIX
    )
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        size_bytes, sha256 = await asyncio.to_thread(_save_upload, file, temp_path)
        try:
            report = await asyncio.to_thread(_run_restore, temp_path)
        finally:
            await reset_engine()
    except ApiError:
        raise
    except backup_service.BackupError as exc:
        # The chosen file cannot be opened or does not fit this device. That is the
        # owner's mistake, not a server fault: 422 with the reason, never a 500.
        # _run_restore maps its own BackupErrors, but this keeps the rule true for
        # every step of the route (saving the upload included).
        logger.warning("owner restore rejected: %s", exc)
        raise ApiError(ErrorCode.BACKUP_INVALID, 422) from exc
    except Exception as exc:
        logger.exception("owner restore failed")
        raise ApiError(ErrorCode.BACKUP_RESTORE_FAILED, 500) from exc
    finally:
        await asyncio.to_thread(temp_path.unlink, missing_ok=True)
        await file.close()

    warning = report.get("erasure_warning") if isinstance(report, dict) else None
    await _record_audit(
        AuditAction.BACKUP_RESTORED,
        current_user,
        metadata={
            "file_name": filename,
            "size_bytes": size_bytes,
            "sha256": sha256,
            # A RESTORE THAT UNDID AN ERASURE IS NOT A CLEAN RESTORE (plan 4.13). The warning is
            # on the audit row as well as in the response, because the person who reads this row
            # six months later is the one who has to answer the patient.
            "erasure_warning": warning,
        },
    )
    settings = get_settings()
    for cookie_name in (
        settings.access_cookie_name,
        settings.refresh_cookie_name,
        settings.csrf_cookie_name,
    ):
        response.delete_cookie(cookie_name, path="/")
    return success_envelope({"file_name": filename, "report": report})


@router.post("/export-key", response_model=BackupKeyOut)
async def export_backup_key(
    body: ExportBackupKeyIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("settings.backup")),
) -> dict[str, object]:
    """Return the 64-hex offline backup key after owner password re-auth."""
    enforce_csrf(request)
    await _verify_owner_password(session, current_user, body.password)
    try:
        key_hex = keystore.ensure_backup_key().hex()
        keystore.mark_backup_key_exported()
    except keystore.KeystoreUnavailableError as exc:
        logger.warning("backup key export unavailable: %s", exc)
        raise ApiError(ErrorCode.BACKUP_FAILED, 500) from exc
    return success_envelope({"backup_key": key_hex})
