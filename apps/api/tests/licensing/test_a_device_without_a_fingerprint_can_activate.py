"""A device whose collector fails can still activate, and says the binding was unverified.

WHY THIS FILE EXISTS. N3 of the 27 Dec lockout audit. `compute_hwid()` raises when an antivirus
blocks PowerShell, WMI is stopped, or the board is virtualised - ordinary on a paid install - and
the activation route answered 503 E-LIC-011, "Windows PowerShell could not be found - contact
support", with no route in the router that could finish an activation on that machine. A new
pharmacy with a locked-down till could not sell, and the sentence pointed at support, who had
nothing to run.

The cure is a route, not a sentence: the device is bound to the identity THE SIGNED FILE NAMES, and
the status says the binding was not verified here. These tests pin both halves - that activation now
succeeds, and that the success is honest about what it did not check - plus the negative that keeps
it safe: a file that does not verify is still refused, so this adds no way to run on a forged file.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from pharmaos_api.errors import ErrorCode
from pharmaos_api.licensing import runtime
from pharmaos_api.licensing.activation import activate_license
from pharmaos_api.licensing.errors import LicensingError
from pharmaos_api.licensing.external_stores import ExternalStoreProvider
from tests.licensing.helpers import TEST_HWID, make_license, make_vendor_key

VENDOR = make_vendor_key()
ACCEPTED = frozenset({"testkid01"})


class FakeStore(ExternalStoreProvider):
    def __init__(self) -> None:
        self.name = "fake"
        self._data: bytes | None = None

    def read_raw(self) -> bytes | None:
        return self._data

    def write_raw(self, data: bytes) -> None:
        self._data = data


def _now() -> datetime:
    return datetime.now(UTC)


async def test_a_device_without_a_collector_activates_and_says_it_did_not_verify(
    licensing_fresh,  # type: ignore[no-untyped-def]
    keystore_per_test,  # type: ignore[no-untyped-def]
) -> None:
    now = _now()
    raw = make_license(
        VENDOR, license_id="LIC-2026-000101", issued_at=now - timedelta(minutes=1), hwid=TEST_HWID
    )
    result = await activate_license(
        licensing_fresh,
        license_file=raw,
        public_key=VENDOR.public_key(),
        accepted_kids=ACCEPTED,
        external_providers=[FakeStore()],
        hwid=None,
        hwid_unavailable=True,
    )
    assert result.status in (runtime.STATUS_ACTIVE, runtime.STATUS_GRACE), result.status
    # THE SUCCESS IS NOT SILENT ABOUT WHAT IT SKIPPED: the status surface carries the diagnostic.
    assert result.runtime.diagnostic == runtime.DIAGNOSTIC_HWID_UNAVAILABLE
    # And the device is bound to the identity the signed file names, not to an empty string.
    assert result.runtime.hwid == TEST_HWID


async def test_a_forged_file_is_still_refused_when_the_collector_is_down(
    licensing_fresh,  # type: ignore[no-untyped-def]
    keystore_per_test,  # type: ignore[no-untyped-def]
) -> None:
    """The negative: the new route must not become a way to activate an unverified file."""
    now = _now()
    raw = make_license(
        VENDOR, license_id="LIC-2026-000102", issued_at=now - timedelta(minutes=1), hwid=TEST_HWID
    )
    tampered = raw[:-8] + b"AAAAAAAA"
    with pytest.raises(LicensingError) as refused:
        await activate_license(
            licensing_fresh,
            license_file=tampered,
            public_key=VENDOR.public_key(),
            accepted_kids=ACCEPTED,
            external_providers=[FakeStore()],
            hwid=None,
            hwid_unavailable=True,
        )
    assert refused.value.code == ErrorCode.LICENSE_INVALID_SIGNATURE
