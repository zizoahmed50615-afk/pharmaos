"""Prove that a request waits on a row lock it did not take itself.

The gap this closes, found twice on 22 Dec (C5, C7): a race test that asserts "the outcome
is still correct" cannot tell the lock it names from any other lock on the same row,
because an incidental UPDATE serialises the two requests just as well. Both of those tests
stayed green with their `FOR UPDATE` removed.

How it makes the claim checkable:

1. `hold_row` takes the row on its OWN connection (`NullPool`, disposed on exit), so the
   request under test blocks on a lock it never took.
2. `assert_blocked` observes the wait FOR A SPECIFIC BACKEND with `pg_blocking_pids(pid)`:
   the holder's pid must appear as the blocker. Not "some lock is waiting", and NOT the
   relation + `NOT granted` filter - a blocked `SELECT ... FOR UPDATE` waits on a TUPLE
   lock whose relation row reads as granted, so that filter reports nothing while the
   request is visibly stuck. That mistake cost two attempts on 22 Dec.
3. The task must still be pending while the wait is observed; only then is the row released.
4. `assert_not_blocked` is the negative control: with nothing held, the SAME request must
   finish. Without it the harness proves "it blocked", not "it blocked on the lock I named".

The waiter never runs on the test's fixture session: a waiter that is blocked when a test
fails poisons that session, and the next query on it blocks forever.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


def _dsn() -> str:
    return os.environ["TEST_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)


class Held:
    """The row this connection holds, and the pid holding it."""

    def __init__(self, session: AsyncSession, pid: int, relation: str) -> None:
        self._session = session
        self.pid = pid
        self._relation = relation

    async def blocked_by_me(self) -> list[int]:
        rows = (
            await self._session.execute(
                text(
                    "SELECT pid FROM pg_stat_activity"
                    " WHERE :h = ANY(pg_blocking_pids(pid)) AND pid <> :h"
                ).bindparams(h=self.pid)
            )
        ).scalars()
        return list(rows)

    async def release(self) -> None:
        await self._session.rollback()


@asynccontextmanager
async def waiter_session() -> AsyncIterator[tuple[AsyncSession, int]]:
    """A primed connection for the request under test's own read.

    Primed on purpose: the connection is opened and its pid read BEFORE the request runs,
    so the harness never races the pool's first connect. A waiter still connecting when the
    poll starts looks exactly like "never waited", which is one of the two false negatives
    this harness cost on 22 Dec.
    """
    engine = create_async_engine(_dsn(), poolclass=NullPool)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    try:
        pid = int((await session.execute(text("SELECT pg_backend_pid()"))).scalar_one())
        yield session, pid
    finally:
        await session.rollback()
        await session.close()
        await engine.dispose()


@asynccontextmanager
async def hold_row(relation: str, row_id: uuid.UUID) -> AsyncIterator[Held]:
    """Hold one row FOR UPDATE on a connection of its own."""
    assert relation.isidentifier(), relation
    engine = create_async_engine(_dsn(), poolclass=NullPool)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    try:
        pid = int((await session.execute(text("SELECT pg_backend_pid()"))).scalar_one())
        await session.execute(
            # The noqa sits on the line ruff flags, which is the one carrying the f-string: black
            # split this call, and a suppression that ends up on the closing paren suppresses
            # nothing - it reads as one and the finding returns.
            text(
                f"SELECT id FROM {relation} WHERE id = :i FOR UPDATE"  # noqa: S608 - test-built probe SQL over fixed table names
            ).bindparams(i=row_id)
        )
        yield Held(session, pid, relation)
    finally:
        await session.rollback()
        await session.close()
        await engine.dispose()


async def assert_blocked(
    held: Held,
    task: asyncio.Task[Any],
    *,
    # The deadline is this harness's own poll budget, not a caller's cancellation policy: it exists
    # so a lock that never appears fails in ten seconds instead of hanging the suite.
    timeout: float = 10.0,  # noqa: ASYNC109
    what: str = "the request",
) -> list[int]:
    """The task is still running AND a backend is waiting because of this row lock."""
    deadline = asyncio.get_running_loop().time() + timeout
    waiting: list[int] = []
    while asyncio.get_running_loop().time() < deadline:
        waiting = await held.blocked_by_me()
        if waiting:
            break
        await asyncio.sleep(0.05)
    assert waiting, f"no backend was blocked by pid {held.pid}: {what} never waited on that row"
    assert not task.done(), f"{what} finished while the row was held"
    return waiting


async def assert_not_blocked(
    call: Callable[[], Awaitable[Any]],
    *,
    # Same reason as assert_blocked: the negative control needs its own deadline.
    timeout: float = 20.0,  # noqa: ASYNC109
    what: str = "the request",
) -> Any:
    """The negative control: with nothing held, the same request must simply finish."""
    try:
        return await asyncio.wait_for(call(), timeout=timeout)
    except TimeoutError:  # pragma: no cover - a failure of the harness, not of the product
        raise AssertionError(
            f"{what} did not finish with nothing held: the harness is wrong"
        ) from None
