"""The clock chain is EVIDENCE; an authorised reactivation is the AUTHORITY.

THE DEAD END, established by running it: a boot whose clock is ahead writes the
high-water forward - into the database row, into the durable mirror, and into the chain
as a boot_seen row. The row and the mirror can be lowered by an activation, which is the
documented cure for a forward-poisoned clock. The CHAIN cannot: it is append-only on
purpose. So the poisoned row kept re-raising the mark, and the boot AFTER the cure
answered `tamper` / `rollback_detected:clock` on a device whose clock was correct and
whose licence was valid. A VM restored with a future clock, or a machine whose date was
set forward once, locked a paying pharmacy with no route back.

WHAT THESE TESTS PIN, in both directions:

* the sequence - poisoned boot, authorised reactivation, boot returns active and the till
  can sell (nothing in the chain is rewritten: the poisoned row is still there);
* the negative - an unauthorised attempt to lower the mark is not authority, and a device
  with a forward clock and no authorised reactivation is still read_only or tamper. That
  second half is what stops this from becoming "the clock guard was removed".
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from pharmaos_api.licensing import chain as chain_mod
from pharmaos_api.licensing.activation import activate_license
from pharmaos_api.licensing.event import LicenseClockEventV1
from pharmaos_api.licensing.state import evaluate_license
from pharmaos_api.security.keystore import get_clock_hmac_key
from tests.licensing.helpers import TEST_HWID, TEST_KID, make_license, make_vendor_key
from tests.licensing.test_license_state import FakeStore

VENDOR = make_vendor_key()
ACCEPTED = frozenset({TEST_KID})


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


async def _boot(factory, store, *, now):  # type: ignore[no-untyped-def]
    """One store object across boots: a fresh FakeStore per boot reads as `wiped`."""
    return await evaluate_license(
        factory,
        public_key=VENDOR.public_key(),
        external_providers=[store],
        now_utc=now,
    )


async def _activate(factory, store, raw: bytes, *, now):  # type: ignore[no-untyped-def]
    return await activate_license(
        factory,
        license_file=raw,
        public_key=VENDOR.public_key(),
        accepted_kids=ACCEPTED,
        external_providers=[store],
        now_utc=now,
        hwid=TEST_HWID,
    )


async def _poison_the_clock(factory, store, *, now: datetime) -> datetime:
    """A boot whose clock is 10 years ahead: the mark goes forward in row, mirror, chain."""
    poisoned = now + timedelta(days=3650)
    forward = await _boot(factory, store, now=poisoned)
    # Not sellable, and not an accusation: the licence is fine, the clock is not.
    assert forward.status == "read_only", forward.incidents
    return poisoned


async def test_poisoned_boot_then_authorised_reactivation_returns_the_till_to_selling(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """THE SEQUENCE, end to end, in one test: the cure has to survive the next boot."""
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    factory = licensing_fresh
    store = FakeStore()
    now = _now()

    first = make_license(
        VENDOR,
        license_id="LIC-2026-0000100",
        issued_at=now - timedelta(days=30),
        valid_until=now + timedelta(days=300),
    )
    assert (await _activate(factory, store, first, now=now)).status == "active"

    poisoned = await _poison_the_clock(factory, store, now=now)

    # THE DEAD END. Correct clock, valid licence, and the device cannot sell: the chain's
    # poisoned boot_seen row is the floor, so `now` reads as a rollback.
    stuck = await _boot(factory, store, now=now)
    assert stuck.status == "tamper", stuck.incidents
    assert ("rollback_detected", "clock") in stuck.incidents

    # The cure that already existed: a NEW file that outranks every rank on the device.
    second = make_license(
        VENDOR,
        license_id="LIC-2026-0000101",
        issued_at=now + timedelta(minutes=1),
        valid_until=now + timedelta(days=365),
    )
    cured = await _activate(factory, store, second, now=now)
    assert cured.new_activation is True
    assert cured.status == "active", cured.status

    # THE BOOT AFTER THE CURE - the one that used to re-lock the device.
    out = await _boot(factory, store, now=now)
    assert out.status == "active", out.incidents
    assert out.tamper_flag is False, out.incidents

    # And the evidence is still there, unedited: the poisoned row was never removed, and
    # the lowering is visible in the chain as its own authorised event.
    async with factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT seq, event_type, high_water_utc FROM license_clock_events "
                    "ORDER BY seq"
                )
            )
        ).all()
    types = [row.event_type for row in rows]
    assert "mark_authorised" in types, types
    assert any(
        row.event_type == "boot_seen" and row.high_water_utc == poisoned for row in rows
    ), "the poisoned evidence row must still be in the chain"
    assert types[-1] != "rollback_detected"


async def test_an_unauthorised_lowering_is_not_authority(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """The negative that keeps the guard honest: writing the event is not enough.

    A `mark_authorised` row appended by anything other than the activation path - here
    through the chain writer with the device's own clock key, which is the most a
    compromised caller could do - is not authority, because the row before it is not the
    activation that carries the same mark. The device stays locked.
    """
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    factory = licensing_fresh
    store = FakeStore()
    now = _now()

    first = make_license(
        VENDOR,
        license_id="LIC-2026-0000200",
        issued_at=now - timedelta(days=30),
        valid_until=now + timedelta(days=300),
    )
    assert (await _activate(factory, store, first, now=now)).status == "active"

    poisoned = await _poison_the_clock(factory, store, now=now)

    key = get_clock_hmac_key()
    assert key is not None
    await chain_mod.append_clock_event(
        None,
        clock_key=key,
        event=LicenseClockEventV1(
            event_type="mark_authorised",
            origin="activation",
            observed_at=now,
            high_water_utc=now,
            ref="PH-2026-000200",
            anomaly_count=0,
        ),
    )

    out = await _boot(factory, store, now=now)
    assert out.status == "tamper", out.incidents
    assert out.tamper_flag is True
    assert ("rollback_detected", "clock") in out.incidents

    # And a forward clock with no authorised reactivation is still read_only: the clock
    # rule was not loosened, only given a way to be superseded.
    forward = await _boot(factory, store, now=poisoned)
    assert forward.status == "read_only", forward.incidents


async def test_re_importing_the_old_file_does_not_move_the_authorised_mark(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """An OLD file is not a cure, and must not become one by accident.

    An old-file activation still appends an `activation` event, carrying that older
    file's own issued_at. If the clock rule read the last activation event it would read
    that lower mark as the floor, and re-importing the customer's existing file would
    silently undo the guard. Authority is `mark_authorised` only, and only the new-
    activation branch writes one.
    """
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    factory = licensing_fresh
    store = FakeStore()
    now = _now()

    first = make_license(
        VENDOR,
        license_id="LIC-2026-0000300",
        issued_at=now - timedelta(days=30),
        valid_until=now + timedelta(days=300),
    )
    await _activate(factory, store, first, now=now)
    await _poison_the_clock(factory, store, now=now)

    second = make_license(
        VENDOR,
        license_id="LIC-2026-0000301",
        issued_at=now + timedelta(minutes=1),
        valid_until=now + timedelta(days=365),
    )
    assert (await _activate(factory, store, second, now=now)).new_activation is True
    assert (await _boot(factory, store, now=now)).status == "active"

    # The customer's existing file, presented again: accepted idempotently, and it must
    # not lower the authoritative mark or re-open the poison.
    again = await _activate(factory, store, first, now=now)
    assert again.new_activation is False
    after = await _boot(factory, store, now=now)
    assert after.status == "active", after.incidents
