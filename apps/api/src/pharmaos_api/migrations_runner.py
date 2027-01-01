"""Python port of packages/db/scripts/apply-migrations.sh (installer decision 7).

Identical semantics to the bash runner, which stays the CI/scratch path:
- every migration file applies in ONE transaction, in filename order;
- applied versions are tracked in ``_pharmaos_migrations``;
- code-defined seeds (RBAC) re-apply on EVERY run — idempotent, "code wins";
- UTF-8 end to end (asyncpg speaks UTF-8 natively — the psql console-codepage
  mojibake class of bugs cannot happen here).

Device path (no bash/psql on the device): asyncpg only. Multi-statement files
with plpgsql bodies work because asyncpg executes parameterless statements
through the simple query protocol.

One deliberate improvement over the bash script: the version INSERT happens
inside the SAME transaction as the migration, so a crash can never leave a
migration applied-but-untracked.
"""

import hashlib
import os
import re
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import asyncpg

from pharmaos_api.config import session_server_settings

# Called with the pending versions BEFORE any of them is applied, but only on
# a database that already has applied migrations (an upgrade — never a fresh
# install). If it raises, nothing is applied (fail-safe, R-05).
BeforePendingHook = Callable[[list[str]], Awaitable[None]]

_MIGRATIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS _pharmaos_migrations (
    version      TEXT PRIMARY KEY,
    applied_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    content_hash TEXT
);
"""


class MigrationError(RuntimeError):
    """A migration failed; the transaction (and version row) rolled back."""


class MigrationTimeoutError(MigrationError):
    """A migration hit a statement or lock deadline and was rolled back.

    A subclass on purpose: every existing handler that catches MigrationError
    keeps working, and a caller that cares (the restore) can tell a deadline
    apart from a broken migration. The message names the version, which deadline
    fired and the first line of the statement, because the underlying asyncpg
    text ("canceling statement due to statement timeout") says none of that and
    is useless in a support conversation.
    """

    def __init__(
        self,
        message: str,
        *,
        version: str,
        kind: str,
        deadline_seconds: int,
        statement_head: str,
    ) -> None:
        super().__init__(message)
        self.version = version
        self.kind = kind
        self.deadline_seconds = deadline_seconds
        self.statement_head = statement_head


def _content_hash(sql: str) -> str:
    """The sha256 of a migration file's text, as applied.

    Recorded in the ledger row and compared on every run. Text rather than bytes because the runner
    already reads the file as text, and a hash that depended on the decoding would differ between
    two
    machines reading the same file.
    """
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def _statement_head(sql: str, *, limit: int = 120) -> str:
    """First meaningful line of a migration, for the error message."""

    for line in sql.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("--"):
            return stripped[:limit]
    return ""


def _migration_deadlines(
    *, statement_timeout: int | None = None, lock_timeout: int | None = None
) -> tuple[int, int]:
    """The two deadlines, from settings unless the caller overrides them."""

    from pharmaos_api.config import get_settings

    settings = get_settings()
    statement = (
        settings.migration_statement_timeout_seconds
        if statement_timeout is None
        else statement_timeout
    )
    lock = settings.migration_lock_timeout_seconds if lock_timeout is None else lock_timeout
    if statement <= 0 or lock <= 0:
        # Zero is the state this change removes, not a way to disable it: a
        # deadline quietly set to zero during an incident is the bug again.
        raise MigrationError(
            "migration deadlines must be positive "
            f"(statement_timeout={statement}, lock_timeout={lock})"
        )
    return int(statement), int(lock)


async def _apply_deadlines(conn: object, *, statement: int, lock: int) -> None:
    """Set both deadlines on this session, server-side.

    SET cannot take bind parameters, and both values are validated ints, so the
    interpolation is safe. Server-side rather than asyncpg's command_timeout:
    the server cancels the statement, aborts the transaction, releases the locks
    and writes the reason to its log; a client-side cancel only asks.
    """

    await conn.execute(f"SET statement_timeout = '{int(statement)}s'")  # type: ignore[attr-defined]
    await conn.execute(f"SET lock_timeout = '{int(lock)}s'")  # type: ignore[attr-defined]


def _frozen_data_dir() -> Path | None:
    """PyInstaller onedir data root (sys._MEIPASS = <install>
    esourcespi    _internal) when frozen; None in dev/CI."""
    import sys

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / "pharmaos-data"
    return None


def default_migrations_dir() -> Path:
    """Frozen device bundle -> PHARMAOS_MIGRATIONS_DIR -> repo layout."""
    env = os.environ.get("PHARMAOS_MIGRATIONS_DIR")
    if env:
        return Path(env)
    frozen = _frozen_data_dir()
    if frozen is not None:
        return frozen / "migrations"
    # .../apps/api/src/pharmaos_api/migrations_runner.py -> repo root
    repo_root = Path(__file__).resolve().parents[4]
    return repo_root / "supabase" / "migrations"


def default_seeds_dir() -> Path:
    env = os.environ.get("PHARMAOS_SEEDS_DIR")
    if env:
        return Path(env)
    frozen = _frozen_data_dir()
    if frozen is not None:
        return frozen / "seeds"
    repo_root = Path(__file__).resolve().parents[4]
    return repo_root / "packages" / "db" / "seeds"


def _load_migrations(migrations_dir: Path) -> list[tuple[str, str]]:
    return [
        (file.stem, file.read_text(encoding="utf-8"))
        for file in sorted(migrations_dir.glob("*.sql"))
    ]


def _load_seeds(seeds_dir: Path) -> list[tuple[str, str]]:
    return [
        (file.name, file.read_text(encoding="utf-8")) for file in sorted(seeds_dir.glob("*.sql"))
    ]


def _dsn_user(dsn: str) -> str:
    """The user part of a DSN, for messages only - never the password."""
    try:
        return dsn.split("://", 1)[1].split("@", 1)[0].split(":", 1)[0]
    except IndexError:
        return "the configured user"


async def _ensure_database_async(dsn: str) -> None:
    """Create the target database when the cluster is fresh (device-init
    provisioned the CLUSTER; the app database is created on first migrate)."""
    import asyncpg as _ap

    try:
        conn = await _ap.connect(dsn)
        await conn.close()
        return
    except _ap.InvalidCatalogNameError:
        pass
    except _ap.InvalidPasswordError as exc:
        # The usual cause is a device whose application role was never
        # provisioned (or whose keystore password no longer matches it). Say so
        # in one line a person can act on instead of a traceback.
        raise MigrationError(
            "cannot connect to the database to create it: the credentials were "
            f"refused for {_dsn_user(dsn)} (a fresh device provisions its roles "
            "during migrate, so a refusal here usually means the keystore password "
            "no longer matches the cluster)"
        ) from exc
    dbname = dsn.rsplit("/", 1)[1].split("?")[0]
    # CREATE DATABASE cannot take a bind parameter, so the identifier is validated
    # strictly (it comes from operator config, never from a request) and quoted.
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", dbname):
        raise MigrationError(f"Refusing to create database with unsafe name: {dbname!r}")
    admin_dsn = dsn.rsplit("/", 1)[0] + "/postgres"
    conn = await _ap.connect(admin_dsn)
    try:
        # Same deadlines as the migration session: CREATE DATABASE can block on a
        # template being in use, and this runs before any swap, so failing fast
        # costs nothing while hanging costs a request that never returns.
        statement_deadline, lock_deadline = _migration_deadlines()
        await _apply_deadlines(conn, statement=statement_deadline, lock=lock_deadline)
        await conn.execute(f'CREATE DATABASE "{dbname}"')
    finally:
        await conn.close()


async def run_migrations_async(
    dsn: str,
    *,
    migrations: list[tuple[str, str]],
    seeds: list[tuple[str, str]],
    before_pending: BeforePendingHook | None = None,
    statement_timeout: int | None = None,
    lock_timeout: int | None = None,
) -> dict[str, object]:
    """Apply pre-loaded migrations + seeds. ``migrations``/``seeds`` carry
    (version-or-filename, sql) — loaded synchronously by run_migrations().

    ``before_pending`` (upgrade safety, R-05) runs once, before the first
    pending migration, when the database already has applied versions. A
    failure aborts the whole run with :class:`MigrationError`: no migration
    and no seed is applied, so the device keeps its pre-upgrade state.

    Every statement runs under a server-side statement_timeout and lock_timeout
    (settings, overridable per call for tests). Without them a blocked statement
    waits forever, and the callers that matter — boot and the post-restore phase
    — then never reach their own error handling."""
    statement_deadline, lock_deadline = _migration_deadlines(
        statement_timeout=statement_timeout, lock_timeout=lock_timeout
    )
    await _ensure_database_async(dsn)

    applied: list[str] = []
    skipped: list[str] = []
    seed_names: list[str] = []

    conn = await asyncpg.connect(dsn, server_settings=session_server_settings())
    try:
        await _apply_deadlines(conn, statement=statement_deadline, lock=lock_deadline)
        await conn.execute(_MIGRATIONS_TABLE_SQL)
        # A LEDGER ROW RECORDS WHAT WAS APPLIED, NOT JUST WHOSE NAME IT HAD. The table was keyed on
        # the
        # file stem alone, so a migration edited after release was a no-op on every database that
        # had
        # applied it - and invisible: fresh installs got the fix, existing installs kept the old
        # body,
        # and both paths were green. It happened three times to one audit-chain file on 2026-12-20
        # (the
        # anchor's constraint name, the append's advisory lock), found by check-upgrade-path.
        # The column arrives on existing databases here rather than in a migration, because a
        # migration
        # cannot fix the ledger it is recorded in.
        await conn.execute(
            "ALTER TABLE _pharmaos_migrations ADD COLUMN IF NOT EXISTS content_hash TEXT"
        )
        tracked = await conn.fetch("SELECT version, content_hash FROM _pharmaos_migrations")
        done = {row["version"] for row in tracked}
        recorded = {row["version"]: row["content_hash"] for row in tracked}
        backfilled: list[str] = []
        edited: list[str] = []
        for version, sql in migrations:
            if version not in done:
                continue
            digest = _content_hash(sql)
            was = recorded.get(version)
            if was is None:
                # A row written before the column existed. Its hash is recorded once, from the file
                # as
                # it stands now, and the mismatch check applies from the next run onwards. That is a
                # backfill, not a pass.
                await conn.execute(
                    "UPDATE _pharmaos_migrations SET content_hash = $2 WHERE version = $1",
                    version,
                    digest,
                )
                backfilled.append(version)
                continue
            if was != digest:
                # AN EDIT AFTER RELEASE IS RECORDED, NOT REFUSED. Refusing here would keep a
                # pharmacy
                # from starting at all: the file it applied has been edited, and the app update that
                # carries the edit is the one asking to boot. The rule that must not be broken is a
                # BUILD-TIME one (no migration file is modified after the commit that created it)
                # and
                # the repair is a new migration that re-creates the object; the runtime's job is to
                # make
                # the drift visible in the run's own result, which it does here. Measured on
                # 2026-12-20: three edits to one audit-chain file left every existing install with
                # the
                # pre-edit function bodies while the fresh path was green.
                await conn.execute(
                    "UPDATE _pharmaos_migrations SET content_hash = $2 WHERE version = $1",
                    version,
                    digest,
                )
                edited.append(f"{version}: {was[:12]} -> {digest[:12]}")
                continue

        pending = [version for version, _ in migrations if version not in done]
        if pending and done and before_pending is not None:
            try:
                await before_pending(pending)
            except Exception as exc:
                raise MigrationError(
                    f"pre-migration safeguard failed; {len(pending)} pending "
                    f"migration(s) NOT applied: {exc}"
                ) from exc

        for version, sql in migrations:
            if version in done:
                skipped.append(version)
                continue
            try:
                async with conn.transaction():
                    await conn.execute(sql)
                    await conn.execute(
                        "INSERT INTO _pharmaos_migrations(version, content_hash) VALUES ($1, $2)",
                        version,
                        _content_hash(sql),
                    )
            except (
                asyncpg.exceptions.QueryCanceledError,
                asyncpg.exceptions.LockNotAvailableError,
            ) as exc:
                # 57014 (statement_timeout) / 55P03 (lock_timeout). Both arrive as
                # an ordinary exception, so the transaction has already rolled
                # back and the version row was never written; what is missing is
                # a message a human can act on.
                kind = (
                    "lock"
                    if isinstance(exc, asyncpg.exceptions.LockNotAvailableError)
                    else "statement"
                )
                deadline = lock_deadline if kind == "lock" else statement_deadline
                detail = (
                    "waited more than the lock deadline for a table lock"
                    if kind == "lock"
                    else "ran longer than the statement deadline"
                )
                raise MigrationTimeoutError(
                    f"migration {version} {detail} "
                    f"({deadline}s, {kind}_timeout) and rolled back; "
                    f"statement: {_statement_head(sql)}",
                    version=version,
                    kind=kind,
                    deadline_seconds=deadline,
                    statement_head=_statement_head(sql),
                ) from exc
            except Exception as exc:
                raise MigrationError(f"migration {version} failed and rolled back: {exc}") from exc
            applied.append(version)

        for name, sql in seeds:
            await conn.execute(sql)
            seed_names.append(name)

        # A ledger row whose subtotal disagrees with its line items stays
        # invisible until someone refunds or reports on it (migration 000300
        # deliberately does not repair history). Surface it here, on every
        # migrate/upgrade, so nobody ships a database that already has one.
        try:
            ledger_mismatches = int(
                await conn.fetchval("SELECT count(*) FROM ledger_subtotal_mismatches()") or 0
            )
            if ledger_mismatches:
                samples = await conn.fetch(
                    "SELECT kind, id FROM ledger_subtotal_mismatches() LIMIT 5"
                )
                print(  # noqa: T201 - migrate output is the operator's channel
                    f"WARNING: {ledger_mismatches} ledger row(s) carry a subtotal that does "
                    "not match their line items: "
                    + ", ".join(f"{row['kind']} {row['id']}" for row in samples),
                    file=sys.stderr,
                )
        except Exception:  # a missing helper must never fail a migration
            ledger_mismatches = 0
        # One role-provisioning step, shared with the restore path: the roles a
        # dump needs are created before pg_restore, and the application role gets
        # its least-privilege shape (and its device password, if configured) on
        # first install. Idempotent, so it runs on every migrate.
        try:
            from pharmaos_api.config import get_settings
            from pharmaos_api.security import keystore
            from pharmaos_api.services import db_roles

            settings = get_settings()
            # The application role's password comes from the device keystore, which
            # is where the installer generates it; config can override it for
            # scratch environments. It never comes from a backup.
            app_password = settings.db_app_password or keystore.get_db_app_password() or ""
            # A developer install has no installer to mint the application role's
            # password, and without one the API cannot connect as app_user at all
            # (readiness: db_unreachable). Mint and STORE it here, exactly like the
            # chain-writer credential below, so the documented migrate is the whole
            # setup and no role needs a hand-run ALTER ROLE.
            if not app_password:
                import secrets as _app_secrets

                app_password = _app_secrets.token_urlsafe(32)
                keystore.set_db_app_password(app_password)
            # A device that predates the chain-writer role has no password for it yet.
            # Mint one here rather than leaving the role unable to log in: this is the
            # same provisioning step that sets the application role's password, and an
            # upgraded device must end up in the state a fresh one does.
            chain_writer_password = keystore.get_chain_writer_password() or ""
            if not chain_writer_password:
                import secrets as _secrets

                chain_writer_password = _secrets.token_urlsafe(32)
                keystore.set_chain_writer_password(chain_writer_password)
            await db_roles.ensure_roles(
                conn,
                {settings.db_app_user},
                app_role=settings.db_app_user,
                app_password=app_password,
                chain_writer_password=chain_writer_password,
            )
        except MigrationError:
            raise
        except Exception as exc:
            # LOUD, and it stops the migrate. A database that migrated without the
            # chain-writer credential looks healthy and cannot append to its clock
            # chain, so activation fails later on a device that passed its install.
            # A warning on stderr with exit 0 is how a pharmacy gets that device.
            raise MigrationError(
                "role provisioning failed, so this database is NOT a usable device: "
                f"{type(exc).__name__}: {exc}. Without the chain-writer credential the "
                "device cannot write clock-chain events and licence activation will "
                "fail. Fix the cause (keystore access, or CREATE ROLE privilege for "
                "the migrating user) and re-run `python -m pharmaos_api.cli migrate`."
            ) from exc
    finally:
        await conn.close()

    return {
        "applied": applied,
        "skipped": skipped,
        "seeds": seed_names,
        "ledger_mismatches": ledger_mismatches,
        # A migration whose file changed after it was applied: recorded here rather than raised,
        # because
        # the app update that carries the edit is the one asking to boot. Build-time is where an
        # edit is
        # refused; this is where it is made visible.
        "edited": edited,
        "backfilled": backfilled,
    }


def run_migrations(
    dsn: str,
    *,
    migrations_dir: Path | None = None,
    seeds_dir: Path | None = None,
    before_pending: BeforePendingHook | None = None,
    statement_timeout: int | None = None,
    lock_timeout: int | None = None,
) -> dict[str, object]:
    """Sync entry point (CLI/backup-restore). Returns applied/skipped/seeds."""
    from pharmaos_api.utils_async import run_coro_sync

    return run_coro_sync(
        run_migrations_async(
            dsn,
            migrations=_load_migrations(migrations_dir or default_migrations_dir()),
            seeds=_load_seeds(seeds_dir if seeds_dir is not None else default_seeds_dir()),
            before_pending=before_pending,
            statement_timeout=statement_timeout,
            lock_timeout=lock_timeout,
        )
    )
