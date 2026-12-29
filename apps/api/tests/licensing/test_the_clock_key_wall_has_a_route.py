"""A device that cannot hold its clock key is offered the action that restores it.

WHY THIS FILE EXISTS. The audit of 27 Dec 2026 (`lockout-ar-a98cfa39.md`, N2) found that
`clock_key_unavailable` - a real state, produced by `state.py` when no link of the key chain
resolves - had NO branch in the HTTP gate. It fell to the unknown-state fallback and answered
503 E-LIC-014, "a licence state this build does not know", for every route except the ones the
fallback exempts. Meanwhile the shell mapped the same word to E-LIC-009 and replaced the upload
button with "restore the device keys first": an action no route in the router performs.

THE CURE IS THE LICENCE FILE. Importing it re-establishes the key, so the gate keeps the recovery
paths open and every other request is refused with the code whose sentence names that action. The
tests below assert the route exists and names the right one; the last test pins the fallback it
used to fall into, so the two cannot be confused again.
"""

from __future__ import annotations

import httpx
import pytest

from pharmaos_api.errors import ErrorCode
from pharmaos_api.licensing import runtime
from pharmaos_api.licensing.runtime import LicenseRuntimeState
from pharmaos_api.main import create_app


@pytest.fixture
async def gate_client() -> httpx.AsyncClient:
    app = create_app(license_scheduler=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture
def clock_key_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        runtime,
        "get_state",
        lambda: LicenseRuntimeState(status=runtime.STATUS_CLOCK_KEY_UNAVAILABLE),
    )


async def test_a_lost_clock_key_does_not_answer_like_an_unknown_state(
    gate_client: httpx.AsyncClient, clock_key_gone: None
) -> None:
    """The defect itself: 503 E-LIC-014 said "this build does not know this state"."""
    res = await gate_client.get("/api/v1/users")
    body = res.json()
    assert body["error"]["code"] != ErrorCode.LICENSE_STATE_UNKNOWN, (
        "clock_key_unavailable still answers as an unknown state, which reads as a build defect "
        "and leaves the pharmacy with no action"
    )
    assert res.status_code == 423
    assert body["error"]["code"] == ErrorCode.LICENSE_KEY_LOST


async def test_the_refusal_names_the_licence_file(
    gate_client: httpx.AsyncClient, clock_key_gone: None
) -> None:
    """A better-worded dead end is still a dead end: the sentence names the action that works."""
    res = await gate_client.get("/api/v1/customers")
    message = res.json()["error"]["message"]
    assert "licence file" in message.lower(), message
    assert "contact support" not in message.lower(), message


async def test_the_status_and_device_reads_stay_open(
    gate_client: httpx.AsyncClient, clock_key_gone: None
) -> None:
    """Support reads the device out over the phone; a locked gate must not refuse the read."""
    for path in ("/api/v1/license/status", "/api/v1/license/device"):
        res = await gate_client.get(path)
        assert res.status_code != 423, (path, res.text)


async def test_activation_is_reachable_because_it_is_the_cure(
    gate_client: httpx.AsyncClient, clock_key_gone: None
) -> None:
    """The upload is the route. If the gate refuses it, the sentence points at nothing."""
    res = await gate_client.post("/api/v1/license/activate", json={})
    assert res.status_code != 423, res.text
    assert res.json().get("error", {}).get("code") != ErrorCode.LICENSE_KEY_LOST


async def test_a_genuinely_unknown_state_still_answers_as_unknown(
    gate_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pair for the branch above: a word this build does not know must NOT borrow its answer."""
    monkeypatch.setattr(
        runtime,
        "get_state",
        lambda: LicenseRuntimeState(status="a_word_from_a_newer_build"),
    )
    res = await gate_client.get("/api/v1/users")
    assert res.status_code == 503
    assert res.json()["error"]["code"] == ErrorCode.LICENSE_STATE_UNKNOWN
