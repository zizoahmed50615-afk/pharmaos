"""
A CLOCK THAT DRIFTS BY HOURS IS WINDOWS CORRECTING ITSELF, NOT FRAUD.

The clock rule fires when the clock is behind the trusted high-water by more than
ROLLBACK_TOLERANCE. Outside that, the product calls it tamper, and a tamper flag is persisted -
which is the state a pharmacy cannot sell out of.

The forward case is the one that has been measured. This file is the other direction: a clock
set BACK by a couple of hours, which is what a power cut and an NTP correction produce with
nobody doing anything at all. It is worse than the forward case for that reason - it needs no
human decision to happen.

Written as a question rather than a fix. If the first test fails, the tolerance is not doing
what its name says and a normal Windows event is a permanent lockout.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pharmaos_api.licensing.state import ROLLBACK_TOLERANCE, evaluate_license
from tests.licensing.helpers import make_vendor_key
from tests.licensing.test_license_state import FakeStore


def _now() -> datetime:
    return datetime.now(UTC)


async def test_a_clock_two_hours_behind_is_not_tamper(  # noqa: E501  type: ignore[no-untyped-def]
    licensing_fresh, keystore_per_test
) -> None:
    factory = licensing_fresh
    now = _now()
    # THE SAME STORE ACROSS BOTH BOOTS. A fresh FakeStore per call reads as a WIPED store on the
    # second boot, and a wiped store is tamper on its own - the first version of this test failed
    # for that reason and would have "proved" a tolerance defect that was not there.
    store = FakeStore()
    await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[store],
        now_utc=now,
    )
    outcome = await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[store],
        now_utc=now - timedelta(hours=2),
    )
    assert outcome.status != "tamper", (
        "a clock two hours behind the high-water was called tamper; the tolerance is"
        f" {ROLLBACK_TOLERANCE}, so this is a lockout from an NTP correction"
    )
    assert outcome.tamper_flag is False


async def test_a_clock_just_past_the_tolerance_is_clock_ahead(  # noqa: E501  type: ignore[no-untyped-def]
    licensing_fresh, keystore_per_test
) -> None:
    """The other side of the same boundary, so the first is not passing trivially."""
    factory = licensing_fresh
    now = _now()
    store = FakeStore()
    await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[store],
        now_utc=now,
    )
    outcome = await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[store],
        now_utc=now - ROLLBACK_TOLERANCE - timedelta(hours=1),
    )
    assert outcome.status == "clock_ahead", outcome.status
    assert outcome.tamper_flag is False
