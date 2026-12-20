"""The device code answers when the status read does not.

THE DEFECT THIS PINS, found by the about lane on 2026-12-20: every consumer of the hwid - the
shell's recovery card, setup, settings, login, the about card - read it from
`GET /api/v1/license/status`, which is the exact endpoint whose failure produces the "could not
read the licence" state. A device code is what a pharmacy reads out to get support, so a support
call that begins "open about and read me the code" failed on exactly the screen where something
was wrong, and the card could not tell "this device has no code" from "we could not read it".

The split is the fix, and it is only a fix if the narrow read survives what the wide read does not:
  1. the device read answers when the status read fails for a reason that is not the licence;
  2. it answers from the snapshot, with no session and no database, so the failure it must survive
     is one it cannot even reach;
  3. it sends the hwid and nothing else - every field added here is a new way for the read to fail;
  4. it is allowlisted exactly where status is, because it exists for the states status fails in;
  5. a device whose state never loaded says so (503) instead of answering a null code, so the card
     can never print "no code" for a device that has one.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest

from pharmaos_api.errors import ErrorCode
from pharmaos_api.licensing import recovery, runtime
from pharmaos_api.main import create_app

HWID = "PHAR-AAAA-BBBB-CCCC-DDDD"


def _client(app: object) -> httpx.AsyncClient:
    """A client that reports a server error as a 500 instead of re-raising it.

    The point of the first test is what the TWO reads answer when the wide one raises, so the
    exception has to be observable as a response - `raise_app_exceptions=True` would stop at the
    status call and never reach the device call.
    """
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)  # type: ignore[arg-type]
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


def _device_is(monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> None:
    """Put ONE state under both reads.

    The suite-wide `_active_license` fixture patches `runtime.get_state` for every test, so a
    `set_state` here would be shadowed by it. Patching the same function again, later, is what
    makes the state this file describes the state the middleware and the route both see.
    """
    state = runtime.LicenseRuntimeState(**kwargs)  # type: ignore[arg-type]
    monkeypatch.setattr(runtime, "get_state", lambda: state)


@pytest.fixture()
async def active_client() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(license_scheduler=False)
    async with _client(app) as client:
        yield client


# ---------------------------------------------------------------------------
# 1. The split, proved by the failure it exists for
# ---------------------------------------------------------------------------


async def test_the_device_read_answers_when_the_status_read_fails(
    active_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure in the status read's own path leaves the device read answering.

    `recovery.live_view` is the correction the status read applies on top of the snapshot: it is
    the one thing the device read does not need, because the correction can only ever rewrite the
    status, never the hwid. A future change that lets it raise (a provider that stops swallowing,
    a row read that surfaces instead of falling back) takes the status read down and must not take
    the code with it - which is the whole reason the two reads are separate routes.
    """
    _device_is(monkeypatch, status=runtime.STATUS_ACTIVE, hwid=HWID)

    async def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("the live correction could not be applied")

    monkeypatch.setattr(recovery, "live_view", _boom)

    status = await active_client.get("/api/v1/license/status")
    assert status.status_code >= 500, (
        "this test is only meaningful while the full status read is failing; it answered "
        f"{status.status_code}, so the failure it exists to survive is not being produced"
    )

    device = await active_client.get("/api/v1/license/device")
    assert device.status_code == 200
    body = device.json()
    assert body["success"] is True
    assert body["data"]["hwid"] == HWID


