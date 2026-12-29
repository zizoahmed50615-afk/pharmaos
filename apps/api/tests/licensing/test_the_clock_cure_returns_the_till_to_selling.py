"""
A PHARMACY THAT SET ITS CLOCK FORWARD ONCE CAN SELL AGAIN, AND NOTHING ELSE CAN USE THAT DOOR.

Measured 25 Dec 2026 before this: activate, boot 300 days forward (answers active - the poison
is silent), boot at the correct clock (tamper), activate a new file at the correct clock
(active), and the NEXT BOOT answered tamper again, for ever. The documented cure did not cure,
because the trusted mark was the maximum over the whole event table and the forward boot's mark
stayed in it.

The floor is now rebuilt from the last activation: WHEN it happened - `observed_at`, not the
licence's `issued_at`, which is in the past and would LOWER the floor and open a downgrade path
- plus the marks written after it. An activation that itself happened at a forward clock is
ignored until the clock comes back, so the cure cannot lock the device it is curing.

These tests are the whole definition of done: two sequences that must end in selling, and three
negatives that must still refuse.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pharmaos_api.licensing.state import evaluate_license
from tests.licensing.helpers import make_license
from tests.licensing.test_license_activation import VENDOR, _activate
from tests.licensing.test_license_state import FakeStore


def _now() -> datetime:
    return datetime.now(UTC)


def _file(license_id: str, issued_at: datetime) -> bytes:
    return make_license(VENDOR, license_id=license_id, issued_at=issued_at)


async def _boot(factory, store, now):  # type: ignore[no-untyped-def]
    return await evaluate_license(
        factory, public_key=VENDOR.public_key(), external_providers=[store], now_utc=now
    )


async def test_the_acceptance_sequence_ends_in_selling(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    """activate, boot 300 days forward, boot at the correct clock, activate a new file: SELLING."""
    factory = licensing_fresh
    now = _now()
    store = FakeStore()
    await _activate(factory, _file("LIC-2026-000001", now - timedelta(days=1)), now=now)

    forward = await _boot(factory, store, now + timedelta(days=300))
    assert (
        forward.status == "active"
    ), "the forward boot is silent; that is the defect's shape, not a pass"

    back = await _boot(factory, store, now)
    # THE CORRECTED CLOCK IS NOT AN ACCUSATION, and since 2026-12-28 it is not a lockout either:
    # the chain verifies, nobody rewrote the history, and the device is granted its one correction
    # window (72 hours, once per rolling 365 days) so the pharmacy sells while a file travels. The
    # window is its own status word, so the screen can show the deadline instead of pretending to
    # be active.
    assert back.status == "clock_correction", f"the corrected clock answered {back.status}"
    assert back.runtime.clock_correction_until is not None
    assert back.tamper_flag is False

    healed = await _activate(factory, _file("LIC-2026-000002", now - timedelta(minutes=1)), now=now)
    assert healed.status == "active"

    after = await _boot(factory, store, now)
    assert after.status == "active", f"the boot after the cure answered {after.status}"
    assert after.tamper_flag is False


async def test_an_activation_recorded_at_the_forward_clock_still_sells(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    """The owner activates while the clock is wrong - Windows NTP at the wrong moment is enough.

    The activation's own wall clock is then in the future. It must not become the floor, or the cure
    locks the device it is curing.
    """
    factory = licensing_fresh
    now = _now()
    store = FakeStore()
    forward = now + timedelta(days=300)
    await _activate(factory, _file("LIC-2026-000001", now - timedelta(days=1)), now=forward)

    first = await _boot(factory, store, now)
    second = await _boot(factory, store, now)
    assert first.status == "active" and first.tamper_flag is False
    assert second.status == "active" and second.tamper_flag is False


async def test_without_a_new_file_the_window_closes_and_the_till_refuses(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    """The negative the window must not open: it is 72 hours, not a cure.

    Without a new file the device sells for the window and then refuses again - it never returns to
    `active`, and a second correction inside the year buys nothing (that is the budget's arm in
    test_the_clock_correction_window.py).
    """
    factory = licensing_fresh
    now = _now()
    store = FakeStore()
    await _activate(factory, _file("LIC-2026-000001", now - timedelta(days=1)), now=now)
    await _boot(factory, store, now + timedelta(days=300))

    first = await _boot(factory, store, now)
    second = await _boot(factory, store, now)
    assert first.status == "clock_correction", first.status
    assert second.status == "clock_correction", "the window restarted on the next boot"
    assert second.runtime.clock_correction_until == first.runtime.clock_correction_until

    # Three days later the window is over and the till refuses again.
    later = await _boot(factory, store, now + timedelta(days=4))
    assert later.status == "clock_ahead", f"the window never closed: {later.status}"
    assert later.status != "active"


async def test_an_old_file_does_not_heal_the_state(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    """An activation that is not newer is not authority - the negative the first seam attempt broke.

    Anchoring the floor on the licence's `issued_at` lowered it, and an old file sold.
    """
    factory = licensing_fresh
    now = _now()
    store = FakeStore()
    await _activate(factory, _file("LIC-2026-000001", now - timedelta(days=1)), now=now)
    older = _file("LIC-2026-000000", now - timedelta(days=2))
    await _activate(factory, older, now=now)
    await _boot(factory, store, now - timedelta(days=2))

    again = await _activate(factory, older, now=now)
    assert again.status == "clock_ahead", f"an old file answered {again.status}"
