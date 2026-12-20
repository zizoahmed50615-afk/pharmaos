"""Patch 22: the hardware collector failed, so use the identity the verified licence binds.

Three cases, and the last two are the ones that keep the fallback from becoming a way to run
without a licence:

  1. the collector failed and a stored licence verifies      -> its hwid is used, and the state says so
  2. the collector failed and there is no stored licence      -> None: the caller fails closed
  3. the collector failed and the signature does NOT verify   -> None: treated exactly as case 2
"""

from __future__ import annotations

import pytest

from pharmaos_api.licensing import state as licence_state
from pharmaos_api.licensing.errors import LicensingError


class _Row:
    def __init__(self, payload: dict | None, signature: str = "sig", kid: str = "kid-1") -> None:
        self.payload = payload or {}
        self.signature = signature
        self.kid = kid


class _Result:
    def __init__(self, row: _Row | None) -> None:
        self._row = row

    def scalar_one_or_none(self) -> _Row | None:
        return self._row


class _Session:
    def __init__(self, row: _Row | None) -> None:
        self._row = row

    async def execute(self, *_args, **_kwargs) -> _Result:
        return _Result(self._row)

    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *_exc) -> bool:
        return False


def _factory(row: _Row | None):
    def make() -> _Session:
        return _Session(row)

    return make


class _Payload:
    def __init__(self, hwid: str | None) -> None:
        self.hwid = hwid


@pytest.mark.asyncio
async def test_a_verified_licence_supplies_the_device_identity(monkeypatch) -> None:
    monkeypatch.setattr(
        licence_state, "verify_stored_payload", lambda *a, **k: _Payload("PHAR-AAAA-BBBB-CCCC")
    )
    hwid = await licence_state.verified_stored_hwid(_factory(_Row({"license_id": "L1"})))
    assert hwid == "PHAR-AAAA-BBBB-CCCC"


@pytest.mark.asyncio
async def test_no_stored_licence_supplies_nothing(monkeypatch) -> None:
    monkeypatch.setattr(
        licence_state, "verify_stored_payload", lambda *a, **k: _Payload("SHOULD-NOT-BE-USED")
    )
    assert await licence_state.verified_stored_hwid(_factory(None)) is None
    assert await licence_state.verified_stored_hwid(_factory(_Row({}, signature=""))) is None


@pytest.mark.asyncio
async def test_a_signature_that_does_not_verify_is_treated_as_no_licence(monkeypatch) -> None:
    def refuse(*_a, **_k):
        raise LicensingError("signature does not verify")

    monkeypatch.setattr(licence_state, "verify_stored_payload", refuse)
    assert await licence_state.verified_stored_hwid(_factory(_Row({"license_id": "L1"}))) is None


def test_the_health_surface_says_when_a_device_is_on_the_fallback(monkeypatch) -> None:
    from pharmaos_api.licensing import runtime
    from pharmaos_api.services import operational_health

    monkeypatch.setattr(
        runtime,
        "get_state",
        lambda: runtime.LicenseRuntimeState(
            status=runtime.STATUS_ACTIVE,
            hwid="PHAR-AAAA-BBBB-CCCC",
            diagnostic=runtime.DIAGNOSTIC_HWID_FROM_LICENCE,
        ),
    )
    state = operational_health.service_state()
    assert state["licence"]["hwid_source"] == "licence_fallback"
    assert state["licence"]["diagnostic"] == "hwid_from_licence"


@pytest.mark.asyncio
async def test_the_boot_fallback_can_actually_run(monkeypatch) -> None:
    """`main._hwid_from_verified_licence` had two names bound in another function's scope.

    It raised NameError on its first line, the `except Exception` swallowed it, and the
    fallback answered None - which is the answer that means "no identity". So a device whose
    hardware collector failed went to STATUS_ERROR and the licence gate answered 503 to every
    route but the recovery allowlist, which is the exact outcome patch 22 exists to prevent.

    The three cases above all exercise `verified_stored_hwid`, the function underneath, which
    is why none of them noticed that the caller could not reach it. This one calls the caller.
    """
    from pharmaos_api import db as db_module
    from pharmaos_api import main as main_module
    from pharmaos_api.licensing import vendor_key

    monkeypatch.setattr(db_module, "get_session_factory", lambda: "factory")
    monkeypatch.setattr(vendor_key, "vendor_key_ring", lambda: "ring")

    async def fake_verified(session_factory, *, keys):  # noqa: ANN001, ANN202
        assert session_factory == "factory"
        assert keys == "ring"
        return "PHAR-AAAA-BBBB-CCCC-DDDD"

    monkeypatch.setattr(licence_state, "verified_stored_hwid", fake_verified)
    assert await main_module._hwid_from_verified_licence() == "PHAR-AAAA-BBBB-CCCC-DDDD"
