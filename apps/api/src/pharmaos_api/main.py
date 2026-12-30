"""Application factory.

- Unified ApiResponse envelope for success and errors (CLAUDE.md).
- No stack traces or sensitive data ever reach the client (forbidden action #6).
- The local API binds to 127.0.0.1 only (see run()).
"""

import asyncio
import contextlib
import datetime as dt
import logging
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Literal, cast

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from pharmaos_api.branch_access import branch_scope_guard
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, error_envelope, success_envelope
from pharmaos_api.failure_class import classify_failure
from pharmaos_api.middleware import (
    LicenseGateMiddleware,
    LoginRateLimitMiddleware,
    MaintenanceGateMiddleware,
    SecurityHeadersMiddleware,
    TillPrinterMiddleware,
)
from pharmaos_api.models import User
from pharmaos_api.routers import (
    access_audit,
    alerts,
    analytics,
    audit,
    auth,
    backup,
    cashier,
    catalog,
    catalog_pipeline,
    catalog_trust,
    compliance,
    config,
    counters,
    customers,
    devices,
    exchanges,
    finance,
    inventory,
    mobile,
    mobile_auth,
    mobile_pairing,
    notifications,
    parked,
    pos,
    pos_draft,
    preferences,
    prescriptions,
    printer_setup,
    privacy,
    purchase_plan,
    purchases,
    receivables,
    reports,
    returns,
    roles,
    setup,
    shortages,
    staff,
    stocktake,
    system_health,
    till_printers,
    tills,
    transfers,
    users,
)
from pharmaos_api.routers import (
    health as health_router,
)
from pharmaos_api.routers import (
    license as license_router,
)
from pharmaos_api.routers.setup import SetupFinishedOut
from pharmaos_api.security.client_identity import ClientIdentityMiddleware

logger = logging.getLogger(__name__)


async def _boot_inventory_maintenance() -> None:
    """Verify the derived inventory cache at boot and self-heal any drift.

    CLAUDE.md invariant: cached_quantity == SUM(active batches) — rebuilt
    periodically and AT BOOT. This runs once on startup so a device coming back
    online (e.g. after the M12 PostgreSQL-restart scenario) always serves a
    correct cache. It must never block or crash startup.
    """
    from pharmaos_api.config import get_settings

    if get_settings().pharmaos_env == "test":
        return  # tests manage their own data; no boot maintenance
    try:
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.services import inventory_service

        async with unit_of_work() as session:
            summary = await inventory_service.boot_check_and_heal(session)
        healed = {bid: s for bid, s in summary.items() if s.get("healed")}
        if healed:
            logger.warning("inventory cache drift healed at boot: %s", healed)
        else:
            logger.info("inventory cache verified at boot (%d branch(es))", len(summary))
    except Exception:  # boot maintenance is best-effort — never stop the API
        logger.exception("inventory boot maintenance skipped (non-fatal)")


async def _boot_alert_evaluation() -> None:
    """Evaluate ALERT_RULES once at startup (P3-M6, ratified D6 — boot / CLI /
    on-demand, no scheduler). Runs AFTER inventory maintenance so a drift alert
    means the healer itself could not restore the invariant. Best-effort: an
    alerts failure must never stop the API (plan convention #8)."""
    from pharmaos_api.config import get_settings

    if get_settings().pharmaos_env == "test":
        return  # tests manage their own data and call the service directly
    try:
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.services import alerts_service

        async with unit_of_work() as session:
            summary = await alerts_service.evaluate_all(session)
        results = cast("list[dict[str, object]]", summary["results"])
        created = sum(cast("int", r["created"]) for r in results)
        logger.info(
            "alerts evaluated at boot: %s branch(es), %s created",
            summary["branches"],
            created,
        )
    except Exception:  # boot maintenance is best-effort — never stop the API
        logger.exception("alert evaluation at boot skipped (non-fatal)")


async def _boot_email_drain() -> None:
    """Drain the queued email channel through the configured provider once at
    startup (P3-M7, ratified D5/D6 — after alert evaluation so rows it just
    queued are the first candidates). The NoopEmailProvider default keeps
    every row pending; a failure must never stop the API (plan convention #8)."""
    from pharmaos_api.config import get_settings

    if get_settings().pharmaos_env == "test":
        return  # tests call the drain directly
    try:
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.services import notification_service

        async with unit_of_work() as session:
            out = await notification_service.dispatch_pending_email(session)
        if out["attempted"] or out["skipped"]:
            logger.info("email drain at boot: %s", out)
    except Exception:  # boot maintenance is best-effort — never stop the API
        logger.exception("email drain at boot skipped (non-fatal)")


async def _assert_postgres_durability() -> None:
    """Refuse to serve on a PostgreSQL that cannot keep a committed sale.

    WHY HERE, AND BEFORE THE MIGRATIONS. This is the first moment on an installed machine when a
    server is answering: the installer never starts one (install-steps.ps1 stops a previous
    postmaster and lays out the device; the cluster is created by device-init and started by this
    process), and device-init initdbs without starting anything. So the first connection a pharmacy
    install ever makes is this one - and it is made BEFORE the boot migrations, because writing to
    a cluster whose fsync is off is how a schema change and a day of sales both disappear in the
    same power cut.

    WHY A REFUSAL AND NOT A WARNING. A product that starts and quietly risks the day's money is the
    failure this whole check exists for; a product that will not start is loud and fixable in a
    minute. The sentence is written for the person at the counter (postgres_contract.refusal):
    which setting, what it found, what it expected, the file, and the lines to change.

    A DATABASE THAT DOES NOT ANSWER IS NOT A VERDICT. The boot migrations already treat an
    unreachable database as an environment condition rather than a defect, and readiness reports
    db_unreachable; this check keeps that behaviour instead of turning a down server into a refusal
    with a settings message nobody could act on.
    """
    import asyncpg

    from pharmaos_api import postgres_contract
    from pharmaos_api.config import default_data_dir, get_settings

    try:
        actual = await postgres_contract.read(get_settings().resolved_database_url)
    except (ConnectionError, OSError, asyncpg.PostgresError) as exc:
        logger.warning(
            "durability contract not checked, database unavailable (non-fatal): %s", exc
        )
        return
    reason = postgres_contract.refusal(actual, default_data_dir() / "pgdata" / "postgresql.conf")
    if reason is not None:
        logger.critical("refusing to serve: %s", reason)
        raise RuntimeError(reason)
    logger.info(
        "postgres durability contract: %s", ", ".join(f"{k}={v}" for k, v in actual.items())
    )


