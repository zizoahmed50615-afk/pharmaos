"""A migration with no deadline waits forever, and the callers that matter never
get to handle it.

Two callers matter. The post-restore phase runs migrations AFTER the swap, so a
statement that blocks there leaves a pharmacy on a restored cluster with the
schema between two versions and nobody watching. The boot path awaits migrations
inside the lifespan, so a blocked statement there means the app never becomes
ready and its own except clauses never run, because nothing returns.

These tests pin the deadlines, the two distinct failures they produce, and that a
rolled-back version leaves no trace.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import asyncpg
import pytest

from pharmaos_api.migrations_runner import (
    MigrationError,
    MigrationTimeoutError,
    run_migrations,
)


@pytest.fixture
async def scratch_dsn() -> object:
    # OWNER CONNECTION, deliberately (2026-12-21): the fixture creates, migrates
    # and drops a database - CREATE DATABASE and DDL, which is the owner's work
    # and which app_user may not do. PHARMAOS_QA_OWNER_URL is that connection;
    # when it is unset the suite already runs as the owner and DATABASE_URL is
    # the same thing.
    base = (
        os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ["DATABASE_URL"]
    )
    admin_dsn = base.rsplit("/", 1)[0] + "/postgres"
    dbname = f"pharmaos_deadline_{uuid.uuid4().hex[:8]}"
    dsn = base.rsplit("/", 1)[0] + f"/{dbname}"
    conn = await asyncpg.connect(admin_dsn)
    await conn.execute(f'CREATE DATABASE "{dbname}"')
    await conn.close()
    yield dsn
    conn = await asyncpg.connect(admin_dsn)
    await conn.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')
    await conn.close()


def _tracked(dsn: str) -> list[str]:
    async def _q() -> list[str]:
        conn = await asyncpg.connect(dsn)
        try:
            rows = await conn.fetch("SELECT version FROM _pharmaos_migrations ORDER BY version")
            return [r["version"] for r in rows]
        finally:
            await conn.close()

    return asyncio.run(_q())


def _empty_seeds(tmp_path: object) -> Path:
    """A seeds dir with no .sql in it: otherwise every migration file is also
    executed a second time as a seed (seeds re-apply on every run by design)."""

    seeds = Path(str(tmp_path)) / "seeds"
    seeds.mkdir(exist_ok=True)
    return seeds


def test_statement_deadline_names_the_migration_and_the_deadline(
    scratch_dsn: object, tmp_path: object
) -> None:
    """A slow statement must fail with a message a support conversation can use."""

    slow = tmp_path / "20260101000100_slow_backfill.sql"  # type: ignore[operator]
    slow.write_text(
        "-- a backfill that will not finish\nSELECT pg_sleep(5);\n",
        encoding="utf-8",
    )

    with pytest.raises(MigrationTimeoutError) as raised:
        run_migrations(
            str(scratch_dsn),
            migrations_dir=tmp_path,  # type: ignore[arg-type]
            seeds_dir=_empty_seeds(tmp_path),
            statement_timeout=1,
            lock_timeout=30,
        )

    exc = raised.value
    assert "20260101000100_slow_backfill" in str(exc)
    assert "1s" in str(exc) and "statement_timeout" in str(exc)
    assert "SELECT pg_sleep(5);" in str(exc)
    assert exc.kind == "statement"
    assert exc.deadline_seconds == 1
    # The version row must not be written, so a retry starts where it stopped.
    assert _tracked(str(scratch_dsn)) == []


def test_lock_deadline_is_reported_as_contention_not_as_a_slow_statement(
    scratch_dsn: object, tmp_path: object
) -> None:
    """55P03 and 57014 must stay distinguishable in the message."""

    setup = tmp_path / "20260101000100_create_alpha.sql"  # type: ignore[operator]
    setup.write_text("CREATE TABLE alpha (id int);", encoding="utf-8")
    run_migrations(
        str(scratch_dsn),
        migrations_dir=tmp_path,  # type: ignore[arg-type]
        seeds_dir=_empty_seeds(tmp_path),
    )

    blocker = tmp_path / "20260101000200_alter_alpha.sql"  # type: ignore[operator]
    blocker.write_text("ALTER TABLE alpha ADD COLUMN note text;", encoding="utf-8")

    async def _hold_lock() -> asyncpg.Connection:
        conn = await asyncpg.connect(str(scratch_dsn))
        await conn.execute("BEGIN")
        await conn.execute("LOCK TABLE alpha IN ACCESS EXCLUSIVE MODE")
        return conn

    async def _run_and_release() -> MigrationTimeoutError:
        conn = await _hold_lock()
        try:
            with pytest.raises(MigrationTimeoutError) as raised:
                run_migrations(
                    str(scratch_dsn),
                    migrations_dir=tmp_path,  # type: ignore[arg-type]
                    seeds_dir=_empty_seeds(tmp_path),
                    statement_timeout=30,
                    lock_timeout=1,
                )
            return raised.value
        finally:
            await conn.execute("ROLLBACK")
            await conn.close()

    exc = asyncio.run(_run_and_release())

    assert exc.kind == "lock"
    assert exc.deadline_seconds == 1
    assert "lock deadline" in str(exc)
    assert "20260101000200_alter_alpha" in str(exc)
    # The blocked migration did not commit, so only the first version is tracked.
    assert _tracked(str(scratch_dsn)) == ["20260101000100_create_alpha"]


def test_a_deadline_failure_is_still_a_migration_error(
    scratch_dsn: object, tmp_path: object
) -> None:
    """Every existing handler catches MigrationError; a deadline must land there.

    This is what keeps the boot path working: its handler list is
    UpgradeBlockedError, MigrationError, then the postgres/OS errors. A deadline
    that were a bare RuntimeError would fall through to the catch-all.
    """

    slow = tmp_path / "20260101000100_slow.sql"  # type: ignore[operator]
    slow.write_text("SELECT pg_sleep(5);", encoding="utf-8")

    with pytest.raises(MigrationError) as raised:
        run_migrations(
            str(scratch_dsn),
            migrations_dir=tmp_path,  # type: ignore[arg-type]
            seeds_dir=_empty_seeds(tmp_path),
            statement_timeout=1,
        )

    assert isinstance(raised.value, MigrationTimeoutError)


def test_deadlines_are_positive() -> None:
    with pytest.raises(MigrationError, match="must be positive"):
        run_migrations(
            "postgresql://unused@127.0.0.1:1/unused",
            migrations_dir=None,
            seeds_dir=None,
            statement_timeout=0,
        )
