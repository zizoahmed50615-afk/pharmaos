"""Smart alerts engine (P3-M6) — evaluates CLAUDE.md's ALERT_RULES into the
`alerts` table with idempotent, deduplicated generation.

Ratified decisions shaping this module:
- D4 — alerts (state) and notifications (delivery, P3-M7) are separate tables.
- D6 — generation is on-demand (POST /alerts/evaluate) + at boot + via CLI
  (the expiry-sweep pattern). No scheduler in Phase 3; evaluation must never
  block or break a primary flow.
- D7 (REVERSED by the owner for F-06) — acknowledging/resolving used to be "not
  an audit event". It is one now: the alert table says an alert was closed, and
  only the audit ledger says who closed it and from which state. The finding and
  the decision about it live in the same ledger.

Idempotency spine: every (rule, entity) finding maps to a branch-scoped
`dedup_key`; `uq_alerts_dedup_active` (partial unique WHERE status <>
'resolved') guarantees one live alert per key. Re-evaluation upserts
(refreshing last_seen/params) and never duplicates; a cleared condition
RESOLVES its alert; a resolved condition that returns opens a FRESH alert
(new first_seen). Acknowledged alerts stay acknowledged while the condition
persists.

Rule coverage vs CLAUDE.md ALERT_RULES (honesty rule: a rule never pretends
to fire from a source that does not exist):
  low_stock / out_of_stock / expiry_critical / expiry_warning / expired /
  high_discount / cash_discrepancy / ereceipt_backlog / ereceipt_rejected /
  tt_report_failed /
  inventory_drift / missing_location (one branch aggregate: stocked SKUs
  with no shelf slot) — evaluated here.
  sync_failed      — NOT yet evaluable: no sync-outbox table exists in the
                     schema (device→cloud sync is beyond Phase 3). The rule is
                     registered so its key/i18n surface is stable; the
                     evaluator wires in when the queue lands.
  backup_overdue   — evaluated from the filesystem: BACKUP_PATH in dev/test,
                     or the fixed production device backup directory.
  disk_space_low   — free space on that backup volume (and the optional
                     secondary destination) below health_service thresholds.
"""

import dataclasses
import datetime as dt
import json
import logging
import os
import uuid
from collections.abc import Awaitable, Callable, Collection
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.licensing import runtime as licence_runtime
from pharmaos_api.timeutil import pharmacy_today
from pharmaos_api.models import Alert, User
from pharmaos_api.services import (
    audit_service,
    backup_service,
    health_service,
    inventory_service,
    notification_service,
    stock_rules,
)
from pharmaos_api.services.stock_rules import IS_LOW_STOCK_SQL, IS_OUT_OF_STOCK_SQL, TRACKED_SQL

logger = logging.getLogger(__name__)

_ALERT_RULES: dict[str, dict[str, str]] = {
    # CLAUDE.md ALERT_RULES — key -> severity + entity vocabulary.
    "low_stock": {"severity": "warning", "entity_type": "medication"},
    "out_of_stock": {"severity": "critical", "entity_type": "medication"},
    "expiry_critical": {"severity": "critical", "entity_type": "batch"},
    "expiry_warning": {"severity": "warning", "entity_type": "batch"},
    "expired": {"severity": "danger", "entity_type": "batch"},
    "high_discount": {"severity": "warning", "entity_type": "invoice"},
    "cash_discrepancy": {"severity": "critical", "entity_type": "cash_session"},
    "ereceipt_backlog": {"severity": "critical", "entity_type": "branch"},
    # A rejection is not a backlog item. A backlog row may still go; a rejected or invalid one
    # is a sale that is NOT legally issued, because the authority has already answered no.
    "ereceipt_rejected": {"severity": "critical", "entity_type": "branch"},
    "tt_report_failed": {"severity": "critical", "entity_type": "branch"},
    "sync_failed": {"severity": "warning", "entity_type": "branch"},
    "backup_overdue": {"severity": "critical", "entity_type": "branch"},
    # R-06: free space on the backup volume(s) below the health thresholds.
    "disk_space_low": {"severity": "critical", "entity_type": "branch"},
    # Wave 1 §2: a job that failed, a corrupt file or a missing second
    # destination is a separate condition from "no backup in 36h" - each one
    # needs its own message.
    "backup_failed": {"severity": "critical", "entity_type": "branch"},
    "inventory_drift": {"severity": "critical", "entity_type": "medication"},
    # Shelf slots (M5): ONE aggregate per branch — a per-medication alert
    # would flood notifications on the first evaluation after rollout.
    "missing_location": {"severity": "warning", "entity_type": "branch"},
    # Stocktake (owner plan M2): no approved session within the branch's
    # daily_overdue_days — with a grace period so fresh installs stay silent
    # (branch.created_at + max(daily_overdue_days, 7)).
    "stocktake_overdue": {"severity": "warning", "entity_type": "branch"},
    # F-12: the security events F-11 now records are only worth recording if
    # somebody is told. These five are the ones where waiting for someone to
    # open the audit log is the same as not noticing.
    "auth_login_failed_account": {"severity": "critical", "entity_type": "user"},
    "auth_login_failed_ip": {"severity": "critical", "entity_type": "branch"},
    "authz_denied_burst": {"severity": "critical", "entity_type": "user"},
    "auth_recovery_code_used": {"severity": "warning", "entity_type": "user"},
    "auth_role_changed": {"severity": "warning", "entity_type": "user"},
    # F-06: the conditions nobody would notice in time. Same rule as F-12 - if
    # waiting for someone to open a screen is the same as not noticing, it is an
    # alert - applied to the four things that can quietly undo the guarantees
    # around it: a broken ledger, a tampered licence, a second factor being
    # guessed, and the permission matrix changing.
    "audit_chain_broken": {"severity": "critical", "entity_type": "audit_log"},
    "licence_tampered": {"severity": "critical", "entity_type": "device"},
    "auth_totp_failed_burst": {"severity": "critical", "entity_type": "user"},
    "role_permissions_changed": {"severity": "warning", "entity_type": "role"},
    "backup_restored": {"severity": "warning", "entity_type": "device"},
}

# Rules whose findings are not branch inventory: they read the audit ledger and
# are evaluated once per run, not once per branch.
SECURITY_RULES: tuple[str, ...] = (
    "auth_login_failed_account",
    "auth_login_failed_ip",
    "authz_denied_burst",
    "auth_recovery_code_used",
    "auth_role_changed",
    "audit_chain_broken",
    "licence_tampered",
    "auth_totp_failed_burst",
    "role_permissions_changed",
    "backup_restored",
)

_LOGIN_FAILED_WINDOW_MINUTES = 10
_LOGIN_FAILED_THRESHOLD = 5
_AUTHZ_DENIED_WINDOW_MINUTES = 60
_AUTHZ_DENIED_THRESHOLD = 10
# F-06: three wrong codes inside a quarter of an hour is not a typo any more.
# Six digits, ten minutes of guessing: the odds only become interesting if the
# attempts are allowed to continue, which is exactly what this stops.
_TOTP_FAILED_WINDOW_MINUTES = 15
_TOTP_FAILED_THRESHOLD = 3
_NOTABLE_EVENT_HOURS = 24

