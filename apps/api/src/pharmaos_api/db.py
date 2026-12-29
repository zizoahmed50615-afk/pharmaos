"""Async database engine & session (SQLAlchemy 2.0).

Models MIRROR the SQL schema in supabase/migrations/ — the migrations are the
single source of schema truth (no Alembic; CLAUDE.md database policy).

THE TRANSACTION BOUNDARY (2026-12-17). Durability is decided in ONE place, not
at whatever line happens to call commit():

* `get_session` — the FastAPI dependency — opens the request's transaction and
  commits it once, after the route has returned, and only if the route returned.
  An exception anywhere in the request rolls the whole thing back, so a request
  that failed halfway leaves nothing behind instead of the first half of itself.
* `unit_of_work` — the same boundary for work that is not an HTTP request: CLI
  commands, boot hooks, workers. Anything that writes outside a request opens
  one of these instead of committing inside a service.
* Services never commit. They `flush()` when they need a generated id or a
  constraint checked, and the boundary they were called under decides the
  outcome. `RequestSession.commit` refuses a commit from inside a request, so
  the rule is enforced by a failure rather than by review.

WRITES THAT MUST SURVIVE A FAILURE. The boundary above has one exception, and
it is a category, not a list of accidents: a write that has to outlive the very
failure it records cannot live in the transaction that fails. It opens its own
session and commits before the raise. Every such write is listed here, because
each one was found the same way - something that used to persist stopped
persisting when the boundary tightened, and the tests did not notice because the
old per-write commits had hidden it:

1. `audit_service.record_independent` - a refusal or incident row (a rejected
   login, a blocked over-return, a failed DDI) must survive the 4xx it records.
2. `ddi_service.record_ddi_audit(..., survives_failure=True)` - the DDI refusal's
   audit, written before the refusal that would otherwise roll it back.
3. `auth_service._persist_login_failure` - the failed-attempt counter and the
   lockout deadline. In the request's transaction the counter is discarded with
   the 401, so no attempt is ever counted and there is no brute-force protection
   at all. This one is a security control, not a record of one.
4. `stocktake_service` approval - the attempt is committed on its own session
   before the refusal that flags a recount, so the refusal cannot un-count itself.
5. `catalog_import_jobs` start/retry - job state must outlive the request that
   started or retried it, including the one that failed.
6. `mobile_auth._revoke_family` - a replayed refresh token revokes its whole
   family before the 401, otherwise the revoke is rolled back by the refusal and a
   stolen token keeps working. It needs `commit_request_now` first, because the
   request already holds those rows; that early commit is named and explained at
   the call site.
7. `routers/printer_setup` and `routers/till_printers` - a failed printer test
   and its audit are true whether or not the request returns 503, so they are
   committed immediately before that raise. Without it the screen says "never
   tested" and the owner retries the same closed port; the LAN till's own test
   print wrote its row in the request and lost it every time.
8. The licence clock chain, which appends as the chain_writer role through its own
   factory so the serving process cannot rewrite the chain that audits it.
9. `mobile_pairing.audit(..., survives_failure=True)` - the four mobile refusal rows
   (a login without `mobile.access`, an unreadable grace token, a refused pair
   completion, a refused re-approval). Each one is written immediately before the
   4xx that reports it, so in the request's transaction the refusal erased its own
   record. The flag is explicit because the same helper writes success rows, which
   must stay in the request.
10. `licensing.recovery.accept_restored_history` - the acceptance is committed
    before the stores outside the database are rewritten, so a failed rewrite
    leaves the record of who accepted and a retry that can reseal, instead of a
    500 over a rolled-back acceptance.

The rule for the next one: if the write has to be true even though the request
failed, it cannot be in the request. Give it its own session, commit it, say why
in its docstring, and add it to this list. If it only has to be true when the
request succeeds, it belongs in the request's transaction and must not commit.

AND THE MIRROR, because a list of when to reach for an independent session is
half a rule. The test is not "must this survive a failure" in the abstract but
"if this request fails, is this record still true":

* The login counter - yes. The wrong password was tried whether or not anything
  else in the request succeeded.
* A DDI refusal, a rejected over-return - yes. The refusal is the outcome.
* A refresh-family revoke - yes. The replay happened; the revoke is the response
  to it.
* A cash-discrepancy audit about a close that rolled back - NO. There was no
  close, so a discrepancy recorded against it is a false record, not a durable
  one. It belongs in the request's transaction with the close it describes
  (cashier_service.close_session), which is where it is now. It used to be
  record_independent "so it persists regardless", and that also made it compete
  for the cash_sessions row the close was holding: one wrong decision, two bugs.
* A refused role change that would leave the pharmacy with no administrator - NO,
  and it was never independent: the guard raises before writing anything. What
  looked like a durability question there was a missing boundary commit in the
  test that raced two changes.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.exc import TimeoutError as _PoolExhausted
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from pharmaos_api.config import get_settings
from pharmaos_api.errors import ApiError, ErrorCode

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_request_session_factory: async_sessionmaker["RequestSession"] | None = None

logger = logging.getLogger(__name__)


class CommitOutsideBoundaryError(RuntimeError):
    """A commit() was attempted while a request owned the transaction.

    Raised by `RequestSession.commit`. It is a programming error, not a runtime
    condition: the caller is a service that should have flushed. The message
    names the rule so the fix is obvious from the traceback alone.
    """


class RequestSession(AsyncSession):
    """The one session an HTTP request runs in.

    `commit()` is refused unless the boundary itself is calling it. A service
    that commits would end the request's transaction early and leave everything
    after it in a second, independent one — which is exactly the shape that let a
    request persist half of itself. The guard turns that into an exception at the
    call site instead of a partial write nobody notices.

    `flush()` is always allowed: it makes rows visible and surfaces constraint
    violations inside the route, which is what a service actually needs.
    """

    _at_boundary: bool = False

    async def commit(self) -> None:
        if not self._at_boundary:
            raise CommitOutsideBoundaryError(
                "session.commit() inside a request: the request owns the transaction "
                "and commits it once when the route returns. Use session.flush() to "
                "make rows visible and to surface constraint violations."
            )
        await super().commit()


async def settle(session: AsyncSession) -> None:
    """End the unit of work the way this session allows.

    A service is not the transaction owner inside a request - the boundary commits
    once, when the route returns - so a service flushes. Called directly (a script,
    a test, a job) the caller IS the owner and gets a real commit. Written as one
    function so the rule is stated once instead of at each call site.
    """
    if isinstance(session, RequestSession):
        await session.flush()
    else:
        await session.commit()


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        # The session timezone carries EVERY local-day semantic (Z-report,
        # daily invoice sequences, report date windows, CURRENT_DATE). Without
        # it a docker PG defaults to UTC and a 00:30-local sale lands on the
        # wrong day — "today" reports silently go empty.
        _engine = create_async_engine(
            get_settings().async_database_url,
            # The pool is DECLARED, not inherited from SQLAlchemy's defaults. A device
            # serves one pharmacy: a handful of tills, one dashboard, the mobile app.
            # The number is not a capacity target, it is the ceiling on what a stuck
            # request can pin - and a request can be stuck for a while: the print route
            # holds its session across `asyncio.to_thread(send_raw, ...)` for the length
            # of the printer timeout, so a printer that has gone quiet holds a
            # connection. Fifteen is the default this used to run on by accident;
            # written down, it is a decision someone can check and change.
            pool_size=5,
            max_overflow=10,
            # A saturated pool must answer, not hang: 30 s of waiting then a 500 is
            # the worst of both (the till stalls AND the client is told the wrong
            # thing). Five seconds is longer than any healthy checkout and short
            # enough that the refusal reaches the screen.
            pool_timeout=5,
            pool_pre_ping=True,
            connect_args={"server_settings": {"timezone": get_settings().device_timezone}},
        )
    return _engine


_chain_writer_factory: async_sessionmaker[AsyncSession] | None = None


def get_chain_writer_session_factory() -> async_sessionmaker[AsyncSession]:
    """A session factory for the clock-chain append ONLY.

    The serving process must not be able to rewrite the chain it is audited by, so the
    append does not run as the application role (which is REVOKEd) and does not run as
    the owner. It runs as chain_writer: INSERT on license_clock_events and nothing else,
    so the credential cannot read the chain back, change a row, or touch another table.

    DELIBERATE EXCEPTION to the one-transaction rule: this is its own transaction by
    construction (a different role, a different connection), which is why it is not
    part of the request's. `licensing/chain.py` is the only writer.
    """
    global _chain_writer_factory
    if _chain_writer_factory is None:
        url = get_settings().resolved_chain_writer_url
        if not url:
            raise RuntimeError(
                "no chain-writer credential on this device: run migrate so role "
                "provisioning can create the chain_writer login (migration "
                "20261212002100). The clock-chain append would dial "
                f"{get_settings().chain_writer_target}"
            )
        _chain_writer_factory = async_sessionmaker(
            create_async_engine(
                url,
                pool_pre_ping=True,
                connect_args={"server_settings": {"timezone": get_settings().device_timezone}},
            ),
            expire_on_commit=False,
        )
    return _chain_writer_factory


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """A plain session factory: tests, CLI bodies, and the few services that own
    a job's transaction (see `unit_of_work`). Request sessions come from
    `_get_request_session_factory` and carry the commit guard."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


