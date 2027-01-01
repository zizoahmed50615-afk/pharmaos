"""Operational CLI.

bootstrap-admin: create the first super_admin user (Phase 0 acceptance:
"clean copy -> docker compose up -> migrate -> super_admin login").

The super_admin ROLE row is upserted here by code (the same code-defined
role the M7 seeder maintains) — never created by hand in the DB.
Credentials come from arguments/environment — never hardcoded (forbidden #4).

backup create / backup restore-drill / backup export-key / backup import-key /
backup restore: operational entry points for the encrypted-backup subsystem.
export-key prints the backup key ONCE for the owner to store OFFLINE — it is
the recovery root; import-key brings it back on a fresh device (never as a
command-line argument — process lists/shell history must not see it); restore
is the safe cluster-level path (staging -> verify -> promote, decision 11).

migrate: apply pending SQL migrations + re-apply code-defined seeds with the
EXACT semantics of packages/db/scripts/apply-migrations.sh (the bash script
stays the CI path; the device has no bash/psql — asyncpg only).

compliance-drain: branch-wide ETA/EDA outbox drain for the scheduled task —
no actor (audit rows carry NULL actor = system, by design) and FAIL-CLOSED in
production when only the local simulator is configured.

Every maintenance command (backup/restore/migrate/catalog-import and the
first-run flow) holds the device-wide maintenance mutex — a 02:00 scheduled
backup can never collide with a manual restore.
 Usage:
    python -m pharmaos_api.cli bootstrap-admin --username <name> --full-name <name>
    (password via PHARMAOS_ADMIN_PASSWORD env var or interactive prompt)
    python -m pharmaos_api.cli backup create [--backup-dir PATH] [--no-cloud]
    python -m pharmaos_api.cli backup restore-drill --file PATH --drill-database-url URL
    python -m pharmaos_api.cli backup export-key
    python -m pharmaos_api.cli backup import-key [--stdin]
    python -m pharmaos_api.cli backup restore --file PATH [--pgdata DIR]
    python -m pharmaos_api.cli migrate [--preflight-only] python -m pharmaos_api.cli health
    python -m pharmaos_api.cli support-diagnostics --startup-stage STAGE
    python -m pharmaos_api.cli compliance-drain
    python -m pharmaos_api.cli eta-provision --client-id <id> --from-stdin
    python -m pharmaos_api.cli eta-provision --check
"""

import argparse
import asyncio
import getpass
import json as _json
import logging
import os
import pathlib
import secrets
import sys
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update

from pharmaos_api.config import session_server_settings
from pharmaos_api.db import unit_of_work
from pharmaos_api.maintenance import MaintenanceBusyError, maintenance_lock
from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password, validate_password_policy
from pharmaos_api.timeutil import pharmacy_today

SUPER_ADMIN_ROLE_CODE = "super_admin"
SUPER_ADMIN_ROLE_NAME_AR = "مالك النظام"

# Exit code for "another maintenance operation is running" — schedulers can
# distinguish it from a real failure (StartWhenAvailable retries later).
MAINTENANCE_BUSY_EXIT = 5
logger = logging.getLogger(__name__)


async def _bootstrap_admin(username: str, full_name: str, password: str) -> int:
    violations = validate_password_policy(password)
    if violations:
        print(f"password policy violations: {', '.join(violations)}", file=sys.stderr)
        return 2

    async with unit_of_work() as session:
        existing_user = (
            await session.execute(
                select(func.count()).select_from(User).where(User.is_deleted.is_(False))
            )
        ).scalar_one()
        if existing_user > 0:
            print(
                "a user already exists on this device - the first-run step is "
                "already done (open PharmaOS and log in).",
                file=sys.stderr,
            )
            return 1

        role = (
            await session.execute(select(Role).where(Role.code == SUPER_ADMIN_ROLE_CODE))
        ).scalar_one_or_none()
        if role is None:
            role = Role(
                code=SUPER_ADMIN_ROLE_CODE, name_ar=SUPER_ADMIN_ROLE_NAME_AR, is_system=True
            )
            session.add(role)
            await session.flush()

        existing = (
            await session.execute(select(User).where(User.username == username))
        ).scalar_one_or_none()
        if existing is not None:
            print(f"user '{username}' already exists — nothing to do.", file=sys.stderr)
            return 1

        # THE FIRST OWNER IS NOT EXEMPT FROM THE PASSWORD GATE. Every other path that hands a
        # password to somebody else sets this - an admin reset sets it (users_admin_service), and
        # deps.get_current_user refuses every route but the change while it is true - and the
        # bootstrap was the one place that skipped it. The consequence of skipping it was that an
        # owner created by the installer could keep the installer's password for the life of the
        # device, with nothing in the product asking them not to. (28 Dec 2026.)
        user = User(
            username=username,
            full_name=full_name,
            password_hash=hash_password(password),
            role_id=role.id,
            password_change_required=True,
        )
        session.add(user)
        await session.commit()
        print(f"super_admin '{username}' created.")
        return 0


def _backup_create(backup_dir: Path, *, cloud: bool) -> int:
    from pharmaos_api.config import get_settings
    from pharmaos_api.services import backup_service

    try:
        result = backup_service.create_backup_job(backup_dir, cloud=cloud)
        print(f"backup created: {backup_dir / str(result['file_name'])}")
        print("checksum sidecar: written")
        if result["secondary_file_name"]:
            print(f"secondary copy: {result['secondary_file_name']}")
        if cloud:
            print(
                "cloud copy: uploaded"
                if result["cloud_uploaded"]
                else "cloud copy: skipped (not configured)"
            )
        from pharmaos_api.security import keystore

        if not keystore.recovery_kit_confirmed():
            print(_kit_copy(RECOVERY_KIT_REMINDER, RECOVERY_KIT_REMINDER_EN), file=sys.stderr)
        if result["pruned_count"]:
            print(
                f"retention: pruned {result['pruned_count']} old backup(s) "
                f"(keeping newest {get_settings().backup_keep_count})"
            )
        return 0
    except Exception as exc:
        logger.exception("Backup job failed (directory=%s)", backup_dir)
        print(f"backup failed: {exc}", file=sys.stderr)
        return 1


def _backup_restore_drill(backup_file: Path, drill_database_url: str) -> int:
    from pharmaos_api.services import backup_service

    counts = backup_service.restore_drill(backup_file, drill_database_url=drill_database_url)
    print(f"restore drill OK: {counts}")
    if counts.get("keys_envelope") == "legacy":
        print(
            "هذه النسخة من الشكل القديم: مفاتيحها داخل الملف نفسه. الاسترجاع نجح، لكن النسخة"
            " ليست محمية بالمفتاح الجديد بعد. شغّل backup rewrap ثم احتفظ بالملف الجديد.",
            file=sys.stderr,
        )
    return 0


def _backup_export_key() -> int:
    from pharmaos_api.security import keystore

    key = keystore.ensure_backup_key().hex()
    keystore.mark_backup_key_exported()
    print(key)
    print(
        "⚠️  Store this backup key OFFLINE (paper/sealed envelope). "
        "Without it, backups cannot be restored after device loss.",
        file=sys.stderr,
    )
    return 0


def _backup_import_key(*, use_stdin: bool) -> int:
    """Import the offline recovery key — NEVER from a command-line argument
    (process lists, shell history and scheduler logs would capture it)."""
    from pharmaos_api.services import backup_service

    key = sys.stdin.read() if use_stdin else getpass.getpass("offline backup key (hex): ")
    try:
        backup_service.import_backup_key(key)
    except ValueError as exc:
        print(f"invalid backup key: {exc}", file=sys.stderr)
        return 2
    print("backup key imported (marked owner-provided) — keep the paper copy safe.")
    return 0


_CONSOLE_UTF8 = True


def _prepare_console() -> bool:
    """Make the console and the two streams able to carry Arabic, and say whether they can.

    Windows gives a process the console's legacy code page, and Python encodes stdout/stderr with
    it; when a character does not fit, stderr substitutes backslash escapes. The result is that the
    one sentence telling a pharmacist to print their recovery key arrives as a run of backslash-u
    escapes rather than as Arabic - a remedy that cannot be read. That is every Arabic string the
    CLI emits, not one message, so the fix belongs here rather than in the message.

    Best effort by design: an old console may refuse the code page, a redirected stream may
    refuse reconfiguration, and a device with neither must still run every command. The return
    value tells the caller whether Arabic will survive, and only the recovery-kit copy falls back
    to English.
    """
    global _CONSOLE_UTF8
    ok = True
    if os.name == "nt":
        try:
            import ctypes

            # WINDLL IS A WINDOWS-ONLY NAME, AND THE TYPE CHECKER READS BOTH PLATFORMS. The runtime
            # guard above is right and stays: this block never runs on linux. But mypy is asked to
            # check the tree for win32 as well as for the host, and on the host's stubs that name
            # does not exist - so the gate reported a platform delta on a line that cannot execute
            # there, and a budget lowered to the linux number would have written that defect into
            # the file the Windows side reads. `getattr` names it the same way on both
            # platforms and changes nothing at runtime on Windows: 65001 is UTF-8, and a zero return
            # means the console refused it.
            windll = getattr(ctypes, "windll", None)
            if windll is None or windll.kernel32.SetConsoleOutputCP(65001) == 0:
                ok = False
        except Exception:
            ok = False
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            ok = False
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except Exception:
            ok = False
    _CONSOLE_UTF8 = ok
    return ok


def _kit_copy(arabic: str, english: str) -> str:
    """The Arabic sentence when the console can carry it, the English floor when it cannot."""
    return arabic if _CONSOLE_UTF8 else english


RECOVERY_KIT_WARNING = (
    "احتفظ بهذه الورقة في مكان آمن. إذا فُقدت، لا يمكن استعادة النسخ الاحتياطية على جهاز جديد:"
    " المفتاح الذي يفتح مفاتيح النسخة موجود على هذه الورقة فقط."
)
RECOVERY_KIT_REMINDER = (
    "تنبيه: نسخك الاحتياطية محمية بمفتاح استعادة لم تؤكد بعد أنك تحتفظ به."
    " اطبعه بـ backup export-recovery-kit ثم أكّد بـ backup confirm-recovery-kit."
)

# THE SAME TWO SENTENCES IN ENGLISH, USED ONLY WHEN THE CONSOLE CANNOT SHOW ARABIC. A pharmacy
# operator on a legacy console was being shown "\u062a\u0646\u0628\u064a\u0647: ..." instead of
# their own language, because Python's stderr falls back to backslashreplace when the encoding
# cannot carry the characters (seen in installer drill run 52745291855). The layer is fixed first -
# see _prepare_console - and these are the floor under it, never the design: the product is
# Arabic-first and an operator should not be handed English because the console is old.
RECOVERY_KIT_WARNING_EN = (
    "Keep this sheet somewhere safe. If it is lost, backups cannot be restored on a new device: "
    "the key that opens the archive's keys exists only on this sheet."
)
RECOVERY_KIT_REMINDER_EN = (
    "Reminder: your backups are protected by a recovery key you have not yet confirmed you hold. "
    "Print it with: backup export-recovery-kit  then confirm with: backup confirm-recovery-kit"
)


def _backup_export_recovery_kit() -> int:
    """Print the recovery kit ONCE for the pharmacy to keep on paper.

    The recovery key is a second secret, not the backup key: the archive holds
    the key bundle wrapped under it, so the file plus the device that made it is
    no longer enough to read an encrypted column. Losing this printout loses the
    ability to restore on a new device, which is why the warning is part of the
    output rather than documentation.
    """
    from pharmaos_api.security import keystore
    from pharmaos_api.security.keystore import KeystoreUnavailableError

    # This command is the remedy the backup reminder names, so when it cannot run it has to SAY why
    # in one line rather than print a traceback. The refusal that can still happen here is a device
    # with a cluster and no recovery key (provisioned before the key was created at device-init, or
    # a wiped keystore): the message then names the true remedies - the device keys or an encrypted
    # backup - and deliberately does not send the operator back to this command.
    try:
        key = keystore.ensure_recovery_key().hex()
    except KeystoreUnavailableError as exc:
        print(f"cannot print a recovery kit: {exc}", file=sys.stderr)
        return 1
    print(key)
    print(_kit_copy(RECOVERY_KIT_WARNING, RECOVERY_KIT_WARNING_EN), file=sys.stderr)
    print(
        "After printing: backup confirm-recovery-kit (the reminder stops only when you say so).",
        file=sys.stderr,
    )
    return 0