_BACKLOG_HOURS = 24
_BACKUP_MAX_AGE_HOURS = 36
_TT_FAILED_RETRIES = 3


@dataclasses.dataclass(frozen=True)
class Finding:
    """One live condition discovered by a rule evaluator."""

    rule_key: str
    entity_type: str
    entity_id: uuid.UUID | None
    params: dict[str, object]
    dedup_key: str  # branch-scoped: the unique index adds branch_id

    @property
    def severity(self) -> str:
        return _ALERT_RULES[self.rule_key]["severity"]

    @property
    def message_key(self) -> str:
        return f"alerts.msg.{self.rule_key}"


# ---------------------------------------------------------------------------
# rule evaluators — each returns the live findings for ONE rule for ONE branch
# ---------------------------------------------------------------------------


async def _eval_low_stock(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """cached_quantity low by the SHARED rule (services/stock_rules.py), tracked
    items only. The threshold fragment, the comparison and the F4 tracked gate
    all come from that one module, so the alert, the stock list and the phone's
    card cannot disagree about which items are low."""
    threshold = inventory_service.LOW_STOCK_THRESHOLD_SQL
    rows = (
        await session.execute(
            text(
                f"""
                SELECT bi.medication_id, bi.cached_quantity,
                       {threshold} AS reorder_point,
                       COALESCE(m.trade_name_ar, m.trade_name) AS name,
                       -- Which column produced the threshold. The number alone cannot
                       -- say it, so the message could only ever read one way and said
                       -- "at or below the reorder point" even when the floor fired.
                       CASE
                           WHEN NULLIF(bi.reorder_point, 0) IS NOT NULL THEN 'reorder_point'
                           WHEN NULLIF(bi.min_stock_level, 0) IS NOT NULL THEN 'min_stock_level'
                           ELSE 'none'
                       END AS threshold_field
                FROM branch_inventory bi
                JOIN medications m ON m.id = bi.medication_id
                WHERE bi.branch_id = :b AND NOT bi.is_deleted AND NOT m.is_deleted
                  AND {TRACKED_SQL}
                  AND {IS_LOW_STOCK_SQL}
                """  # noqa: S608 (interpolated fragments are module constants; values are bound)
            ).bindparams(b=branch_id)
        )
    ).all()
    return [
        Finding(
            rule_key="low_stock",
            entity_type="medication",
            entity_id=r[0],
            params={
                "medication_id": str(r[0]),
                "name": r[3],
                "quantity": str(r[1]),
                # The effective number, kept under its old key so nothing that already
                # reads it breaks, plus the field that produced it, so the sentence can
                # name the threshold the branch actually set.
                "reorder_point": str(r[2]),
                "threshold_field": r[4],
            },
            dedup_key=f"low_stock:{r[0]}",
        )
        for r in rows
    ]


async def _eval_out_of_stock(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """Nothing left to sell, by the SHARED out-of-stock rule (tracked items only)."""
    rows = (await session.execute(text(f"""
                SELECT bi.medication_id,
                       COALESCE(m.trade_name_ar, m.trade_name) AS name
                FROM branch_inventory bi
                JOIN medications m ON m.id = bi.medication_id
                WHERE bi.branch_id = :b AND NOT bi.is_deleted AND NOT m.is_deleted
                  AND {TRACKED_SQL}
                  AND {IS_OUT_OF_STOCK_SQL}
                """).bindparams(b=branch_id))).all()  # noqa: S608 (module constants)
    return [
        Finding(
            rule_key="out_of_stock",
            entity_type="medication",
            entity_id=r[0],
            params={"medication_id": str(r[0]), "name": r[1]},
            dedup_key=f"out_of_stock:{r[0]}",
        )
        for r in rows
    ]


async def _eval_expiry(
    session: AsyncSession, branch_id: uuid.UUID, *, rule_key: str
) -> list[Finding]:
    """Expiry horizon per ACTIVE batch with quantity, in the shared buckets
    (services/stock_rules.py): 0-30d critical, 31-90d warning. The windows come
    from the same constants the expiry screen buckets by, so a batch appears in
    exactly one severity on every surface."""
    bucket = "critical" if rule_key == "expiry_critical" else "warning"
    min_days, max_days = stock_rules.expiry_window_days(bucket)
    rows = (await session.execute(text("""
                SELECT b.id, b.quantity, b.expiry_date,
                       COALESCE(m.trade_name_ar, m.trade_name) AS name
                FROM medication_batches b
                JOIN medications m ON m.id = b.medication_id
                WHERE b.branch_id = :b AND NOT b.is_deleted
                  AND NOT m.is_deleted
                  AND b.status = 'active' AND b.quantity > 0
                  AND b.expiry_date >= CURRENT_DATE + :min_days
                  AND b.expiry_date <= CURRENT_DATE + :max_days
                ORDER BY b.expiry_date, b.id, b.id
                """).bindparams(b=branch_id, min_days=min_days, max_days=max_days))).all()
    return [
        Finding(
            rule_key=rule_key,
            entity_type="batch",
            entity_id=r[0],
            params={
                "batch_id": str(r[0]),
                "name": r[3],
                "quantity": str(r[1]),
                "expiry_date": r[2].isoformat(),
                "window": str(max_days),
            },
            dedup_key=f"{rule_key}:{r[0]}",
        )
        for r in rows
    ]


async def _eval_expired(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """Batches past their date that still hold stock.

    ONE PREDICATE WITH THE TILE (decision, 19 Dec). This fired on ``status='expired'`` alone, which
    is the sweep's own write-off: a batch whose units were written off last week kept alerting, and
    a pharmacist who taps the alert finds an empty shelf. A false alert beside a true one is how a
    home screen teaches someone to ignore both. The fact is the stock, not the status - the same
    predicate the expired counter uses, so the two can no longer disagree.
    """
    rows = (await session.execute(text("""
                SELECT b.id, b.quantity, b.expiry_date,
                       COALESCE(m.trade_name_ar, m.trade_name) AS name
                FROM medication_batches b
                JOIN medications m ON m.id = b.medication_id
                WHERE b.branch_id = :b AND NOT b.is_deleted
                  AND NOT m.is_deleted AND b.quantity > 0 AND b.expiry_date < :today
                """).bindparams(b=branch_id, today=pharmacy_today()))).all()
    return [
        Finding(
            rule_key="expired",
            entity_type="batch",
            entity_id=r[0],
            params={
                "batch_id": str(r[0]),
                "name": r[3],
                "quantity": str(r[1]),
                "expiry_date": r[2].isoformat(),
            },
            dedup_key=f"expired:{r[0]}",
        )
        for r in rows
    ]


async def _eval_high_discount(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """Invoices in the last 24h whose discount rate exceeded the branch's
    max_discount_percent (pre-discount gross = total + discount_amount).
    A limit of 0 means the branch configured no ceiling -> the rule is inert
    (loyalty redeem-as-discount is normal behavior, not a policy breach)."""
    limit_row = (await session.execute(text("""
                SELECT max_discount_percent FROM settings
                WHERE branch_id = :b AND NOT is_deleted
                """).bindparams(b=branch_id))).first()
    if limit_row is None or not limit_row[0]:
        return []
    max_pct = limit_row[0]
    rows = (await session.execute(text("""
                SELECT i.id, i.invoice_number, i.discount_amount,
                       (i.total + i.discount_amount) AS pre_discount
                FROM invoices i
                WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
                  AND i.discount_amount > 0
                  AND i.created_at >= NOW() - (:h || ' hours')::interval
                  AND i.discount_amount * 100
                      / NULLIF(i.total + i.discount_amount, 0) > :max_pct
                """).bindparams(b=branch_id, h=_BACKLOG_HOURS, max_pct=max_pct))).all()
    return [
        Finding(
            rule_key="high_discount",
            entity_type="invoice",
            entity_id=r[0],
            params={
                "invoice_id": str(r[0]),
                "invoice_number": r[1],
                "discount": str(r[2]),
                "max_percent": str(max_pct),
            },
            dedup_key=f"high_discount:{r[0]}",
        )
        for r in rows
    ]


async def _eval_cash_discrepancy(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """Closed drawers in the last 24h whose counted cash != expected."""
    rows = (await session.execute(text("""
                SELECT cs.id, cs.discrepancy, cs.closed_at
                FROM cash_sessions cs
                WHERE cs.branch_id = :b AND NOT cs.is_deleted AND cs.status = 'closed'
                  AND cs.discrepancy IS NOT NULL AND cs.discrepancy <> 0
                  AND cs.closed_at >= NOW() - (:h || ' hours')::interval
                """).bindparams(b=branch_id, h=_BACKLOG_HOURS))).all()
    return [
        Finding(
            rule_key="cash_discrepancy",
            entity_type="cash_session",
            entity_id=r[0],
            params={"session_id": str(r[0]), "discrepancy": str(r[1])},
            dedup_key=f"cash_discrepancy:{r[0]}",
        )
        for r in rows
    ]


async def _eval_ereceipt_backlog(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """ETA receipts stuck 'pending' for more than 24h (one branch-level alert)."""
    count = (await session.execute(text("""
                SELECT COUNT(*) FROM ereceipt_queue
                WHERE branch_id = :b AND NOT is_deleted
                  AND status = 'pending'
                  AND created_at < NOW() - (:h || ' hours')::interval
                """).bindparams(b=branch_id, h=_BACKLOG_HOURS))).scalar_one()
    if not count:
        return []
    return [
        Finding(
            rule_key="ereceipt_backlog",
            entity_type="branch",
            entity_id=None,
            params={"count": str(count), "hours": str(_BACKLOG_HOURS)},
            dedup_key="ereceipt_backlog",
        )
    ]


async def _eval_ereceipt_rejected(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """E-receipts the authority REJECTED or marked INVALID (one branch-level alert).

    Why this is a rule of its own and not a wider backlog: a backlog row has not reached the
    authority yet and may still go, while these rows have an answer and the answer is no. Each
    one is a sale that is not legally issued, so there is no age threshold - the first one fires.

    The params name the count and the OLDEST row's date, because the oldest is the sale that has
    been unissued longest and the one an inspector asks about first. A row that later goes
    through (a re-issue, a successful retry) leaves this count, and the framework resolves the
    alert on the next evaluation with no finding - so the alert means "there is one now", not
    "there was one once".
    """
    row = (
        await session.execute(
            text("""
                SELECT COUNT(*) AS count, MIN(created_at) AS oldest
                FROM ereceipt_queue
                WHERE branch_id = :b AND NOT is_deleted
                  AND status IN ('rejected', 'invalid')
                """).bindparams(b=branch_id)
        )
    ).first()
    count = int(row.count or 0) if row is not None else 0
    if not count:
        return []
    oldest = getattr(row, "oldest", None)
    return [
        Finding(
            rule_key="ereceipt_rejected",
            entity_type="branch",
            entity_id=None,
            params={
                "count": str(count),
                "oldest": oldest.date().isoformat() if oldest is not None else "",
            },
            dedup_key="ereceipt_rejected",
        )
    ]


async def _eval_tt_report_failed(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """EDA events failed after more than 3 report attempts (branch aggregate —
    an unconfigured adapter must not storm per-event alerts)."""
    count = (await session.execute(text("""
                SELECT COUNT(*) FROM tt_events
                WHERE branch_id = :b AND NOT is_deleted
                  AND status = 'failed' AND report_attempts > :retries
                """).bindparams(b=branch_id, retries=_TT_FAILED_RETRIES))).scalar_one()
    if not count:
        return []
    return [
        Finding(
            rule_key="tt_report_failed",
            entity_type="branch",
            entity_id=None,
            params={"count": str(count), "retries": str(_TT_FAILED_RETRIES)},
            dedup_key="tt_report_failed",
        )
    ]


async def _eval_sync_failed(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """NOT YET EVALUABLE — the schema has no sync outbox (device->cloud sync is
    beyond Phase 3); registered in _ALERT_RULES so the key/i18n surface is
    stable. Wire the trigger here when the queue table lands. Never pretend."""
    return []


def _configured_backup_dir() -> Path | None:
    """Resolve the same primary directory used by the backup CLI.

    Development/test stays inert unless BACKUP_PATH is explicit. Production
    must never depend on a scheduler environment variable: it uses the fixed
    %ProgramData%\\PharmaOS\\backups path.
    """
    raw = os.environ.get("BACKUP_PATH")
    if raw:
        return Path(raw)
    from pharmaos_api.config import is_production_process

    if is_production_process():
        return backup_service.default_backup_dir()
    return None


def _newest_backup_file() -> tuple[float, str] | None:
    """Sync filesystem scan (tiny local IO, safe inside the async evaluator):
    the newest encrypted backup file in the configured dir, or None."""
    backup_dir = _configured_backup_dir()
    if backup_dir is None:
        return None
    newest: tuple[float, str] | None = None
    try:
        for candidate in backup_dir.glob("*" + backup_service.BACKUP_SUFFIX):
            if candidate.is_file() and backup_service.verify_checksum(candidate):
                mtime = candidate.stat().st_mtime
                if newest is None or mtime > newest[0]:
                    newest = (mtime, candidate.name)
    except OSError:
        return None
    return newest


async def _eval_backup_overdue(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """Last successful encrypted backup older than 36h is a critical alert."""
    if _configured_backup_dir() is None:
        return []
    newest = _newest_backup_file()
    if newest is not None:
        age_hours = (dt.datetime.now(dt.UTC).timestamp() - newest[0]) / 3600
        if age_hours <= _BACKUP_MAX_AGE_HOURS:
            return []
    return [
        Finding(
            rule_key="backup_overdue",
            entity_type="branch",
            entity_id=None,
            params={
                "hours": str(_BACKUP_MAX_AGE_HOURS),
                "last_backup": newest[1] if newest else None,
                "never": newest is None,
            },
            dedup_key="backup_overdue",
        )
    ]


def _backup_health_snapshot() -> dict[str, object] | None:
    """Backup subsystem verdict for the alert rules (None = not configured).

    Shares backup_service.backup_health with the owner dashboard, so the alert
    and the screen can never disagree about what is wrong.
    """
    if _configured_backup_dir() is None:
        return None
    from pharmaos_api.config import get_settings

    settings = get_settings()
    return backup_service.backup_health(
        backup_dir=backup_service.default_backup_dir(),
        secondary_dir=settings.backup_secondary_path,
        min_free_bytes=int(settings.disk_free_min_bytes),
        max_age_hours=float(settings.backup_max_age_hours),
    )


_BACKUP_FAILURE_CODES = frozenset(
    {
        "backup_job_failed",
        "backup_never_run",
        "backup_corrupt",
        "secondary_missing",
        "secondary_corrupt",
        "secondary_stale",
    }
)


async def _eval_backup_failed(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """The backup job itself is unhealthy (failed, corrupt, or the second
    destination is unreachable) — distinct from `backup_overdue`, which only
    measures age."""
    health = _backup_health_snapshot()
    if health is None:
        return []
    raw_issues = health.get("issues")
    issues = (
        [i for i in raw_issues if isinstance(i, dict) and i.get("code") in _BACKUP_FAILURE_CODES]
        if isinstance(raw_issues, list)
        else []
    )
    if not issues:
        return []
    return [
        Finding(
            rule_key="backup_failed",
            entity_type="branch",
            entity_id=None,
            params={
                "codes": ",".join(str(i.get("code")) for i in issues),
                "detail": "; ".join(str(i.get("detail") or "") for i in issues)[:400],
            },
            dedup_key="backup_failed",
        )
    ]


async def _eval_disk_space_low(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """Backup volume (and the optional secondary destination) nearly full.

    Same inertness as backup_overdue: dev/test stays silent unless BACKUP_PATH
    is explicit; production always measures the fixed device backup volume."""
    primary = _configured_backup_dir()
    if primary is None:
        return []
    from pharmaos_api.config import get_settings

    findings: list[Finding] = []
    seen: set[str] = set()
    for role, path in (("primary", primary), ("secondary", get_settings().backup_secondary_path)):
        if path is None:
            continue
        state = health_service.disk_state(Path(path))
        if state is None or not state.is_low or state.path in seen:
            continue
        seen.add(state.path)
        findings.append(
            Finding(
                rule_key="disk_space_low",
                entity_type="branch",
                entity_id=None,
                params={
                    "volume": role,
                    "path": state.path,
                    "free_gb": f"{state.free_bytes / 1024**3:.1f}",
                    "free_percent": f"{state.free_percent:.1f}",
                },
                dedup_key=f"disk_space_low:{role}",
            )
        )
    return findings


async def _eval_inventory_drift(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """cached_quantity != SUM(active batches) — reuses the Phase-1 drift_check
    read model (boot_heal runs BEFORE alert evaluation, so a firing drift alert
    means the healer itself could not restore the invariant)."""
    drifted = await inventory_service.drift_check(session, branch_id)
    return [
        Finding(
            rule_key="inventory_drift",
            entity_type="medication",
            entity_id=uuid.UUID(row["medication_id"]),
            params={
                "medication_id": row["medication_id"],
                "cached": row["cached"],
                "truth": row["truth"],
            },
            dedup_key=f"inventory_drift:{row['medication_id']}",
        )
        for row in drifted
    ]


async def _eval_missing_location(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """Stocked SKUs with no shelf slot — ONE branch aggregate (never one
    alert per medication: the first post-rollout evaluation would flood
    delivery). Only rows with sellable stock count; zero-stock rows are a
    catalog concern, not a picker's problem. Clears on re-evaluation once
    every stocked SKU is slotted."""
    count = (await session.execute(text("""
                SELECT COUNT(*) FROM branch_inventory bi
                JOIN medications m ON m.id = bi.medication_id
                WHERE bi.branch_id = :b AND NOT bi.is_deleted AND NOT m.is_deleted
                  AND bi.cached_quantity > 0 AND bi.shelf_location IS NULL
                """).bindparams(b=branch_id))).scalar_one()
    if not count:
        return []
    return [
        Finding(
            rule_key="missing_location",
            entity_type="branch",
            entity_id=None,
            params={"count": str(count)},
            dedup_key="missing_location",
        )
    ]


async def _eval_stocktake_overdue(session: AsyncSession, branch_id: uuid.UUID) -> list[Finding]:
    """No approved stocktake session within the branch's daily_overdue_days
    (default 7 — floor of 7 so a misconfigured 1-day branch is not nagged
    hourly). Grace: the countdown starts from the branch's creation when no
    session was ever approved, so brand-new installations do not start with
    an immediate overdue warning. One branch aggregate, clearing on the next
    approved session."""
    row = (await session.execute(text("""
                WITH st AS (
                    SELECT COALESCE(MAX(s.daily_overdue_days), 7) AS days
                    FROM stocktake_settings s WHERE s.branch_id = :b
                )
                SELECT GREATEST(st.days, 7)::int,
                       (SELECT MAX(ss.approved_at) FROM stocktake_sessions ss
                        WHERE ss.branch_id = :b AND ss.status = 'approved'
                          AND NOT ss.is_deleted),
                       (SELECT MIN(br.created_at) FROM branches br WHERE br.id = :b)
                FROM st
                """).bindparams(b=branch_id))).one()
    days, last_approved, branch_created = row
    reference = last_approved or branch_created
    if reference is None:
        return []
    if reference.tzinfo is None:  # defensive: TIMESTAMPTZ arrives tz-aware
        reference = reference.replace(tzinfo=dt.UTC)
    if dt.datetime.now(dt.UTC) < reference + dt.timedelta(days=days):
        return []
    return [
        Finding(
            rule_key="stocktake_overdue",
            entity_type="branch",
            entity_id=None,
            params={"days": str(int(days))},
            dedup_key="stocktake_overdue",
        )
    ]


def _security_evaluator(
    rule_key: str,
) -> Callable[[AsyncSession, uuid.UUID | None], Awaitable[list[Finding]]]:
    """Wrap a security rule as an ordinary evaluator (F-12).

    Every rule in the map has the same (session, branch_id) shape. These ignore
    the branch — their findings are device-wide — but they are registered like
    the rest so a rule can never exist with nothing to evaluate it.
    """

    async def _run(session: AsyncSession, branch_id: uuid.UUID | None) -> list[Finding]:
        return await _eval_security_rule(session, rule_key)

    return _run


# Branch evaluators take a real branch id; the security ones ignore it. The
# mapping is typed loosely for that reason, and `_generate` is the only caller.
_EVALUATORS: dict[str, Callable[..., Awaitable[list[Finding]]]] = {
    "low_stock": _eval_low_stock,
    "out_of_stock": _eval_out_of_stock,
    "expiry_critical": lambda s, b: _eval_expiry(s, b, rule_key="expiry_critical"),
    "expiry_warning": lambda s, b: _eval_expiry(s, b, rule_key="expiry_warning"),
    "expired": _eval_expired,
    "high_discount": _eval_high_discount,
    "cash_discrepancy": _eval_cash_discrepancy,
    "ereceipt_backlog": _eval_ereceipt_backlog,
    "ereceipt_rejected": _eval_ereceipt_rejected,
    "tt_report_failed": _eval_tt_report_failed,
    "sync_failed": _eval_sync_failed,
    "backup_overdue": _eval_backup_overdue,
    "backup_failed": _eval_backup_failed,
    "disk_space_low": _eval_disk_space_low,
    "inventory_drift": _eval_inventory_drift,
    "missing_location": _eval_missing_location,
    "stocktake_overdue": _eval_stocktake_overdue,
    # F-12 security rules. They read the audit ledger rather than branch
    # inventory, so the branch argument is unused — but they are registered here
    # like every other rule, because a rule with no evaluator never fires and
    # nothing else would notice.
    "auth_login_failed_account": _security_evaluator("auth_login_failed_account"),
    "auth_login_failed_ip": _security_evaluator("auth_login_failed_ip"),
    "authz_denied_burst": _security_evaluator("authz_denied_burst"),
    "auth_recovery_code_used": _security_evaluator("auth_recovery_code_used"),
    "auth_role_changed": _security_evaluator("auth_role_changed"),
    "audit_chain_broken": _security_evaluator("audit_chain_broken"),
    "licence_tampered": _security_evaluator("licence_tampered"),
    "auth_totp_failed_burst": _security_evaluator("auth_totp_failed_burst"),
    "role_permissions_changed": _security_evaluator("role_permissions_changed"),
    "backup_restored": _security_evaluator("backup_restored"),
}

# ---------------------------------------------------------------------------
# generation — idempotent upsert + stale resolution
# ---------------------------------------------------------------------------

_UPSERT_SQL = text("""
    INSERT INTO alerts (branch_id, rule_key, severity, entity_type, entity_id,
                        message_key, params, dedup_key)
    VALUES (:b, :rule, :severity, :entity_type, :entity_id,
            :message_key, CAST(:params AS jsonb), :dedup_key)
    -- NULL branch means device-wide; the index pins NULL to one sentinel so
    -- "one live alert per condition" holds for global rows too (F-12b).
    ON CONFLICT (COALESCE(branch_id, '00000000-0000-0000-0000-000000000000'::uuid),
                 dedup_key) WHERE status <> 'resolved'
    DO UPDATE SET last_seen = NOW(),
                  severity = EXCLUDED.severity,
                  message_key = EXCLUDED.message_key,
                  params = EXCLUDED.params
    RETURNING id, (xmax = 0) AS inserted
""")

_RESOLVE_SQL = text("""
    UPDATE alerts SET status = 'resolved'
    WHERE branch_id IS NOT DISTINCT FROM :b AND rule_key = :rule AND NOT is_deleted
      AND status <> 'resolved'
      AND NOT (dedup_key = ANY(CAST(:keys AS text[])))
    RETURNING id
""")


async def _generate(
    session: AsyncSession, branch_id: uuid.UUID | None, rule_key: str
) -> tuple[int, int, int, int]:
    """Run one rule's evaluator, then apply its findings."""
    findings = await _EVALUATORS[rule_key](session, branch_id)
    return await _apply_findings(session, branch_id, rule_key, findings)


async def _apply_findings(
    session: AsyncSession,
    branch_id: uuid.UUID | None,
    rule_key: str,
    findings: list[Finding],
) -> tuple[int, int, int, int]:
    """Upsert one rule's findings, resolve stale alerts, and notify on NEWLY
    CREATED alerts (P3-M7 — one notification burst per new condition; refreshes
    never re-notify). Returns (created, refreshed, live_findings, resolved).

    The dedup key is the aggregation: twenty failed logins on one account are one
    finding with a count, so the alert opens once and is refreshed while the
    condition holds.
    """
    created = 0
    refreshed = 0
    keys: list[str] = []
    new_alerts: list[Alert] = []
    for f in findings:
        row = (
            await session.execute(
                _UPSERT_SQL.bindparams(
                    b=branch_id,
                    rule=rule_key,
                    severity=f.severity,
                    entity_type=f.entity_type,
                    entity_id=f.entity_id,
                    message_key=f.message_key,
                    params=json.dumps(f.params),
                    dedup_key=f.dedup_key,
                )
            )
        ).first()
        if row is None:  # pragma: no cover — the upsert always returns its row
            raise RuntimeError("alert upsert returned no row")
        if row.inserted:
            created += 1
            alert = await session.get(Alert, row.id)
            if alert is not None:
                new_alerts.append(alert)
        else:
            refreshed += 1
        keys.append(f.dedup_key)
    result = await session.execute(_RESOLVE_SQL.bindparams(b=branch_id, rule=rule_key, keys=keys))
    resolved = len(result.scalars().all())
    for alert in new_alerts:
        # Delivery fan-out (in_app/desktop/email per severity) — best-effort by
        # convention #8: a notification failure must never break alert
        # generation. The SAVEPOINT keeps the alert upserts alive if the
        # fan-out raises (a bare rollback would poison the whole transaction).
        try:
            async with session.begin_nested():
                await notification_service.create_from_alert(session, alert)
        except Exception:  # noqa: BLE001 — delivery is never load-bearing
            logger.exception("notification fan-out failed for alert %s", alert.id)
    await session.flush()
    return created, refreshed, len(findings), resolved


# ---------------------------------------------------------------------------
# F-12 — security events, read from the audit ledger
# ---------------------------------------------------------------------------


async def _security_findings(session: AsyncSession) -> dict[uuid.UUID | None, list[Finding]]:
    """Turn the last hour of refusals into per-branch findings.

    Each finding is AGGREGATED: one per account, one per address, one per actor —
    not one per event. That is what makes the alert open once for twenty failed
    logins instead of twenty times, and what makes it refresh while the condition
    lasts instead of notifying again on every evaluation.
    """
    grouped: dict[uuid.UUID | None, list[Finding]] = {}

    async def _add(finding: Finding) -> None:
        # Device-wide, on purpose: a login attempt is not a branch's business.
        grouped.setdefault(None, []).append(finding)

    # 1. Failed logins on one account inside the window.
    accounts = (
        await session.execute(
            text(
                "SELECT actor_user_id, actor_username, COUNT(*) AS n FROM audit_logs "
                "WHERE action = 'auth.login_failed' "
                "AND created_at >= NOW() - make_interval(mins => :minutes) "
                "GROUP BY actor_user_id, actor_username HAVING COUNT(*) >= :threshold"
            ),
            {"minutes": _LOGIN_FAILED_WINDOW_MINUTES, "threshold": _LOGIN_FAILED_THRESHOLD},
        )
    ).all()
    for user_id, username, count in accounts:
        await _add(
            Finding(
                rule_key="auth_login_failed_account",
                entity_type="user",
                entity_id=user_id,
                params={
                    "username": username,
                    "attempts": int(count),
                    "window_minutes": _LOGIN_FAILED_WINDOW_MINUTES,
                },
                dedup_key=f"login_failed:{username}",
            ),
        )

    # 2. Failed logins from one address inside the window — the same burst seen
    #    across many account names, which is what guessing looks like.
    addresses = (
        await session.execute(
            text(
                "SELECT host(ip_address) AS ip, COUNT(*) AS n FROM audit_logs "
                "WHERE action = 'auth.login_failed' AND ip_address IS NOT NULL "
                "AND created_at >= NOW() - make_interval(mins => :minutes) "
                "GROUP BY 1 HAVING COUNT(*) >= :threshold"
            ),
            {"minutes": _LOGIN_FAILED_WINDOW_MINUTES, "threshold": _LOGIN_FAILED_THRESHOLD},
        )
    ).all()
    for ip, count in addresses:
        await _add(
            Finding(
                rule_key="auth_login_failed_ip",
                entity_type="branch",
                entity_id=None,
                params={
                    "ip": str(ip),
                    "attempts": int(count),
                    "window_minutes": _LOGIN_FAILED_WINDOW_MINUTES,
                },
                dedup_key=f"login_failed_ip:{ip}",
            ),
        )

    # 3. Repeated permission refusals by one actor.
    denials = (
        await session.execute(
            text(
                "SELECT actor_user_id, actor_username, COUNT(*) AS n FROM audit_logs "
                "WHERE action = 'authz.denied' AND actor_user_id IS NOT NULL "
                "AND created_at >= NOW() - make_interval(mins => :minutes) "
                "GROUP BY actor_user_id, actor_username HAVING COUNT(*) >= :threshold"
            ),
            {"minutes": _AUTHZ_DENIED_WINDOW_MINUTES, "threshold": _AUTHZ_DENIED_THRESHOLD},
        )
    ).all()
    for user_id, username, count in denials:
        await _add(
            Finding(
                rule_key="authz_denied_burst",
                entity_type="user",
                entity_id=user_id,
                params={
                    "username": username,
                    "denials": int(count),
                    "window_minutes": _AUTHZ_DENIED_WINDOW_MINUTES,
                },
                dedup_key=f"authz_denied:{user_id}",
            ),
        )

    # 4. A recovery code was spent. Rare enough that every use is worth telling
    #    the owner about: it means a phone is gone or a code was written down.
    recovery = (
        await session.execute(
            text(
                "SELECT DISTINCT ON (actor_user_id) actor_user_id, actor_username, "
                "created_at, metadata FROM audit_logs "
                "WHERE action = 'auth.recovery_code_used' "
                "AND created_at >= NOW() - make_interval(hours => :hours) "
                "ORDER BY actor_user_id, created_at DESC, id"
            ),
            {"hours": _NOTABLE_EVENT_HOURS},
        )
    ).all()
    for user_id, username, created_at, metadata in recovery:
        await _add(
            Finding(
                rule_key="auth_recovery_code_used",
                entity_type="user",
                entity_id=user_id,
                params={
                    "username": username,
                    "used_at": created_at.isoformat(),
                    "remaining_codes": (metadata or {}).get("remaining_codes"),
                },
                dedup_key=f"recovery_code:{user_id}",
            ),
        )

    # 5. Somebody's role changed — including a promotion nobody asked for.
    role_changes = (
        await session.execute(
            text(
                "SELECT DISTINCT ON (a.entity_id) a.entity_id, u.username, a.metadata, "
                "a.created_at FROM audit_logs a LEFT JOIN users u ON u.id = a.entity_id "
                "WHERE a.action = 'user.role_changed' AND a.entity_id IS NOT NULL "
                "AND a.created_at >= NOW() - make_interval(hours => :hours) "
                "ORDER BY a.entity_id, a.created_at DESC, a.id"
            ),
            {"hours": _NOTABLE_EVENT_HOURS},
        )
    ).all()
    for user_id, username, metadata, created_at in role_changes:
        await _add(
            Finding(
                rule_key="auth_role_changed",
                entity_type="user",
                entity_id=user_id,
                params={
                    "username": username,
                    "from_role": (metadata or {}).get("from_role"),
                    "to_role": (metadata or {}).get("to_role"),
                    "changed_at": created_at.isoformat(),
                },
                dedup_key=f"role_changed:{user_id}",
            ),
        )

    # 6. The audit ledger, checked against the anchor (F-06).
    #
    # Not a re-walk of the rows that are still there: deleting the tail leaves a
    # perfectly consistent chain, and only the seals say a position existed. This
    # is the same check the health endpoint runs, so the alert and the screen can
    # never disagree about whether the ledger is intact.
    ledger = await audit_service.integrity(session)
    if not ledger["intact"]:
        await _add(
            Finding(
                rule_key="audit_chain_broken",
                entity_type="audit_log",
                entity_id=None,
                params={
                    "broken_links": len(ledger["chain"]),
                    "failed_anchors": len(ledger["anchors"]),
                    "anchor_log_problems": len(ledger["anchor_log"]),
                    "unsealed_rows": ledger["gap"],
                    "first_problem": (
                        ledger["chain"][0]["problem"]
                        if ledger["chain"]
                        else (
                            ledger["anchors"][0]["problem"]
                            if ledger["anchors"]
                            else (ledger["anchor_log"][0] if ledger["anchor_log"] else None)
                        )
                    ),
                },
                dedup_key="audit_chain_broken",
            )
        )

    # 7. A licence that no longer verifies (F-06).
    #
    # The runtime state is computed by the gate and carries the tamper flag the
    # licensing chain sets when the clock, the device binding or the signature
    # stops adding up. No state at all is NOT tampering: it means the gate has not
    # run yet, and it already fails closed on its own.
    licence_state = licence_runtime.get_state()
    if licence_state is not None and licence_state.tamper_flag:
        await _add(
            Finding(
                rule_key="licence_tampered",
                entity_type="device",
                entity_id=None,
                params={
                    "status": licence_state.status,
                    "diagnostic": licence_state.diagnostic,
                },
                dedup_key="licence_tampered",
            )
        )

    # 8. Repeated wrong second factors on one account (F-06).
    #
    # The reset is the user's own success: `user_totp.updated_at` moves when a code
    # is accepted, so "failures newer than that" is "failures since the last
    # success". A fat-fingered digit does not accumulate forever, and a real
    # guesser cannot hide behind yesterday's typo.
    totp_bursts = (
        await session.execute(
            text(
                "SELECT a.actor_user_id, u.username, COUNT(*) AS n "
                "FROM audit_logs a "
                "JOIN user_totp t ON t.user_id = a.actor_user_id "
                "LEFT JOIN users u ON u.id = a.actor_user_id "
                "WHERE a.action = 'auth.totp_failed' "
                "AND a.actor_user_id IS NOT NULL "
                "AND a.created_at >= NOW() - make_interval(mins => :minutes) "
                "AND a.created_at > COALESCE(t.updated_at, '-infinity'::timestamptz) "
                "GROUP BY a.actor_user_id, u.username "
                "HAVING COUNT(*) >= :threshold"
            ),
            {"minutes": _TOTP_FAILED_WINDOW_MINUTES, "threshold": _TOTP_FAILED_THRESHOLD},
        )
    ).all()
    for user_id, username, count in totp_bursts:
        await _add(
            Finding(
                rule_key="auth_totp_failed_burst",
                entity_type="user",
                entity_id=user_id,
                params={"username": username, "failures": int(count)},
                dedup_key=f"totp_failed_burst:{user_id}",
            )
        )

    # 9. The permission matrix moved (F-06).
    #
    # `auth_role_changed` above is about which role a PERSON holds; this is about
    # what a role can DO. Widening a role is quieter and lasts longer.
    permission_changes = (
        await session.execute(
            text(
                "SELECT DISTINCT ON (a.entity_id) a.entity_id, a.action, a.metadata, "
                "a.created_at FROM audit_logs a "
                "WHERE a.action IN ('role.permissions_changed', 'role.created', 'role.renamed') "
                "AND a.entity_id IS NOT NULL "
                "AND a.created_at >= NOW() - make_interval(hours => :hours) "
                "ORDER BY a.entity_id, a.created_at DESC, a.id"
            ),
            {"hours": _NOTABLE_EVENT_HOURS},
        )
    ).all()
    for role_id, action, metadata, created_at in permission_changes:
        await _add(
            Finding(
                rule_key="role_permissions_changed",
                entity_type="role",
                entity_id=role_id,
                params={
                    "action": action,
                    "role_name": (metadata or {}).get("role_name") or (metadata or {}).get("name"),
                    "changed_at": created_at.isoformat(),
                },
                dedup_key=f"role_permissions_changed:{role_id}",
            )
        )

    # 10. A restore actually ran (F-06).
    #
    # A restore replaces every row on the device. If nobody asked for it, this is
    # the single most consequential thing that can happen, so it is reported even
    # though the person who ran it already knows.
    restores = (
        await session.execute(
            text(
                "SELECT id, actor_username, metadata, created_at FROM audit_logs "
                "WHERE action = 'backup.restored' "
                "AND created_at >= NOW() - make_interval(hours => :hours) "
                "ORDER BY created_at DESC, id LIMIT 10"
            ),
            {"hours": _NOTABLE_EVENT_HOURS},
        )
    ).all()
    for row_id, actor_username, metadata, created_at in restores:
        await _add(
            Finding(
                rule_key="backup_restored",
                entity_type="device",
                entity_id=None,
                params={
                    "actor": actor_username,
                    "restored_at": created_at.isoformat(),
                    "backup_name": (metadata or {}).get("backup_name")
                    or (metadata or {}).get("file"),
                },
                # One alert per restore, not one per evaluation.
                dedup_key=f"backup_restored:{row_id}",
            )
        )

    return grouped


async def _eval_security_rule(session: AsyncSession, rule_key: str) -> list[Finding]:
    """The findings of ONE security rule (F-12).

    The evaluator signature is (session, branch_id) for every rule in the map, so
    this one ignores the branch: these findings are device-wide by design. It is
    registered like any other rule so a rule can never exist without something
    that evaluates it.
    """
    grouped = await _security_findings(session)
    return [finding for finding in grouped.get(None, []) if finding.rule_key == rule_key]


async def evaluate_security(session: AsyncSession) -> dict[str, object]:
    """Evaluate the security rules once (boot / cron / CLI), idempotently.

    Every security alert is device-wide (`branch_id IS NULL`): a login attempt
    does not belong to a branch, and inventing one is worse than saying so. Each
    rule is applied with whatever it found — including nothing, which is what
    resolves an alert whose window has passed.
    """
    created = refreshed = resolved = 0
    by_rule: dict[str, int] = {}
    errors: list[str] = []
    for rule_key in SECURITY_RULES:
        try:
            # A savepoint, not a rollback: one failing rule discards only its own
            # rows. A rollback here would discard every rule that already ran in
            # this session — under the request boundary that is the whole request.
            async with session.begin_nested():
                rule_created, rule_refreshed, live, rule_resolved = await _generate(
                    session, None, rule_key
                )
        except Exception:
            logger.exception("security alert rule failed: %s", rule_key)
            errors.append(rule_key)
            continue
        created += rule_created
        refreshed += rule_refreshed
        resolved += rule_resolved
        by_rule[rule_key] = live
    return {
        "created": created,
        "refreshed": refreshed,
        "resolved": resolved,
        "findings": by_rule,
        "errors": errors,
    }


async def evaluate_branch(session: AsyncSession, branch_id: uuid.UUID) -> dict[str, object]:
    """Evaluate EVERY rule for one branch, idempotently. Safe to call as often
    as wanted (boot / cron / manual) — repeats never duplicate alerts.

    One failing rule never aborts the rest: each rule runs isolated in its own
    SAVEPOINT (a SQL error poisons everything the session did, so a plain rollback
    would throw away the rules that already succeeded) and the failure is recorded
    in `errors` with a log line — never silently dropped."""
    by_rule: dict[str, int] = {}
    errors: list[str] = []
    created_total = 0
    refreshed_total = 0
    resolved_total = 0
    for rule_key in _ALERT_RULES:
        if rule_key in SECURITY_RULES:
            continue
        if rule_key not in _EVALUATORS:  # fail-closed wiring guard (KeyError -> diagnosis)
            logger.error("alert rule has no evaluator: %s", rule_key)
            errors.append(rule_key)
            continue
        try:
            # Savepoint per rule (see evaluate_security): the failing rule loses its
            # own rows and nothing else, which is what the docstring above promises.
            async with session.begin_nested():
                created, refreshed, findings, resolved = await _generate(
                    session, branch_id, rule_key
                )
        except Exception:
            logger.exception("alert evaluator failed: %s", rule_key)
            errors.append(rule_key)
            continue
        created_total += created
        refreshed_total += refreshed
        resolved_total += resolved
        by_rule[rule_key] = findings
    live = (await session.execute(text("""
                SELECT COUNT(*) FROM alerts
                WHERE branch_id = :b AND NOT is_deleted AND status <> 'resolved'
                """).bindparams(b=branch_id))).scalar_one()
    return {
        "branch_id": str(branch_id),
        "created": created_total,
        "refreshed": refreshed_total,
        "resolved": resolved_total,
        "findings": by_rule,
        "errors": errors,
        "live_alerts": int(live),
    }


async def evaluate_all(
    session: AsyncSession, *, allowed_branch_ids: Collection[uuid.UUID] | None = None
) -> dict[str, object]:
    """Evaluate every ACTIVE branch (boot / CLI entry point); a non-global caller
    (F-001) evaluates only its member branches."""
    branches = (
        (await session.execute(text("SELECT id FROM branches WHERE NOT is_deleted")))
        .scalars()
        .all()
    )
    if allowed_branch_ids is not None:
        branches = [b for b in branches if b in allowed_branch_ids]
    results = [await evaluate_branch(session, b) for b in branches]
    return {
        "branches": len(results),
        "results": results,
        "security": await evaluate_security(session),
    }


# ---------------------------------------------------------------------------
# lifecycle — list / acknowledge / resolve
# ---------------------------------------------------------------------------


async def list_alerts(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    status: str = "active",
    skip: int = 0,
    limit: int = 50,
) -> dict[str, object]:
    """Branch alert list, newest condition first (page <= 100).

    Includes the device-wide alerts (`branch_id IS NULL`): the person looking at
    a branch's screen is the person who has to see that someone is guessing
    passwords on this device.
    """
    if status not in {"active", "acknowledged", "resolved", "all"}:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown status filter.")
    limit = min(max(limit, 1), 100)
    params: dict[str, object] = {"b": branch_id, "skip": skip, "lim": limit, "st": status}
    rows = (await session.execute(text("""
                SELECT id, rule_key, severity, entity_type, entity_id,
                       message_key, params, status, first_seen, last_seen,
                       acknowledged_by, acknowledged_at
                FROM alerts
                WHERE (branch_id = :b OR branch_id IS NULL) AND NOT is_deleted
                  AND (:st = 'all' OR status = :st)
                ORDER BY CASE severity
                             WHEN 'critical' THEN 0
                             WHEN 'danger' THEN 1
                             ELSE 2 END,
                         last_seen DESC
                OFFSET :skip LIMIT :lim
                """).bindparams(**params))).mappings().all()
    total = (await session.execute(text("""
                SELECT COUNT(*) FROM alerts
                WHERE (branch_id = :b OR branch_id IS NULL) AND NOT is_deleted
                  AND (:st = 'all' OR status = :st)
                """).bindparams(b=branch_id, st=status))).scalar_one()
    items = []
    for r in rows:
        item = dict(r)
        item["id"] = str(r["id"])
        item["entity_id"] = str(r["entity_id"]) if r["entity_id"] else None
        item["acknowledged_by"] = str(r["acknowledged_by"]) if r["acknowledged_by"] else None
        items.append(item)
    return {
        "branch_id": str(branch_id),
        "alerts": items,
        "pagination": {"skip": skip, "limit": limit, "total": int(total)},
    }


async def alert_summary(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID | None = None,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
) -> dict[str, object]:
    """Live-alert counts by severity — the dashboard banner's data source.

    ``branch_id=None`` rolls up across ALL branches (P3-M8 polish): the banner
    must never hide a second branch's emergency behind a first-branch-only
    query. With a branch_id the response stays exactly the M6 shape."""
    if branch_id is None and allowed_branch_ids is not None:
        # F-001: a non-global caller's roll-up covers ONLY its member branches.
        rows = (await session.execute(text("""
                    SELECT severity, COUNT(*) FROM alerts
                    WHERE NOT is_deleted AND status <> 'resolved'
                      AND (branch_id = ANY(:ids) OR branch_id IS NULL)
                    GROUP BY severity
                    """).bindparams(ids=list(allowed_branch_ids)))).all()
    elif branch_id is None:
        rows = (await session.execute(text("""
                    SELECT severity, COUNT(*) FROM alerts
                    WHERE NOT is_deleted AND status <> 'resolved'
                    GROUP BY severity
                    """))).all()
    else:
        rows = (await session.execute(text("""
                    SELECT severity, COUNT(*) FROM alerts
                    WHERE (branch_id = :b OR branch_id IS NULL)
                      AND NOT is_deleted AND status <> 'resolved'
                    GROUP BY severity
                    """).bindparams(b=branch_id))).all()
    by_severity = {r[0]: int(r[1]) for r in rows}
    return {
        "branch_id": str(branch_id) if branch_id is not None else None,
        "warning": by_severity.get("warning", 0),
        "danger": by_severity.get("danger", 0),
        "critical": by_severity.get("critical", 0),
        "total": sum(by_severity.values()),
    }


# The row is locked, read, then moved: the audit entry has to name the state it
# moved FROM, and RETURNING only ever shows the new row. One transaction, so an
# alert that says it was acknowledged always has the row saying who did it.
async def acknowledge(
    session: AsyncSession, *, alert_id: uuid.UUID, actor: User
) -> dict[str, object]:
    """A human saw it: active -> acknowledged (422 if it is not active)."""
    row = (
        await session.execute(
            text(
                "SELECT id, status, branch_id FROM alerts "
                "WHERE id = :i AND NOT is_deleted AND status = 'active' FOR UPDATE"
            ).bindparams(i=alert_id)
        )
    ).first()
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Alert is not active.")
    await session.execute(
        text(
            "UPDATE alerts SET status = 'acknowledged', "
            "acknowledged_by = :actor, acknowledged_at = NOW() WHERE id = :i"
        ).bindparams(i=alert_id, actor=actor.id)
    )
    await audit_service.record(
        session,
        AuditAction.ALERT_ACKNOWLEDGED,
        actor=actor,
        branch_id=row[2],
        entity_type="alert",
        entity_id=row[0],
        metadata={"from_status": row[1], "to_status": "acknowledged"},
    )
    await session.flush()
    return {"id": str(row[0]), "status": "acknowledged"}


async def resolve(session: AsyncSession, *, alert_id: uuid.UUID, actor: User) -> dict[str, object]:
    """Handled: active|acknowledged -> resolved (the lifecycle sink).

    Closing an alert is a decision, not housekeeping: it stops the device from
    telling anyone again, so it is recorded with the state it came from.
    """
    row = (
        await session.execute(
            text(
                "SELECT id, status, branch_id FROM alerts "
                "WHERE id = :i AND NOT is_deleted AND status <> 'resolved' FOR UPDATE"
            ).bindparams(i=alert_id)
        )
    ).first()
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Alert is not resolvable.")
    await session.execute(
        text("UPDATE alerts SET status = 'resolved' WHERE id = :i").bindparams(i=alert_id)
    )
    await audit_service.record(
        session,
        AuditAction.ALERT_RESOLVED,
        actor=actor,
        branch_id=row[2],
        entity_type="alert",
        entity_id=row[0],
        metadata={"from_status": row[1], "to_status": "resolved"},
    )
    await session.flush()
    return {"id": str(row[0]), "status": "resolved"}
