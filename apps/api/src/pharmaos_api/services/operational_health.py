"""Operational health for the pharmacy owner (Wave 1 §5).

readiness.py answers one question for the installer: "may this build serve?"
That is a schema gate. This module answers the owner's question — "is my
pharmacy's system healthy right now?" — and it is deliberately honest about
what it cannot see:

- database: reachable? at the schema this build expects?
- backup: last job outcome, newest file per destination, its age and whether
  its checksum still matches (a corrupt file is not a backup);
- disk: free bytes/percent on the data volume and the backup volume;
- external operations: how many ETA e-receipts and EDA track-and-trace events
  are still queued or failed. These are the only operations that ever leave
  the device, and a queue that keeps growing is the earliest sign that the
  credentials or the connection are wrong;
- services: whether ETA/EDA run against the local simulator or real
  credentials, and whether the fail-closed production gate is active;
- printer: configured host/port and whether it answers a TCP connect (never
  a print — the dashboard must not eject paper);
- recent operational errors: the newest failure rows from the audit log.

Nothing here mutates state, and nothing here needs the internet: the whole
report is built from the local database, the local filesystem and one LAN
socket probe.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import socket
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import __version__
from pharmaos_api.config import default_data_dir, get_settings
from pharmaos_api.licensing import runtime as license_runtime
from pharmaos_api.services import backup_service
from pharmaos_api.services.compliance import eda_tt_adapter, eta_adapter

logger = logging.getLogger(__name__)

#: Process start, used for the uptime figure. Set at import; the API is one
#: long-lived process on the device, so import time is boot time.
_STARTED_AT = dt.datetime.now(dt.UTC)

_RECENT_ERROR_ACTIONS = (
    "ereceipt.failed",
    "tt_event.failed",
    "sync.failed",
    "cash_session.discrepancy",
)

_PRINTER_PROBE_TIMEOUT_SECONDS = 1.5


def uptime_seconds(now: dt.datetime | None = None) -> float:
    moment = now or dt.datetime.now(dt.UTC)
    return round((moment - _STARTED_AT).total_seconds(), 1)


async def _database_section(session: AsyncSession | None) -> dict[str, object]:
    """Database state + schema version. Never raises: an unreachable database
    is a finding, not an error for the caller."""
    from pharmaos_api.services.readiness import normalize_schema_version

    # Normalised once, and never None: the comparison below has to be a string
    # comparison to say which way a mismatch runs.
    expected = normalize_schema_version(backup_service.SUPPORTED_SCHEMA_VERSION) or ""
    started = dt.datetime.now(dt.UTC)
    if session is None:
        return {
            "status": "unavailable",
            "reason": "no_session",
            "schema_version": None,
            "expected_schema": expected,
            "latency_ms": None,
        }
    try:
        applied_raw = (
            await session.execute(text("SELECT MAX(version) FROM _pharmaos_migrations"))
        ).scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001 - any failure means "cannot confirm"
        logger.warning("operational health: database probe failed: %s", exc)
        return {
            "status": "unavailable",
            "reason": "db_unreachable",
            # The exception text stays in the log; the payload carries a stable
            # code so a response never leaks SQL, a DSN or a path.
            "detail": "database_probe_failed",
            "schema_version": None,
            "expected_schema": expected,
            "latency_ms": None,
        }
    latency_ms = round((dt.datetime.now(dt.UTC) - started).total_seconds() * 1000, 1)
    applied = normalize_schema_version(applied_raw)
    if applied is None or applied != expected:
        # Say which way the mismatch runs. A database AHEAD of the code means a
        # migration from another branch or worktree is applied - the QA database
        # is shared - and the fix is to rebuild it at this tree's head, not to
        # look for a code defect. A database BEHIND means this build expects a
        # migration that was never applied. The two need opposite actions and a
        # bare "schema_mismatch" leaves the reader to guess which one they have.
        if applied is not None and applied > expected:
            detail = "database_ahead_of_code"
        elif applied is not None:
            detail = "database_behind_code"
        else:
            detail = "database_reports_no_schema_version"
        return {
            "status": "unavailable",
            "reason": "schema_mismatch",
            "detail": detail,
            "schema_version": applied,
            "expected_schema": expected,
            "latency_ms": latency_ms,
        }
    return {
        "status": "ready",
        "reason": None,
        "schema_version": applied,
        "expected_schema": expected,
        "latency_ms": latency_ms,
    }


async def _external_operations_section(session: AsyncSession | None) -> dict[str, object]:
    """Queued/failed ETA e-receipts and EDA track-and-trace events.

    These are the only operations on the device that need the outside world,
    so their backlog is the honest measure of "is anything stuck on the
    network" — the sale itself never waits for them.
    """
    settings = get_settings()
    empty = {
        "ereceipt": {
            "pending": 0,
            "failed": 0,
            "accepted": 0,
            "last_error": None,
            "needs_attention": 0,
            "oldest_pending_at": None,
            "pending_age_seconds": None,
            "stalled": False,
        },
        "tt_events": {"pending": 0, "failed": 0, "reported": 0, "last_error": None},
        "total_pending": 0,
        "available": session is not None,
    }
    if session is None:
        return empty
    try:
        row = (await session.execute(text("""
                    SELECT
                        count(*) FILTER (WHERE status IN ('pending','building','signed',
                                                          'submitting','submitted','held',
                                                          'unconfirmed')) AS e_pending,
                        count(*) FILTER (WHERE status = 'failed') AS e_failed,
                        count(*) FILTER (WHERE status = 'accepted') AS e_accepted,
                        -- The states a human has to look at. `abandoned` is here because a row
                        -- that stopped retrying must not become a quieter kind of forever.
                        count(*) FILTER (WHERE status IN ('failed','abandoned','unconfirmed',
                                                          'rejected')) AS e_attention,
                        -- Age, not just count: a backlog of one that has sat for three days is
                        -- the only symptom of a device whose scheduled drain never registered.
                        min(created_at) FILTER (WHERE status IN ('pending','building','signed',
                                                                  'submitting','submitted',
                                                                  'held','unconfirmed')) AS e_oldest
                    FROM ereceipt_queue
                    WHERE NOT is_deleted
                    """))).first()
        tt_row = (await session.execute(text("""
                    SELECT
                        count(*) FILTER (WHERE status = 'pending') AS t_pending,
                        count(*) FILTER (WHERE status = 'failed') AS t_failed,
                        count(*) FILTER (WHERE status = 'reported') AS t_reported
                    FROM tt_events
                    WHERE NOT is_deleted
                    """))).first()
        last_errors = (await session.execute(text("""
                    SELECT 'ereceipt' AS source, last_error
                    FROM ereceipt_queue
                    WHERE NOT is_deleted AND last_error IS NOT NULL
                    ORDER BY updated_at DESC NULLS LAST, id
                    LIMIT 1
                    """))).first()
        dispense_row = (await session.execute(text("""
                    SELECT
                        count(*) FILTER (WHERE status IN ('partial','unscanned','review'))
                            AS d_pending,
                        count(*) FILTER (WHERE status = 'complete') AS d_complete,
                        count(*) FILTER (WHERE status = 'not_required') AS d_not_required
                    FROM tt_dispense_log
                    WHERE NOT is_deleted
                    """))).first()
        tt_error = (await session.execute(text("""
                    SELECT last_error
                    FROM tt_events
                    WHERE NOT is_deleted AND last_error IS NOT NULL
                    ORDER BY updated_at DESC NULLS LAST, id
                    LIMIT 1
                    """))).scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001 - the dashboard must still render
        logger.warning("operational health: external-operations query failed: %s", exc)
        return {**empty, "available": False, "detail": "external_operations_unavailable"}

    e_pending = int(row.e_pending or 0) if row is not None else 0
    e_failed = int(row.e_failed or 0) if row is not None else 0
    e_attention = int(row.e_attention or 0) if row is not None else 0
    oldest = row.e_oldest if row is not None else None
    age_seconds: int | None = None
    if oldest is not None:
        if isinstance(oldest, dt.datetime):
            moment = oldest if oldest.tzinfo is not None else oldest.replace(tzinfo=dt.UTC)
            age_seconds = max(int((dt.datetime.now(dt.UTC) - moment).total_seconds()), 0)
        else:  # a driver that hands back a string still yields a usable age
            try:
                moment = dt.datetime.fromisoformat(str(oldest))
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=dt.UTC)
                age_seconds = max(int((dt.datetime.now(dt.UTC) - moment).total_seconds()), 0)
            except ValueError:
                age_seconds = None
    stall_after = int(getattr(settings, "compliance_stall_seconds", 3600) or 3600)
    t_pending = int(tt_row.t_pending or 0) if tt_row is not None else 0
    t_failed = int(tt_row.t_failed or 0) if tt_row is not None else 0
    d_pending = int(dispense_row.d_pending or 0) if dispense_row is not None else 0
    return {
        "ereceipt": {
            "pending": e_pending,
            "failed": e_failed,
            "accepted": int(row.e_accepted or 0) if row is not None else 0,
            "last_error": last_errors.last_error if last_errors is not None else None,
            "needs_attention": e_attention,
            "oldest_pending_at": oldest.isoformat() if isinstance(oldest, dt.datetime) else None,
            "pending_age_seconds": age_seconds,
            # Stalled means receipts are waiting and the oldest has outlived the drain cadence by
            # a wide margin: the drain is not running, or it runs and cannot submit.
            "stalled": bool(e_pending and age_seconds is not None and age_seconds > stall_after),
            "stall_threshold_seconds": stall_after,
        },
        "tt_events": {
            "pending": t_pending,
            "failed": t_failed,
            "reported": int(tt_row.t_reported or 0) if tt_row is not None else 0,
            "last_error": tt_error,
        },
        "dispense_log": {
            "pending": d_pending,
            "complete": int(dispense_row.d_complete or 0) if dispense_row is not None else 0,
            "not_required": (
                int(dispense_row.d_not_required or 0) if dispense_row is not None else 0
            ),
        },
        "total_pending": e_pending + t_pending + d_pending,
        "total_failed": e_failed + t_failed,
        "available": True,
    }


def service_state() -> dict[str, object]:
    """ETA/EDA service mode, in the words the owner can act on.

    Both entries come from the adapters' own state (``eta_adapter.adapter_state``,
    ``eda_tt_adapter.adapter_state``), never from an "is it simulated" boolean. That boolean could
    only answer one question, and its "no" covered both a provisioned adapter and no adapter at
    all: a device between installing and finishing its ETA setup read as configured, and the
    readiness report tells the pharmacy it is ready from the same word.
    """
    production = bool(get_settings().is_production)

    # Patch 22: a device whose hardware collector failed runs on the identity its verified licence
    # binds. It keeps selling, which is the point - and it must not look identical to a healthy
    # device to whoever reads this, or a broken collector stays broken for a year.
    licence = license_runtime.get_state()
    hwid_source = "none"
    if licence is not None:
        if licence.diagnostic == license_runtime.DIAGNOSTIC_HWID_FROM_LICENCE:
            hwid_source = "licence_fallback"
        elif licence.hwid:
            hwid_source = "collected"
    return {
        "licence": {
            "hwid_source": hwid_source,
            "diagnostic": licence.diagnostic if licence is not None else None,
        },
        "eta": _service_entry(
            eta_adapter.adapter_state(),
            production=production,
            blocked_state="blocked_no_credentials",
            configured_detail="Real ETA credentials are configured.",
        ),
        "eda": _service_entry(
            eda_tt_adapter.adapter_state(),
            production=production,
            blocked_state="blocked_no_channel",
            configured_detail="The EDA reporting channel is configured.",
        ),
    }


_SIMULATOR_MODES = (eta_adapter.ADAPTER_SIMULATOR, eda_tt_adapter.EDA_SIMULATOR)


def _service_entry(
    state: eta_adapter.AdapterState,
    *,
    production: bool,
    blocked_state: str,
    configured_detail: str,
) -> dict[str, object]:
    """One service, in the four fields the screen and the readiness report read."""
    if state.can_submit:
        life = "ready"
    elif production:
        # Production refuses a simulator (and an unconfigured adapter) before a row is touched,
        # so "blocked" is the state the owner has to act on rather than a queue that quietly fills.
        life = blocked_state
    elif state.mode in _SIMULATOR_MODES:
        life = "simulator"
    else:
        life = "unconfigured"
    return {
        "mode": state.mode,
        "state": life,
        "fail_closed_active": production and state.fail_closed,
        "detail": state.reason or configured_detail,
    }


def _probe_printer(host: str, port: int, timeout: float) -> dict[str, object]:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"reachable": True, "detail": None}
    except OSError:
        return {"reachable": False, "detail": "printer_connect_failed"}


async def printer_section() -> dict[str, object]:
    """Configured printer + a TCP reachability probe (never a print job)."""
    settings = get_settings()
    host = settings.printer_host
    if not host:
        return {
            "configured": False,
            "host": None,
            "port": None,
            "reachable": None,
            "detail": "printer_not_configured",
        }
    port = int(settings.printer_port)
    timeout = min(float(settings.printer_timeout_seconds), _PRINTER_PROBE_TIMEOUT_SECONDS)
    probe = await asyncio.to_thread(_probe_printer, host, port, timeout)
    return {
        "configured": True,
        "host": host,
        "port": port,
        "reachable": probe["reachable"],
        "detail": probe["detail"],
    }


async def _recent_errors(
    session: AsyncSession | None, *, limit: int = 10
) -> list[dict[str, object]]:
    if session is None:
        return []
    try:
        rows = (
            await session.execute(
                text("""
                    SELECT action, created_at, entity_type, metadata
                    FROM audit_logs
                    WHERE action = ANY(:actions)
                    ORDER BY created_at DESC, id
                    LIMIT :lim
                    """),
                {"actions": list(_RECENT_ERROR_ACTIONS), "lim": limit},
            )
        ).all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("operational health: recent-errors query failed: %s", exc)
        return []
    out: list[dict[str, object]] = []
    for row in rows:
        meta = row.metadata if isinstance(row.metadata, dict) else {}
        error = meta.get("error") if isinstance(meta, dict) else None
        out.append(
            {
                "at": row.created_at.isoformat() if row.created_at else None,
                "action": row.action,
                "entity_type": row.entity_type,
                "message": (str(error)[:300] if error is not None else None),
            }
        )
    return out


def _disk_section() -> dict[str, object]:
    settings = get_settings()
    data_dir = default_data_dir()
    backup_dir = backup_service.default_backup_dir()
    return {
        "data": backup_service.free_space_report(data_dir),
        "backups": backup_service.free_space_report(backup_dir),
        "secondary": (
            backup_service.free_space_report(settings.backup_secondary_path)
            if settings.backup_secondary_path
            else None
        ),
        "min_free_bytes": int(settings.disk_free_min_bytes),
    }


def _backup_section() -> dict[str, object]:
    settings = get_settings()
    return backup_service.backup_health(
        backup_dir=backup_service.default_backup_dir(),
        secondary_dir=settings.backup_secondary_path,
        min_free_bytes=int(settings.disk_free_min_bytes),
        max_age_hours=float(settings.backup_max_age_hours),
    )


async def build_report(session: AsyncSession | None) -> dict[str, Any]:
    """The whole dashboard payload. Each section fails independently."""
    settings = get_settings()
    database = await _database_section(session)
    backup = _backup_section()
    external = await _external_operations_section(session)
    printer = await printer_section()
    errors = await _recent_errors(session)

    verdicts: list[dict[str, object]] = []
    if database["status"] != "ready":
        verdicts.append(
            {"code": "database_not_ready", "severity": "critical", "detail": database.get("reason")}
        )
    raw_backup_issues = backup.get("issues")
    for issue in raw_backup_issues if isinstance(raw_backup_issues, list) else []:
        verdicts.append(
            {
                "code": issue.get("code"),
                "severity": (
                    "critical"
                    if issue.get("code") in ("backup_corrupt", "backup_never_run", "disk_space_low")
                    else "warning"
                ),
                "detail": issue.get("detail"),
            }
        )
    if external.get("total_failed"):
        # THE CODE SLOT IS A CODE. The numbers a sentence would have carried live in `context`, and
        # the screen composes the sentence from its own words - `detail` is rendered raw on that
        # screen, so a sentence here is an English sentence in an Arabic page.
        verdicts.append(
            {
                "code": "external_operations_failed",
                "severity": "warning",
                "detail": None,
                "context": {"failed": int(external["total_failed"])},
            }
        )
    ereceipt = external.get("ereceipt")
    ereceipt = ereceipt if isinstance(ereceipt, dict) else {}
    if ereceipt.get("stalled"):
        age_minutes = int((ereceipt.get("pending_age_seconds") or 0) // 60)
        verdicts.append(
            {
                "code": "ereceipt_stalled",
                "severity": "critical",
                "detail": None,
                "context": {
                    "pending": int(ereceipt.get("pending") or 0),
                    "oldest_minutes": age_minutes,
                },
            }
        )
    if ereceipt.get("needs_attention"):
        verdicts.append(
            {
                "code": "ereceipt_needs_attention",
                "severity": "warning",
                "detail": None,
                "context": {"needs_attention": int(ereceipt.get("needs_attention") or 0)},
            }
        )
    if printer.get("configured") and printer.get("reachable") is False:
        verdicts.append(
            {"code": "printer_unreachable", "severity": "warning", "detail": printer.get("detail")}
        )

    return {
        "generated_at": dt.datetime.now(dt.UTC).isoformat(),
        "app": {
            "version": __version__,
            "environment": settings.pharmaos_env,
            "is_production": bool(settings.is_production),
            "started_at": _STARTED_AT.isoformat(),
            "uptime_seconds": uptime_seconds(),
        },
        "database": database,
        "backup": backup,
        "disk": _disk_section(),
        "external_operations": external,
        "services": service_state(),
        "printer": printer,
        "recent_errors": errors,
        "verdicts": verdicts,
        "overall": "ok" if not any(v["severity"] == "critical" for v in verdicts) else "critical",
    }
