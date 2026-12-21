"""The pool guard must still be able to fail, and must not blame an innocent test.

The guard fails a test when a connection outlived the previous one and is still inside
a transaction. It is checked at SETUP, before any fixture of the current test has run,
so the answer cannot contain the current test's own session - which is what it used to
contain, and why it was blaming tests for connections that were merely in flight.

Two directions, and the second is the one that gets skipped when a guard is narrowed:

  * the check MUST report a real leak - proved by leaking a connection on purpose and
    calling the check itself, so the proof does not depend on pytest sequencing two
    tests;
  * an ordinary test that uses `db_session` MUST NOT be blamed - proved by this file
    passing.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


async def test_a_leaked_connection_is_reported() -> None:
    """The check can fail: a connection left inside a transaction is found."""
    import os

    from tests.conftest import _leaked_connections

    url = os.environ["TEST_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    conn = await engine.connect()
    await conn.execute(text("SELECT 1"))  # begins a transaction, never ended
    try:
        found = _leaked_connections()
        assert found, "the guard did not see a connection that is idle in transaction"
        assert any("SELECT 1" in row[4] for row in found), f"the guard named {found}"
    finally:
        await conn.close()
        await engine.dispose()


async def test_an_ordinary_session_is_not_blamed(db_session) -> None:  # type: ignore[no-untyped-def]
    """The other direction: a test using the pool normally must not trip the guard."""
    await db_session.execute(text("SELECT 1"))


async def test_a_connection_older_than_this_session_is_not_blamed() -> None:
    """The floor: a backend that predates this run is a dead run's leftover.

    A run killed at the shell ceiling leaves backends behind, and the next run's first
    test used to inherit the blame for them. The floor ignores anything older than the
    session, and this test moves the session's start into the future to prove the floor
    is doing the ignoring - the leak below is real, and it is still not reported.
    """
    import os
    import time

    import tests.conftest as conftest_module
    from tests.conftest import _leaked_connections

    url = os.environ["TEST_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    conn = await engine.connect()
    await conn.execute(text("SELECT 1"))
    saved = list(conftest_module._SESSION_STARTED_AT)
    try:
        # A session that started an hour in the future: every live backend is older.
        conftest_module._SESSION_STARTED_AT[:] = [time.time() + 3600]
        assert _leaked_connections() == [], (
            "the floor did not ignore a backend that predates the session, so a killed "
            "run would still blame the next one"
        )
    finally:
        conftest_module._SESSION_STARTED_AT[:] = saved
        await conn.close()
        await engine.dispose()
