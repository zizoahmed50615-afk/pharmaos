"""An unhandled error says what KIND of failure it was, as a field.

Found when a lane's cluster listened on 55432 and the API's default was 5432: activation
answered "Unexpected error. incident d10907d79e63", the exception under it was a bare
ConnectionRefusedError, and it took four log dives to learn that. The class is decided from
the exception's type and SQLSTATE, never its message, and crosses in the envelope's details.
"""

import errno
import socket

import asyncpg
import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import create_async_engine

from pharmaos_api.db import get_session_factory
from pharmaos_api.failure_class import FailureClass, classify_failure


async def test_a_real_refused_connection_is_a_connection_failure() -> None:
    # the lane's exact failure: nothing listening on the port. Port 1 is never a database.
    engine = create_async_engine("postgresql+asyncpg://u:p@127.0.0.1:1/none")
    try:
        with pytest.raises(Exception) as caught:
            async with engine.connect():
                pass
    finally:
        await engine.dispose()
    assert classify_failure(caught.value) is FailureClass.CONNECTION


async def test_a_missing_table_is_a_migration_failure_through_sqlalchemy() -> None:
    async with get_session_factory()() as session:
        with pytest.raises(DBAPIError) as caught:
            await session.execute(text("select * from table_that_was_never_migrated"))
    assert classify_failure(caught.value) is FailureClass.MIGRATION


def test_the_other_classes_by_sqlstate_and_type() -> None:
    assert classify_failure(asyncpg.InvalidPasswordError()) is FailureClass.CREDENTIAL
    assert classify_failure(asyncpg.InsufficientPrivilegeError()) is FailureClass.PERMISSION
    assert classify_failure(asyncpg.UndefinedColumnError()) is FailureClass.MIGRATION
    assert classify_failure(asyncpg.CannotConnectNowError()) is FailureClass.CONNECTION
    assert classify_failure(OSError(errno.ECONNREFUSED, "x")) is FailureClass.CONNECTION
    assert classify_failure(socket.gaierror(-2, "x")) is FailureClass.CONNECTION
    assert classify_failure(ValueError("boom")) is FailureClass.UNCLASSIFIED


def test_the_driver_error_under_a_wrapper_is_found_not_hidden() -> None:
    inner = asyncpg.InvalidPasswordError()
    wrapped = OperationalError("select 1", {}, inner)
    assert classify_failure(wrapped) is FailureClass.CREDENTIAL
    chained = RuntimeError("activation failed")
    chained.__cause__ = ConnectionRefusedError(errno.ECONNREFUSED, "refused")
    assert classify_failure(chained) is FailureClass.CONNECTION


def test_the_class_is_decided_from_type_not_message_text() -> None:
    refused_text = ValueError("connection refused")
    password_text = RuntimeError("password authentication failed")
    assert classify_failure(refused_text) is FailureClass.UNCLASSIFIED
    assert classify_failure(password_text) is FailureClass.UNCLASSIFIED


async def test_the_envelope_carries_the_class_and_the_incident_id() -> None:
    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)

    @app.get("/__refused")
    async def refused() -> None:
        raise ConnectionRefusedError(errno.ECONNREFUSED, "Connect call failed")

    @app.get("/__bug")
    async def bug() -> None:
        raise ValueError("a real bug")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        refused_body = (await c.get("/__refused")).json()
        bug_body = (await c.get("/__bug")).json()
    for body, expected in ((refused_body, "connection"), (bug_body, "unclassified")):
        assert body["success"] is False
        assert body["error"]["code"] == "E-SYS-001"
        assert body["error"]["details"]["failure_class"] == expected
        assert len(body["error"]["details"]["incident_id"]) == 12