def _get_request_session_factory() -> async_sessionmaker[RequestSession]:
    global _request_session_factory
    if _request_session_factory is None:
        _request_session_factory = async_sessionmaker(
            get_engine(), class_=RequestSession, expire_on_commit=False
        )
    return _request_session_factory


async def _rollback_quietly(session: AsyncSession) -> None:
    """Discard the transaction without masking the error that caused it.

    When PostgreSQL dies mid-request the connection is already gone, so the
    rollback raises ConnectionDoesNotExistError and would replace the real error
    (or, worse, turn a failed sale into an unhandled 500 stack).
    """
    try:
        await session.rollback()
    except Exception as exc:  # noqa: BLE001 - a dead socket cannot be rolled back
        logger.warning("rollback after a lost connection failed: %s", exc)


async def _close_quietly(session: AsyncSession) -> None:
    try:
        await session.close()
    except Exception as exc:  # noqa: BLE001 - a dead socket cannot be closed
        logger.warning("session close after a lost connection failed: %s", exc)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency — ONE transaction per request.

    Opened when the request starts, committed once after the route returns, and
    rolled back on any exception, including one raised while committing. The
    commit happens before the response leaves the process, so a request can never
    answer 200 for work that was not made durable.

    Wave 1 §1: when PostgreSQL dies mid-request the connection is already gone,
    so the rollback that closing the session performs raises
    ConnectionDoesNotExistError and would replace the real error (or, worse,
    turn a failed sale into an unhandled 500 stack). The dead connection is
    discarded by the pool either way; closing must never mask the outcome.
    """
    session = _get_request_session_factory()()
    try:
        yield session
        session._at_boundary = True
        try:
            await session.commit()
        finally:
            session._at_boundary = False
    except _PoolExhausted as exc:
        # Every connection is busy. This is NOT a dead database and NOT a licence
        # refusal, so it gets its own code and a Retry-After: a client can branch on
        # it and wait, where a 500 told it the request was broken.
        #
        # THIS CLAUSE SITS AFTER THE COMMIT, NOT AROUND IT. Written the other way it
        # replaced the boundary commit instead of widening its errors: the statements
        # after `yield` became this handler's body, unreachable behind the raise, and
        # every request answered 200 for work that was never committed - a duplicate
        # username included. The 503 is about a connection that could not be
        # acquired, so it belongs on the same try that yields, below the commit it
        # must never replace.
        await _rollback_quietly(session)
        raise ApiError(
            ErrorCode.DEVICE_BUSY,
            503,
            headers={"Retry-After": "2"},
        ) from exc
    except BaseException:
        await _rollback_quietly(session)
        raise
    finally:
        await _close_quietly(session)


async def commit_request_now(session: AsyncSession, *, why: str) -> None:
    """End the request's transaction HERE, on purpose, and say why.

    The one caller is the till registry change (`routers/tills.py`): the row must
    be durable before the edge gateway is reloaded, because the compensating
    action — put the previous gateway config back — only means anything if the
    database either has the row or has not. Committing at the boundary instead
    would leave the gateway running a config the database never recorded.

    `why` is required and is a sentence for the next reader: this call is a
    deliberate hole in the one-transaction rule, and a hole with no reason
    written next to it is how the rule got lost the first time.
    """
    if not why or not why.strip():
        raise ValueError("commit_request_now needs a reason")
    if not isinstance(session, RequestSession):
        # Not a request session (CLI, worker, test): an ordinary commit is the
        # same thing there, and the caller already owns its boundary.
        await session.commit()
        return
    session._at_boundary = True
    try:
        await session.commit()
    finally:
        session._at_boundary = False


@asynccontextmanager
async def unit_of_work() -> AsyncIterator[AsyncSession]:
    """The boundary for work that is not an HTTP request.

    CLI commands, boot hooks and workers write through this instead of letting a
    service commit: same rule, same single commit at the end, same rollback when
    the body raises. `async with unit_of_work() as session:` is the whole
    contract — the session is usable exactly like a request's.
    """
    session = get_session_factory()()
    try:
        yield session
        await session.commit()
    except BaseException:
        await _rollback_quietly(session)
        raise
    finally:
        await _close_quietly(session)


async def reset_engine() -> None:
    """Dispose and rebuild the pool after a cluster-level restore."""

    global _engine, _session_factory, _request_session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
    _request_session_factory = None
