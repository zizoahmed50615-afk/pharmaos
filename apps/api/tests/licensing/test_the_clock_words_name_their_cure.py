"""The two clock words have their own codes and their sentences name the cure.

WHY THIS FILE EXISTS. `clock_ahead` was added to the vocabulary on 25 Dec 2026 (eda623ce,
20261226000900) with
its own status word and a comment stating its cure, and it reached neither the HTTP layer nor the
shell: the
middleware had no branch for it, so it answered normally, and the web's status map had no entry, so
the licence
screen fell through to E-LIC-001 and told a pharmacy to ACTIVATE A LICENCE IT ALREADY HAD. Measured
26 Dec 2026
on a3441b67: apps/web/src/app/(app)/layout.tsx:35-41 listed five statuses and not this one, and
:178 fell back to
E-LIC-001.

AND THE OLDER WORD BORROWED AN ACCUSATION. `clock_error` answered E-LIC-006, whose sentence is
"License
integrity check failed — contact support" - a pharmacy whose CMOS battery died was told its licence
had been
tampered with, and was given no cure.

So these tests assert three things per word: the code is its own, the sentence is not the integrity
sentence, and
the sentence names what settles it - a licence issued at or after this device's last activation.
"""

from __future__ import annotations

import pathlib

from pharmaos_api import errors
from pharmaos_api.errors import ErrorCode

#: The words the cure must be expressed in. status_words.py:29 states it as "a licence issued at or
# after the
#: last activation"; a sentence that does not say this leaves the reader with no next step.
CURE = "on or after this device's last activation"


def test_clock_ahead_has_its_own_code() -> None:
    assert ErrorCode.LICENSE_CLOCK_AHEAD == "E-LIC-012"
    assert ErrorCode.LICENSE_CLOCK_AHEAD != ErrorCode.LICENSE_TAMPER_DETECTED


def test_clock_error_has_no_code_because_it_has_no_producer() -> None:
    """N7 of the 27 Dec audit, decided by the owner: REMOVE THE WALL.

    clock_error was a status word with a screen, a dictionary entry and a code, and nothing that
    ever produced it: clock_ahead is "the clock is ahead", clock_key_unavailable is "the device
    cannot verify the clock at all", and there is no third condition where a clock is readable,
    verifiable and wrong in some other way. Its code is gone, so a wall cannot grow back behind it
    without a code and a sentence to render.
    """
    assert not hasattr(ErrorCode, "LICENSE_CLOCK_DISAGREES")
    # The population is the module's own code table, not a hand-written list: a code that survives
    # anywhere in errors.py is a code a screen can render again.
    assert "E-LIC-013" not in pathlib.Path(errors.__file__).read_text(encoding="utf-8")


def test_clock_ahead_sentence_names_the_cure() -> None:
    sentence = errors._FALLBACK_MESSAGES[ErrorCode.LICENSE_CLOCK_AHEAD]
    assert CURE in sentence, sentence
    assert "integrity check failed" not in sentence.lower(), sentence


async def test_a_persisted_clock_error_lands_on_the_clock_ahead_cure() -> None:
    """A row an older build wrote must not fall to the unknown-state wall: it maps to clock_ahead,
    which is the state that carries the cure."""
    payload = await _refusal(runtime.STATUS_CLOCK_ERROR)
    assert payload["error"]["code"] == "E-LIC-012"
    assert payload["error"]["code"] != "E-LIC-006"
    assert CURE in payload["error"]["message"]


def test_neither_clock_word_is_the_activation_instruction() -> None:
    # The defect was a sentence that passed while saying the wrong thing: a licensed pharmacy was
    # told to
    # activate. Neither clock sentence may carry the activation wording.
    for code in (ErrorCode.LICENSE_CLOCK_AHEAD,):
        sentence = errors._FALLBACK_MESSAGES[code].lower()
        assert "activation required" not in sentence, sentence
        assert "activate" not in sentence.replace("activation", ""), sentence


#
# ------------------------------------------------------------------------------------------------
#
#
# ------------------------------------------------------------------------------------------------
# AND THE WIRE. A sentence table nobody reads is a comment: these drive the gate itself, the way
# test_tamper_login_confinement does, and assert the CODE the client branches on and the sentence
# it shows.

import json  # noqa: E402
from typing import Any  # noqa: E402

import pytest  # noqa: E402

from pharmaos_api import middleware  # noqa: E402
from pharmaos_api.licensing import runtime  # noqa: E402


async def _refusal(status_word: str) -> dict[str, Any]:
    gate = middleware.LicenseGateMiddleware(None)
    gate.app = _App()  # type: ignore[misc]
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            middleware.runtime,
            "get_state",
            lambda: runtime.LicenseRuntimeState(status=status_word, diagnostic=None),
        )
        await gate(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/reports/inventory-value",
                "headers": [],
                "query_string": b"",
            },
            receive,
            send,
        )
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return json.loads(body)