async def _run_boot_migrations() -> None:
    """Run database migrations in-process at boot (decision 7).

    Ensures no separate CLI process is needed.

    Wave 1 §3: an upgrade is gated. Pending migrations on an existing database
    first take a mandatory encrypted backup (recorded in upgrade_state.json);
    if that backup fails, migrations do NOT run and readiness reports
    `upgrade_backup_failed` — a half-upgraded pharmacy is worse than an old
    schema that still sells. A fresh device has nothing to lose and skips it.

    Fail-open is for the environment, not for bugs: a backup that cannot be
    taken, a migration that rolled back, or a database that is down leave the
    API serving the schema it is on. An unexpected error (a settings field that
    does not exist, a bad import, a config error) is a defect in THIS build and
    is never swallowed — it flags readiness, so the device is reported not
    ready instead of booting quietly on a stale schema.
    """
    import asyncpg

    from pharmaos_api.config import get_settings
    from pharmaos_api.migrations_runner import MigrationError, MigrationTimeoutError
    from pharmaos_api.services import upgrade_gate

    if get_settings().pharmaos_env == "test":
        return
    try:
        from pharmaos_api.migrations_runner import (
            _load_migrations,
            _load_seeds,
            default_migrations_dir,
            default_seeds_dir,
            run_migrations_async,
        )
        from pharmaos_api.services import backup_service

        s = get_settings()
        migrations = _load_migrations(default_migrations_dir())
        backup_dir = backup_service.default_backup_dir()
        preflight = await upgrade_gate.preflight(
            s.resolved_database_url,
            migrations=migrations,
            backup_dir=backup_dir,
            min_free_bytes=int(s.disk_free_min_bytes),
        )
        raw_blockers = preflight.get("blockers")
        blockers = raw_blockers if isinstance(raw_blockers, list) else []
        if blockers:
            logger.warning("upgrade preflight: %s", "; ".join(str(b) for b in blockers))
        if preflight.get("backup_required"):
            logger.info(
                "upgrade pending: %d migration(s) will be applied after a pre-upgrade backup",
                len(preflight.get("pending") or []),  # type: ignore[arg-type]
            )

        report = await run_migrations_async(
            s.resolved_database_url,
            migrations=migrations,
            seeds=_load_seeds(default_seeds_dir()),
            # R-05: the one mandatory backup before an upgrade touches the schema.
            # It is the same encrypted backup the upgrade gate takes (same
            # create_backup_job into default_backup_dir), so the boot path wires
            # it through the runner hook only - never both, or an upgrade would
            # dump the database twice. If it fails the pending migrations are NOT
            # applied and the API keeps serving the schema it is on.
            before_pending=backup_service.pre_migration_backup_hook(hold_maintenance_lock=True),
        )
        applied = report.get("applied")
        if applied:
            logger.info("boot migrations applied: %s", applied)
    except upgrade_gate.UpgradeBlockedError as exc:
        # Deliberate fail-open: the gate refused to start the upgrade, so nothing
        # was migrated. Readiness already reports upgrade_backup_failed and the
        # pharmacy keeps selling on the schema it is on.
        logger.warning("boot migrations refused by the upgrade gate (non-fatal): %s", exc)
    except MigrationError as exc:
        # A migration (or the safeguard the runner wraps in one) failed and was
        # rolled back. The database is still consistent at the last version that
        # committed; readiness reports the gate block or schema_mismatch.
        # A deadline is not a broken migration: the schema is behind on purpose
        # and nothing about it is wrong, only slow. Left to schema_mismatch the
        # installer cannot tell that device apart from one that was never
        # upgraded, and the deadline lives only in this log line. Scoped to the
        # deadline so a malformed migration keeps the generic reason.
        if isinstance(exc, MigrationTimeoutError):
            upgrade_gate.record_boot_error(exc)
        logger.error("boot migrations did not complete (non-fatal): %s", exc)
    except (ConnectionError, OSError, asyncpg.PostgresError) as exc:
        # The database is down or refused the connection: an environment
        # condition, not a defect in this build. Readiness reports db_unreachable.
        logger.warning("boot migrations skipped, database unavailable (non-fatal): %s", exc)
    except Exception as exc:
        # Anything left is a defect in THIS build: a settings field that does not
        # exist, a bad import, an inconsistent config. Swallowing it as
        # "non-fatal" booted the API on a stale schema with nothing but a log
        # line nobody on the till reads, so it is flagged for readiness and
        # logged as critical instead.
        upgrade_gate.record_boot_error(exc)
        logger.critical(
            "boot migrations aborted by an unexpected error - readiness will refuse",
            exc_info=exc,
        )


async def _boot_ddi_sync() -> None:
    """Ensure approved DDI dataset ingredients exist in DB and backfill unmapped meds."""
    from pharmaos_api.config import get_settings

    if get_settings().pharmaos_env == "test":
        return
    try:
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.services import ddi_service

        async with unit_of_work() as session:
            out = await ddi_service.backfill_ddi_catalog_and_mappings(session)
        if out["ingredients_ensured"] or out["mappings_created"]:
            logger.info("DDI boot sync: %s", out)
    except Exception:  # boot maintenance is best-effort — never stop the API
        logger.exception("DDI boot sync skipped (non-fatal)")


async def _boot_retention_sweep() -> None:
    """Run the privacy retention clock at boot.

    A retention period that nothing enforces is a sentence in a document. The device has no
    scheduler of its own for this (celery is the cloud path), so the sweep rides the same
    background boot maintenance that heals the inventory cache: every start is a tick. It
    writes a run row per rule, including the rules it had no period for, so "we looked" is
    provable and "we never looked" cannot hide behind it.

    It cannot purge what it has no period for: the mandated classes carry an open legal
    question and are reported as skipped.
    """
    from pharmaos_api.config import get_settings

    if get_settings().pharmaos_env == "test":
        return  # tests run the sweep explicitly, against their own data
    try:
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.services import privacy_service

        async with unit_of_work() as session:
            result = await privacy_service.run_retention_sweep(session, trigger="boot")
        if result["rows_purged"]:
            logger.info("privacy retention sweep: %s", result)
    except Exception:  # boot maintenance is best-effort - never stop the API
        logger.exception("privacy retention sweep skipped (non-fatal)")


