"""Operational health for the pharmacy owner (WAVE 1 / R-07).

GET /api/v1/system/health-details?branch_id=  — `settings.view`
(super_admin + branch_manager). The liveness probe `/api/v1/health` stays
unauthenticated and minimal; this richer report is permission-gated and
branch-scoped (the central branch guard authorizes ``branch_id``).
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.services import health_service

router = APIRouter(prefix="/api/v1/system", tags=["health"])


class HealthDatabaseReady(BaseModel):
    """The probe answered. `schema_matches_app` compares the applied migration's timestamp stem with
    the one this build pins, so a database one migration behind says so here instead of looking
    healthy."""

    status: Literal["ok"]
    latency_ms: float
    schema_version: str | None
    schema_matches_app: bool


class HealthDatabaseUnavailable(BaseModel):
    """The probe threw. There is no latency to report and no version to compare, and inventing
    either would be a green tick nobody earned."""

    status: Literal["critical"]
    latency_ms: None


class HealthBackupJob(BaseModel):
    """The last recorded backup job, as the status file wrote it. Every field is optional because
    the file is written by an older build as easily as this one, and a truncated file must still
    render."""

    status: str | None
    completed_at: str | None
    backup_file: str | None
    error: str | None


class HealthBackupSection(BaseModel):
    """Filesystem only: `newest_verified_file` is null when nothing on the disk verifies, which is
    the difference between no backup and a backup that would not restore."""

    status: str
    directory: str
    newest_verified_file: str | None
    newest_age_hours: float | None
    last_job: HealthBackupJob | None
    secondary_configured: bool


class HealthVolume(BaseModel):
    """One volume. The byte fields are null when the volume could not be measured at all — the
    fallback row carries only a path and an `unknown` status."""

    path: str
    status: str
    total_bytes: int | None = None
    free_bytes: int | None = None
    free_percent: float | None = None


class HealthDiskSection(BaseModel):
    status: str
    min_free_bytes: int
    min_free_percent: float
    volumes: list[HealthVolume]


class HealthEreceiptCounts(BaseModel):
    """`mode` names which adapter would actually run and `reason` says what is missing. `simulated`
    stays for older readers and is true only when the simulator is the thing that would submit."""

    pending: int
    failed: int
    simulated: bool
    mode: str
    can_submit: bool
    reason: str | None


class HealthTtCounts(BaseModel):
    pending: int
    failed: int
    simulated: bool


class HealthComplianceSection(BaseModel):
    status: str
    ereceipt: HealthEreceiptCounts
    tt: HealthTtCounts


class HealthAlertsSection(BaseModel):
    status: str
    active_by_severity: dict[str, int]


class HealthStatusOnlySection(BaseModel):
    """A section whose probe failed. It keeps the one field it can still answer honestly."""

    status: Literal["unknown"]


class HealthPrinterSection(BaseModel):
    """Configuration only, never a print job. `verified` is false because nothing here prints."""

    status: str
    configured: bool
    verified: bool


class HealthSections(BaseModel):
    database: HealthDatabaseReady | HealthDatabaseUnavailable
    backup: HealthBackupSection
    disk: HealthDiskSection
    compliance: HealthComplianceSection | HealthStatusOnlySection
    alerts: HealthAlertsSection | HealthStatusOnlySection
    printer: HealthPrinterSection


class HealthDetailsData(BaseModel):
    """`overall` is the worst section verdict, with the printer left out of it: an unconfigured
    printer is not a device fault and must not paint the screen red."""

    overall: str
    app_version: str
    generated_at: str
    sections: HealthSections


class HealthDetailsOut(BaseModel):
    success: Literal[True]
    data: HealthDetailsData


@router.get("/health-details", response_model=HealthDetailsOut)
async def health_details(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("settings.view")),
) -> dict[str, object]:
    return success_envelope(await health_service.health_details(session, branch_id=branch_id))