async def test_the_device_read_issues_no_sql_at_all(
    active_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The architectural half of the same claim: it never asks the database anything.

    The status read goes to the row for the live tamper correction, so a database that answers
    wrongly, slowly or not at all is inside its path. The device read answers from the snapshot the
    process already holds, and this counts the statements it issues: zero. That is the property
    that makes it survive what the wide read does not, and it is measured rather than asserted from
    the shape of the code.

    (The app-level branch guard still resolves a request session for every route; it opens no
    connection unless the request references a branch, and this one references none. What this test
    pins is that no statement is executed, which is what a database failure would have to interrupt.)
    """
    from sqlalchemy import event

    from pharmaos_api.db import get_engine

    _device_is(monkeypatch, status=runtime.STATUS_ACTIVE, hwid=HWID)
    engine = get_engine()
    seen: list[str] = []

    def _record(*args: object) -> None:
        # before_cursor_execute(conn, cursor, statement, parameters, context, executemany)
        seen.append(str(args[2]))

    event.listen(engine.sync_engine, "before_cursor_execute", _record)
    try:
        device = await active_client.get("/api/v1/license/device")
        assert device.status_code == 200
        device_statements = list(seen)
        seen.clear()
        status = await active_client.get("/api/v1/license/status")
        assert status.status_code == 200
        status_statements = list(seen)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _record)

    assert device_statements == [], (
        "the device read is supposed to answer from the snapshot; it issued "
        f"{device_statements}"
    )
    assert status_statements, (
        "the status read is supposed to go to the row for the live correction; it issued no SQL, "
        "so this test is comparing against the wrong route"
    )


# ---------------------------------------------------------------------------
# 2. The shape: the code and nothing else
# ---------------------------------------------------------------------------


async def test_the_device_read_sends_the_hwid_and_nothing_else(
    active_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not the state, not the dates, not the payload.

    A narrower read is what lets it answer while the wide read is failing. Every licence fact added
    here would be one more thing that has to be readable for a support call to start, and one more
    fact leaving an unauthenticated surface.
    """
    _device_is(monkeypatch, status=runtime.STATUS_ACTIVE, hwid=HWID)
    res = await active_client.get("/api/v1/license/device")
    assert res.status_code == 200
    assert set(res.json()["data"]) == {"hwid"}


async def test_the_device_read_and_the_status_read_send_the_same_code(
    active_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One fact, one value. Two reads of the hwid that disagree would be a support call about
    which code is the real one."""
    _device_is(monkeypatch, status=runtime.STATUS_ACTIVE, hwid=HWID)
    status = (await active_client.get("/api/v1/license/status")).json()["data"]
    device = (await active_client.get("/api/v1/license/device")).json()["data"]
    assert device["hwid"] == status["hwid"] == HWID


# ---------------------------------------------------------------------------
# 3. Allowlisted exactly where status is
# ---------------------------------------------------------------------------


async def test_an_unlicensed_device_can_read_its_code(
    active_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unlicensed device is the one most likely to be read out over the phone: it cannot print
    a receipt, so the code is the whole support conversation."""
    _device_is(monkeypatch, status=runtime.STATUS_UNLICENSED, hwid=HWID, needs_activation=True)
    device = await active_client.get("/api/v1/license/device")
    assert device.status_code == 200
    assert device.json()["data"]["hwid"] == HWID
    # And the confinement is still a confinement: a non-allowlisted route stays refused.
    blocked = await active_client.get("/api/v1/users")
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == ErrorCode.LICENSE_REQUIRED


async def test_a_flagged_device_can_read_its_code(
    active_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tampered device wakes into a full-screen recovery card. Refusing the code there would
    confine the recovery to a screen that cannot print what the recovery needs."""
    _device_is(monkeypatch, status=runtime.STATUS_TAMPER, hwid=HWID)
    device = await active_client.get("/api/v1/license/device")
    assert device.status_code == 200
    assert device.json()["data"]["hwid"] == HWID
    blocked = await active_client.get("/api/v1/users")
    assert blocked.status_code == 423


def test_the_allowlist_is_one_list_and_the_device_route_is_in_it() -> None:
    """Named so that widening the confinement, or narrowing the recovery allowlist, shows up as a
    diff on a list instead of a screen that silently lost the code."""
    from pharmaos_api import middleware

    assert ("GET", "/api/v1/license/device") in middleware.TAMPER_RECOVERY_PATHS


# ---------------------------------------------------------------------------
# 4. No state means no answer, never a null code
# ---------------------------------------------------------------------------


async def test_a_device_whose_state_never_loaded_says_so_instead_of_answering_null(
    active_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one failure the narrow read cannot survive is the snapshot not existing at all.

    It must say that (503, the same code the status read uses) rather than answer
    `hwid: null`, because a null is indistinguishable from "this device has no code" - the exact
    conflation the split exists to remove.
    """
    monkeypatch.setattr(runtime, "get_state", lambda: None)
    res = await active_client.get("/api/v1/license/device")
    assert res.status_code == 503
    body = res.json()
    assert body["success"] is False
    assert body["error"]["code"] == ErrorCode.LICENSE_STATE_ERROR