def _backup_import_recovery_kit(*, use_stdin: bool) -> int:
    """Bring the recovery key onto a new device — never as a command argument."""
    from pharmaos_api.security import keystore

    key_hex = sys.stdin.read().strip() if use_stdin else getpass.getpass("recovery key (hex): ")
    try:
        keystore.set_recovery_key(bytes.fromhex(key_hex.strip().lower()))
    except ValueError:
        print("invalid recovery key: it must be 64 hex characters (32 bytes)", file=sys.stderr)
        return 2
    print("recovery key imported — this device can now open its archives' key bundle.")
    return 0


def _backup_confirm_recovery_kit() -> int:
    from pharmaos_api.security import keystore

    keystore.mark_recovery_kit_confirmed()
    print("recorded: the recovery kit is printed and stored offline.")
    return 0


def _backup_rewrap(backup_file: Path) -> int:
    """Re-seal an older archive's keys under the recovery key.

    Says plainly that the original file is still there and still in the old
    shape - opening an old backup is not the same as securing it.
    """
    from pharmaos_api.services import backup_service

    try:
        new_file = backup_service.rewrap_archive(backup_file)
    except backup_service.BackupError as exc:
        print(f"rewrap refused: {exc}", file=sys.stderr)
        return 1
    print(f"rewrapped: {new_file}")
    print(
        f"the original is untouched and still legacy-shaped: {backup_file.name}. "
        "Verify the new file, then remove the old one yourself — "
        "this command does not delete restore points.",
        file=sys.stderr,
    )
    return 0


def _backup_import_keys(backup_file: Path) -> int:
    """Import ONLY the clock HMAC key from a backup (P4 §M2).

    Refuses when a key already exists, touches no DB and no other secret.
    Full `restore` REPLACES secrets on promotion; `import-keys` is the
    surgical complement for a device whose DB is fine but key is lost.
    """
    from pharmaos_api.services import backup_service

    try:
        members = backup_service.decrypt_backup(backup_file)
        keys = backup_service.parse_keys_bundle(members, require_db_password=False)
        backup_service.import_clock_key_only(keys)
    except Exception as exc:
        print(f"import-keys failed: {exc}", file=sys.stderr)
        return 1
    print("clock HMAC key imported — no other secret touched, no DB touched.")
    return 0


def _backup_restore(backup_file: Path, pgdata: Path, live_port: int, staging_port: int) -> int:
    """Safe cluster-level restore: staging -> verify -> promote (decision 11).
    Any failure rolls the device back to exactly its pre-restore state."""
    from pharmaos_api.services import backup_service

    try:
        report = backup_service.restore_to_cluster(
            backup_file,
            pgdata_dir=pgdata,
            live_port=live_port,
            staging_port=staging_port,
        )
    except Exception as exc:
        print(f"restore failed: {exc}", file=sys.stderr)
        return 1
    print("restore promoted and verified:")
    print(_json.dumps(report, indent=2, default=str))
    return 0


def _encoding_refusal(dsn: str) -> str | None:
    """The reason this database cannot be migrated, or None if it can.

       WHY THIS EXISTS, and why it sits at the top of migrate rather than at the migration that
       noticed. 20261210001200_arabic_search_variants converts text between encodings, and on a
       cluster whose database is not UTF8 it fails with "conversion between UTF8 and SQL_ASCII is
       not supported" - after 72 migrations have already been applied. The documented docker path
       is UTF8 and never meets this; a pharmacy restoring onto a hand-built cluster meets a
       half-migrated database and a message about a conversion, which is an incident rather than a
       message. A precondition that fails at step zero is a sentence somebody can act on.
    Two queries, and it writes nothing.
    """
    import asyncio

    import asyncpg

    async def _probe(target: str) -> tuple[str, str]:
        conn = await asyncpg.connect(target, server_settings=session_server_settings())
        try:
            server = str(await conn.fetchval("SHOW server_encoding"))
            database = str(
                await conn.fetchval(
                    "SELECT pg_encoding_to_char(encoding) FROM pg_database "
                    "WHERE datname = current_database()"
                )
            )
            return server, database
        finally:
            await conn.close()

    inherited = ""
    try:
        server, database = asyncio.run(_probe(dsn))
    except Exception:  # noqa: BLE001 - a database that is not there yet is not this check's failure
        # The runner creates the database, and a created database inherits the cluster's
        # encoding - so ask the cluster through the maintenance database instead.
        parts = dsn.rsplit("/", 1)
        maintenance = parts[0] + "/postgres" if len(parts) == 2 else dsn
        try:
            server, _ = asyncio.run(_probe(maintenance))
        except Exception:  # noqa: BLE001 - cannot tell, so do not pretend to
            return None
        database = server
        inherited = " (the database does not exist yet and will inherit the cluster's encoding)"

    if server.upper().replace("-", "") == "UTF8" and database.upper().replace("-", "") == "UTF8":
        return None
    return (
        "migrate refused before applying anything: this database must be UTF8 and it is "
        f"server_encoding={server}, database_encoding={database}{inherited}. Arabic search, the "
        "receipt text and the catalogue all assume UTF8, and a non-UTF8 database fails part-way "
        "through the migrations rather than at the start. Create it with: "
        "CREATE DATABASE pharmaos WITH ENCODING 'UTF8' TEMPLATE template0; on a cluster "
        "initialised with --encoding=UTF8, then run migrate again."
    )


def _migrate(
    database_url: str | None,
    migrations_dir: str | None,
    seeds_dir: str | None,
    preflight_only: bool = False,
) -> int:
    """Device migration path (decision 7) — bash-script semantics, asyncpg.

    Wave 1 §3: the upgrade gate runs first. A database that already has a
    schema takes a mandatory encrypted backup before the first migration
    statement; a failed backup aborts the upgrade (exit 4) instead of leaving a
    half-upgraded pharmacy. `--preflight-only` prints the plan and changes
    nothing — that is what the installer and a support call use.

    Exit 6: the database is not UTF8, refused before anything was applied. The
    migrations convert text between encodings from 20261210001200 onward, so a
    non-UTF8 database used to fail part-way through with a message about a
    conversion; the check is at the top now, and it names the encoding it found.
    """
    from pharmaos_api.config import get_settings
    from pharmaos_api.migrations_runner import (
        MigrationError,
        _load_migrations,
        default_migrations_dir,
        run_migrations,
    )
    from pharmaos_api.services import backup_service, upgrade_gate
    from pharmaos_api.utils_async import run_coro_sync

    settings = get_settings()
    # Migrations run as the database OWNER, never as the serving role: on a fresh
    # device the application role does not exist yet (role provisioning happens
    # inside this run) and the app database itself is created here, which the
    # app role may not do. The serving role is what the API uses afterwards.
    dsn = database_url or settings.owner_database_url
    # THE ENCODING PRECONDITION, BEFORE ANYTHING IS WRITTEN. See _encoding_refusal.
    refusal = _encoding_refusal(dsn)
    if refusal is not None:
        print(refusal, file=sys.stderr)
        return 6
    resolved_migrations_dir = Path(migrations_dir) if migrations_dir else default_migrations_dir()
    migrations = _load_migrations(resolved_migrations_dir)
    backup_dir = backup_service.default_backup_dir()
    preflight = run_coro_sync(
        upgrade_gate.preflight(
            dsn,
            migrations=migrations,
            backup_dir=backup_dir,
            min_free_bytes=int(settings.disk_free_min_bytes),
        )
    )
    if preflight_only:
        print(_json.dumps(preflight, indent=2, default=str))
        return 0

    try:
        # `main()` already holds the device-wide maintenance lock for migrate.
        upgrade_state = upgrade_gate.ensure_pre_migration_backup(
            backup_dir=backup_dir,
            report=preflight,
            lock_held=True,
            # As the OWNER, the same role the migrations run as. The dump has to
            # read every schema; the serving role cannot by design, and a gate that
            # dumps as the serving role blocks the migration that would grant it.
            database_url=dsn,
        )
    except upgrade_gate.UpgradeBlockedError as exc:
        print(f"migrate blocked before applying anything: {exc}", file=sys.stderr)
        return 4

    try:
        report = run_migrations(
            dsn,
            migrations_dir=resolved_migrations_dir,
            seeds_dir=Path(seeds_dir) if seeds_dir else None,
        )
    except MigrationError as exc:
        print(f"migrate failed: {exc}", file=sys.stderr)
        if upgrade_state is not None:
            print(
                "the pre-upgrade backup recorded in "
                f"{backup_dir / upgrade_gate.UPGRADE_STATE_FILENAME} is the rollback point "
                f"({upgrade_state.get('backup_file')})",
                file=sys.stderr,
            )
        return 1
    print(
        _json.dumps(
            {
                "applied": report["applied"],
                "skipped": len(report["skipped"]),  # type: ignore[arg-type]
                "ledger_mismatches": report.get("ledger_mismatches", 0),
                "seeds": report["seeds"],
                "pre_upgrade_backup": (
                    upgrade_state.get("backup_file") if upgrade_state is not None else None
                ),
            },
            indent=2,
        )
    )
    return 0


async def _health_report() -> int:
    """Print the operational health report (same payload as the dashboard)."""
    from pharmaos_api.db import unit_of_work
    from pharmaos_api.services import operational_health

    async with unit_of_work() as session:
        report = await operational_health.build_report(session)
    print(_json.dumps(report, indent=2, default=str))
    return 0


async def _compliance_drain() -> int:
    """Branch-wide ETA/EDA outbox drain (decisions 8): every active branch,
    actor=None (audit actor_user_id NULL = system, by design), fail-closed in
    production when only the local simulator is configured. Designed for the
    15-minute scheduled task — no interactive context, no branch argument."""
    from pharmaos_api.models import Branch
    from pharmaos_api.services.compliance import ereceipt_service, tt_service

    out: dict[str, object] = {}
    async with unit_of_work() as session:
        branches = (
            (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))))
            .scalars()
            .all()
        )
        for branch in branches:
            out[str(branch.id)] = {
                "ereceipts": await ereceipt_service.drain(session, branch_id=branch.id),
                # The verdict for what was just submitted arrives from Get Receipt Details, not
                # from the submission. Polling in the same pass means the scheduled task is the
                # only thing an operator has to keep running: submit, then ask what was decided.
                "ereceipt_verdicts": await ereceipt_service.poll_validation(
                    session, branch_id=branch.id
                ),
                "tt_events": await tt_service.drain(session, branch_id=branch.id),
            }
    print(_json.dumps({"branches": out}, indent=2, default=str))
    return 0


def _device_serial_report(expect: str | None) -> dict[str, object]:
    """The serial this device would put in ETA's chain, so it can be compared with what ETA has.

    ETA's seller.deviceSerialNumber is the installation's hardware fingerprint, not a value anyone
    types. If ETA registered a different serial for this POS, the first submission is refused and
    the refusal looks like a credential problem, which is the confusing error this report exists to
    prevent. Nothing secret is involved: it is this machine's own identity.

    Two values are reported because they answer different questions. runtime_hwid is what a running
    app would send; it is only populated once the process has computed its licence state, so in a
    fresh CLI process it is usually None. machine_hwid is computed here and now from the same
    sources, and it is what the runtime state was built from at activation.
    """
    from pharmaos_api.licensing import hwid as hwid_module
    from pharmaos_api.services.compliance import ereceipt_service, eta_provisioning

    runtime_hwid = ereceipt_service.installation_device_id()
    machine_hwid: str | None = None
    machine_error: str | None = None
    try:
        machine_hwid = hwid_module.compute_hwid()
    except Exception as exc:  # collection can fail on odd hardware; report it, do not traceback
        machine_error = f"{type(exc).__name__}: {exc}"
    if runtime_hwid:
        would_send: str | None = runtime_hwid
        source = "runtime licence state: what a running app sends"
        fell_back = False
    elif machine_hwid:
        # A fresh CLI process has not computed the licence state, so this is the same fingerprint
        # from the same sources, computed now. It is reported AS a fallback: an operator comparing
        # a serial must know which value they are comparing, not just that one was printed.
        would_send = machine_hwid
        source = (
            "computed now by hwid.compute_hwid(); this process has no runtime licence state, so "
            "the value a running app would send was not read from one"
        )
        fell_back = True
    else:
        would_send = None
        source = "unavailable"
        fell_back = False
    report: dict[str, object] = {
        "would_send": would_send,
        "would_send_source": source,
        "fell_back_to_computed": fell_back,
        "runtime_hwid": runtime_hwid,
        "machine_hwid": machine_hwid,
        "source": "the licence hardware fingerprint (license_runtime hwid / hwid.compute_hwid)",
        "compare_with": "the deviceSerialNumber ETA registered for this POS",
    }
    if machine_error:
        report["machine_hwid_error"] = machine_error
    comparison = eta_provisioning.serial_comparison(
        str(report["would_send"]) if report["would_send"] else None, expect
    )
    report.update(comparison)
    return report


