"""Operational health endpoints for the pharmacy owner (Wave 1 §5).

`/operational-health` is the one screen that answers "is my system healthy?":
database, backup (both destinations), disk, pending external operations,
printer, app version and the newest operational errors.

Read-only, permission `settings.view` (super_admin, branch_manager). It is a
business route like the backup controls, so the license gate still applies —
a locked-out device does not hand out diagnostics before activation.
"""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.services import audit_service, operational_health

router = APIRouter(prefix="/api/v1/system", tags=["system-health"])

_owner = Depends(require_permission("settings.view"))


class FreeSpaceOut(BaseModel):
    """Free and total bytes for one volume. The byte fields are null when the volume could not be
    measured, and `error` says why - a disk nobody can measure is not a disk with space."""

    path: str
    exists: bool
    free_bytes: int | None
    total_bytes: int | None
    free_percent: float | None
    error: str | None


class BackupDestinationOut(BaseModel):
    """One backup destination. `newest_checksum_ok` is null when there is no file to check and
    false when the sidecar hash no longer matches: a file that fails its checksum is corruption,
    not a backup, and the screen has to be able to say that."""

    path: str
    exists: bool
    writable: bool
    backup_count: int
    newest_file: str | None
    newest_age_hours: float | None
    newest_checksum_ok: bool | None
    newest_size_bytes: int | None
    free_bytes: int | None
    total_bytes: int | None
    free_percent: float | None
    error: str | None = None


class BackupIssueOut(BaseModel):
    """One stable problem code (`backup_never_run`, `backup_stale`, `disk_space_low`, ...), so the
    dashboard, the alert rules and the support bundle agree without re-deriving the state.
    `at` is set only where the issue has a moment attached."""

    code: str | None
    detail: str | None
    at: str | None = None


class BackupPolicyOut(BaseModel):
    """The retention policy the device actually applies, sent with the health answer so the screen
    does not restate it from a copy that can drift."""

    unit: str
    default_keep: int
    minimum_keep: int
    destinations: str
    rule: str


class BackupHealthData(BaseModel):
    """`state` is the whole-subsystem verdict: `ok`, or `attention` when `issues` is not empty.
    `last_job` is the recorded job outcome, or null when nothing was ever recorded - which is not
    the same as a job that succeeded."""

    state: Literal["ok", "attention"]
    issues: list[BackupIssueOut]
    last_job: dict[str, object] | None
    primary: BackupDestinationOut
    secondary: BackupDestinationOut | None
    policy: BackupPolicyOut
    max_age_hours: float
    min_free_bytes: int


class BackupHealthOut(BaseModel):
    success: Literal[True]
    data: BackupHealthData


class DatabaseReadyOut(BaseModel):
    status: Literal["ready"]
    reason: None
    schema_version: str
    expected_schema: str
    latency_ms: float


class DatabaseUnavailableOut(BaseModel):
    """`detail` says which way a schema mismatch runs, because a database ahead of the code and a
    database behind it need opposite actions: the first is another branch's migration applied to a
    shared database, the second is a migration this build expects that was never applied."""

    status: Literal["unavailable"]
    reason: Literal["no_session", "db_unreachable", "schema_mismatch"]
    detail: (
        Literal[
            "database_probe_failed",
            "database_ahead_of_code",
            "database_behind_code",
            "database_reports_no_schema_version",
        ]
        | None
    ) = None
    schema_version: str | None
    expected_schema: str
    latency_ms: float | None


class EreceiptQueueOut(BaseModel):
    """The Tax Authority queue. `needs_attention` counts the states a person has to look at,
    `abandoned` included: a row that stopped retrying must not become a quieter kind of forever.
    `stalled` is true when receipts are waiting and the oldest has outlived the drain cadence,
    which is the only symptom of a drain that never runs."""

    pending: int
    failed: int
    accepted: int
    last_error: str | None
    needs_attention: int
    oldest_pending_at: str | None
    pending_age_seconds: int | None
    stalled: bool
    stall_threshold_seconds: int | None = None


class TtQueueOut(BaseModel):
    pending: int
    failed: int
    reported: int
    last_error: str | None


class DispenseQueueOut(BaseModel):
    """Dispensed lines by whether they can be reported: waiting, complete, and not required."""

    pending: int
    complete: int
    not_required: int


class ExternalOperationsOut(BaseModel):
    """The only work on the device that needs the outside world, so its backlog is the honest
    measure of "is anything stuck on the network". `detail` is set only when the queries failed,
    and then `available` is false: the totals are zeros that mean nothing."""

    ereceipt: EreceiptQueueOut
    tt_events: TtQueueOut
    #: The dispense queue: lines waiting, complete, and needing no pack serial. It was added to the
    #: payload and not to this model, so the dashboard could not count the queue it draws.
    dispense_log: "DispenseQueueOut"
    total_pending: int
    total_failed: int | None = None
    available: bool
    detail: str | None = None