async def _boot_disk_encryption_check() -> None:
    """Ask the device whether its disk is encrypted, once per start (plan 4.12).

    The answer is remembered for this process and read by the sale path, so the probe is paid for
    once rather than on every sale. When the answer is "not encrypted" and an exception is
    configured, the exception is written to the audit chain - the plan asks for a documented
    exception, and the audit row is where a later reader finds it.
    """
    from pharmaos_api.config import get_settings
    from pharmaos_api.security import disk_encryption

    if get_settings().pharmaos_env == "test":
        return  # tests set the state explicitly; probing a CI box would only answer "unknown"
    state = disk_encryption.refresh()
    if state["status"] != disk_encryption.UNENCRYPTED:
        logger.info("disk encryption: %s (%s)", state["status"], state["detail"])
        return
    reason = disk_encryption.exception_reason()
    if reason is None:
        logger.warning(
            "disk not encrypted: selling is stopped on this device (%s)", state["detail"]
        )
        return
    logger.warning("disk not encrypted: selling continues under a documented exception")
    try:
        from pharmaos_api.audit import AuditAction
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.services import audit_service

        async with unit_of_work() as session:
            await audit_service.record(
                session,
                AuditAction.DEVICE_UNENCRYPTED_EXCEPTION,
                actor=None,
                entity_type="device",
                metadata={
                    "reason": reason,
                    "method": state["method"],
                    "detail": state["detail"],
                    "checked_at": state["checked_at"],
                },
            )
    except Exception:  # boot maintenance is best-effort - never stop the API
        logger.exception("unencrypted-device exception could not be audited")


async def _run_background_boot_maintenance() -> None:
    """Non-blocking background boot maintenance.

    Performs DDI catalog sync, inventory healing, alert evaluation, email drain and the
    privacy retention sweep.
    """
    await _boot_ddi_sync()
    await _boot_inventory_maintenance()
    await _boot_alert_evaluation()
    await _boot_email_drain()
    await _boot_retention_sweep()
    await _boot_disk_encryption_check()


async def _boot_license_evaluation() -> None:
    """Boot: evaluate license state (fail-closed) (P4 §4)."""
    from pharmaos_api.config import ConfigError
    from pharmaos_api.db import get_session_factory
    from pharmaos_api.licensing import runtime
    from pharmaos_api.licensing.errors import LicensingError
    from pharmaos_api.licensing.external_stores import default_providers
    from pharmaos_api.licensing.hwid import HwidCollectionError, compute_hwid
    from pharmaos_api.licensing.state import evaluate_license
    from pharmaos_api.licensing.vendor_key import vendor_key_ring
    from pharmaos_api.security.keystore import KeystoreUnavailableError

    # HWID is a recovery identifier, not a database-dependent value. Compute it
    # before opening the DB so a missing keystore never hides the device code
    # that support needs to issue a recovery license.
    machine_hwid: str | None = None
    hwid_from_licence = False
    try:
        machine_hwid = compute_hwid()
    except HwidCollectionError:
        # THE COLLECTOR FAILED, AND AN ACTIVATED DEVICE MUST NOT GO DARK FOR IT (patch 22).
        # compute_hwid raises when the collector cannot run or a component reports a placeholder
        # serial - an antivirus blocking PowerShell, WMI stopped, a virtualised board. The device
        # does not lose its identity in that case: the licence it was activated with is stored and
        # its signature covers the hwid it binds, so that value is used instead of failing every
        # receipt on the machine with "no installation identity" while the till keeps selling.
        # The licence's own checks (expiry, grace, revocation, clock high-water) all still run
        # below, unchanged: this restores an identity, it grants nothing.
        logger.exception("boot license evaluation: the device hardware identity is unavailable")
        machine_hwid = await _hwid_from_verified_licence()
        if machine_hwid is None:
            # NO STORED LICENCE AND NO COLLECTOR. This used to set STATUS_ERROR, which the gate
            # answers 503 E-LIC-007 "temporarily unavailable - retrying" for every request, for
            # ever: nothing retries, and the screen offered no action. A device in this state is
            # not in an error, it is UNLICENSED with an unreadable identity - and activation now
            # accepts exactly that device (routers/license.py binds it to the identity the signed
            # file names). So the state says what is true, the upload is offered, and the
            # diagnostic says the identity could not be read here.
            runtime.set_state(
                runtime.LicenseRuntimeState(
                    status=runtime.STATUS_UNLICENSED,
                    hwid=None,
                    diagnostic=runtime.DIAGNOSTIC_HWID_UNAVAILABLE,
                )
            )
            return
        hwid_from_licence = True
    except Exception:
        logger.exception("boot license evaluation could not compute the device HWID")

    try:
        key_ring = vendor_key_ring()
    except LicensingError as exc:
        if exc.reason == "vendor_key_not_baked":
            # NO TRUST SET IN THIS BUILD: no licence can be verified, and no retry
            # will change that. This is the pre-activation state, so the device says
            # "unlicensed, needs activation" and the installer is sent to the
            # activation route - which the gate already allows in every state. The
            # set of routes refused while unlicensed does not change here; only what
            # the device says about itself does.
            logger.warning("no vendor key in this build: device is unlicensed, not broken")
            runtime.set_state(
                runtime.LicenseRuntimeState(
                    status=runtime.STATUS_UNLICENSED,
                    hwid=machine_hwid,
                    # The licence-status payload reports this field, and a device with
                    # no trust set has nothing to activate with: it needs activation.
                    needs_activation=True,
                    diagnostic=runtime.DIAGNOSTIC_NO_VENDOR_KEY,
                )
            )
            return
        # A trust set that exists but cannot be loaded IS a broken device: keep the
        # error state (503, retry) for it, because a support call can fix that.
        logger.exception("boot license evaluation: the vendor key set could not be loaded")
        runtime.set_state(
            runtime.LicenseRuntimeState(
                status=runtime.STATUS_ERROR,
                hwid=machine_hwid,
                diagnostic=runtime.DIAGNOSTIC_LICENSE_EVALUATION,
            )
        )
        return
    except Exception:
        # vendor_key missing or broken -> error state (not tamper)
        runtime.set_state(
            runtime.LicenseRuntimeState(
                status=runtime.STATUS_ERROR,
                hwid=machine_hwid,
                diagnostic=runtime.DIAGNOSTIC_LICENSE_EVALUATION,
            )
        )
        return

    try:
        await evaluate_license(
            get_session_factory(),
            keys=key_ring,
            external_providers=default_providers(),
            hwid=machine_hwid,
        )
    except KeystoreUnavailableError:
        # The OS keystore itself failed to answer (read error, fail-closed in
        # production): the same device-keystore recovery diagnostic as a missing
        # DB_PASSWORD, not the generic license-evaluation one.
        logger.exception("boot license evaluation blocked: device keystore unavailable")
        runtime.set_state(
            runtime.LicenseRuntimeState(
                status=runtime.STATUS_ERROR,
                hwid=machine_hwid,
                diagnostic=runtime.DIAGNOSTIC_DEVICE_KEYSTORE,
            )
        )
    except ConfigError as exc:
        # A provisioned device with a missing DB_PASSWORD is a device-keystore
        # recovery problem, not a license-file problem. Keep the HWID visible
        # and give the gate a stable recovery diagnostic.
        logger.exception("boot license evaluation blocked by device configuration")
        diagnostic = (
            runtime.DIAGNOSTIC_DEVICE_KEYSTORE
            if "keystore" in str(exc).lower() or "db_password" in str(exc).lower()
            else runtime.DIAGNOSTIC_LICENSE_EVALUATION
        )
        runtime.set_state(
            runtime.LicenseRuntimeState(
                status=runtime.STATUS_ERROR,
                hwid=machine_hwid,
                diagnostic=diagnostic,
            )
        )
    except Exception:
        logger.exception("boot license evaluation failed")
        runtime.set_state(
            runtime.LicenseRuntimeState(
                status=runtime.STATUS_ERROR,
                hwid=machine_hwid,
                diagnostic=runtime.DIAGNOSTIC_LICENSE_EVALUATION,
            )
        )

    if hwid_from_licence:
        # Record that this device is running on the fallback, so support can see it. Only when the
        # evaluation itself succeeded: a state that carries its own diagnostic is the more important
        # one, and overwriting it would hide a licence problem behind a collector problem.
        current = runtime.get_state()
        if current is not None and current.diagnostic is None:
            runtime.set_state(replace(current, diagnostic=runtime.DIAGNOSTIC_HWID_FROM_LICENCE))


