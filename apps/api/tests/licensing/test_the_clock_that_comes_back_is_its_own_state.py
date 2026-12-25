"""
A CLOCK THAT WAS SET FORWARD ONCE IS NOT A TAMPER, AND ITS CURE NEEDS A DATE.

One comparison catches two different things: a rewritten history (the chain does not verify) and a
device whose clock was ahead once and has come back (nobody touched the history). The second used to
answer `tamper`, set the durable flag, and have no route back to selling.

The state is its own now and it is DURABLE, because a word that is not persisted is cured by
nothing.
Its cure is a licence issued at or after THIS DEVICE'S LAST ACTIVATION - not at or after the moment
the disagreement was noticed, which is behind by exactly as much as an old file is old (measured:
test_a_clock_incident_then_an_old_file_stays_refused), and not the jumped mark, which is in the
future and would make the cure unreachable.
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


async def _poisoned(factory, now):  # type: ignore[no-untyped-def]
    """activate at `now`, boot 300 days forward, boot at `now` - the ordinary accident."""
    store = FakeStore()
    await _activate(factory, _file("LIC-2026-000001", now - timedelta(days=1)), now=now)
    await _boot(factory, store, now + timedelta(days=300))
    return store


async def test_the_corrected_clock_is_clock_ahead_and_not_sellable(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    store = await _poisoned(factory, now)

    back = await _boot(factory, store, now)
    assert back.status == "clock_ahead", f"the corrected clock answered {back.status}"
    assert back.tamper_flag is False, "nobody rewrote the history; the flag must stay clear"
    assert back.status not in ("active", "grace"), "clock_ahead must not sell"
    assert back.runtime.diagnostic is not None
    assert back.runtime.diagnostic.startswith("clock_ahead:clock:"), (
        f"the verdict does not name its magnitude: {back.runtime.diagnostic}"
    )


async def test_the_state_survives_the_next_boot(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    store = await _poisoned(factory, now)
    await _boot(factory, store, now)

    second = await _boot(factory, store, now)
    assert second.status == "clock_ahead", "the state must not evaporate on the next boot"
    assert second.status != "active"


async def test_an_old_file_does_not_cure_it(licensing_fresh, keystore_per_test) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    store = await _poisoned(factory, now)
    await _boot(factory, store, now)

    old = await _activate(factory, _file("LIC-2026-000000", now - timedelta(days=2)), now=now)
    assert old.status == "clock_ahead", f"an old file answered {old.status}"


async def test_a_file_issued_at_the_last_activation_cures_it(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    store = await _poisoned(factory, now)
    await _boot(factory, store, now)

    healed = await _activate(factory, _file("LIC-2026-000002", now - timedelta(minutes=1)), now=now)
    assert healed.status == "active", f"the cure answered {healed.status}"
    after = await _boot(factory, store, now)
    assert after.status == "active" and after.tamper_flag is False


async def test_a_device_activated_at_a_forward_clock_can_still_be_cured(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    """The trap: a future-dated licence ranks every real one as old, so nothing could cure it.

    A pharmacy hits this when Windows corrects a clock mid-install: the licence the vendor issued
    at that moment carries a date the device can never reach, and until now the device answered
    clock_ahead for ever. A future-dated incumbent gives no ranking floor.
    """
    factory = licensing_fresh
    now = _now()
    store = FakeStore()
    forward = now + timedelta(days=300)
    await _activate(factory, _file("LIC-2026-000001", forward - timedelta(days=1)), now=forward)

    back = await _boot(factory, store, now)
    assert back.status != "active", (
        "a device activated in the future must not sell at the real clock"
    )

    healed = await _activate(factory, _file("LIC-2026-000002", now - timedelta(minutes=1)), now=now)
    assert healed.status == "active", f"the cure answered {healed.status} and no licence could"
    after = await _boot(factory, store, now)
    assert after.status == "active", f"the boot after the cure answered {after.status}"


async def test_an_incumbent_inside_the_band_keeps_its_rank(  # noqa: E501
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    """A licence issued within 24h of this device's clock keeps its rank, so an older file is
    still refused. Only beyond that window does the incumbent stop providing a floor at all."""
    factory = licensing_fresh
    now = _now()
    await _activate(factory, _file("LIC-2026-000001", now - timedelta(days=1)), now=now)
    # a vendor file issued ahead of this device's clock (inside the 24h a file may be issued
    # ahead), activated at the real clock: the incumbent is future-dated, the anchor is real
    await _activate(factory, _file("LIC-2026-000002", now + timedelta(hours=12)), now=now)

    old = await _activate(factory, _file("LIC-2026-000000", now - timedelta(days=2)), now=now)
    # The anchor refuses it as an activation: it does not become the licence this device runs on.
    # (The status it reports is the incumbent's, which is still active - that is the device
    # describing itself, not accepting the older file.)
    assert old.new_activation is False, "an older file was accepted past the incumbent's rank"
    from sqlalchemy import select

    from pharmaos_api.models.license import LicenseState

    async with factory() as session:
        row = (await session.execute(select(LicenseState).limit(1))).scalar_one()
        assert row.license_id == "LIC-2026-000002", row.license_id
