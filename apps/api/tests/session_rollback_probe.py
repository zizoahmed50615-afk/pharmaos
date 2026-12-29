"""A session that a test must roll back, checked while it happens rather than in its source.

The boundary guard (tests/test_transaction_boundary.py) fails any helper that opens its own
session and writes through it without committing. One case is the opposite on purpose: the
draft suite proves that a sale whose boundary commit fails takes the draft clear with it, so
its helper opens a session, writes, and must roll back.

Accepting that by looking for the word "rollback" in the source would be the same mistake as
a docstring that mentions `.commit()`: prose about a rollback is not a rollback. So the
exemption is a context manager that watches the session and fails at exit unless

  * the session actually rolled back, and
  * nothing was flushed after the rollback (a write that lands after the rollback is the
    silent loss this whole family of guards exists to catch), and
  * the session was closed.

The guard test accepts a helper only when it uses this manager, so the source-level marker
and the runtime check are the same thing.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session_factory


@asynccontextmanager
async def session_that_must_roll_back() -> AsyncIterator[AsyncSession]:
    session = get_session_factory()()
    rolled_back = False
    writes_after_rollback = 0

    def _after_rollback(_session: object) -> None:
        nonlocal rolled_back
        rolled_back = True

    def _after_flush(_session: object, _ctx: object) -> None:
        nonlocal writes_after_rollback
        if rolled_back:
            writes_after_rollback += 1

    def _before_execute(*_args: object) -> None:
        # Raw SQL does not go through flush, so an ORM-only counter would miss it. Every
        # statement the session's engine runs after the rollback is one too many.
        nonlocal writes_after_rollback
        if rolled_back:
            writes_after_rollback += 1

    # AsyncSession refuses event listeners ("asynchronous events are not implemented at this
    # time"): the events fire on the synchronous session underneath it.
    target = session.sync_session
    bind = target.get_bind()
    event.listen(target, "after_rollback", _after_rollback)
    event.listen(target, "after_flush", _after_flush)
    event.listen(bind, "before_cursor_execute", _before_execute)
    try:
        yield session
    finally:
        try:
            assert rolled_back, (
                "this helper's session must roll back before it closes: it writes on purpose "
                "and the rollback is the assertion, so a session that ends without one leaves "
                "its rows behind for the next test"
            )
            assert writes_after_rollback == 0, (
                f"{writes_after_rollback} statement(s) ran AFTER the rollback: a write that "
                "lands after the rollback is the silent loss this probe exists to catch"
            )
        finally:
            event.remove(target, "after_rollback", _after_rollback)
            event.remove(target, "after_flush", _after_flush)
            event.remove(bind, "before_cursor_execute", _before_execute)
            await session.close()
