"""Readiness for the installer's gate (plan §6.6, G12).

Liveness is `/api/v1/health`: it answers 200 even with no database, because it
only says the process is up. Readiness is different — the app is not usable until
the database answers AND the schema is the one this build expects. A build that
starts against an older schema would serve wrong data rather than fail, which is
the worst outcome for a pharmacy, so readiness refuses instead.
"""

from __future__ import annotations

import logging
import re

import asyncpg
from sqlalchemy import text

from pharmaos_api.db import get_session_factory
from pharmaos_api.services.backup_service import SUPPORTED_SCHEMA_VERSION

logger = logging.getLogger(__name__)

_VERSION_PREFIX = re.compile(r"^(\d+)")


def normalize_schema_version(raw: str | None) -> str | None:
    """Migrations are tracked by version; some installs stored the file name.

    A stored `20261208000100_mobile_devices_pairing.sql` and `20261208000100` are
    the same schema, so compare the leading digits rather than the raw string.
    """
    if not raw:
        return None
    match = _VERSION_PREFIX.match(raw.strip())
    return match.group(1) if match else None


async def _probe_database() -> str | None:
    """Return the highest applied migration, or raise if the database is unreachable."""
    async with get_session_factory()() as session:
        row = await session.execute(text("SELECT MAX(version) FROM _pharmaos_migrations"))
        return row.scalar_one_or_none()


#: Every field the readiness report answers with, always.
#:
#: One shape, every time, because a caller that polls a health endpoint and gets
#: `{"status": "ready"}` cannot tell "fine" from "fine, but the schema is behind". The
#: fields that do not apply to a given outcome are null rather than absent, so a client
#: reads one schema and a screen can show the field that explains the failure.
READINESS_FIELDS: tuple[str, ...] = (
    "status",
    "reason",
    "detail",
    "schema",
    "expected_schema",
    "runtime_role",
    "expected_runtime_role",
)


async def check_readiness(*, can_see_schema: bool = True) -> dict[str, object]:
    """The readiness report, normalized to one shape (see READINESS_FIELDS).

    `can_see_schema` is a VALUE rule, never a shape rule: a caller that may not read the
    build's schema numbers gets the same keys in the same types, with `schema` and
    `expected_schema` null. The numbers are a build fingerprint and the LAN has no
    business reading one, but a body that drops keys for that caller is worse - the client
    then branches on presence and gets the one path nobody tested wrong.
    """
    report = await _check_readiness()
    normalized = {field: report.get(field) for field in READINESS_FIELDS}
    if not can_see_schema:
        normalized["schema"] = None
        normalized["expected_schema"] = None
    return normalized


async def _check_readiness() -> dict[str, object]:
    expected = normalize_schema_version(SUPPORTED_SCHEMA_VERSION)
    # Wave 1 §3: an upgrade that refused to start (pre-upgrade backup failed)
    # leaves the old schema in place on purpose. Readiness must say why, or the
    # installer/desktop only sees "unavailable" and nobody knows the cause.
    from pharmaos_api.services import upgrade_gate

    block = upgrade_gate.last_block()
    if block is not None:
        return {
            "status": "unavailable",
            "reason": str(block.get("reason")),
            "detail": block.get("detail"),
            "expected_schema": expected,
        }
    try:
        applied_raw = await _probe_database()
    except (asyncpg.exceptions.UndefinedTableError, asyncpg.exceptions.UndefinedColumnError):
        # The server answered, so it is up; the schema is simply not there yet
        # (a fresh database, or a migration that never ran). Reporting that as
        # "unreachable" sends the installer after a network fault.
        logger.warning("readiness: database has no migration table yet")
        return {"status": "unavailable", "reason": "schema_missing", "expected_schema": expected}
    except Exception as exc:  # noqa: BLE001 - any failure here is "not ready"
        logger.warning("readiness: database unreachable: %s", exc)
        return {"status": "unavailable", "reason": "db_unreachable", "expected_schema": expected}

    applied = normalize_schema_version(applied_raw)
    if applied is None or applied != expected:
        # Which way the mismatch runs, because the two need opposite fixes and
        # the QA database is shared between worktrees. Ahead means a migration
        # from another branch is applied to this database and it has to be
        # rebuilt at this tree's head; behind means this build expects a
        # migration nobody applied. A bare "schema_mismatch" leaves the reader to
        # guess, and six tests once went red on one with no reason at all.
        if applied is None:
            detail = "database_reports_no_schema_version"
        elif applied > (expected or ""):
            detail = "database_ahead_of_code"
        else:
            detail = "database_behind_code"
        return {
            "status": "unavailable",
            "reason": "schema_mismatch",
            "detail": detail,
            "schema": applied,
            "expected_schema": expected,
        }
    from pharmaos_api.config import get_settings

    settings = get_settings()
    report: dict[str, object] = {"status": "ready", "schema": applied, "expected_schema": expected}
    if settings.runtime_uses_owner_role:
        # Temporary migration state (v2 plan, A1): a device that has not run role
        # provisioning yet still serves, but on the owner role — where every REVOKE
        # is paper. It is usable, so not 503; it is not right, so not "ready".
        report["status"] = "degraded"
        report["reason"] = "runtime_role_owner"
        report["runtime_role"] = settings.runtime_role
        report["expected_runtime_role"] = settings.db_app_user
    return report
