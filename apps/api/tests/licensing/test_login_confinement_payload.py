"""The confined login's BODY, not only its status.

The defect this pins: `_license_confinement()` returned
`ErrorCode.LICENSE_TAMPER_DETECTED.value`, and ErrorCode is a plain class of string
constants, so the handler raised AttributeError and POST /auth/login answered 500
E-SYS-001 at exactly the moment a flagged pharmacy needs to be told what it can still
reach. The middleware allowlist was right; the body was what broke.

Every test that touched this path asserted the status code, which was 200 either way in
a unit test that never called the function. So this one asserts the payload the person
actually reads, field by field.
"""

from __future__ import annotations

import pytest

from pharmaos_api import middleware
from pharmaos_api.errors import ErrorCode
from pharmaos_api.licensing import runtime
from pharmaos_api.routers.auth import _license_confinement


@pytest.fixture()
def flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    state = runtime.LicenseRuntimeState(status=runtime.STATUS_TAMPER)
    monkeypatch.setattr(runtime, "get_state", lambda: state)


@pytest.fixture()
def active(monkeypatch: pytest.MonkeyPatch) -> None:
    state = runtime.LicenseRuntimeState(status=runtime.STATUS_ACTIVE)
    monkeypatch.setattr(runtime, "get_state", lambda: state)


def test_the_payload_says_why_the_session_is_confined(flagged: None) -> None:
    payload = _license_confinement()
    assert payload is not None
    assert payload["confined"] is True
    assert payload["status"] == runtime.STATUS_TAMPER
    # The code, not a repr and not an AttributeError: the client branches on this.
    assert payload["error_code"] == "E-LIC-006"
    assert payload["error_code"] == ErrorCode.LICENSE_TAMPER_DETECTED
    assert isinstance(payload["message_ar"], str) and payload["message_ar"].strip()


def test_the_payload_names_exactly_the_reachable_surface(flagged: None) -> None:
    payload = _license_confinement()
    assert payload is not None
    expected = sorted(f"{method} {path}" for method, path in middleware.TAMPER_RECOVERY_PATHS)
    assert payload["reachable"] == expected
    # The list the middleware enforces and the list the client is told must be one list.
    assert "POST /api/v1/auth/login" in payload["reachable"]
    assert "POST /api/v1/license/tamper/clear" in payload["reachable"]


def test_an_unflagged_device_gets_no_confinement_note(active: None) -> None:
    assert _license_confinement() is None
