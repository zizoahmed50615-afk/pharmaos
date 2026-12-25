"""
A LICENCE REPORTS WHICH KEY SIGNED IT, or the sidecar's `keyring` is a claim.

A build serving with the development keyring merged in was indistinguishable from a shipped one
from the outside: the API reported the licence's status and HWID and nothing about the key that
signed it, so a capture's provenance block had to assert `dev-plus-shipped` rather than measure
it.

The row has carried the kid since activation (`fresh_row.kid = container.kid`). These tests are
the two halves that make it leave the process: the runtime state carries it into `public_view`,
and the route's response model declares it - because FastAPI answers with the model, and a field
the model does not declare is dropped silently on a 200. That second half is the defect that hid
`supplier_payments` on the counter's sheet the same day.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pharmaos_api.licensing import runtime
from pharmaos_api.licensing.payload import LicensePayloadV1
from pharmaos_api.routers.license import LicenseStatusData

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
KID = "2b5c2c97"


def _payload() -> LicensePayloadV1:
    return LicensePayloadV1(
        schema_version=1,
        license_id="LIC-2026-000005",
        kind="subscription",
        customer="PharmaOS rehearsal",
        hwid="PHAR-OLWK-FUHV-5GUS-2FAC",
        issued_at=NOW - timedelta(days=1),
        valid_until=NOW + timedelta(days=365),
        features=(),
    )


def test_the_runtime_state_carries_the_kid_into_the_public_view() -> None:
    state = runtime.build_runtime_state(
        status=runtime.STATUS_ACTIVE,
        payload=_payload(),
        now_utc=NOW,
        high_water_utc=None,
        signing_kid=KID,
    )
    assert runtime.public_view(state)["signing_kid"] == KID


def test_an_unlicensed_device_names_no_signing_key() -> None:
    state = runtime.build_runtime_state(
        status=runtime.STATUS_UNLICENSED, payload=None, now_utc=NOW, high_water_utc=None
    )
    assert runtime.public_view(state)["signing_kid"] is None


def test_the_status_model_keeps_the_kid_rather_than_dropping_it() -> None:
    """The route answers with this model, so an undeclared field never reaches the client."""
    state = runtime.build_runtime_state(
        status=runtime.STATUS_ACTIVE,
        payload=_payload(),
        now_utc=NOW,
        high_water_utc=None,
        signing_kid=KID,
    )
    assert LicenseStatusData.model_validate(runtime.public_view(state)).signing_kid == KID