async def _eta_provision(
    *,
    client_id: str | None,
    from_stdin: bool,
    prompt: bool,
    check_only: bool,
    write_env: bool,
    expect_device_serial: str | None = None,
) -> int:
    """Put the ETA credentials where the adapter reads them, and report the whole checklist.

    The two secrets go into the OS keystore (ETA_CLIENT_SECRET, ETA_PRESHARED_KEY) and are never
    printed, never passed as command-line arguments and never written to .env. The client id and
    the POS header values are non-secret configuration: they live in the device .env, and this
    command names the ones that are missing (with --write-env it writes the client id itself).

    It also reports the seller block per branch, because that is the other half of "enrolled":
    credentials without a branch code, an activity code and a split address produce a receipt the
    authority rejects, and the pharmacy should learn that here rather than at the first sale.
    """
    from pharmaos_api.config import get_settings, runtime_env_file
    from pharmaos_api.security import keystore
    from pharmaos_api.services.compliance import eta_adapter, eta_provisioning

    settings = get_settings()
    out: dict[str, object] = {}
    problems: list[str] = []
    written: list[str] = []

    # First, and outside every try: the serial question is the one that turns a live submission
    # into a confusing credential error, and it needs no database to answer.
    serial_report = _device_serial_report(expect_device_serial)
    out["device_serial"] = serial_report
    if not serial_report.get("would_send"):
        problems.append(
            "device serial: neither the runtime nor a fresh computation produced one, so the "
            "receipt chain has no deviceSerialNumber (usually an activation problem)"
        )
    if serial_report.get("matches") is False:
        problems.append(
            "device serial does not match the serial given for ETA: ETA would refuse the receipt"
        )

    if not check_only:
        if from_stdin:
            raw = sys.stdin.read().strip()
            try:
                payload = _json.loads(raw) if raw else {}
            except ValueError as exc:
                print(f"stdin is not JSON: {exc}", file=sys.stderr)
                return 2
        elif prompt:
            payload = {
                "client_secret": getpass.getpass("ETA client secret: "),
                "pre_shared_key": getpass.getpass("ETA pre-shared key: "),
            }
        else:
            print(
                "nothing to write: pass --from-stdin (a JSON object on stdin) or --prompt, or "
                "--check to only report what is already set",
                file=sys.stderr,
            )
            return 2
        provided, input_problems = eta_provisioning.parse_secret_input(payload)
        if input_problems:
            out["input_problems"] = input_problems
            problems += input_problems
        if provided:
            written, write_problems = eta_provisioning.write_secrets(
                provided, set_secret=keystore.set_secret, read_secret=keystore.get_secret
            )
            out["written"] = written
            problems += write_problems

    report = eta_provisioning.checklist(settings, read_secret=keystore.get_secret)
    problems += list(report["missing"])
    out.update(report)

    # The client id is non-secret, so it belongs in the device .env. Writing it here is opt-in:
    # the .env is the installer's file and a command should not edit it behind the operator.
    if client_id:
        current = str(getattr(settings, "eta_client_id", None) or "").strip()
        if current != client_id:
            env_line = f"ETA_CLIENT_ID={client_id}"
            if write_env:
                path = runtime_env_file()
                try:
                    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
                    kept = [line for line in lines if not line.strip().startswith("ETA_CLIENT_ID=")]
                    kept.append(env_line)
                    path.write_text("\n".join(kept) + "\n", encoding="utf-8")
                    out["env_file"] = {
                        "path": str(path),
                        "wrote": "ETA_CLIENT_ID",
                        "note": "restart the API for the new value to be read",
                    }
                    out["settings"]["eta_client_id"] = {"set": True, "env": "ETA_CLIENT_ID"}
                    problems = [
                        item for item in problems if not item.startswith("setting eta_client_id ")
                    ]
                except OSError as exc:
                    out["env_file"] = {"path": str(path), "error": str(exc)}
                    problems.append(f"could not write {path}: {exc}")
            else:
                out["env_file"] = {"would_write": env_line}
                problems.append("setting eta_client_id (env ETA_CLIENT_ID) is not set")

    # --- the seller block, per branch ---------------------------------------
    try:
        from pharmaos_api.models import Branch, EReceiptQueue
        from pharmaos_api.models.settings import Settings as BranchSettings
        from pharmaos_api.services.compliance import ereceipt_service

        device_serial = ereceipt_service.installation_device_id()
        seller: dict[str, object] = {}
        async with unit_of_work() as session:
            if written:
                # New credentials mean the fault schedule is about the OLD ones: clear it so the
                # next drain tries again immediately instead of waiting out the longest interval.
                cleared = await session.execute(
                    update(EReceiptQueue)
                    .where(EReceiptQueue.next_attempt_at.is_not(None))
                    .values(config_fault_attempts=0, next_attempt_at=None)
                )
                out["backoff_cleared"] = int(cleared.rowcount or 0)
            else:
                waiting = (
                    await session.execute(
                        select(func.count())
                        .select_from(EReceiptQueue)
                        .where(EReceiptQueue.next_attempt_at.is_not(None))
                    )
                ).scalar_one()
                out["rows_waiting_on_credentials"] = int(waiting or 0)
            rows = (
                await session.execute(
                    select(BranchSettings, Branch.name)
                    .join(Branch, Branch.id == BranchSettings.branch_id)
                    .where(
                        BranchSettings.is_deleted.is_(False),
                        Branch.is_deleted.is_(False),
                    )
                )
            ).all()
            for row, branch_name in rows:
                missing = eta_adapter.seller_block_missing(row, device_serial=device_serial)
                seller[str(branch_name)] = {"complete": not missing, "missing": missing}
                problems += [f"seller block, branch {branch_name}: {item}" for item in missing]
        out["seller_block"] = seller or {"note": "no branch settings row yet"}
        if not seller:
            problems.append("no branch settings row: the seller block has nothing to read")
    except Exception as exc:  # the database may not be up yet; report it, do not traceback
        out["seller_block"] = {"error": f"could not read branch settings: {exc}"}
        problems.append(f"could not read branch settings: {exc}")

    out["complete"] = not problems
    out["problems"] = problems
    print(_json.dumps(out, indent=2, ensure_ascii=False, default=str))
    return 0 if not problems else 2


async def _bootstrap_branch(name: str) -> int:
    """Create the first branch (country/currency from settings — EG/EGP default)."""
    from pharmaos_api.config import get_settings
    from pharmaos_api.models import Branch

    s = get_settings()
    async with unit_of_work() as session:
        existing = (
            (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))))
            .scalars()
            .first()
        )
        if existing is not None:
            print(f"branch already exists: {existing.name} ({existing.id})", file=sys.stderr)
            return 1
        branch = Branch(name=name, country_code=s.country_code, currency_code=s.default_currency)
        session.add(branch)
        await session.commit()
        print(f"branch created: {branch.id}")
        return 0


async def _ddi_review_status() -> int:
    """Print the active DDI dataset record and whether its review is attested."""
    from pharmaos_api.services import ddi_service

    async with unit_of_work() as session:
        state = await ddi_service.get_active_dataset_review(session)
    if state is None:
        print("no active DDI dataset record", file=sys.stderr)
        return 1
    for key, value in state.items():
        print(f"{key}: {value}")
    if state["release_status"] == "CLINICALLY_APPROVED" and (
        state["review_attestation"] != "attested"
    ):
        print(
            "WARNING: release_status claims CLINICALLY_APPROVED but no review is attested "
            "(no recorded evidence). Run ddi-attest-review after a real clinical review.",
            file=sys.stderr,
        )
    return 0


async def _ddi_attest_review(
    username: str, password: str, dataset_version: str, evidence: str
) -> int:
    """A pharmacist / owner records that THEY reviewed `dataset_version`.

    Re-authenticates with the person's own password (a shell on the device is not
    enough) and requires an evidence reference. Never run on someone's behalf."""
    from pharmaos_api.errors import ApiError
    from pharmaos_api.security.passwords import verify_password
    from pharmaos_api.services import ddi_service

    async with unit_of_work() as session:
        actor = (
            await session.execute(
                select(User).where(User.username == username, User.is_deleted.is_(False))
            )
        ).scalar_one_or_none()
        if (
            actor is None
            or not actor.is_active
            or not verify_password(actor.password_hash, password)
        ):
            print("authentication failed", file=sys.stderr)
            return 1
        try:
            state = await ddi_service.attest_dataset_review(
                session, actor=actor, dataset_version=dataset_version, evidence_ref=evidence
            )
        except ApiError as exc:
            print(f"refused: {exc.code} {exc.message}", file=sys.stderr)
            return 1
    print(f"attested: {state.get('dataset_version')} by {username}")
    return 0


