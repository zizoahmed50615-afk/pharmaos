"""A flagged device must be able to authenticate, and to reach nothing else.

The defect this file pins: a cold boot with the tamper flag up has no session, and
POST /auth/login answered 423 while the device was flagged, so the only session that
could clear the flag was one that outlived it. A pharmacy whose machine restarted into
a flag could never clear it - the recovery existed for exactly that person and could
not reach them.

Two assertions, deliberately independent of the gate happening to be broad today:
1. the reachable list is a named constant, so widening the gate cannot silently
   widen the confinement without a diff in this file;
2. a confined session is REFUSED on a route outside that list, and the refusal is a
   refusal (423 with the tamper code), not a redirect that leaves the caller unsure.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from pharmaos_api import middleware
from pharmaos_api.licensing import runtime


class _App:
    """The application behind the gate: answers 200 to anything it is handed."""

    def __init__(self) -> None:
        self.reached: list[str] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.reached.append(scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b'{"ok":true}'})


async def _call(
    gate: middleware.LicenseGateMiddleware, method: str, path: str
) -> tuple[int, str, dict[str, str]]:
    app = _App()
    gate.app = app  # type: ignore[misc]
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await gate(
        {"type": "http", "method": method, "path": path, "headers": [], "query_string": b""},
        receive,
        send,
    )
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    headers = {
        name.decode("latin-1").lower(): value.decode("latin-1")
        for name, value in start.get("headers", [])
    }
    return start["status"], body.decode("utf-8"), headers


@pytest.fixture()
def flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    """The device boots flagged: this is the state a restarted pharmacy wakes into."""
    state = runtime.LicenseRuntimeState(status=runtime.STATUS_TAMPER, diagnostic=None)
    monkeypatch.setattr(middleware.runtime, "get_state", lambda: state)


EXPECTED_REACHABLE = {
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/license/status"),
    # A flagged device is read out to support, and the code is the first thing support asks for.
    ("GET", "/api/v1/license/device"),
    ("POST", "/api/v1/license/activate"),
    ("POST", "/api/v1/license/revocation"),
    ("GET", "/api/v1/license/tamper"),
    ("GET", "/api/v1/license/tamper/history"),
    ("POST", "/api/v1/license/tamper/clear"),
}


def test_the_confined_surface_is_a_named_list_and_this_is_all_of_it() -> None:
    """Widening the confinement is a change to this set, and the diff says so."""
    assert middleware.TAMPER_RECOVERY_PATHS == EXPECTED_REACHABLE


async def test_a_flagged_device_can_sign_in(flagged: None) -> None:
    """Login succeeds on a flagged device: the recovery is for the person locked out."""
    status, _, _ = await _call(
        middleware.LicenseGateMiddleware(None), "POST", "/api/v1/auth/login"
    )
    assert status == 200


async def test_a_confined_session_is_refused_outside_the_list_and_it_is_a_refusal(
    flagged: None,
) -> None:
    """Not a redirect, not a 500: 423 with the tamper code, so the client knows why."""
    status, body, headers = await _call(
        middleware.LicenseGateMiddleware(None), "GET", "/api/v1/reports/inventory-value"
    )
    assert status == 423
    payload = json.loads(body)
    # The tamper code itself, not "some licence error": the client branches on the code.
    assert payload["error"]["code"] == "E-LIC-006"
    # A refusal, not a redirect: no Location header, so nothing follows it and leaves
    # the caller unsure whether the request happened.
    assert "location" not in headers


async def test_the_recovery_routes_are_reachable_while_flagged(flagged: None) -> None:
    """Every route on the list passes the gate, so the cure is never blocked by the flag."""
    for method, path in sorted(EXPECTED_REACHABLE):
        status, _, _ = await _call(middleware.LicenseGateMiddleware(None), method, path)
        assert status == 200, (method, path, status)