async def _hwid_from_verified_licence() -> str | None:
    """The identity the stored licence binds, when the hardware collector cannot provide one.

    BOTH NAMES BELOW ARE IMPORTED HERE, and that is the fix for a defect this function had
    since it was written: `vendor_key_ring` and `get_session_factory` are bound in
    `_boot_license_evaluation`'s own local scope, so this function could not see them. It
    raised NameError on its first line, the `except Exception` below swallowed it, and the
    fallback returned None - which is the answer that means "no identity", so a device whose
    collector failed went to STATUS_ERROR and the licence gate answered 503 to every route
    but the recovery allowlist. That is the exact outcome patch 22 was written to prevent
    (see the comment in `_boot_license_evaluation`), and it could not happen while this
    function could not run. Ruff's F821 is what found it, which is why the guard here is the
    linter and not a new test of the collector.
    """
    from pharmaos_api.db import get_session_factory
    from pharmaos_api.licensing import state as licence_state
    from pharmaos_api.licensing.vendor_key import vendor_key_ring

    try:
        keys = vendor_key_ring()
    except Exception:
        logger.exception("hwid fallback: the vendor key ring is unavailable")
        return None
    try:
        return await licence_state.verified_stored_hwid(get_session_factory(), keys=keys)
    except Exception:
        logger.exception("hwid fallback: reading the stored licence failed")
        return None


async def _license_periodic_task() -> None:
    """Periodically re-evaluate license state every 15 minutes (P4 §4).

    Clean cancellation on shutdown; cycle failure sets STATUS_ERROR (never silent pass).
    """
    interval_seconds = 900  # 15 minutes
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await _boot_license_evaluation()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("license periodic check failed")
            from pharmaos_api.licensing import runtime

            current = runtime.get_state()
            if current is not None and current.status not in (
                runtime.STATUS_TAMPER,
                runtime.STATUS_KEY_LOST,
            ):
                runtime.set_state(
                    runtime.LicenseRuntimeState(
                        status=runtime.STATUS_ERROR,
                        hwid=current.hwid if current is not None else None,
                        diagnostic=runtime.DIAGNOSTIC_LICENSE_EVALUATION,
                    )
                )


async def _audit_anchor_periodic_task() -> None:
    """Seal the audit chain on a cadence (F-03b).

    The first seal used to wait for the first drawer close, and the newest one for
    the next: rows written in between were protected by nothing. This bounds that
    window. Failure is logged, never swallowed silently — an unsealed ledger is
    exactly what the seal exists to prevent.
    """
    interval_seconds = 1800  # 30 minutes
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            from pharmaos_api.db import unit_of_work
            from pharmaos_api.services import audit_service

            async with unit_of_work() as session:
                sealed = await audit_service.anchor_if_due(session)
            if sealed is not None:
                logger.info("audit chain sealed at position %s", sealed["chain_seq"])
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("audit chain cadence seal failed")