async def _skeleton_demo_data() -> int:
    """Walking-skeleton demo data: one medication (box/strip/tablet + barcode + batch).

    Exists so the M12 hardware test (scan -> sale -> print) can run on a fresh
    device BEFORE Phase 1 catalog seeding. Idempotent by barcode.
    """
    import datetime as dt
    from decimal import Decimal

    from pharmaos_api.models import (
        Branch,
        Medication,
        MedicationBarcode,
        MedicationBatch,
    )
    from pharmaos_api.models.catalog import MedicationPackaging as Packaging

    demo_barcode = "6224000000017"
    async with unit_of_work() as session:
        branch = (
            (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))))
            .scalars()
            .first()
        )
        if branch is None:
            print("no branch — run bootstrap-branch first.", file=sys.stderr)
            return 1
        exists = (
            await session.execute(
                select(MedicationBarcode).where(MedicationBarcode.barcode == demo_barcode)
            )
        ).scalar_one_or_none()
        if exists is not None:
            print("demo data already present.", file=sys.stderr)
            return 1

        from sqlalchemy import text as sql_text

        from pharmaos_api.models.base import Base  # noqa: F401  (explicit models below)

        unit_ids: dict[str, str] = {}
        for name_ar in ("علبة", "شريط", "قرص"):
            row = (
                await session.execute(
                    sql_text(
                        "INSERT INTO units (name_ar) VALUES (:n) "
                        "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                    ).bindparams(n=name_ar)
                )
            ).scalar_one()
            unit_ids[name_ar] = str(row)

        med = Medication(trade_name="Panadol Demo 500mg", trade_name_ar="بنادول تجريبي ٥٠٠")
        session.add(med)
        await session.flush()

        levels = [
            Packaging(
                medication_id=med.id,
                level=1,
                unit_id=unit_ids["علبة"],
                name_ar="علبة",
                qty_in_parent=None,
                selling_price=Decimal("90.00"),
            ),
            Packaging(
                medication_id=med.id,
                level=2,
                unit_id=unit_ids["شريط"],
                name_ar="شريط",
                qty_in_parent=Decimal(3),
                selling_price=Decimal("30.00"),
                is_default_sale=True,
            ),
            Packaging(
                medication_id=med.id,
                level=3,
                unit_id=unit_ids["قرص"],
                name_ar="قرص",
                qty_in_parent=Decimal(10),
                selling_price=Decimal("3.50"),
            ),
        ]
        session.add_all(levels)
        await session.flush()

        session.add(MedicationBarcode(medication_id=med.id, barcode=demo_barcode, is_primary=True))
        session.add(
            MedicationBatch(
                branch_id=branch.id,
                medication_id=med.id,
                batch_number="DEMO-001",
                expiry_date=pharmacy_today() + dt.timedelta(days=365),
                quantity=Decimal(300),
                purchase_price=Decimal("2.00"),
            )
        )
        await session.commit()
        print(f"demo medication ready — barcode: {demo_barcode} (300 tablets in stock)")
        return 0


async def _skeleton_sale(barcode: str, qty: str, print_host: str | None, out_file: str) -> int:
    """The M12 vertical slice: scan -> sale (FEFO, atomic) -> ESC/POS receipt."""
    from decimal import Decimal

    from sqlalchemy import select as sa_select

    from pharmaos_api.models import Branch, User
    from pharmaos_api.printing.escpos import build_receipt, send_raw
    from pharmaos_api.services import receipt_service, sales_service

    async with unit_of_work() as session:
        branch = (
            (await session.execute(sa_select(Branch).where(Branch.is_deleted.is_(False))))
            .scalars()
            .first()
        )
        cashier = (
            (await session.execute(sa_select(User).where(User.is_deleted.is_(False))))
            .scalars()
            .first()
        )
        if branch is None or cashier is None:
            print(
                "need a branch and a user — run bootstrap-branch / bootstrap-admin.",
                file=sys.stderr,
            )
            return 1

        invoice = await sales_service.create_sale(
            session,
            branch_id=branch.id,
            lines=[sales_service.SaleLine(barcode=barcode, quantity=Decimal(qty))],
            cashier=cashier,
        )
        receipt = await receipt_service.load_invoice_receipt(session, invoice.id)
        payload = build_receipt(
            receipt_service.to_receipt_data(receipt),
            open_drawer=receipt.has_cash_payment,
        )
        summary = f"total {invoice.total} {invoice.currency_code}"
        print(f"sale completed: {invoice.invoice_number} — {summary}")
        if print_host:
            send_raw(payload, host=print_host)
            print(f"receipt sent to printer at {print_host}:9100 (drawer pulse included)")
        else:
            # One-shot CLI write; blocking I/O is fine here (no event-loop traffic).
            with open(out_file, "wb") as fh:  # noqa: ASYNC230
                fh.write(payload)
            print(f"no printer host given — ESC/POS bytes written to {out_file}")
        return 0


async def _catalog_seed(file_path: str, price_source: str, update_prices: bool) -> int:
    """P1-M6: seed/import the catalog from CSV (CC0 dataset) or XLSX (staff template).
    --update-prices: the same file also refreshes existing items' level-1 prices
    (old -> new recorded in price history) — the monthly price-list path."""
    from pharmaos_api.services.seed_service import seed_catalog

    async with unit_of_work() as session:
        report = await seed_catalog(
            session,
            file_path=Path(file_path),
            price_source=price_source,
            update_prices=update_prices,
        )
    print(_json.dumps(report.as_dict(), ensure_ascii=False, indent=1))
    return 0 if not report.errors else 3


async def _catalog_workbook(
    file_path: str | None,
    *,
    dry_run: bool,
    limit: int | None,
    offset: int,
    report_path: str | None,
    purge_demo: bool,
) -> int:
    """WAVE 3 slice 2: import the pharmacy's workbook as catalog, or purge demo stock.

    --dry-run runs every stage for real and rolls back, so the counts are the counts
    the real import would produce.
    """
    import json as _json

    from pharmaos_api.catalog_workbook_import import import_workbook, purge_demo_stock
    from pharmaos_api.models import User

    async with unit_of_work() as session:
        actor = (
            await session.execute(
                select(User)
                .where(User.is_deleted.is_(False))
                .order_by(User.created_at, User.id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if actor is None:
            print("no user exists yet: create the first admin before importing")
            return 5

        if purge_demo:
            removed = await purge_demo_stock(session, actor=actor)
            print(_json.dumps({"demo_stock_removed": removed}, ensure_ascii=False))
            return 0

        if file_path is None:
            print("--file is required unless --purge-demo is given")
            return 2
        counts = await import_workbook(
            session, actor=actor, path=file_path, dry_run=dry_run, limit=limit, offset=offset
        )
    payload = counts.as_dict()
    payload["dry_run"] = dry_run
    text_out = _json.dumps(payload, ensure_ascii=False, indent=1)
    print(text_out)
    if report_path:
        with open(report_path, "w", encoding="utf-8") as handle:  # noqa: ASYNC230
            handle.write(text_out)
    return 0


async def _import_reverse(job_id: str, *, reason: str, actor_username: str) -> int:
    """Undo an import whose stock has not moved, with a reason and a name.

    THE PRODUCT'S RULE, NOT THE CLI'S: an import that is wrong and untouched is a typo, and it
    can go back out. An import that is wrong and has been sold from is a different fact about the
    business - the stock has moved - and the service refuses it with that sentence, pointing at the
    stocktake
    path. This command adds no permission to that decision; it is a shell around it for the case the
    wizard cannot serve, which is a pharmacy on the phone with support.

    Exit codes: 0 reversed, 2 bad arguments, 4 no such job, 5 no such user, 6 refused (already
    reversed, nothing to reverse, or the stock has moved).
    """
    import json as _json
    import uuid as _uuid

    from pharmaos_api.errors import ApiError
    from pharmaos_api.models import User
    from pharmaos_api.services import catalog_import_jobs

    try:
        job_uuid = _uuid.UUID(job_id)
    except ValueError:
        print(f"not a job id: {job_id}")
        return 2
    if not reason.strip():
        print("--reason is required: it is the only thing that explains the missing stock")
        return 2

    async with unit_of_work() as session:
        job = await catalog_import_jobs.get(session, job_uuid, for_update=True)
        if job is None:
            print(f"no import job with id {job_id}")
            return 4
        actor = (
            await session.execute(
                select(User).where(User.username == actor_username, User.is_deleted.is_(False))
            )
        ).scalar_one_or_none()
        if actor is None:
            print(f"no user named {actor_username}")
            return 5
        try:
            result = await catalog_import_jobs.reverse_import(
                session, actor=actor, job=job, reason=reason
            )
        except ApiError as exc:
            print(exc.message if hasattr(exc, "message") else str(exc))
            return 6
        print(_json.dumps(result, ensure_ascii=False, indent=2))
        return 0


async def _import_reconcile(
    job_id: str,
    *,
    theirs_path: str | None = None,
    sign_off: bool = False,
    actor_username: str | None = None,
) -> int:
    """Compare one import's totals against the pharmacy's own figures.

    THIS COMMAND EXISTS BECAUSE THE ROUTER THAT USED TO DO IT WAS RETIRED, not because the work
    stopped being needed. `POST /api/v1/catalog/import` is the pharmacy's path now, and the staged
    workbook-import job surface (list, retry, recover, reconciliation) went with it - but
    `pilot_import` still records a switch-day sign-off on the job, and `import-cutover` still
    creates one, so a support engineer needs a way to read and sign that comparison without an
    HTTP endpoint. Same functions, same payload; the shell is a terminal instead of a route.

    Without `--sign-off` it prints the comparison and writes nothing. With it, the figures file is
    recorded against the job's current snapshot revision, and a stale or incomplete snapshot is
    refused rather than signed.

    Exit codes: 0 printed or signed, 2 bad arguments or figures file, 3 refused (incomplete or
    stale snapshot), 4 no such job, 5 no such user.
    """
    import json as _json
    import uuid as _uuid

    from pharmaos_api.models import User
    from pharmaos_api.services import catalog_import_jobs, pilot_import

    try:
        job_uuid = _uuid.UUID(job_id)
    except ValueError:
        print(f"not a job id: {job_id}")
        return 2

    figures: dict[str, object] = {}
    if theirs_path is not None:
        # noqa: ASYNC240 - blocking read is the CLI's job here, and it happens before any
        # database work starts (the same rule _pharmacy_export follows).
        raw = pathlib.Path(theirs_path).read_text(encoding="utf-8")  # noqa: ASYNC240
        loaded = _json.loads(raw)
        if not isinstance(loaded, dict):
            print("the figures file must be a JSON object of key -> decimal string")
            return 2
        figures = loaded

    if sign_off and not actor_username:
        # A sign-off names a person. Defaulting to whoever happens to be first in the users table
        # would put a name on a reconciliation they never saw.
        print("--sign-off needs --actor: the sign-off records who compared the figures")
        return 2

    async with unit_of_work() as session:
        job = await catalog_import_jobs.get(session, job_uuid, for_update=sign_off)
        if job is None:
            print(f"no import job with id {job_id}")
            return 4

        if not sign_off:
            view = pilot_import.reconciliation_view(job, figures=figures or None)
            print(_json.dumps(view, ensure_ascii=False, indent=2))
            return 0

        actor = (
            await session.execute(
                select(User).where(User.username == actor_username, User.is_deleted.is_(False))
            )
        ).scalar_one_or_none()
        if actor is None:
            print(f"no user named {actor_username}")
            return 5

        revision, missing, _ = pilot_import.reconciliation_snapshot(job)
        try:
            await pilot_import.record_sign_off(
                session,
                job=job,
                actor=actor,
                their_figures=figures,
                snapshot_revision=revision,
                acknowledged_unanswered=[],
            )
        except pilot_import.ReconciliationIncompleteError as exc:
            print(
                _json.dumps(
                    {"reason": exc.reason, "categories": list(exc.keys), "lines": exc.lines},
                    ensure_ascii=False,
                )
            )
            return 3
        print(_json.dumps(pilot_import.reconciliation_view(job), ensure_ascii=False, indent=2))
        return 0


def _cutover_maps_command(args: Any) -> int:
    """--list-maps / --draft-map: the map commands that touch no database.

    They are here rather than behind a second subcommand because a map is only
    ever needed while standing in front of an export file, and an operator holding
    one should not have to learn a second command name for it.
    """
    from pharmaos_api.services import cutover_maps

    if args.list_maps:
        for slug, name, origin in cutover_maps.available_maps():
            print(f"{slug:<24} {origin:<10} {name}")
        print(f"\nsaved maps live in {cutover_maps.maps_dir()}")
        return 0

    slug = str(args.draft_map).strip()
    if not args.file:
        print("--draft-map needs --file: the map is drafted from a real workbook's headers")
        return 2
    source = pathlib.Path(args.file)
    if not source.is_file():  # noqa: ASYNC240 - blocking read is the CLI's job here
        print(f"{args.file}: no such file")
        return 2
    try:
        mapping, unmatched = cutover_maps.draft_from_workbook(
            source, slug=slug, name=f"Draft from {source.name}"
        )
        saved = cutover_maps.save_map(mapping, draft=True)
    except cutover_maps.CutoverMapError as exc:
        print(f"{exc}")
        return 3
    print(f"drafted {slug!r} from {source.name} and saved it at {saved}")
    print(
        f"it is a draft, not a map: fill in the headers below, then move it to"
        f" {cutover_maps.maps_dir() / (slug + '.json')} and pass --map {slug}"
    )
    if unmatched:
        print("headers this draft could not place - name them in the map before importing:")
        for sheet, headers in unmatched.items():
            print(f"  {sheet}: {', '.join(headers)}")
    else:
        print("every header in the file matched a column the reader knows")
    return 0


async def _pharmacy_export(
    file_path: str,
    *,
    branch: str | None,
    switch_date: str | None,
    dry_run: bool,
    report_path: str | None,
    actor_username: str | None,
    map_ref: str | None = None,
    save_map_as: str | None = None,
) -> int:
    """Move a pharmacy's existing data in from the export we defined.

    The reader, the plan and the write path live in services/cutover_import and
    services/cutover_format; this is the entry point that a cutover run actually
    uses. The file is a workbook, the format is docs/cutover-export-format.md, and
    every row that is not imported is named by its spreadsheet row.

    Exit codes: 0 done, 2 nothing to read, 3 not this format, 4 this exact file was
    already imported, 5 no owner or branch to import into.
    """
    import datetime as dt
    import json as _json

    from pharmaos_api.errors import ApiError, ErrorCode
    from pharmaos_api.models import Branch, User
    from pharmaos_api.services import catalog_import_jobs, cutover_import, cutover_maps

    # Plan task 7.5: the old system's vocabulary is a saved map, not code. Without
    # --map the documented format is used, which is what most exports are.
    mapping = None
    if map_ref:
        try:
            mapping = cutover_maps.load_map(map_ref)
        except cutover_maps.CutoverMapError as exc:
            print(f"{exc}")
            return 3
        print(
            f"reading with map {mapping.slug!r} ({mapping.name})"
            + (f" - {mapping.notes}" if mapping.notes else "")
        )
    if save_map_as:
        if mapping is None:
            print("--save-map needs --map: there is nothing to save but the built-in format")
            return 3
        try:
            saved = cutover_maps.save_map(
                cutover_maps.CutoverMap(
                    slug=save_map_as,
                    name=mapping.name,
                    sheets=mapping.sheets,
                    date_formats=mapping.date_formats,
                    notes=mapping.notes,
                )
            )
        except cutover_maps.CutoverMapError as exc:
            print(f"{exc}")
            return 3
        print(f"saved this map as {save_map_as!r} at {saved}")

    source = pathlib.Path(file_path)
    # Reading the workbook is blocking file IO; in a CLI that is the point, and it
    # happens before any database work starts.
    if not source.is_file():  # noqa: ASYNC240 - blocking read is the CLI's job here
        print(f"{file_path}: no such file")
        return 2
    raw = source.read_bytes()  # noqa: ASYNC240
    try:
        workbook = cutover_import.read_workbook(source, mapping)
    except cutover_import.CutoverFormatError as exc:
        print(
            _json.dumps(
                {"error": str(exc), "sheet": exc.sheet, "column": exc.column},
                ensure_ascii=False,
            )
        )
        return 3

    async with unit_of_work() as session:
        if actor_username:
            actor = (
                await session.execute(
                    select(User).where(User.username == actor_username, User.is_deleted.is_(False))
                )
            ).scalar_one_or_none()
        else:
            actor = (
                await session.execute(
                    select(User)
                    .where(User.is_deleted.is_(False))
                    .order_by(User.created_at, User.id)
                    .limit(1)
                )
            ).scalar_one_or_none()
        if actor is None:
            print("no user exists yet: create the first admin before importing")
            return 5

        branches = (
            (
                await session.execute(
                    select(Branch).where(Branch.is_deleted.is_(False), Branch.is_active.is_(True))
                )
            )
            .scalars()
            .all()
        )
        if branch:
            wanted = branch.strip().casefold()
            matches = [row for row in branches if wanted in {row.name.casefold(), str(row.id)}]
        else:
            matches = list(branches)
        if len(matches) != 1:
            print(
                "name the branch with --branch: "
                + (
                    "none is active"
                    if not matches
                    else ", ".join(f"{row.name} ({row.id})" for row in matches)
                )
            )
            return 5
        branch_row = matches[0]

        switch = dt.date.fromisoformat(switch_date) if switch_date else pharmacy_today()
        plan = await cutover_import.plan_cutover(
            session, workbook=workbook, branch_id=branch_row.id, today=switch
        )
        digest = cutover_import.file_sha256(raw)
        if dry_run:
            report = await cutover_import.apply_cutover(
                session,
                actor=actor,
                branch_id=branch_row.id,
                plan=plan,
                switch_date=switch,
                today=switch,
                file_name=source.name,
                raw_sha256=digest,
                dry_run=True,
            )
        else:
            # The job row is the record of this cutover: it carries the totals the
            # reconciliation screen compares against, the pharmacy's own figures at
            # sign-off, and the file fingerprint that makes a second run of the same
            # file a decision instead of an accident.
            try:
                job, started = await catalog_import_jobs.start(
                    session, actor=actor, file_name=source.name, raw=raw
                )
            except ApiError as error:
                if error.code != ErrorCode.CATALOG_IMPORT_BUSY:
                    raise
                # The one-import-at-a-time rule is real. Name the job holding the
                # slot instead of leaving the operator to guess why the cutover
                # refused to start.
                blocking = await catalog_import_jobs.list_recent(session, limit=1)
                held = blocking[0] if blocking else None
                print(
                    "another catalogue import is still running on this device"
                    + (
                        f": job {held.id} ({held.file_name}, status {held.status},"
                        f" started {held.started_at})"
                        if held is not None
                        else ""
                    )
                    + ". Close or recover it before running the cutover."
                )
                return 5
            if not started:
                print(
                    f"{source.name} was already imported on"
                    f" {job.finished_at or job.created_at} as job {job.id};"
                    " nothing was written again."
                )
                return 4
            job.stage = "importing"
            job.started_at = job.started_at or dt.datetime.now(dt.UTC)
            try:
                report = await cutover_import.apply_cutover(
                    session,
                    actor=actor,
                    branch_id=branch_row.id,
                    plan=plan,
                    import_job_id=job.id,
                    switch_date=switch,
                    today=switch,
                    file_name=source.name,
                    raw_sha256=digest,
                )
                await session.commit()
            except Exception as exc:  # noqa: BLE001 - the job row records any failure
                await session.rollback()
                job.status = catalog_import_jobs.STATUS_FAILED
                job.error_code = "E-CAT-018"
                job.error_detail = str(exc)[:500]
                job.finished_at = dt.datetime.now(dt.UTC)
                await session.commit()
                raise
            job.status = catalog_import_jobs.STATUS_SUCCEEDED
            job.stage = catalog_import_jobs.STAGE_DONE
            job.counts = report.as_dict()
            job.finished_at = dt.datetime.now(dt.UTC)
            await session.commit()

    print(cutover_import.summarise(report))
    if report_path:
        with open(report_path, "w", encoding="utf-8") as handle:  # noqa: ASYNC230
            handle.write(cutover_import.report_json(report))
    return 0


async def _inventory_maintenance(command: str) -> int:
    """P1-M7/M11: drift check / cache rebuild / expiry sweep (periodic + at boot)."""
    import json as _json

    from pharmaos_api.models import Branch
    from pharmaos_api.services import inventory_service

    async with unit_of_work() as session:
        out: dict[str, object] = {}
        if command == "expiry-sweep":
            out["expiry_sweep"] = await inventory_service.expiry_sweep(session, trigger="cli")
        else:
            branches = (
                (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))))
                .scalars()
                .all()
            )
            for branch in branches:
                if command == "rebuild":
                    out[str(branch.id)] = {
                        "rows": await inventory_service.rebuild_cache(session, branch.id)
                    }
                else:
                    drift = await inventory_service.drift_check(session, branch.id)
                    out[str(branch.id)] = {"drift_rows": drift}
    print(_json.dumps(out, ensure_ascii=False, indent=1))
    if command == "check" and any(v["drift_rows"] for v in out.values()):  # type: ignore[index]
        return 4
    return 0


async def _catalog_cold_chain_review(csv_path: str | None) -> list[Sequence[object]]:
    """Stocktake M2: the is_cold_chain keyword backfill is a heuristic — this
    review lists the DISAGREEMENTS for a human pass right after migrating:
    (a) storage_conditions suggests cold but the flag is unset (false
    negatives would MISS the fridge in the daily-quick scope);
    (b) the flag is set with no cold keyword (false positives)."""
    import json as _json

    from sqlalchemy import text as _text

    async with unit_of_work() as session:
        rows = (await session.execute(_text("""
                    SELECT id, trade_name, trade_name_ar, storage_conditions AS sc,
                           is_cold_chain
                    FROM medications
                    WHERE NOT is_deleted
                      AND (
                        (storage_conditions IS NOT NULL AND NOT is_cold_chain
                         AND (sc ~* :pat))
                        OR (is_cold_chain AND (storage_conditions IS NULL
                                               OR NOT (sc ~* :pat)))
                      )
                    ORDER BY trade_name
                    """).bindparams(pat="تبريد|ثلاجة|2-8|2–8|cold|refriger"))).all()
    out = [
        {
            "id": str(r[0]),
            "trade_name": r[1],
            "trade_name_ar": r[2],
            "storage_conditions": r[3],
            "is_cold_chain": r[4],
        }
        for r in rows
    ]
    print(_json.dumps(out, ensure_ascii=False, indent=1))
    print(f"candidates: {len(out)}", file=sys.stderr)
    return list(rows)


def _write_cold_chain_csv(csv_path: str, rows: list[Sequence[object]]) -> None:
    import csv as _csv

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = _csv.writer(fh)
        w.writerow(["id", "trade_name", "trade_name_ar", "storage_conditions", "is_cold_chain"])
        for r in rows:
            w.writerow([str(r[0]), r[1], r[2], r[3], r[4]])
    print(f"CSV written: {csv_path}")


async def _alerts_evaluate() -> int:
    """Evaluate ALERT_RULES for every active branch (P3-M6, ratified D6 —
    boot / CLI / on-demand; cron-able on the device like expiry-sweep)."""
    import json as _json

    from pharmaos_api.services import alerts_service

    async with unit_of_work() as session:
        out = await alerts_service.evaluate_all(session)
    print(_json.dumps(out, indent=2, default=str))
    return 0


async def _notifications_drain_email() -> int:
    """Drain queued email notifications through the configured provider
    (P3-M7, ratified D5/D6 — cron-able on the device like alerts-evaluate).
    The NoopEmailProvider default keeps every row pending (nothing claimed,
    nothing lost); a configured provider marks sent_at only on an actual send."""
    import json as _json

    from pharmaos_api.services import notification_service

    async with unit_of_work() as session:
        out = await notification_service.dispatch_pending_email(session)
    print(_json.dumps(out, indent=2))
    return 0


def _device_init(pgdata: str | None) -> int:
    """First-run device provisioning (installer decisions 1/12) - runs in the
    DAILY USER's session so DPAPI keys are minted by the account that will
    read them forever. Generates the DB password in memory, initdb's the
    cluster with the runtime contract (SCRAM + ICU ar-EG; the search itself matches
    on the ASCII key pharmaos_search_key, so it does not depend on the ctype), stores
    DB_PASSWORD in the keystore, and securely deletes the transient pwfile.
    Idempotent: refuses to run twice (a second run would create a cluster the
    keystore cannot authenticate to)."""
    from pathlib import Path as _Path

    from pharmaos_api.config import default_data_dir, get_settings
    from pharmaos_api.security import keystore
    from pharmaos_api.services import backup_service

    s = get_settings()
    pgdata_dir = _Path(pgdata) if pgdata else default_data_dir() / "pgdata"
    stored = keystore.get_db_password()
    cluster_ready = (pgdata_dir / "PG_VERSION").is_file()

    if cluster_ready and not stored:
        # Never point a new password at an existing cluster. The database may
        # contain encrypted production data and the other DPAPI secrets may
        # still be recoverable under the original Windows profile.
        print(
            "device keystore is missing DB_PASSWORD while an existing PostgreSQL "
            "cluster is present; refusing reinitialization. Restore the original "
            "Windows keystore or an encrypted PharmaOS backup.",
            file=sys.stderr,
        )
        return 3

    if stored and cluster_ready:
        print(
            "device already provisioned (keystore + cluster present) - nothing to do.",
            file=sys.stderr,
        )
        return 1

    # The DPAPI-stored password is the recovery root for the CLUSTER: when the
    # keystore survived but pgdata was wiped (or the reverse), re-create the
    # cluster WITH the stored password instead of failing - the device heals.
    password = stored or os.urandom(24).hex()  # URL-safe hex; strong (192 bits)
    # The installer grants Modify to pgdata itself, but not to its parent
    # (ProgramData\PharmaOS). Keep all recovery work inside writable paths;
    # renaming pgdata beside itself fails for a normal daily Windows user.
    pgdata_dir.mkdir(parents=True, exist_ok=True)
    if not cluster_ready and any(pgdata_dir.iterdir()):
        # initdb requires an empty/nonexistent dir. Quarantine leftovers in the
        # writable backups directory rather than renaming pgdata itself.
        quarantine = default_data_dir() / "backups" / f"pgdata.broken-{uuid.uuid4().hex[:8]}"
        quarantine.mkdir(parents=True, exist_ok=False)
        for entry in list(pgdata_dir.iterdir()):
            entry.rename(quarantine / entry.name)
        print(f"quarantined unusable pgdata at {quarantine}", file=sys.stderr)

    # Provision all non-rotating secrets in the same Windows user context as
    # the DB password *before* initdb. initdb creates PG_VERSION very early;
    # doing it first leaves a false "provisioned" marker when Credential
    # Manager rejects a key write, which strands the next startup in recovery.
    keystore.ensure_jwt_keypair()
    keystore.ensure_encryption_key()
    keystore.ensure_backup_key()
    # THE RECOVERY KEY BELONGS IN THIS LIST, AND ITS ABSENCE COST THE FIRST BACKUP ON A REAL DEVICE.
    # ensure_recovery_key() is called by create_backup to wrap the archive's key bundle, and
    # _refuse_secret_regeneration() refuses to generate a secret once pgdata\PG_VERSION exists - by
    # which time this function has already created the cluster. So on a freshly installed device the
    # first backup failed with "device keystore entry BACKUP_RECOVERY_KEY is missing ... while a
    # database cluster is present", and the remedy that message names - print the kit with
    # `backup export-recovery-kit` - calls the same function and refuses with the same words.
    # Found by installer drill run 52741213761, which reached `backup create` for the first time and
    # got that traceback (keystore.py:303, :396, backup_service.py:384).
    #
    # Creating it here, before initdb, is what the comment above asks for: every non-rotating
    # secret exists before the marker that makes the device look provisioned. The guard is
    # untouched, so the real recovery case - a device that already holds archives and has lost its
    # key - still refuses rather than silently generating a key that can never open them. The
    # print-and-confirm flow does not change: the kit is still printed by
    # `backup export-recovery-kit`, and the first backup still says the key is unconfirmed until the
    # owner confirms it.
    keystore.ensure_recovery_key()
    keystore.set_db_password(password)
    # The runtime connects as the application role (F-02), which owns nothing and
    # cannot disable a trigger. Its password is device state: generated here with
    # the other secrets, never written into a migration or a dump.
    app_password = keystore.get_db_app_password()
    if not app_password:
        app_password = secrets.token_urlsafe(32)
        keystore.set_db_app_password(app_password)
    # The clock-chain append role's password, minted with the other device secrets so
    # the role can log in the moment migrations provision it (20261212002100).
    if not keystore.get_chain_writer_password():
        keystore.set_chain_writer_password(secrets.token_urlsafe(32))

    # Build the cluster inside the writable pgdata directory and publish its
    # contents only after initdb and the pinned configuration have completed.
    # The parent is intentionally not writable for daily users, so a sibling
    # staging directory under ProgramData cannot be used here.
    staging_dir = pgdata_dir / f".pgdata-init-{uuid.uuid4().hex[:8]}"
    try:
        backup_service._init_staging(
            staging_dir, db_user=s.db_user, db_password=password, port=s.db_port
        )
        leftovers = [entry for entry in pgdata_dir.iterdir() if entry != staging_dir]
        if leftovers:
            raise RuntimeError(
                "PostgreSQL data directory became non-empty during initialization: "
                f"{', '.join(str(entry) for entry in leftovers[:3])}"
            )
        for entry in list(staging_dir.iterdir()):
            entry.rename(pgdata_dir / entry.name)
        staging_dir.rmdir()
    except Exception:
        # Preserve the failed init for support instead of deleting evidence.
        if staging_dir.exists():
            failed_dir = pgdata_dir / f".pgdata-init-failed-{uuid.uuid4().hex[:8]}"
            try:
                staging_dir.rename(failed_dir)
                print(f"preserved failed PostgreSQL init at {failed_dir}", file=sys.stderr)
            except OSError:
                logger.exception("could not preserve failed PostgreSQL init at %s", staging_dir)
        raise

    print(f"device cluster provisioned: {pgdata_dir}")
    print("next: pharmaos-api migrate")
    return 0


def _setup_status_cmd() -> int:
    import json as _json

    from pharmaos_api.models import Branch
    from pharmaos_api.security import keystore

    async def _collect() -> dict[str, object]:
        from pharmaos_api.services import installation_state

        async with unit_of_work() as session:
            users = int(
                (await session.execute(select(func.count()).select_from(User))).scalar_one()
            )
            branches = int(
                (await session.execute(select(func.count()).select_from(Branch))).scalar_one()
            )
            state = await installation_state.get_all(session)
        return {
            "users": users,
            "branches": branches,
            "setup_complete": state.get("setup_complete") == "1",
            "last_completed_step": state.get("last_completed_step", "none"),
            "backup_key_exported": keystore.backup_key_exported(),
        }

    print(_json.dumps(asyncio.run(_collect()), indent=2))
    return 0


def _setup_complete() -> int:
    """Flip installation_state.setup_complete (the LAST wizard step - after
    this, a restored device skips the wizard, decision 7)."""
    from pharmaos_api.security import keystore
    from pharmaos_api.services import installation_state

    if not keystore.backup_key_exported():
        print(
            "refusing setup completion: export and store the offline backup key first "
            "(backup export-key).",
            file=sys.stderr,
        )
        return 2

    async def _mark() -> None:
        async with unit_of_work() as session:
            await installation_state.set_values(
                session,
                {"setup_complete": "1", "last_completed_step": "complete"},
            )

    asyncio.run(_mark())
    print("setup marked complete.")
    return 0


async def _postgres_settings_async(assert_expected: bool) -> int:
    """Print and optionally assert the PostgreSQL durability contract.

    The contract itself, the decision and the operator's refusal sentence live in
    pharmaos_api/postgres_contract.py, because the API's startup runs the same check before the boot
    migrations: one implementation, so the CLI, the smoke test and a pharmacy's first start cannot
    drift into saying different things about the same server.
    """
    from pharmaos_api import postgres_contract
    from pharmaos_api.config import default_data_dir, get_settings

    actual = await postgres_contract.read(get_settings().resolved_database_url)
    print(_json.dumps({"actual": actual, "expected": postgres_contract.EXPECTED}, indent=2))
    if not assert_expected:
        return 0
    reason = postgres_contract.refusal(actual, default_data_dir() / "pgdata" / "postgresql.conf")
    if reason is not None:
        print(reason, file=sys.stderr)
        return 3
    return 0


def _postgres_settings(assert_expected: bool) -> int:
    return asyncio.run(_postgres_settings_async(assert_expected))


def _device_reset() -> int:
    """Delete the device keystore secrets (smoke-test/debug tool). DANGEROUS on
    a device with real data: the encrypted fields become undecryptable unless
    the keys were bundled in a backup. Requires --yes."""
    from pharmaos_api.security import keystore

    names = [
        keystore.DB_PASSWORD_NAME,
        keystore.JWT_PRIVATE_KEY_NAME,
        keystore.JWT_PUBLIC_KEY_NAME,
        keystore.ENCRYPTION_KEY_NAME,
        keystore.BACKUP_KEY_NAME,
        keystore.BACKUP_KEY_IMPORTED_FLAG,
        keystore.BACKUP_KEY_EXPORTED_FLAG,
        keystore.CLOCK_HMAC_KEY_NAME,
    ]
    for name in names:
        keystore.delete_secret(name)
    print(f"deleted {len(names)} keystore entries (service '{keystore.SERVICE_NAME}').")
    return 0


def _device_health() -> int:
    """Print non-secret device/keystore health for support and upgrades."""
    from pharmaos_api.config import default_data_dir
    from pharmaos_api.security import keystore

    data_dir = default_data_dir()

    def _safe_is_file(path: Path) -> bool | None:
        try:
            return path.is_file()
        except OSError:
            # Support may run under a non-owner account that cannot inspect
            # protected pgdata. Unknown is safer and more useful than a crash.
            return None

    result = {
        "data_dir": str(data_dir),
        "cluster_present": _safe_is_file(data_dir / "pgdata" / "PG_VERSION"),
        "license_store_present": _safe_is_file(data_dir / "license-store.json"),
        "keystore": keystore.device_secret_health(),
    }
    print(_json.dumps(result, indent=2, sort_keys=True))
    return 0


def _pki(args: argparse.Namespace) -> int:
    """Root CA and gateway certificate operations (plan §4.5, D18-B)."""
    from pharmaos_api.services import pki_service

    base = pathlib.Path(args.dir) if getattr(args, "dir", None) else pki_service.default_dir()
    try:
        if args.pki_command == "init":
            print(pki_service.dumps(pki_service.init_root(base, force=args.force)))
        elif args.pki_command == "issue-leaf":
            kwargs = {"hosts": args.host}
            if args.days is not None:
                kwargs["days"] = args.days
            print(pki_service.dumps(pki_service.issue_leaf(base, **kwargs)))
        elif args.pki_command == "status":
            print(pki_service.dumps(pki_service.status(base)))
        elif args.pki_command == "caddyfile":
            print(pki_service.caddyfile(base, listen=args.listen, upstream=args.upstream))
        else:  # pragma: no cover - argparse enforces the choices
            return 2
    except pki_service.PkiError as exc:
        print(f"pki: {exc}", file=sys.stderr)
        return 1
    return 0


async def _till_caddyfile(args: argparse.Namespace) -> int:
    """Write the till gateway Caddyfile from the till registry, then reload the gateway.

    The allowlist is the active tills, never a typed list, so the file cannot
    drift from the registry. Refuses (exit 1, reason on stderr) when the gateway
    is off, when the gateway secret is missing, when no till is active, when a
    till address cannot be matched, or when no reload command is configured — in
    every one of those cases nothing is written.
    """
    from pharmaos_api.db import unit_of_work
    from pharmaos_api.security import keystore
    from pharmaos_api.services import pki_service, till_gateway_service

    if args.create_token:
        keystore.ensure_till_gateway_token()
    pki_dir = pathlib.Path(args.dir) if args.dir else pki_service.default_dir()
    async with unit_of_work() as session:
        try:
            result = await till_gateway_service.apply(
                session, pki_dir=pki_dir, path=args.out, skip_reload=args.no_reload
            )
        except till_gateway_service.TillGatewayError as exc:
            print(f"pki: {exc}", file=sys.stderr)
            return 1
        await session.commit()
    print(pki_service.dumps(result.as_dict()))
    return 0


def _update_verify(
    manifest_path: str, package_dir: str | None, installed_schema: str | None, as_json: bool
) -> int:
    """Prove a package came from the vendor, or say exactly why it does not."""
    from pharmaos_api.licensing.update_errors import UpdateVerificationError
    from pharmaos_api.licensing.update_manifest import describe_manifest, verify_update_manifest

    raw = Path(manifest_path).read_bytes()
    try:
        manifest = verify_update_manifest(
            raw,
            package_dir=Path(package_dir) if package_dir else None,
            installed_schema_version=installed_schema,
        )
    except UpdateVerificationError as exc:
        payload = {"verified": False, "code": exc.code, "reason": exc.reason}
        print(
            _json.dumps(payload, ensure_ascii=False)
            if as_json
            else f"REFUSED {exc.code}: {exc.reason}"
        )
        return 1
    facts = describe_manifest(manifest)
    if as_json:
        print(_json.dumps({"verified": True, **facts}, ensure_ascii=False))
    else:
        print(f"verified: pharmaos {facts['version']} (schema {facts['schema_version']})")
        print(f"  channel {facts['channel']}  kid {facts['kid']}  built {facts['issued_at']}")
        print(f"  files   {len(facts['files'])}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The CLI surface, in one place so a test can assert what it accepts."""
    parser = argparse.ArgumentParser(prog="pharmaos-api")
    sub = parser.add_subparsers(dest="command", required=True)

    boot = sub.add_parser("bootstrap-admin", help="Create the first super_admin user.")
    boot.add_argument("--username", required=True)
    boot.add_argument("--full-name", required=True)

    backup = sub.add_parser("backup", help="Encrypted backup operations.")
    backup_sub = backup.add_subparsers(dest="backup_command", required=True)
    b_create = backup_sub.add_parser("create", help="Create an encrypted backup now.")
    b_create.add_argument(
        "--backup-dir",
        default=None,
        help="Default: BACKUP_PATH env, or <data dir>/backups on a production device.",
    )
    b_create.add_argument("--no-cloud", action="store_true")
    b_drill = backup_sub.add_parser("restore-drill", help="Restore into a scratch DB and verify.")
    b_drill.add_argument("--file", required=True)
    b_drill.add_argument("--drill-database-url", required=True)
    backup_sub.add_parser("export-key", help="Print the backup key for OFFLINE safekeeping.")
    backup_sub.add_parser(
        "export-recovery-kit",
        help="Print the recovery kit ONCE for the pharmacy's safe (paper).",
    )
    b_kit_import = backup_sub.add_parser(
        "import-recovery-kit",
        help="Import the recovery key on a new device (hidden prompt or --stdin).",
    )
    b_kit_import.add_argument(
        "--stdin", action="store_true", help="Read the key from stdin (automation)."
    )
    b_rewrap = backup_sub.add_parser(
        "rewrap",
        help="Re-seal an older (legacy) archive's keys under the recovery key.",
    )
    b_rewrap.add_argument("--file", required=True)
    backup_sub.add_parser(
        "confirm-recovery-kit",
        help="Record that the printed kit is stored offline (stops the reminder).",
    )
    b_import = backup_sub.add_parser(
        "import-key",
        help="Import the offline recovery key (hidden prompt or --stdin; never an argument).",
    )
    b_import.add_argument(
        "--stdin", action="store_true", help="Read the key from stdin (automation)."
    )
    b_restore = backup_sub.add_parser(
        "restore",
        help="Safe full restore: staging cluster -> verify -> promote (rollback on failure).",
    )
    b_restore.add_argument("--file", required=True)
    b_restore.add_argument(
        "--pgdata",
        default=None,
        help="Live cluster data dir (default: <data dir>/pgdata).",
    )
    b_restore.add_argument("--live-port", type=int, default=5433)
    b_restore.add_argument("--staging-port", type=int, default=55433)
    b_import_keys = backup_sub.add_parser(
        "import-keys",
        help=(
            "Import ONLY the clock HMAC key from a backup (refuses when one exists; no DB touched)."
        ),
    )
    b_import_keys.add_argument("--file", required=True)

    pki = sub.add_parser("pki", help="The app's own root CA and gateway certificate.")
    pki_sub = pki.add_subparsers(dest="pki_command", required=True)
    p_init = pki_sub.add_parser("init", help="Create the P-256 root CA (once per pharmacy).")
    p_init.add_argument("--dir", default=None, help="PKI directory (default: system data dir).")
    p_init.add_argument("--force", action="store_true", help="Replace an existing root.")
    p_leaf = pki_sub.add_parser(
        "issue-leaf", help="Issue the 90-day gateway certificate for a LAN address."
    )
    p_leaf.add_argument("--dir", default=None)
    p_leaf.add_argument(
        "--host",
        action="append",
        required=True,
        help="LAN IP or DNS name the phone will dial (repeatable).",
    )
    p_leaf.add_argument("--days", type=int, default=None, help="Validity in days (default 90).")
    p_status = pki_sub.add_parser("status", help="Show the root and leaf state as JSON.")
    p_status.add_argument("--dir", default=None)
    p_caddy = pki_sub.add_parser("caddyfile", help="Print the gateway Caddyfile.")
    p_caddy.add_argument("--dir", default=None)
    p_caddy.add_argument("--listen", default=":8443")
    p_caddy.add_argument("--upstream", default="127.0.0.1:8000")
    p_till_caddy = pki_sub.add_parser(
        "till-caddyfile",
        help="Write the till gateway Caddyfile from the till registry and reload Caddy.",
    )
    p_till_caddy.add_argument(
        "--dir", default=None, help="PKI directory (default: system data dir)."
    )
    p_till_caddy.add_argument(
        "--out", default=None, help="Caddyfile path (default: <data dir>/caddy/Caddyfile.tills)."
    )
    p_till_caddy.add_argument(
        "--create-token",
        action="store_true",
        help="Create the gateway secret in the keystore first if it does not exist yet.",
    )
    p_till_caddy.add_argument(
        "--no-reload",
        action="store_true",
        help="Write the file only (first install, before Caddy is running).",
    )

    b_branch = sub.add_parser("bootstrap-branch", help="Create the first branch.")
    b_branch.add_argument("--name", required=True)

    sub.add_parser(
        "ddi-review-status",
        help="Show the active DDI dataset record and whether its clinical review is attested.",
    )
    ddi_att = sub.add_parser(
        "ddi-attest-review",
        help="Record YOUR clinical review of a DDI dataset version (own password).",
    )
    ddi_att.add_argument("--username", required=True)
    ddi_att.add_argument("--dataset-version", required=True)
    ddi_att.add_argument("--evidence", required=True, help="Where the review is recorded.")

    sub.add_parser("skeleton-demo-data", help="Seed one demo medication for the M12 hardware test.")
    # THE DEVICE'S OWN ACCOUNT OF ITSELF, for the rehearsal step and for a support call: the
    # resolved device zone, where its zone data came from, and whether the fallback was taken. Safe
    # to paste.
    sub.add_parser("doctor", help="Print the device's timezone resolution as JSON (safe to share).")

    b_sale = sub.add_parser("skeleton-sale", help="M12 slice: scan -> sale -> ESC/POS receipt.")
    b_sale.add_argument("--barcode", required=True)
    b_sale.add_argument("--qty", default="1")
    b_sale.add_argument("--print-host", help="Network ESC/POS printer IP (port 9100).")
    b_sale.add_argument("--out-file", default="receipt.escpos.bin")

    c_workbook = sub.add_parser(
        "catalog-workbook",
        help="Import the inventory workbook as catalog (demo stock kept apart).",
    )
    c_workbook.add_argument("--file", default=None, help="Workbook (.xlsx) to import.")
    c_workbook.add_argument(
        "--dry-run",
        action="store_true",
        help="Run every stage and roll back: report the counts, write nothing.",
    )
    c_workbook.add_argument("--limit", type=int, default=None, help="Import at most N rows.")
    c_workbook.add_argument(
        "--offset", type=int, default=0, help="Skip the first N rows (chunked imports)."
    )
    c_workbook.add_argument("--report", default=None, help="Write the counts JSON to this path.")
    c_workbook.add_argument(
        "--purge-demo",
        action="store_true",
        help="Delete the demo stock rows (catalog, prices and batches untouched).",
    )
    c_rev = sub.add_parser(
        "import-reverse",
        help="Undo an import whose stock has not moved (support tool).",
    )
    c_rev.add_argument("--job", required=True, help="The import job id (a UUID).")
    c_rev.add_argument("--reason", required=True, help="Why the import is being undone.")
    c_rev.add_argument("--actor", required=True, help="Username performing the reversal.")
    c_rec = sub.add_parser(
        "import-reconcile",
        help="Compare one import's totals against the pharmacy's own figures (support tool).",
    )
    c_rec.add_argument("--job", required=True, help="The import job id (a UUID).")
    c_rec.add_argument(
        "--theirs",
        default=None,
        help="JSON object of category -> decimal string, the pharmacy's own figures.",
    )
    c_rec.add_argument(
        "--sign-off",
        action="store_true",
        help="Record the comparison against the job's current snapshot instead of printing it.",
    )
    c_rec.add_argument(
        "--actor", default=None, help="Username signing off (required with --sign-off)."
    )
    # WAS CALLED pharmacy-export, WHICH IS A COMMAND NAMED FOR ITS INPUT RATHER THAN ITS WORK. It
    # reads a cutover workbook and imports it; anyone looking for the cutover importer would grep
    # for "import" and find import-key, import-keys and import-recovery-kit and conclude there was
    # none. Named for what it does now, beside the other import commands.
    c_export = sub.add_parser(
        "import-cutover",
        help="Import a pharmacy's old-system export (items, stock, balances).",
    )
    c_export.add_argument(
        "--file", required=True, help="The export workbook (.xlsx) the old system produced."
    )
    c_export.add_argument(
        "--branch",
        default=None,
        help="Branch name or id to import into (default: the only active branch).",
    )
    c_export.add_argument(
        "--switch-date",
        default=None,
        help="The day the pharmacy switches (YYYY-MM-DD); balances are dated to it.",
    )
    c_export.add_argument(
        "--dry-run",
        action="store_true",
        help="Read, convert and report without writing a single row.",
    )
    c_export.add_argument("--report", default=None, help="Write the full JSON report to this path.")
    c_export.add_argument(
        "--map",
        default=None,
        metavar="SLUG_OR_PATH",
        help=(
            "Column map for this pharmacy's old system: a built-in or saved slug, or a"
            " path to a map .json. Default: the documented format (legacy-v1)."
        ),
    )
    c_export.add_argument(
        "--save-map",
        default=None,
        metavar="SLUG",
        help=(
            "Save the map used by this run under this slug in the data directory, so the"
            " next pharmacy on the same system is one flag away."
        ),
    )
    c_export.add_argument(
        "--list-maps",
        action="store_true",
        help="Print every column map this installation can use, then exit.",
    )
    c_export.add_argument(
        "--draft-map",
        default=None,
        metavar="SLUG",
        help=(
            "Read the workbook's headers and save a draft map under this slug, naming"
            " every header it could not place. Nothing is imported."
        ),
    )
    c_export.add_argument(
        "--actor",
        default=None,
        help="Username to record as the importer (default: the first user).",
    )

    c_seed = sub.add_parser(
        "catalog-import",
        help=(
            "Import the catalog from CSV or XLSX (and optionally rewrite prices on existing rows)."
        ),
    )
    c_seed.add_argument("--file", required=True)
    c_seed.add_argument("--source", default="seed", choices=["seed", "import"])
    c_seed.add_argument(
        "--update-prices",
        action="store_true",
        help="Existing names get their level-1 price updated (old->new in history).",
    )

    inv = sub.add_parser("inventory", help="Inventory cache maintenance.")
    inv_sub = inv.add_subparsers(dest="inventory_command", required=True)
    inv_sub.add_parser("drift-check", help="Verify cached_quantity == SUM(active batches).")
    inv_sub.add_parser("rebuild-cache", help="Rebuild the derived cache from batch truth.")
    inv_sub.add_parser(
        "expiry-sweep", help="Mark past-expiry active batches as expired (cron-able)."
    )
    ccr = sub.add_parser(
        "catalog-cold-chain-review",
        help="Review is_cold_chain candidates (post-migration; CSV with --csv).",
    )
    ccr.add_argument("--csv", default=None, help="Write the review table as CSV to this path.")
    upd = sub.add_parser("update", help="Update packages: prove a package before it runs.")
    upd_sub = upd.add_subparsers(dest="update_command", required=True)
    u_verify = upd_sub.add_parser(
        "verify", help="Verify a signed update manifest (and its package files)."
    )
    u_verify.add_argument("--manifest", required=True, help="Signed manifest (.json).")
    u_verify.add_argument(
        "--package-dir", default=None, help="Directory holding the package files to hash."
    )
    u_verify.add_argument(
        "--installed-schema",
        default=None,
        help="Refuse a package that would migrate the database below this schema version.",
    )
    u_verify.add_argument("--json", action="store_true", help="Print the accepted facts as JSON.")

    sub.add_parser(
        "alerts-evaluate",
        help="Evaluate ALERT_RULES idempotently for every branch (P3-M6, cron-able).",
    )
    sub.add_parser(
        "notifications-drain-email",
        help="Send queued email notifications via the configured provider (P3-M7, cron-able).",
    )
    sub.add_parser(
        "compliance-drain",
        help="Branch-wide ETA/EDA outbox drain (installer decision 8; cron-able, actor=None).",
    )
    eta_prov = sub.add_parser(
        "eta-provision",
        help="Write the ETA credentials to the keystore and report the full enrolment checklist.",
    )
    eta_prov.add_argument(
        "--client-id", default=None, help="ETA client id (non-secret; goes in the device .env)."
    )
    eta_prov.add_argument(
        "--from-stdin",
        action="store_true",
        help='Read {"client_secret": ..., "pre_shared_key": ...} from stdin (never argv).',
    )
    eta_prov.add_argument(
        "--prompt", action="store_true", help="Prompt for the two secrets instead of reading stdin."
    )
    eta_prov.add_argument(
        "--check", action="store_true", help="Only report what is set; write nothing."
    )
    eta_prov.add_argument(
        "--write-env",
        action="store_true",
        help="Also set ETA_CLIENT_ID in the device .env (non-secret).",
    )
    eta_prov.add_argument(
        "--expect-device-serial",
        default=None,
        metavar="SERIAL",
        help="Compare this device's hardware serial with the serial ETA registered for the POS.",
    )

    dev_init = sub.add_parser(
        "device-init",
        help="First-run provisioning: DB password, initdb (SCRAM + ICU ar-EG), secrets.",
    )
    dev_init.add_argument("--pgdata", default=None, help="Default: <data dir>/pgdata.")
    sub.add_parser(
        "setup-status",
        help="First-run wizard state (users/branches/setup_complete) as JSON.",
    )
    sub.add_parser("setup-complete", help="Mark first-run setup complete.")
    pg_settings = sub.add_parser(
        "postgres-settings", help="Print PostgreSQL durability settings (installer smoke gate)."
    )
    pg_settings.add_argument("--assert", dest="assert_expected", action="store_true")
    dev_reset = sub.add_parser(
        "device-reset",
        help="Delete device keystore secrets (debug tool; --yes required).",
    )
    dev_reset.add_argument("--yes", action="store_true")
    sub.add_parser(
        "device-health",
        help="Print non-secret device and keystore health for support.",
    )
    m_cmd = sub.add_parser(
        "migrate",
        help="Apply pending SQL migrations + re-apply seeds (device path, asyncpg).",
    )
    m_cmd.add_argument("--database-url", default=None)
    m_cmd.add_argument("--migrations-dir", default=None)
    m_cmd.add_argument("--seeds-dir", default=None)
    # Wave 1 §3: show what an upgrade would do (and whether a backup is
    # required) without touching the database.
    m_cmd.add_argument("--preflight-only", action="store_true")

    from pharmaos_api.services.support_diagnostics import BOOT_STAGES

    diagnostics = sub.add_parser(
        "support-diagnostics", help="Save the local, redacted support JSON (no upload)."
    )
    diagnostics.add_argument("--startup-stage", choices=BOOT_STAGES)
    diagnostics.add_argument("--launcher-log-unwritable", action="store_true")

    sub.add_parser(
        "health",
        help="Print the operational health report (database, backup, disk, queues).",
    )

    sub.add_parser(
        "hwid",
        help="Print this device's hardware id as JSON (no server or licence needed).",
    )

    return parser


def _doctor_report() -> dict[str, object]:
    """What the device can say about itself in one JSON object.

    The frozen build has to resolve Africa/Cairo through zoneinfo rather than falling back to the
    OS clock, and nothing could ask it: a frozen exe cannot run arbitrary code, and the CLI had
    no command that reported the zone. A pharmacist on the phone during a pilot needs the same
    answer more than the rehearsal does - "run doctor and send me what it prints" is the
    difference between a support call and a guess.

    It prints four facts and nothing else: the resolved zone, where the zone data came from (the
    system's own tz database, the bundled tzdata package, or nothing), the tzdata version, and
    whether the fallback was taken. No paths, no licence state, no database URL.
    """
    import importlib.util
    from zoneinfo import TZPATH, ZoneInfo, ZoneInfoNotFoundError

    from pharmaos_api.config import get_settings

    key = get_settings().device_timezone
    fallback = False
    try:
        ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError):
        fallback = True
    on_system = any(os.path.exists(os.path.join(root, key)) for root in TZPATH)
    bundled = importlib.util.find_spec("tzdata") is not None
    source = "system" if on_system else ("bundled" if bundled else "missing")
    version = "absent"
    if bundled:
        try:
            import tzdata  # type: ignore[import-untyped]

            version = str(
                getattr(tzdata, "IANA_VERSION", None)
                or getattr(tzdata, "IERS_VERSION", None)
                or "unknown"
            )
        except (
            Exception
        ):  # noqa: BLE001 - a doctor that crashes is worse than one that says "unknown"
            version = "unknown"
    return {
        "device_timezone": key,
        "zoneinfo_source": source,
        "tzdata_version": version,
        "fallback_taken": fallback,
    }


def main(argv: list[str] | None = None) -> int:
    # Before any output: the console has to be able to carry Arabic, or the recovery-kit copy falls
    # back to English. See _prepare_console for why this is a layer and not a message fix.
    _prepare_console()
    parser = build_parser()
    args = parser.parse_args(argv)

    # One device-wide maintenance lock around every maintenance command —
    # a scheduled backup can never collide with a restore/migrate/seed (ق13).
    # Non-maintenance commands (bootstrap-*, skeleton-*) run without it.
    maintenance_commands = {
        "device-init",
        "backup",
        "migrate",
        "catalog-import",
        "inventory",
        "alerts-evaluate",
        "compliance-drain",
        "eta-provision",
        "notifications-drain-email",
    }
    # `backup restore` takes the lock inside restore_to_cluster, so the CLI must not
    # take it again: the device lock is not re-entrant, and a second acquisition in
    # this process would refuse a restore that nothing else is holding.
    owns_its_own_lock = args.command == "backup" and (
        getattr(args, "backup_command", "") == "restore"
    )
    try:
        if args.command in maintenance_commands and not owns_its_own_lock:
            with maintenance_lock():
                return _dispatch(args)
        return _dispatch(args)
    except MaintenanceBusyError as exc:
        print(f"busy: {exc}", file=sys.stderr)
        return MAINTENANCE_BUSY_EXIT
    except Exception as exc:
        # CLI commands are launched by Electron during startup. Never leak a
        # Python traceback into a Windows error dialog; keep the safe failure
        # visible to the orchestrator and log a recovery-oriented message.
        from pharmaos_api.config import ConfigError
        from pharmaos_api.security.keystore import KeystoreUnavailableError

        if args.command == "device-init":
            logger.exception("device-init failed")
            print(f"device-init failed: {exc}", file=sys.stderr)
            return 3
        if isinstance(exc, (ConfigError, KeystoreUnavailableError)):
            print(f"device initialization unavailable: {exc}", file=sys.stderr)
            return 3
        raise


def _dispatch(args: argparse.Namespace) -> int:  # noqa: C901 (flat CLI dispatch)
    if args.command == "doctor":
        print(_json.dumps(_doctor_report(), indent=2, default=str))
        return 0
    if args.command == "bootstrap-admin":
        password = os.environ.get("PHARMAOS_ADMIN_PASSWORD") or getpass.getpass(
            "super_admin password: "
        )
        return asyncio.run(_bootstrap_admin(args.username, args.full_name, password))
    if args.command == "eta-provision":
        return asyncio.run(
            _eta_provision(
                client_id=args.client_id,
                from_stdin=args.from_stdin,
                prompt=args.prompt,
                check_only=args.check,
                write_env=args.write_env,
                expect_device_serial=args.expect_device_serial,
            )
        )
    if args.command == "backup":
        if args.backup_command == "create":
            from pharmaos_api.services.backup_service import default_backup_dir

            backup_dir = Path(args.backup_dir) if args.backup_dir else default_backup_dir()
            return _backup_create(backup_dir, cloud=not args.no_cloud)
        if args.backup_command == "restore-drill":
            return _backup_restore_drill(Path(args.file), args.drill_database_url)
        if args.backup_command == "export-key":
            return _backup_export_key()
        if args.backup_command == "import-key":
            return _backup_import_key(use_stdin=args.stdin)
        if args.backup_command == "export-recovery-kit":
            return _backup_export_recovery_kit()
        if args.backup_command == "import-recovery-kit":
            return _backup_import_recovery_kit(use_stdin=args.stdin)
        if args.backup_command == "confirm-recovery-kit":
            return _backup_confirm_recovery_kit()
        if args.backup_command == "rewrap":
            return _backup_rewrap(Path(args.file))
        if args.backup_command == "import-keys":
            return _backup_import_keys(Path(args.file))
        if args.backup_command == "restore":
            from pharmaos_api.config import default_data_dir

            pgdata = Path(args.pgdata) if args.pgdata else default_data_dir() / "pgdata"
            return _backup_restore(Path(args.file), pgdata, args.live_port, args.staging_port)
    if args.command == "device-reset":
        if not args.yes:
            print("refusing: pass --yes (this deletes the device secrets).", file=sys.stderr)
            return 2
        return _device_reset()
    if args.command == "device-health":
        return _device_health()
    if args.command == "setup-status":
        return _setup_status_cmd()
    if args.command == "setup-complete":
        return _setup_complete()
    if args.command == "postgres-settings":
        return _postgres_settings(args.assert_expected)
    if args.command == "device-init":
        return _device_init(args.pgdata)
    if args.command == "pki":
        if args.pki_command == "till-caddyfile":
            return asyncio.run(_till_caddyfile(args))
        return _pki(args)
    if args.command == "bootstrap-branch":
        return asyncio.run(_bootstrap_branch(args.name))
    if args.command == "ddi-review-status":
        return asyncio.run(_ddi_review_status())
    if args.command == "ddi-attest-review":
        attest_password = os.environ.get("PHARMAOS_ATTEST_PASSWORD") or getpass.getpass(
            "your password: "
        )
        return asyncio.run(
            _ddi_attest_review(args.username, attest_password, args.dataset_version, args.evidence)
        )
    if args.command == "skeleton-demo-data":
        return asyncio.run(_skeleton_demo_data())
    if args.command == "inventory":
        cmd = {"rebuild-cache": "rebuild", "expiry-sweep": "expiry-sweep"}.get(
            args.inventory_command, "check"
        )
        return asyncio.run(_inventory_maintenance(cmd))
    if args.command == "catalog-cold-chain-review":
        rows = asyncio.run(_catalog_cold_chain_review(args.csv))
        if args.csv:
            _write_cold_chain_csv(args.csv, rows)
        return 0
    if args.command == "alerts-evaluate":
        return asyncio.run(_alerts_evaluate())
    if args.command == "notifications-drain-email":
        return asyncio.run(_notifications_drain_email())
    if args.command == "compliance-drain":
        return asyncio.run(_compliance_drain())
    if args.command == "migrate":
        return _migrate(
            args.database_url,
            args.migrations_dir,
            args.seeds_dir,
            preflight_only=bool(args.preflight_only),
        )
    if args.command == "support-diagnostics":
        from pharmaos_api.services.support_diagnostics import run_cli

        return run_cli(args.startup_stage, args.launcher_log_unwritable)
    if args.command == "update":
        return _update_verify(args.manifest, args.package_dir, args.installed_schema, args.json)
    if args.command == "health":
        return asyncio.run(_health_report())
    if args.command == "hwid":
        # The rehearsal needs the HWID to issue a licence, and it needs it before
        # the API is serving. `health` cannot answer that: it queries the database
        # and takes no arguments, which is why `health --json` failed and the
        # licence step was never exercised.
        from pharmaos_api.licensing.hwid import (
            SOURCE_NAMES,
            HwidCollectionError,
            collect_sources,
            hwid_from_sources,
        )

        report: dict[str, object]
        try:
            sources = collect_sources()
            report = {
                "hwid": hwid_from_sources(*sources),
                "sources_present": dict(zip(SOURCE_NAMES, map(bool, sources), strict=True)),
            }
        except HwidCollectionError as exc:
            # A degraded identity is not an identity. Report the failure in the
            # same shape, so the caller (the rehearsal, a support script) can say
            # which source is missing instead of issuing a licence bound to a
            # value that would stop matching after a reinstall.
            report = {
                "hwid": None,
                "sources_present": dict.fromkeys(SOURCE_NAMES, False),
                "error": str(exc),
            }
            print(_json.dumps(report))
            return 1
        print(_json.dumps(report))
        return 0
    if args.command == "catalog-workbook":
        return asyncio.run(
            _catalog_workbook(
                args.file,
                dry_run=args.dry_run,
                limit=args.limit,
                offset=args.offset,
                report_path=args.report,
                purge_demo=args.purge_demo,
            )
        )
    if args.command == "import-reverse":
        return asyncio.run(_import_reverse(args.job, reason=args.reason, actor_username=args.actor))
    if args.command == "import-reconcile":
        return asyncio.run(
            _import_reconcile(
                args.job,
                theirs_path=args.theirs,
                sign_off=args.sign_off,
                actor_username=args.actor,
            )
        )
    if args.command == "import-cutover":
        if args.list_maps or args.draft_map:
            return _cutover_maps_command(args)
        return asyncio.run(
            _pharmacy_export(
                args.file,
                branch=args.branch,
                switch_date=args.switch_date,
                dry_run=args.dry_run,
                report_path=args.report,
                actor_username=args.actor,
                map_ref=args.map,
                save_map_as=args.save_map,
            )
        )
    if args.command == "catalog-import":
        return asyncio.run(_catalog_seed(args.file, args.source, args.update_prices))
    if args.command == "skeleton-sale":
        return asyncio.run(_skeleton_sale(args.barcode, args.qty, args.print_host, args.out_file))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