async def test_a_clock_that_ran_ahead_is_refused_with_its_own_code_and_its_cure() -> None:
    payload = await _refusal(runtime.STATUS_CLOCK_AHEAD)
    assert payload["error"]["code"] == "E-LIC-012"
    assert CURE in payload["error"]["message"]
    assert payload["error"]["code"] != "E-LIC-001", "a licensed device was told to activate"

    assert "integrity check failed" not in payload["error"]["message"].lower()
    assert CURE in payload["error"]["message"]


async def test_a_tamper_still_says_it_is_a_tamper() -> None:
    # The other direction: making the clock words honest must not soften the real accusation.
    payload = await _refusal(runtime.STATUS_TAMPER)
    assert payload["error"]["code"] == "E-LIC-006"


# ---------------------------------------------------------------------------
# THE SAME DEFECT ONE LAYER DOWN: an unrecognised state is not "activate".
#
# The gate's last branch answered E-LIC-001 for any status word it did not know, so a device
# holding a status
# written by a different build was told to activate a licence it already had - exactly what the
# clock words did
# to a pharmacy whose CMOS battery died. The shell now has its own code for the same fact
# (E-LIC-014), so the
# two layers cannot disagree about what an unknown state means.
# ---------------------------------------------------------------------------


class _App:
    """The application behind the gate: it must never be reached in a refused state."""

    def __init__(self) -> None:
        self.reached: list[str] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.reached.append(scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b'{"ok":true}'})


async def _call(gate: middleware.LicenseGateMiddleware, method: str, path: str):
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
    return start["status"], json.loads(body.decode("utf-8")), app


@pytest.mark.asyncio
async def test_a_status_word_this_build_does_not_know_is_not_activation_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = runtime.LicenseRuntimeState(status="state_from_a_newer_build", diagnostic=None)
    monkeypatch.setattr(middleware.runtime, "get_state", lambda: state)
    gate = middleware.LicenseGateMiddleware(_App())
    status, payload, app = await _call(gate, "GET", "/api/v1/medications")
    code = payload["error"]["code"]
    assert code == ErrorCode.LICENSE_STATE_UNKNOWN, payload
    assert (
        code != ErrorCode.LICENSE_REQUIRED
    ), "an unknown state still tells the pharmacy to activate"
    assert status == 503, status
    assert app.reached == [], "the request was served in a state this build cannot check"
    sentence = payload["error"]["message"].lower()
    assert "activation required" not in sentence, sentence


#: THE FIVE CODES THAT STILL SAY "Unexpected error." ON THE WIRE, measured on a3441b67 + this
# batch. They are
#: not this batch's copy to write: E-STK-003/004/005 belong to the stocktake lane and E-SRT-001/002
# to the
#: shortages lane, and inventing five sentences for other lanes inside a clock-words batch is the
# "one change at
#: a time" rule broken for the sake of a green. Named here so the class cannot grow silently: the
# set below may
#: only fall, and a sixth code with no sentence fails this test.
UNSPOKEN_CODES = {
    "E-STK-003",
    "E-STK-004",
    "E-STK-005",
    "E-SRT-001",
    "E-SRT-002",
}


def _codes_without_a_fallback() -> set[str]:
    # ErrorCode is a plain class of string constants, not an Enum: read its members off the class.
    codes = {
        name: value
        for name, value in vars(ErrorCode).items()
        if not name.startswith("_") and isinstance(value, str)
    }
    return {value for value in codes.values() if value not in errors._FALLBACK_MESSAGES}


def test_every_licence_code_has_a_sentence_on_the_wire() -> None:
    # The family this batch owns, including the new E-LIC-014. A licence code with no fallback reads
    # "Unexpected error." in the mobile client, an installer log and a support call, and the web
    # hides it
    # because the screen translates the code.
    missing = sorted(code for code in _codes_without_a_fallback() if code.startswith("E-LIC-"))
    assert missing == [], f"licence codes with no fallback sentence: {missing}"


def test_no_new_code_ships_without_a_sentence_on_the_wire() -> None:
    missing = _codes_without_a_fallback()
    new = missing - UNSPOKEN_CODES
    assert (
        new == set()
    ), f"codes with no fallback sentence, and not in the known five: {sorted(new)}"


def test_unknown_state_sentence_is_not_the_activation_instruction() -> None:
    sentence = errors._FALLBACK_MESSAGES[ErrorCode.LICENSE_STATE_UNKNOWN]
    assert "activation required" not in sentence.lower(), sentence
    assert "recognise" in sentence.lower(), sentence