async def _expiry_sweep_periodic_task() -> None:
    """Quarantine past-expiry stock on a CADENCE, not only at boot.

    THE SWEEP USED TO RUN AT BOOT AND BY CLI, AND NOWHERE ELSE. A pharmacy that leaves its
    server up for a month therefore quarantined nothing for a month, and nothing on any screen
    said so - a boot-time task sits in front of nobody. The button stays for the manual case;
    this is the half that does not depend on somebody remembering.

    IT IS SAFE TO RUN WHILE THE PHARMACY IS TRADING, and the reason is in the sale path rather
    than here: FEFO selects `expiry_date >= today`, so a past-date batch was already unsellable
    before the sweep touched it. The sweep aligns the STATUS and the derived cache with what the
    gate already enforced; it cannot turn a sale that would have succeeded into one that fails.
    A product that gated on status instead of on the date could not run this on a schedule.

    It is not silent: the inventory header reads the last sweep's time from the ledger
    (`last_sweep_at` on the expiry alerts), because the sweep lowers `cached_quantity` and a
    number that drops at 3am with no record is a support call.

    A CADENCE MEASURED FROM BOOT IS NOT A CADENCE, and the first version of this task was
    exactly that: `sleep(86400)` from whenever the process started. Two things follow, and both
    are the defect it exists to fix, one layer down. A device restarted more often than its
    interval never reaches a sweep at all - the installer's own upgrade path restarts the API,
    and so does every support call - and a device that does reach one quarantines at whatever
    minute it happened to boot, which for a shop that opens at 09:00 is mid-trade. So the wait
    is the time left until the pharmacy's next local midnight (`pharmacy_today()`'s own
    boundary, when the shop is shut and the sale path's `expiry_date >= today` has already
    flipped), and the configured interval is a ceiling for an operator who wants a tighter one.
    A process that is down at midnight is covered by the boot sweep, which runs before the app
    serves; the two together leave no day unswept.
    """
    from pharmaos_api.config import get_settings
    from pharmaos_api.timeutil import seconds_until_next_local_midnight

    interval_seconds = max(60, int(get_settings().expiry_sweep_seconds or 86400))
    while True:
        # min(), not the interval alone: the boundary is the default and the ceiling is what an
        # operator asked for. Re-derived every pass, so a restart changes nothing and a clock
        # correction cannot accumulate.
        await asyncio.sleep(min(float(interval_seconds), seconds_until_next_local_midnight()))
        try:
            if get_settings().pharmaos_env == "test":
                continue  # tests manage their own data; no cadence sweep
            from pharmaos_api.db import unit_of_work
            from pharmaos_api.services import inventory_service

            async with unit_of_work() as session:
                out = await inventory_service.expiry_sweep(session, trigger="auto")
            if out.get("swept"):
                logger.info("expiry sweep on cadence: %s batch(es) quarantined", out["swept"])
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("expiry sweep on cadence failed")


async def _inventory_cache_periodic_task() -> None:
    """Re-derive the inventory cache on a cadence, not only at boot (19 Dec).

    `boot_check_and_heal` repairs the derived cache when the API starts, and that was the
    only automatic repair: a pharmacy does not restart its server between sales, so drift
    that arrived mid-day - a partial restore, a support person's SQL fix, a hand-run script -
    stayed on every list screen until the next restart while the till refused the sale with
    "insufficient stock". The sell gate now names that disagreement (E-STK-008), and this is
    the other half: the number the screens read is re-derived from the batch rows within one
    cadence, so the disagreement is a window rather than a state.

    A repair is logged, never silent: a cache that somebody wrote by hand is an event that
    needs explaining, and a heal nobody can see is the same as no record of it at all.
    """
    from pharmaos_api.config import get_settings

    # The interval is a setting, not a literal: it IS the bound on a stale cache, so an
    # operator with a busier shelf can shorten it. Floored at 60 s so a zero or a typo cannot
    # turn the task into a busy loop against the database.
    interval_seconds = max(60, int(get_settings().inventory_cache_sweep_seconds or 900))
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            if get_settings().pharmaos_env == "test":
                continue  # tests manage their own data; no cadence heal
            from pharmaos_api.db import unit_of_work
            from pharmaos_api.services import inventory_service

            async with unit_of_work() as session:
                summary = await inventory_service.heal_cache_drift(session)
            healed = {bid: s for bid, s in summary.items() if s.get("healed")}
            if healed:
                logger.warning("inventory cache drift healed on cadence: %s", healed)
                stale = {
                    bid: s["stale_shortages"]
                    for bid, s in healed.items()
                    if s.get("stale_shortages")
                }
                if stale:
                    # The repair fixes the number, not the queue: a shortage row the drifted
                    # cache opened is closed by a receive, and there is no honest status for
                    # "the record was wrong". Named here so the heal is never silently partial.
                    logger.warning("shortage rows the healed cache no longer justifies: %s", stale)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("inventory cache cadence heal failed")


async def _apply_pending_restore_review() -> None:
    """After a backup restore, park every mobile device before serving (plan §5.4).

    Runs in the boot path, before the app accepts a request: a restored database
    still says its devices are approved, and they are not — the owner has to
    re-approve each one (E-MOB-009).
    """
    from pharmaos_api.config import default_data_dir, get_settings
    from pharmaos_api.db import unit_of_work
    from pharmaos_api.services import restore_marker
    from pharmaos_api.services.mobile_auth import apply_pending_restore_review

    if get_settings().pharmaos_env == "test":
        return
    pgdata_dir = default_data_dir() / "pgdata"
    if not restore_marker.is_pending(pgdata_dir):
        return
    async with unit_of_work() as session:
        await apply_pending_restore_review(session, pgdata_dir)


async def _reconcile_till_gateway() -> None:
    """Regenerate the till gateway config from the registry at start-up.

    Covers the crash window where the config was written and the gateway
    reloaded, then the process died before the registry commit: the file is one
    step ahead of the database, and the next start puts it back. Never fatal: a
    device that cannot reach its gateway still has to boot.
    """
    from pharmaos_api.services import till_gateway_service

    try:
        await till_gateway_service.reconcile()
    except Exception:  # noqa: BLE001 - never block boot on the gateway
        logger.exception("could not reconcile the till gateway at boot")


