"""The settings card's three fields come from ONE state, so they cannot disagree.

The symptom that started this: a licence card reading "remaining days: 240"
while "valid until: not applicable" and "device code: not applicable". Those
three values are rendered by `SoftwareLicenseCard` from a single
`GET /api/v1/license/status` body, and that body is `public_view(state)`.

This file pins the invariant that makes the combination impossible: `days_left`,
`valid_until` and `hwid` are jointly present or jointly absent, because all three
derive from the same stored payload. If a future change lets one of them come
from a different source, one of these tests goes red — which is the only way a
contradictory card can be caught before a pharmacist photographs it.
"""

from datetime import UTC, datetime, timedelta

from pharmaos_api.licensing.payload import LicensePayloadV1
from pharmaos_api.licensing.runtime import (
    STATUS_ACTIVE,
    STATUS_UNLICENSED,
    build_runtime_state,
    public_view,
)

NOW = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
HWID = "PHAR-AAAA-BBBB-CCCC-DDDD"


def _payload(days: int) -> LicensePayloadV1:
    return LicensePayloadV1(
        schema_version=1,
        license_id="LIC-2026-000001",
        customer="صيدلية النور",
        hwid=HWID,
        issued_at=NOW,
        valid_until=NOW + timedelta(days=days),
        kind="subscription",
        features=[],
    )


def test_a_licensed_device_reports_all_three_fields() -> None:
    state = build_runtime_state(
        status=STATUS_ACTIVE, payload=_payload(240), now_utc=NOW, high_water_utc=None
    )
    view = public_view(state)
    assert view["valid_until"] == "2027-08-14T10:00:00Z"
    assert view["days_left"] == 240
    assert view["hwid"] == HWID


def test_an_unlicensed_device_reports_none_of_them() -> None:
    """The 'not applicable' case: no payload means no date, no count, no device
    code — never a count without the date it counts down to."""
    state = build_runtime_state(
        status=STATUS_UNLICENSED, payload=None, now_utc=NOW, high_water_utc=None
    )
    view = public_view(state)
    assert view["valid_until"] is None
    assert view["days_left"] is None
    assert view["hwid"] is None


def test_the_three_fields_are_never_individually_present() -> None:
    """The invariant, stated as a property over the two states that exist."""
    for status, payload in (
        (STATUS_ACTIVE, _payload(30)),
        (STATUS_ACTIVE, _payload(240)),
        (STATUS_UNLICENSED, None),
    ):
        view = public_view(
            build_runtime_state(
                status=status, payload=payload, now_utc=NOW, high_water_utc=None
            )
        )
        present = [
            view["valid_until"] is not None,
            view["days_left"] is not None,
            view["hwid"] is not None,
        ]
        assert len(set(present)) == 1, f"contradictory card fields: {view}"
