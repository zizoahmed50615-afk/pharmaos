"""The immutable runtime license state + the atomic swap (P4 §4).

The gate middleware (M2) reads this via a module-attribute lookup —
`runtime.get_state()` — on EVERY request, so tests can monkeypatch the provider
function (P4 §4: never `from … import` the function or capture it at middleware
construction). The state is memory-only and carries NO key material, ever.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pharmaos_api.licensing.payload import LicensePayloadV1
from pharmaos_api.licensing.status_words import (
    STATUS_ACTIVE,
    STATUS_CLOCK_AHEAD,
    STATUS_CLOCK_CORRECTION,
    STATUS_CLOCK_ERROR,
    STATUS_CLOCK_KEY_UNAVAILABLE,
    STATUS_ERROR,
    STATUS_GRACE,
    STATUS_KEY_LOST,
    STATUS_READ_ONLY,
    STATUS_REVOKED,
    STATUS_TAMPER,
    STATUS_UNLICENSED,
    STATUS_VOCABULARY,
)

#: Re-exported from licensing.status_words, which is the one list. Listed here so the names this
#: module has always exposed stay importable from it, and so a linter does not read them as dead.
__all__ = [
    "GRACE_DAYS",
    "WARNING_DAYS",
    "STATUS_ACTIVE",
    "STATUS_CLOCK_ERROR",
    "STATUS_CLOCK_AHEAD",
    "STATUS_CLOCK_CORRECTION",
    "STATUS_CLOCK_KEY_UNAVAILABLE",
    "STATUS_ERROR",
    "STATUS_GRACE",
    "STATUS_KEY_LOST",
    "STATUS_READ_ONLY",
    "STATUS_REVOKED",
    "STATUS_TAMPER",
    "STATUS_UNLICENSED",
    "STATUS_VOCABULARY",
]

GRACE_DAYS = 30
WARNING_DAYS = 14


# Safe, non-sensitive diagnostics for a locked device. These values are
# deliberately descriptive rather than exception text: they are exposed only
# through the local license-status surface so the UI can choose the correct
# recovery path without leaking secrets.
DIAGNOSTIC_DEVICE_KEYSTORE = "device_keystore_unavailable"
DIAGNOSTIC_LICENSE_EVALUATION = "license_evaluation_failed"
#: No trust set is baked into this build, so no licence can exist on this device
#: yet. That is the pre-activation state, not a failed evaluation: nothing about
#: a retry can change it, and saying "temporarily unavailable" sends the operator
#: to wait instead of to activate.
DIAGNOSTIC_NO_VENDOR_KEY = "no_vendor_key"
#: The keystore holds no clock key while a tamper flag is up: the screen has to say
#: both, because the recovery is reachable only through the flag and the key is why
#: the licence could not be re-verified.
DIAGNOSTIC_KEY_LOST = "license_key_lost"
#: The hardware identity could not be collected at all (no PowerShell, or every
#: attempt returned an incomplete tuple). Distinct from a licence that is
#: missing or bound elsewhere: the device cannot say which licence it holds
#: until its own identity can be read.
DIAGNOSTIC_HWID_UNAVAILABLE = "hwid_unavailable"
#: The hardware collector failed and the device is running on the identity its stored, verified
#: licence binds (patch 22). Not an error state: the pharmacy can keep selling, and the value exists
#: so that a device running on the fallback is VISIBLE to support rather than looking healthy.
DIAGNOSTIC_HWID_FROM_LICENCE = "hwid_from_licence"

# Every status past active/grace blocks mutations; the distinction is the
# message + the recovery path shown to the user.
BLOCKING_STATUSES = frozenset(
    {
        STATUS_UNLICENSED,
        STATUS_READ_ONLY,
        STATUS_REVOKED,
        STATUS_CLOCK_ERROR,
        STATUS_KEY_LOST,
        STATUS_ERROR,
        STATUS_TAMPER,
    }
)


@dataclass(frozen=True, slots=True)
class LicenseRuntimeState:
    """Immutable per-boot/activation snapshot — memory-only reads for the gate."""

    status: str
    hwid: str | None = None
    #: WHICH KEY SIGNED THE LICENCE THAT IS RUNNING. The row has carried it since activation
    #: (`fresh_row.kid = container.kid`), and it never left the process: a build serving with the
    #: development keyring merged in was indistinguishable from a shipped one from the outside, so
    #: `keyring` in a capture sidecar was a declaration rather than a measurement. Null when
    #: there is no verified payload - an unlicensed device has no signing key to name.
    signing_kid: str | None = None
    license_id: str | None = None
    customer_name: str | None = None
    valid_until: datetime | None = None
    grace_until: datetime | None = None
    days_left: int | None = None
    needs_activation: bool = False
    warning: bool = False  # active but inside the 14-day renewal window
    tamper_flag: bool = False
    high_water_utc: datetime | None = None
    diagnostic: str | None = None
    #: The licence on this installation was issued for a different machine and
    #: the self-service window is running. Selling continues; the status surface
    #: shows the device code to send and the date it stops. False once a file for
    #: THIS machine is activated. See licensing/device_binding.py.
    device_mismatch: bool = False
    device_mismatch_deadline: datetime | None = None
    #: When the correction window closes, or None. The screen shows it: a window that is not shown
    #: is a pharmacy that finds out it is dark again by being refused a sale.
    clock_correction_until: datetime | None = None


_module_state: LicenseRuntimeState | None = None


def get_state() -> LicenseRuntimeState | None:
    """Module-attribute lookup point for the gate (P4 §4). None ⇒ the gate
    DENIES (fail-closed) — the state simply has not been computed yet."""
    return _module_state


def set_state(state: LicenseRuntimeState | None) -> None:
    """Atomic swap — a single module-global reference reassignment."""
    global _module_state
    _module_state = state


def build_runtime_state(
    *,
    status: str,
    payload: LicensePayloadV1 | None,
    now_utc: datetime,
    high_water_utc: datetime | None,
    hwid: str | None = None,
    signing_kid: str | None = None,
    tamper_flag: bool = False,
    device_mismatch: bool = False,
    device_mismatch_deadline: datetime | None = None,
    clock_correction_until: datetime | None = None,
    diagnostic: str | None = None,
) -> LicenseRuntimeState:
    effective_now = _effective_now(now_utc, high_water_utc)
    valid_until = payload.valid_until if payload is not None else None
    grace_until = valid_until + timedelta(days=GRACE_DAYS) if valid_until is not None else None
    # A NEGATIVE "DAYS REMAINING" IS NOT A FACT. Once the licence has expired the count of days
    # remaining is zero, not minus one: the grace window is the thing that still has time in it, and
    # it is reported separately as grace_until. The screen was rendering "1- يوم" in grace.
    days_left = (
        max(0, (valid_until - effective_now).days)
        if valid_until is not None and payload is not None
        else None
    )
    warning = bool(
        payload is not None
        and valid_until is not None
        and effective_now >= valid_until - timedelta(days=WARNING_DAYS)
    )
    return LicenseRuntimeState(
        status=status,
        hwid=hwid or (payload.hwid if payload is not None else None),
        signing_kid=signing_kid,
        license_id=payload.license_id if payload is not None else None,
        customer_name=payload.customer if payload is not None else None,
        valid_until=valid_until,
        grace_until=grace_until,
        days_left=days_left,
        needs_activation=payload is None or status == STATUS_UNLICENSED,
        warning=warning,
        tamper_flag=tamper_flag,
        high_water_utc=high_water_utc,
        device_mismatch=device_mismatch,
        device_mismatch_deadline=device_mismatch_deadline,
        clock_correction_until=clock_correction_until,
        diagnostic=diagnostic,
    )


def effective_now(now_utc: datetime, high_water_utc: datetime | None) -> datetime:
    """The gate's expiry clock (P4 §4): the high-water mark never lets a rolled
    back clock un-expire a license between periodic reconciliations."""
    return _effective_now(now_utc, high_water_utc)


def _effective_now(now_utc: datetime, high_water_utc: datetime | None) -> datetime:
    now = now_utc.astimezone(UTC)
    if high_water_utc is None:
        return now
    return max(now, high_water_utc.astimezone(UTC))


def public_view(state: LicenseRuntimeState) -> dict[str, Any]:
    """GET /license/status body (M2) — the frozen nullability contract (P4 §6):
    unlicensed → valid_until/days_left null, needs_activation true; no
    signature/customer/license_id ever leaves the authenticated surface."""
    return {
        "status": state.status,
        "hwid": state.hwid,
        "valid_until": (
            None
            if state.valid_until is None
            else state.valid_until.astimezone(UTC).isoformat().replace("+00:00", "Z")
        ),
        "days_left": state.days_left,
        # The grace window, additive like the two below: a card that says "days remaining" on an
        # expired licence has no true number to show, and the window is the number that exists.
        "grace_until": (
            None
            if state.grace_until is None
            else state.grace_until.astimezone(UTC).isoformat().replace("+00:00", "Z")
        ),
        "needs_activation": state.needs_activation,
        "diagnostic": state.diagnostic,
        # WHICH KEY SIGNED THIS LICENCE, so a reader can tell a shipped trust set from a development
        # one without being told. It is a kid, not a key: it names a public identifier the device
        # already trusts, and the signature itself never leaves the device.
        "signing_kid": state.signing_kid,
        # Additive, and deliberately so: an older client ignores them, and the
        # settings card needs them to say "this licence is for another machine,
        # send this code, it stops working on <date>" instead of an expiry story.
        "device_mismatch": state.device_mismatch,
        "clock_correction_until": (
            None
            if state.clock_correction_until is None
            else state.clock_correction_until.astimezone(UTC).isoformat().replace("+00:00", "Z")
        ),
        "device_mismatch_deadline": (
            None
            if state.device_mismatch_deadline is None
            else state.device_mismatch_deadline.astimezone(UTC).isoformat().replace("+00:00", "Z")
        ),
    }