async def _close_interrupted_imports() -> None:
    """Fail catalog imports a stopped API left mid-flight.

    A 'running' job whose process is gone is not running. Left alone it shows a
    spinner forever AND blocks every later import (one at a time), so the boot
    path closes it with a reason the screen can act on. Boot must not die here:
    an import bookkeeping problem is not a reason to refuse to serve.
    """
    from pharmaos_api.db import unit_of_work
    from pharmaos_api.services import catalog_import_jobs

    try:
        async with unit_of_work() as session:
            closed = await catalog_import_jobs.mark_interrupted(session)
        if closed:
            logger.warning("closed %d interrupted catalog import(s) at boot", closed)
    except Exception:  # noqa: BLE001 - never block boot on bookkeeping
        logger.exception("could not close interrupted catalog imports at boot")


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    # THE WALL, BEFORE THE FIRST REQUEST. A production process refuses to SERVE unless the vendor
    # trust set carries VENDOR_KID and none of the keys we hold. The decision is
    # licensing/trust_policy.py; this runs it. Here and not at module import, deliberately: `app =
    # create_app()` runs at import, and an assertion there refuses to IMPORT as well as to serve. A
    # production tree with no vendor key then cannot be imported by the installer's migration step,
    # the OpenAPI generator or the test harness - broader than the requirement, and it would block
    # the installer's own steps. Serving is where the risk is. The verification path carries its own
    # assertion (vendor_key_ring), so nothing verifies around this.
    from pharmaos_api.licensing.vendor_key import assert_vendor_trust_set_in_production

    assert_vendor_trust_set_in_production()

    # Temporary migration state (v2 plan, A1): while the runtime still uses the
    # owner role, say so in the ledger once per run. A log line is easy to lose;
    # an audit row is what the support bundle and the owner both read.
    try:
        from pharmaos_api.audit import AuditAction
        from pharmaos_api.config import get_settings
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.services import audit_service

        settings = get_settings()
        if settings.runtime_uses_owner_role:
            async with unit_of_work() as session:
                await audit_service.record(
                    session,
                    AuditAction.RUNTIME_OWNER_ROLE_FALLBACK,
                    metadata={
                        "runtime_role": settings.runtime_role,
                        "expected_role": settings.db_app_user,
                    },
                )
                await session.commit()
    except Exception as exc:  # noqa: BLE001 - boot must never depend on this
        logger.warning("could not record the runtime-role fallback: %s", exc)

    await _assert_postgres_durability()
    await _run_boot_migrations()
    await _apply_pending_restore_review()
    await _close_interrupted_imports()
    await _reconcile_till_gateway()

    # P4-M2: evaluate license at boot (fail-closed)
    await _boot_license_evaluation()

    task = asyncio.create_task(_run_background_boot_maintenance())

    # P4-M2: periodic license evaluation task
    scheduler_task: asyncio.Task[None] | None = None
    anchor_task: asyncio.Task[None] | None = None
    cache_task: asyncio.Task[None] | None = None
    expiry_task: asyncio.Task[None] | None = None
    if getattr(_app.state, "license_scheduler", True):
        scheduler_task = asyncio.create_task(_license_periodic_task())
        # F-03b rides the same switch: tests that build the app without
        # background schedulers get neither.
        anchor_task = asyncio.create_task(_audit_anchor_periodic_task())
        # The derived inventory cache rides it too, for the same reason: a test app that
        # does not start background work must not have its database rewritten behind it.
        cache_task = asyncio.create_task(_inventory_cache_periodic_task())
        # The expiry sweep rides the same switch, for the same reason: a test app that does not
        # start background work must not have its batches rewritten behind it.
        expiry_task = asyncio.create_task(_expiry_sweep_periodic_task())

    try:
        yield
    finally:
        task.cancel()
        if scheduler_task is not None:
            scheduler_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await scheduler_task
        if anchor_task is not None:
            anchor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await anchor_task
        if cache_task is not None:
            cache_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cache_task
        if expiry_task is not None:
            expiry_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await expiry_task


