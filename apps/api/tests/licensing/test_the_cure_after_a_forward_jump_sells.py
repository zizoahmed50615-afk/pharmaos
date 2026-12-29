"""The cure after a forward jump has to return the till to selling, not just the verdict.

MEASURED 27 DEC 2026 on 1570061f, with 228 migrations and the repo's own fixtures: activate at a
clock 400 days forward with a 365-day licence, correct the clock, activate a fresh 365-day file -
`POST /activate` answers `active` - and the NEXT BOOT answers read_only, days_left 0, grace_until
400 days out.

The clock verdict had already been cured (the floor is rebuilt from the last genuine activation).
The EXPIRY LADDER had not: it still counted the mark the forward boot wrote, because it used the
maximum over the whole chain. So the product told the pharmacy it was fixed and refused to sell at
the next boot, which is the worst shape a lockout can have.

The rule that closes it, and the reason it is asymmetric on purpose:
  * a clock set BACK never lowers the ladder - the mirror and the tamper flag catch it before the
    ladder is reached, and the table maximum still applies when there is no activation to rebuild
    from;
  * a clock that ran FORWARD may be corrected, because the ladder now reads the floor rebuilt from
    the last GENUINE activation - it can never walk back past an activation the device performed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pharmaos_api.licensing.state import decide_status


def _now() -> datetime:
    return datetime.now(UTC)


def _payload(valid_until: datetime):
    from pharmaos_api.licensing.payload import LicensePayloadV1

    return LicensePayloadV1(
        schema_version=1,
        license_id="LIC-2026-000001",
        customer="صيدلية الاختبار",
        hwid="PHAR-AAAA-BBBB-CCCC-DDDD",
        issued_at=valid_until - timedelta(days=365),
        valid_until=valid_until,
        features=[],
        kind="subscription",
    )


def test_a_forward_mark_no_longer_expires_the_licence_after_the_cure() -> None:
    """The exact arithmetic the audit measured: a 400-day mark against a 365-day licence."""
    now = _now()
    payload = _payload(now + timedelta(days=365))
    poisoned = now + timedelta(days=400)

    # Before the fix this is what every boot did, cure or no cure: the table maximum decides.
    assert (
        decide_status(
            payload=payload,
            now_utc=now,
            high_water_utc=poisoned,
            tamper=False,
            key_lost=False,
            structure_error=False,
        )
        == "read_only"
    ), "the poisoned mark must still expire a licence when nothing rebuilds the floor"

    # After the cure the ladder reads the floor rebuilt from the last genuine activation, which is
    # this boot's own clock: the licence is alive, and the till sells.
    assert (
        decide_status(
            payload=payload,
            now_utc=now,
            high_water_utc=poisoned,
            tamper=False,
            key_lost=False,
            structure_error=False,
            expiry_high_water_utc=now - timedelta(minutes=1),
        )
        == "active"
    )


def test_the_rebuilt_floor_cannot_un_expire_a_lapsed_licence() -> None:
    """The negative: the floor is not a licence extender, only a correction of a bad mark."""
    now = _now()
    expired = _payload(now - timedelta(days=10))
    assert (
        decide_status(
            payload=expired,
            now_utc=now,
            high_water_utc=now,
            tamper=False,
            key_lost=False,
            structure_error=False,
            expiry_high_water_utc=now - timedelta(days=5),
        )
        == "grace"
    ), "a licence that ran out ten days ago must not be revived by a lower floor"


def test_a_clock_that_went_back_still_cannot_lower_the_ladder() -> None:
    """A BACKWARD move never lowers the mark: with no floor to rebuild from, the maximum stands."""
    now = _now()
    payload = _payload(now + timedelta(days=10))
    future_mark = now + timedelta(days=400)
    # no expiry floor (nothing to rebuild from) - the table maximum decides, as it always has
    assert (
        decide_status(
            payload=payload,
            now_utc=now,
            high_water_utc=future_mark,
            tamper=False,
            key_lost=False,
            structure_error=False,
        )
        == "read_only"
    )
