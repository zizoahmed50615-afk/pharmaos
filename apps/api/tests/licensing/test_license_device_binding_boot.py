"""Device binding at boot, on a real database.

The failure this file exists for is not "a mismatch is detected". It is the
opposite: a mismatch must never arrive as `error` or `tamper`. `evaluate_license`
wraps everything in a broad `except Exception` that returns STATUS_ERROR, so any
mistake inside the new comparison — a name that does not resolve, a chain event
type the schema rejects, a column that is not there — presents to a pharmacy as
a bricked till that looks tampered. A test that only asserted "mismatch is
refused" would pass while the app was unusable.

The other half is the window: a real pharmacy keeps selling while a new file
travels, and a file for THIS machine ends it.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from pharmaos_api.licensing import device_binding
from pharmaos_api.licensing.activation import activate_license
from pharmaos_api.licensing.external_stores import ExternalStoreProvider
from pharmaos_api.licensing.hwid import HwidCollectionError, hwid_from_sources
from pharmaos_api.licensing.state import evaluate_license
from tests.licensing.helpers import TEST_HWID, make_license, make_vendor_key

VENDOR = make_vendor_key()
ACCEPTED = frozenset({"testkid01"})

#: The machine this test's licence was issued for (helpers.make_license uses
#: TEST_HWID), and a different one.
THIS_MACHINE_SOURCES = ("BOARD-A", "CPU-A", "DISK-A", "GUID-A")
OTHER_MACHINE_SOURCES = ("BOARD-B", "CPU-B", "DISK-B", "GUID-B")
OTHER_MACHINE_HWID = hwid_from_sources(*OTHER_MACHINE_SOURCES)


class FakeStore(ExternalStoreProvider):
    """In-memory external store — one instance per test, or a second call looks
    like a wiped store and correctly tampers."""

    def __init__(self, name: str = "fake") -> None:
        self.name = name
        self._data: bytes | None = None
        self.writes = 0

    def read_raw(self) -> bytes | None:
        return self._data

    def write_raw(self, data: bytes) -> None:
        self._data = data
        self.writes += 1


def _now() -> datetime:
    return datetime.now(UTC)


@pytest.fixture()
def collector(monkeypatch: pytest.MonkeyPatch):
    """Pin the machine identity so the test does not depend on the platform's
    collector. Patched on the module because `evaluate_binding` resolves it at
    call time."""

    def _pin(sources: tuple[str, str, str, str]) -> None:
        monkeypatch.setattr(device_binding, "collect_sources", lambda: sources)

    _pin(OTHER_MACHINE_SOURCES)
    return _pin


async def _activate(
    factory,
    *,
    now: datetime,
    hwid: str = TEST_HWID,
    license_id: str = "LIC-2026-000001",
):  # type: ignore[no-untyped-def]
    raw = make_license(
        VENDOR, license_id=license_id, issued_at=now - timedelta(minutes=1), hwid=hwid
    )
    return await activate_license(
        factory,
        license_file=raw,
        public_key=VENDOR.public_key(),
        accepted_kids=ACCEPTED,
        external_providers=[FakeStore()],
        now_utc=now,
        hwid=hwid,
    )


async def _boot(factory, store, *, now: datetime, hwid: str | None):  # type: ignore[no-untyped-def]
    return await evaluate_license(
        factory,
        public_key=VENDOR.public_key(),
        external_providers=[store],
        now_utc=now,
        hwid=hwid,
    )


async def test_a_mismatch_inside_the_window_keeps_selling_and_is_not_an_error(
    licensing_fresh, keystore_per_test, collector
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    await _activate(factory, now=now)

    outcome = await _boot(
        factory, FakeStore(), now=now + timedelta(minutes=5), hwid=OTHER_MACHINE_HWID
    )

    # The whole point: a real answer, not a failure dressed up as one.
    assert outcome.status not in ("error", "tamper"), outcome.status
    assert outcome.tamper_flag is False
    assert outcome.runtime.device_mismatch is True
    assert outcome.runtime.device_mismatch_deadline is not None
    assert outcome.runtime.device_mismatch_deadline > now + timedelta(days=6)
    assert (
        outcome.runtime.diagnostic != device_binding.DIAGNOSTIC_DEVICE_MISMATCH
    )  # window still open

    async with factory() as session:
        since = (
            await session.execute(text("SELECT device_mismatch_since FROM license_state"))
        ).scalar()
    assert since is not None, "the window must be anchored on the first sighting"


async def test_after_the_window_it_is_read_only_with_the_device_mismatch_diagnostic(
    licensing_fresh, keystore_per_test, collector
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    await _activate(factory, now=now)
    store = FakeStore()
    await _boot(factory, store, now=now, hwid=OTHER_MACHINE_HWID)

    # Backdate the anchor past the window (license_state is an ordinary state
    # table, not the append-only chain).
    async with factory() as session, session.begin():
        await session.execute(
            text("UPDATE license_state SET device_mismatch_since = :since"),
            {"since": now - timedelta(days=8)},
        )

    outcome = await _boot(factory, store, now=now + timedelta(minutes=1), hwid=OTHER_MACHINE_HWID)

    assert outcome.status == "read_only"
    assert outcome.runtime.diagnostic == device_binding.DIAGNOSTIC_DEVICE_MISMATCH
    assert (
        outcome.tamper_flag is False
    ), "a mismatch is not tampering and must not be reported as it"


async def test_a_file_for_this_machine_clears_the_window(
    licensing_fresh, keystore_per_test, collector
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    await _activate(factory, now=now)
    store = FakeStore()
    await _boot(factory, store, now=now, hwid=OTHER_MACHINE_HWID)

    # The owner re-issued for the machine the pharmacy actually has.
    result = await _activate(
        factory, now=now + timedelta(days=1), hwid=OTHER_MACHINE_HWID, license_id="LIC-2026-000002"
    )
    assert result.status == "active"

    async with factory() as session:
        since = (
            await session.execute(text("SELECT device_mismatch_since FROM license_state"))
        ).scalar()
    assert since is None, "a file for this machine ends the window"

    outcome = await _boot(
        factory, store, now=now + timedelta(days=1, minutes=1), hwid=OTHER_MACHINE_HWID
    )
    assert outcome.runtime.device_mismatch is False
    assert outcome.status == "active"


async def test_a_collector_failure_is_not_a_mismatch_and_does_not_error(
    licensing_fresh, keystore_per_test, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    """No PowerShell, a placeholder serial, a locked-down machine: the identity
    cannot be read. Refusing here would accuse the customer of the one thing we
    cannot see, and the e-receipt chain reads the same value."""
    factory = licensing_fresh
    now = _now()
    await _activate(factory, now=now)

    def _raise():
        raise HwidCollectionError(HwidCollectionError.INTERPRETER_MISSING, ("baseboard",))

    monkeypatch.setattr(device_binding, "collect_sources", _raise)

    outcome = await _boot(factory, FakeStore(), now=now + timedelta(minutes=5), hwid=None)

    assert outcome.status not in ("error", "tamper"), outcome.status
    assert outcome.runtime.device_mismatch is False
    async with factory() as session:
        since = (
            await session.execute(text("SELECT device_mismatch_since FROM license_state"))
        ).scalar()
    assert since is None


async def test_the_first_sighting_appends_one_chain_event_and_only_one(
    licensing_fresh, keystore_per_test, collector
) -> None:  # type: ignore[no-untyped-def]
    """The chain event is the record a copy cannot quietly drop, so it must be
    written once per installation, not on every boot."""
    factory = licensing_fresh
    now = _now()
    await _activate(factory, now=now)
    store = FakeStore()

    await _boot(factory, store, now=now, hwid=OTHER_MACHINE_HWID)
    await _boot(factory, store, now=now + timedelta(hours=2), hwid=OTHER_MACHINE_HWID)

    async with factory() as session:
        count = (
            await session.execute(
                text(
                    "SELECT count(*) FROM license_clock_events WHERE event_type = 'device_mismatch'"
                )
            )
        ).scalar()
    assert count == 1


async def test_a_restored_row_does_not_restart_a_window_the_chain_already_anchored(
    licensing_fresh, keystore_per_test, collector
) -> None:  # type: ignore[no-untyped-def]
    """THE ANCHOR LIVES IN THE ROW, AND THE ROW IS THE THING A COPY RESTORES.

    The first sighting writes `license_state.device_mismatch_since` and appends a `device_mismatch`
    event to the chain. The chain is the record a copy cannot quietly drop, and the row is an
    ordinary state table: restoring a database backup taken before the first sighting takes the
    anchor with it. Today the next boot reads a NULL anchor, calls the mismatch a first sighting and
    starts a fresh seven days, so a copier who keeps an old backup has a window that never ends.

    The chain already knows when the disagreement was first seen. The window is anchored there.
    """
    factory = licensing_fresh
    now = _now()
    await _activate(factory, now=now)
    store = FakeStore()
    await _boot(factory, store, now=now, hwid=OTHER_MACHINE_HWID)

    async def _restore_a_backup_from_before_the_first_sighting() -> None:
        async with factory() as session, session.begin():
            await session.execute(text("UPDATE license_state SET device_mismatch_since = NULL"))

    # Inside the anchored window the till still sells: the fix is an anchor, not "always read_only".
    await _restore_a_backup_from_before_the_first_sighting()
    inside = await _boot(factory, store, now=now + timedelta(days=1), hwid=OTHER_MACHINE_HWID)
    assert inside.status != "read_only", inside.status
    deadline = inside.runtime.device_mismatch_deadline
    assert deadline is not None
    assert abs(deadline - (now + timedelta(days=7))) < timedelta(
        minutes=2
    ), f"the window restarted from the boot instead of the chain's first sighting: {deadline}"

    # And once the anchored window is over, the restored row does not buy seven more days.
    await _restore_a_backup_from_before_the_first_sighting()
    after = await _boot(factory, store, now=now + timedelta(days=10), hwid=OTHER_MACHINE_HWID)
    assert after.status == "read_only", f"a restored row restarted the window: {after.status}"
    assert after.runtime.diagnostic == device_binding.DIAGNOSTIC_DEVICE_MISMATCH
    assert after.tamper_flag is False