def create_app(license_scheduler: bool = True) -> FastAPI:
    app = FastAPI(
        title="PharmaOS API",
        version="1.1.0",
        docs_url=None,
        redoc_url=None,
        # No OpenAPI schema on the device either (P3-M8 OWASP gate: the local
        # API surface should be exactly the endpoints the app calls — nothing
        # self-describing for anything else reading 127.0.0.1).
        openapi_url=None,
        lifespan=_lifespan,
        # F-001: ONE central branch/entity authorization check before every handler.
        dependencies=[Depends(branch_scope_guard)],
    )
    app.state.license_scheduler = license_scheduler

    # Middleware LIFO order (outermost executed first):
    # ClientIdentity (1st) -> SecurityHeaders -> LicenseGate -> LoginRateLimit -> app
    app.add_middleware(LoginRateLimitMiddleware)
    app.add_middleware(MaintenanceGateMiddleware)
    app.add_middleware(LicenseGateMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    # Till printer context: resolves the calling till's own printer for the two
    # endpoints that print (multi-till). Added BEFORE ClientIdentityMiddleware so
    # it runs inside it and can key on the address the gateway vouched for.
    app.add_middleware(TillPrinterMiddleware)
    # Outermost (added last): resolves who the caller really is once, for the
    # rate limiters and for every audit row written inside the request. See
    # security/client_identity.py for the gateway trust rule.
    app.add_middleware(ClientIdentityMiddleware)

    app.include_router(license_router.router)
    app.include_router(backup.router)
    app.include_router(health_router.router)
    app.include_router(system_health.router)
    app.include_router(auth.router)
    app.include_router(pos.router)
    app.include_router(parked.router)
    app.include_router(pos_draft.router)
    app.include_router(exchanges.router)
    app.include_router(users.router)
    app.include_router(staff.router)
    app.include_router(roles.router)
    app.include_router(config.router)
    app.include_router(till_printers.router)
    app.include_router(tills.router)
    app.include_router(printer_setup.router)
    app.include_router(setup.router)
    app.include_router(catalog.router)
    app.include_router(catalog_pipeline.router)
    app.include_router(catalog_trust.router)
    app.include_router(inventory.router)
    app.include_router(transfers.router)
    app.include_router(stocktake.router)
    app.include_router(shortages.router)
    app.include_router(counters.router)
    app.include_router(alerts.router)
    app.include_router(audit.router)
    app.include_router(access_audit.router)
    app.include_router(notifications.router)
    app.include_router(cashier.router)
    app.include_router(purchases.router)
    app.include_router(purchase_plan.router)
    app.include_router(customers.router)
    app.include_router(privacy.router)
    app.include_router(receivables.router)
    app.include_router(returns.router)
    app.include_router(prescriptions.router)
    app.include_router(finance.router)
    app.include_router(compliance.router)
    app.include_router(reports.router)
    app.include_router(analytics.router)
    app.include_router(mobile.router)
    app.include_router(mobile_pairing.router)
    app.include_router(mobile_auth.router)
    app.include_router(devices.router)
    app.include_router(preferences.router)

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content=error_envelope(exc.code, exc.message, exc.details),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        from pharmaos_api.validation_text import (
            CODE_LIST_FORMAT,
            GLN_FORMAT,
            TAX_REGISTRATION_FORMAT,
            UNPRINTABLE_TEXT,
        )

        # Field locations only — never echo submitted values back. A validator
        # may supply an authored message (a value_error whose text is written by
        # us, not by the caller), and that message is what tells the user how to
        # fix the input; anything else stays location + type.
        details = []
        for err in exc.errors():
            entry: dict[str, object] = {
                "loc": [str(part) for part in err.get("loc", [])],
                "type": err.get("type", ""),
            }
            if err.get("type") in ("value_error", CODE_LIST_FORMAT, GLN_FORMAT):
                authored = str(err.get("msg", ""))
                if authored.startswith("Value error, "):
                    authored = authored[len("Value error, ") :]
                if authored:
                    entry["message"] = authored
            details.append(entry)
        # A control character in printed text is its own refusal (E-VAL-002): the
        # UI has to say "this cannot be printed", not "validation failed".

        if any(err.get("type") == TAX_REGISTRATION_FORMAT for err in exc.errors()):
            return JSONResponse(
                status_code=422,
                content=error_envelope(
                    ErrorCode.TAX_REGISTRATION_INVALID,
                    "The tax registration number must be 9 digits, as shown on the tax card.",
                    details,
                ),
            )
        if any(err.get("type") == UNPRINTABLE_TEXT for err in exc.errors()):
            return JSONResponse(
                status_code=422,
                content=error_envelope(
                    ErrorCode.UNPRINTABLE_TEXT,
                    "This text contains control characters that cannot be printed.",
                    [d for d in details if d["type"] == UNPRINTABLE_TEXT],
                ),
            )
        # A value that is not in a code list the authority publishes has one right answer, and the
        # validator already wrote it ("four digits from ETA's activity list, a retail pharmacy is
        # 4772"). "Validation failed" would leave a manager with no idea what to type, so the
        # authored sentence becomes the message rather than a detail nobody renders.
        if any(err.get("type") in (CODE_LIST_FORMAT, GLN_FORMAT) for err in exc.errors()):
            authored = next(
                (
                    str(d["message"])
                    for d in details
                    if d["type"] in (CODE_LIST_FORMAT, GLN_FORMAT) and d.get("message")
                ),
                "That value is not one the authority's code list contains.",
            )
            return JSONResponse(
                status_code=422,
                content=error_envelope(ErrorCode.VALIDATION_FAILED, authored, details),
            )
        return JSONResponse(
            status_code=422,
            content=error_envelope(ErrorCode.VALIDATION_FAILED, "Validation failed.", details),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        # Routing-level rejections (404 unknown path, 405 wrong method) join the
        # unified envelope too — the client's t(`errors.${code}`) path never
        # meets a bare {"detail": ...} body (P3-M8, E-GEN-001). Starlette's
        # computed headers (e.g. 405's RFC-9110 Allow) are forwarded untouched.
        if exc.status_code == 404:
            message = "The requested resource was not found."
        else:
            message = f"Request rejected with status {exc.status_code}."
        return JSONResponse(
            status_code=exc.status_code,
            content=error_envelope(ErrorCode.NOT_FOUND, message),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        # Real error goes to the log ONLY (forbidden action #6: no stack traces to
        # clients). The incident id is the one thing that crosses: it is in the
        # response the till shows and in the log line, so an operator can report it
        # and we can find the exception. Run 49296640735 answered "Unexpected error."
        # to a sale and neither side had anything to join on.
        #
        # The failure CLASS crosses with it, as its own field (connection, credential,
        # permission, migration, unclassified): decided from the exception's type and
        # SQLSTATE, never its text. A refused connection used to read exactly like a bug.
        incident_id = uuid.uuid4().hex[:12]
        failure_class = classify_failure(exc).value
        logger.exception(
            "Unhandled error incident_id=%s failure_class=%s",
            incident_id,
            failure_class,
            exc_info=exc,
            extra={"incident_id": incident_id, "failure_class": failure_class},
        )
        return JSONResponse(
            status_code=500,
            content=error_envelope(
                "E-SYS-001",
                "Unexpected error.",
                {"incident_id": incident_id, "failure_class": failure_class},
            ),
        )

    class HealthData(BaseModel):
        """The liveness probe's whole body.

        Declared rather than left as `dict[str, object]`: this is the route a monitor
        polls, and a probe whose answer nothing describes is the same shape of defect as a
        screen reading a field the API never sends. It stays unauthenticated and minimal on
        purpose - it says the process is up, nothing more.

        `database` is the exception, and it earns its place: a capture rig that records which
        database
        its frames came from has to read it from the API, not from a shell variable the operator
        set.
        A restart that drops DATABASE_URL comes up on another database and answers every screen with
        plausible data, and nothing in a frame would say so. The name only - never the URL, the
        host,
        the user or the password.
        """

        database: str | None = None
        # The chain writer's database, when it is a separate one. A device whose licence chain is
        # written somewhere other than its own data is a device that can flag itself tampered on the
        # next boot: the external store advances with the chain that wrote last, and the boot that
        # reads a shorter chain calls it a rollback. This rig did exactly that tonight, so the probe
        # says both.
        chain_database: str | None = None

        status: str

    class HealthOut(BaseModel):
        success: Literal[True]
        data: HealthData

    @app.get("/api/v1/health", operation_id="health_api_v1_health_get", response_model=HealthOut)
    async def health() -> dict[str, object]:
        # The database NAME this process is actually connected to, read from its own settings.
        def db_name(url: str | None) -> str | None:
            if not url:
                return None
            return url.rstrip("/").rsplit("/", 1)[-1].split("?", 1)[0] or None

        try:
            from pharmaos_api.config import get_settings

            settings = get_settings()
            database = db_name(settings.resolved_database_url)
            chain_database = db_name(settings.resolved_chain_writer_url) or database
        except Exception:  # noqa: BLE001 - a probe that cannot answer must not fail the probe
            database = None
            chain_database = None
        return success_envelope(
            {"status": "ok", "database": database, "chain_database": chain_database}
        )

    @app.head("/api/v1/health", include_in_schema=False)
    async def health_head() -> Response:
        return Response(status_code=200)

    class ReadyReportData(BaseModel):
        """One readiness shape, every field present, only `status` always meaningful.

        Decided 17 Dec: the short verdict a LAN caller used to receive is gone. It dropped
        exactly the field that explains a failure, so a caller polling this could not tell
        "fine" from "fine, but the schema is behind" - and the till polls it every few
        seconds, which can afford the bytes and cannot afford to be told the wrong thing.

        The schema numbers are permissioned by VALUE, not by presence: a caller that is not
        the local machine (or the till's own gateway) receives `schema` and
        `expected_schema` as null and everything else unchanged.

        `schema_version` carries the `schema` key on the wire: `schema` is a deprecated
        attribute on BaseModel, and naming the field that would shadow it.
        """

        status: str
        reason: str | None
        detail: str | None
        schema_version: str | None = Field(alias="schema")
        expected_schema: str | None
        runtime_role: str | None
        expected_runtime_role: str | None

    class ReadyOut(BaseModel):
        success: Literal[True]
        data: ReadyReportData

    @app.get("/api/v1/health/ready", operation_id="health_ready_get", response_model=ReadyOut)
    async def health_ready(request: Request, response: Response) -> dict[str, object]:
        """G12: usable means database reachable AND schema at this build's version.

        "degraded" is usable (a device mid-migration is still a working till),
        "unavailable" is not. Only the latter is a 503.

        Every caller gets the same keys. The applied and expected schema are a build
        fingerprint, and that restriction was deliberate: a caller that came through the
        till gateway is a LAN client, and the gateway proxies this path without an address
        check, so it gets those two fields as null. The reason and detail still say which
        way a mismatch runs, so a LAN reader is not left guessing - it just is not told the
        version number.
        """
        from pharmaos_api.security.client_identity import client_identity
        from pharmaos_api.services.readiness import check_readiness

        identity = client_identity(request)
        peer = request.client.host if request.client else ""
        local = not identity.via_gateway and peer in ("127.0.0.1", "::1", "")
        report = await check_readiness(can_see_schema=local)
        response.status_code = 200 if report.get("status") in ("ready", "degraded") else 503
        return success_envelope(report)

    class SetupStatusData(BaseModel):
        """First-run state plus the two facts the shell shows without asking.

        Declared rather than a bare dict so the render harness has something to hold
        its fixture to: this is the second route in the harness contract
        (harness_contract.ROUTES), and the fixture for it carried three of these eight
        fields when it was added.
        """

        users: int
        branches: int
        setup_complete: bool
        last_completed_step: str
        backup_key_exported: bool
        device_timezone: str
        market_timezone: str
        timezone_mismatch: bool

    class SetupStatusOut(BaseModel):
        """The ApiResponse envelope, typed so OpenAPI describes it (same shape as
        PosSearchOut: the contract guard unwraps `data`)."""

        success: Literal[True]
        data: SetupStatusData

    @app.get("/api/v1/system/setup-status", response_model=SetupStatusOut)
    async def system_setup_status() -> dict[str, object]:
        from sqlalchemy import func, select

        from pharmaos_api.config import get_settings
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.models import Branch, User
        from pharmaos_api.security import keystore
        from pharmaos_api.services import installation_state
        from pharmaos_api.timeutil import timezone_mismatch

        async with unit_of_work() as session:
            users = (await session.execute(select(func.count()).select_from(User))).scalar_one()
            branches = (
                await session.execute(select(func.count()).select_from(Branch))
            ).scalar_one()
            state = await installation_state.get_all(session)
        settings = get_settings()
        mismatch = timezone_mismatch()
        return success_envelope(
            {
                "users": users,
                "branches": branches,
                "setup_complete": state.get("setup_complete") == "1",
                "last_completed_step": state.get("last_completed_step", "none"),
                "backup_key_exported": keystore.backup_key_exported(),
                # The device clock is a fact the shell can show without asking a
                # question: when the device's zone is not the pharmacy's, receipts
                # print in the device's zone and the shell says so, once per session.
                "device_timezone": settings.device_timezone,
                "market_timezone": settings.market_timezone,
                "timezone_mismatch": mismatch is not None,
            }
        )

    @app.post("/api/v1/system/setup-complete", response_model=SetupFinishedOut)
    async def system_setup_complete(
        actor: User = Depends(get_current_user),
        _: None = Depends(require_permission("settings.users")),
    ) -> dict[str, object]:
        """F-010: finishing first-run setup needs the OWNER's session (settings.users =
        super_admin). Anonymous callers get 401: the desktop shell already falls back to
        the OS-level `pharmaos-api setup-complete` CLI when this returns non-2xx.
        The actor is logged and recorded in installation_state."""
        from pharmaos_api.db import unit_of_work
        from pharmaos_api.security import keystore
        from pharmaos_api.services import installation_state

        if not keystore.backup_key_exported():
            # Raised rather than returned as a JSONResponse: a handler that returns a Response
            # bypasses response-model serialization, so the success shape this route declares would
            # be a promise nothing keeps. The envelope and the status code are identical either
            # way - the ApiError handler builds the same body.
            raise ApiError(
                ErrorCode.BACKUP_KEY_EXPORT_REQUIRED,
                409,
                message="Export and store the offline backup key before finishing setup.",
            )

        async with unit_of_work() as session:
            if await installation_state.is_setup_complete(session):
                return success_envelope({"status": "complete", "already_complete": True})
            await installation_state.set_values(
                session,
                {
                    "setup_complete": "1",
                    "last_completed_step": "complete",
                    "setup_completed_by": actor.username,
                    "setup_completed_at": dt.datetime.now(dt.UTC).isoformat(),
                },
            )
        logger.info("first-run setup completed by owner session user=%s", actor.username)
        return success_envelope({"status": "complete", "already_complete": False})

    return app


app = create_app()


def run() -> None:
    """Entry point — binds to 127.0.0.1 only (CLAUDE.md local security rule)."""
    import uvicorn

    from pharmaos_api.config import get_settings

    s = get_settings()
    uvicorn.run("pharmaos_api.main:app", host=s.api_host, port=s.api_port)
