"""What kind of failure an unhandled error was, as a value rather than a traceback.

Why this exists: a fresh install pointed at a database that is not listening answered
"Unexpected error. incident 1234", and the only way to learn it was a refused connection was
four trips through the log. The class is decided from the exception's TYPE and SQLSTATE, never
from its message text, walks the cause chain (SQLAlchemy wraps the driver's error, which wraps
the OS's), and is a small closed set so a screen can say which without parsing anything.

    connection    the database (or another service) could not be reached at all
    credential    it was reached and refused the login
    permission    it was reached and the role may not do this
    migration     it was reached and a table, column or function this code expects is missing
    unclassified  none of the above; the traceback in the log is the only evidence
"""

from __future__ import annotations

import errno
import socket
from enum import StrEnum

import asyncpg


class FailureClass(StrEnum):
    CONNECTION = "connection"
    CREDENTIAL = "credential"
    PERMISSION = "permission"
    MIGRATION = "migration"
    UNCLASSIFIED = "unclassified"


_CONNECTION_ERRNOS = {
    errno.ECONNREFUSED,
    errno.ECONNRESET,
    errno.ENETUNREACH,
    errno.EHOSTUNREACH,
    errno.ETIMEDOUT,
}
# SQLSTATE classes and codes, from the Postgres manual (appendix A).
_CREDENTIAL_SQLSTATES = {"28000", "28P01"}
_PERMISSION_SQLSTATES = {"42501"}
_MIGRATION_SQLSTATES = {"42P01", "42703", "42883"}  # undefined table / column / function
_CONNECTION_SQLSTATE_PREFIXES = ("08",)  # connection exception
_STARTUP_SQLSTATES = {"57P03"}  # cannot_connect_now: the server is still starting


def _classify_one(exc: BaseException) -> FailureClass | None:
    sqlstate = getattr(exc, "sqlstate", None)
    if isinstance(sqlstate, str):
        if sqlstate in _CREDENTIAL_SQLSTATES:
            return FailureClass.CREDENTIAL
        if sqlstate in _PERMISSION_SQLSTATES:
            return FailureClass.PERMISSION
        if sqlstate in _MIGRATION_SQLSTATES:
            return FailureClass.MIGRATION
        if sqlstate in _STARTUP_SQLSTATES or sqlstate.startswith(_CONNECTION_SQLSTATE_PREFIXES):
            return FailureClass.CONNECTION
    if isinstance(
        exc, asyncpg.InvalidPasswordError | asyncpg.InvalidAuthorizationSpecificationError
    ):
        return FailureClass.CREDENTIAL
    if isinstance(exc, asyncpg.InsufficientPrivilegeError):
        return FailureClass.PERMISSION
    if isinstance(exc, asyncpg.UndefinedTableError | asyncpg.UndefinedColumnError):
        return FailureClass.MIGRATION
    if isinstance(exc, ConnectionError | socket.gaierror | TimeoutError):
        return FailureClass.CONNECTION
    if isinstance(exc, OSError) and exc.errno in _CONNECTION_ERRNOS:
        return FailureClass.CONNECTION
    return None


def classify_failure(exc: BaseException) -> FailureClass:
    """The most specific class found anywhere in the exception's cause chain.

    Depth-first over __cause__ and __context__, outermost first, with a visited set so a
    cycle cannot loop. A wrapper that classifies as nothing (SQLAlchemy's) never hides the
    driver's error underneath it.
    """
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        current = stack.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        found = _classify_one(current)
        if found is not None:
            return found
        for nxt in (current.__cause__, current.__context__):
            if nxt is not None:
                stack.append(nxt)
        if isinstance(current, BaseExceptionGroup):
            stack.extend(current.exceptions)
        orig = getattr(current, "orig", None)  # SQLAlchemy DBAPIError
        if isinstance(orig, BaseException):
            stack.append(orig)
    return FailureClass.UNCLASSIFIED
