"""A build with no vendor key is unlicensed, not broken.

`vendor_key_ring()` raises when the baked trust set is empty - the pre-launch
state of every build that has not been given the vendor's public key. The boot
path treated that like any other failure: STATUS_ERROR, the generic
`license_evaluation_failed` diagnostic, and E-LIC-007 "temporarily unavailable -
retrying" on every gated route. Nothing about a retry can change an empty trust
set, so a fresh install told the operator to wait instead of to activate.

An empty trust set is now its own state: unlicensed, needs activation, with a
diagnostic that says why. What does NOT change is what an unlicensed device will answer: the gate's allowlist
is untouched by this change. test_license_gate_m2.py holds that line - the exact
allowlist, and that an unlicensed caller is refused everywhere else.
"""

import pytest

from pharmaos_api.licensing import runtime
from pharmaos_api.licensing.errors import LicensingError


async def _boot_with(monkeypatch: pytest.MonkeyPatch, reason: str | None) -> None:
    from pharmaos_api import main
    from pharmaos_api.licensing import vendor_key

    def _raise() -> None:
        raise LicensingError("E-LIC-007", reason)

    monkeypatch.setattr(vendor_key, "vendor_key_ring", _raise)
    runtime.set_state(None)
    await main._boot_license_evaluation()


async def test_no_vendor_key_is_unlicensed_and_needs_activation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _boot_with(monkeypatch, "vendor_key_not_baked")
    # conftest pins runtime.get_state to an ACTIVE state so route tests can run;
    # the boot path writes the real module state, so read that.
    state = runtime._module_state
    assert state is not None
    assert state.status == runtime.STATUS_UNLICENSED
    assert state.diagnostic == runtime.DIAGNOSTIC_NO_VENDOR_KEY
    assert state.needs_activation is True


async def test_a_broken_trust_set_is_still_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key set that exists but cannot be read is a support problem, not activation."""
    await _boot_with(monkeypatch, "vendor_key_unreadable")
    state = runtime._module_state
    assert state is not None
    assert state.status == runtime.STATUS_ERROR
    assert state.diagnostic == runtime.DIAGNOSTIC_LICENSE_EVALUATION