class DiskSectionOut(BaseModel):
    """`secondary` is null when no second destination is configured - not an empty volume."""

    data: FreeSpaceOut
    backups: FreeSpaceOut
    secondary: FreeSpaceOut | None
    min_free_bytes: int


class LicenceIdentityOut(BaseModel):
    """Where the hardware id came from. `licence_fallback` means the collector failed and the device
    is running on the identity its licence binds: it keeps selling, and it must not look identical
    to a healthy device to whoever reads this."""

    hwid_source: Literal["none", "licence_fallback", "collected"]
    diagnostic: str | None


class ServiceEntryOut(BaseModel):
    """One external service in the four fields the screen and the readiness report read. `state`
    names what the owner has to act on: ready, blocked (production refuses an unconfigured or
    simulated adapter before a row is touched), simulator, or unconfigured."""

    mode: str
    state: str
    fail_closed_active: bool
    detail: str


class ServicesOut(BaseModel):
    licence: LicenceIdentityOut
    eta: ServiceEntryOut
    eda: ServiceEntryOut


class PrinterOut(BaseModel):
    """Configured printer plus a TCP reachability probe, never a print job. `reachable` is null when
    nothing is configured, which is not the same as a printer that is down."""

    configured: bool
    host: str | None
    port: int | None
    reachable: bool | None
    detail: str | None


class RecentErrorOut(BaseModel):
    """One operational error from the audit log. `message` is truncated to 300 characters: enough
    to recognise the failure, not a place to dump a stack trace into a dashboard."""

    at: str | None
    action: str
    entity_type: str | None
    message: str | None


class VerdictOut(BaseModel):
    """One reason the device is not simply healthy, with the stable code the alert rules use.

    `detail` is a code or nothing - never a sentence, because the screen renders it raw. The numbers
    a
    sentence would have needed live in `context`, and the screen composes its own sentence from
    them.
    """

    code: str | None
    severity: Literal["critical", "warning"]
    detail: str | None
    context: dict[str, int] | None = None


class AppInfoOut(BaseModel):
    version: str
    environment: str
    is_production: bool
    started_at: str
    uptime_seconds: float


class OperationalHealthData(BaseModel):
    """The owner dashboard: every section is probed independently, so one failing probe degrades
    its own section instead of the page. `overall` is `critical` when any verdict is critical and
    `ok` otherwise - a warning is not an emergency."""

    generated_at: str
    app: AppInfoOut
    database: DatabaseReadyOut | DatabaseUnavailableOut
    backup: BackupHealthData
    disk: DiskSectionOut
    external_operations: ExternalOperationsOut
    services: ServicesOut
    printer: PrinterOut
    recent_errors: list[RecentErrorOut]
    verdicts: list[VerdictOut]
    overall: Literal["ok", "critical"]


class OperationalHealthOut(BaseModel):
    success: Literal[True]
    data: OperationalHealthData


class ChainProblemOut(BaseModel):
    """One audit row whose link or hash does not hold."""

    chain_seq: int
    id: str
    problem: str


class AnchorProblemOut(BaseModel):
    """One seal the ledger no longer satisfies: the case the chain alone cannot see, because a
    shorter chain is a consistent one."""

    anchor_id: str
    chain_seq: int
    problem: str


class AnchorGapOut(BaseModel):
    """How much of the ledger sits beyond the newest seal. Not a verdict - an unsealed tail is
    normal between two seals - but it is the region a tail deletion would go unnoticed in, so it is
    reported rather than left implicit. `sealed_seq` is null before the first seal."""

    sealed_seq: int | None
    head_seq: int
    rows_unsealed: int
    seal_age_minutes: int | None


class AuditIntegrityData(BaseModel):
    """`intact` is the whole answer, and it is false when any of the three checks found something.
    `anchor_log` is the seal log outside the database checked against the rows in it."""

    chain: list[ChainProblemOut]
    anchors: list[AnchorProblemOut]
    anchor_log: list[str]
    gap: AnchorGapOut
    intact: bool


class AuditIntegrityOut(BaseModel):
    success: Literal[True]
    data: AuditIntegrityData


@router.get("/operational-health", response_model=OperationalHealthOut)
async def operational_health_report(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _owner,
) -> dict[str, object]:
    """Full owner dashboard payload (one round-trip, every section independent)."""
    report = await operational_health.build_report(session)
    return success_envelope(report)


@router.get("/backup-health", response_model=BackupHealthOut)
async def backup_health_report(_: None = _owner) -> dict[str, object]:
    """Backup-only slice for the small badge that polls more often than the page."""
    return success_envelope(operational_health._backup_section())


@router.get("/audit-integrity", response_model=AuditIntegrityOut)
async def audit_integrity(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _owner,
) -> dict[str, object]:
    """F-03: does the audit ledger hold together, and does it still reach the seal?

    `chain` is a hole or a rewritten row. `anchors` is a tail that no longer
    reaches a position sealed on a printed Z report — the case the chain alone
    cannot see, because a shorter chain is a consistent one.
    """
    return success_envelope(await audit_service.integrity(session))
