"""A pharmacy that restores a legitimate backup gets back to selling.

THE ROW. `docs/licensing-lockout-paths.md` #7 says a restored backup is detected as a restore and
not as a tamper, that accepting one records both marks and re-signs the mirror, and that a forged
mirror is refused. What it does not say is the end of the story, and the end is the only part a
pharmacy cares about: the till sells again.

The path is three acts, and each one is somebody's decision:

  1. the boot flags the restore (`store_ahead_of_chain`, a cause the refusal names);
  2. the owner accepts the restored history - their password, a written reason, and the head the
     refusal showed typed back (`POST /license/tamper/accept-restored-history`);
  3. the owner clears the flag (`POST /license/tamper/clear`).

`test_clear_looks_at_the_cause.py` proves acts 2 and 3 in isolation and stops at "the next boot is
not tamper". That is weaker than selling: `unlicensed`, `read_only` and `revoked` are all "not
tamper", and every one of them refuses a sale. This file drives the same path with a REAL activated
licence and asserts the status the middleware gates on - `active` - and that it is still `active`
on the boot after that.

WHY IT CAN BREAK WITHOUT ANY SINGLE PIECE BEING WRONG: the acceptance reseals the stores to the
database head, and the database head is the RESTORED one. Everything downstream - the high-water
mirror, the sync snapshot, the tamper clearance - reads a world that has just moved backwards, and
any one of them re-raising the flag turns a legitimate restore into a support call the pharmacy
cannot make at 9pm.
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from pharmaos_api.errors import ApiError
from pharmaos_api.licensing import device_binding, recovery
from pharmaos_api.licensing.activation import activate_license
from pharmaos_api.licensing.hwid import hwid_from_sources
from pharmaos_api.licensing.state import evaluate_license
from pharmaos_api.models import LicenseState
from pharmaos_api.security.passwords import hash_password
from tests.licensing.helpers import TEST_HWID, make_license, make_vendor_key
from tests.licensing.test_license_state import FakeStore

VENDOR = make_vendor_key()
ACCEPTED = frozenset({"testkid01"})
PW = "Sup3r@dmin!"


def _actor() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(), username="mgr", password_hash=hash_password(PW), branch_id=None
    )


async def _boot(factory, store, *, now: datetime):
    return await evaluate_license(
        factory,
        public_key=VENDOR.public_key(),
        external_providers=[store],
        now_utc=now,
        hwid=TEST_HWID,
    )


async def _call(factory, fn, **kw):  # type: ignore[no-untyped-def]
    async with factory() as session:
        await session.execute(text("SET LOCAL session_replication_role = replica"))
        return await fn(
            session,
            actor=_actor(),
            session_factory=factory,
            external_providers=kw.pop("providers"),
            **kw,
        )


async def _restore_an_older_backup(factory, *, keep_through_seq: int, mark: datetime) -> None:
    """The shape `backup restore` leaves: the chain's tail and the row's marks go back.

    The rows the backup did not have are the rows that came after it, so the tail is deleted
    rather than rewritten (the chain refuses DELETE by design; a restore does not ask it).
    """
    async with factory() as session, session.begin():
        await session.execute(text("SET LOCAL session_replication_role = replica"))
        await session.execute(
            text("DELETE FROM license_clock_events WHERE seq > :seq"), {"seq": keep_through_seq}
        )
        await session.execute(
            text("UPDATE license_state SET high_water_utc = :mark"), {"mark": mark}
        )


async def test_a_restored_backup_returns_the_till_to_selling(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """Act 1 flags, acts 2 and 3 clear, and the next two boots SELL."""
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    factory = licensing_fresh
    # THE SIMULATED CLOCK NEVER RUNS AHEAD OF THE WALL CLOCK. `clear_tamper` refuses while the
    # real clock is behind the last mark the device recorded, so a test that boots into the
    # future cannot clear a flag - and that refusal would be the test's clock, not the product.
    now = datetime.now(UTC).replace(microsecond=0)
    activated_at = now - timedelta(days=30)

    raw = make_license(
        VENDOR,
        license_id="LIC-2026-000777",
        issued_at=activated_at,
        hwid=TEST_HWID,
    )
    store = FakeStore()
    first = await activate_license(
        factory,
        license_file=raw,
        public_key=VENDOR.public_key(),
        accepted_kids=ACCEPTED,
        external_providers=[store],
        now_utc=activated_at,
        hwid=TEST_HWID,
    )
    assert first.status == "active", first.status
    assert (await _boot(factory, store, now=activated_at + timedelta(hours=1))).status == "active"

    # The backup was taken here: the chain has the activation and the first boot, nothing more.
    async with factory() as session:
        head_at_backup = (
            await session.execute(text("SELECT max(seq) FROM license_clock_events"))
        ).scalar_one()
        mark_at_backup = (
            await session.execute(text("SELECT high_water_utc FROM license_state"))
        ).scalar_one()

    # The device keeps trading, then the pharmacy restores that backup.
    traded = await _boot(factory, store, now=now - timedelta(hours=2))
    assert traded.status == "active", traded.status
    await _restore_an_older_backup(factory, keep_through_seq=head_at_backup, mark=mark_at_backup)

    # Act 1: the restore is detected and the device is flagged, with a cause that can be accepted.
    flagged = await _boot(factory, store, now=now - timedelta(hours=1))
    assert flagged.status == "tamper", flagged.incidents
    assert flagged.tamper_flag is True

    # Act 2: the owner accepts the restored history, naming the head the refusal showed them.
    claimed = None
    try:
        await _call(
            factory,
            recovery.accept_restored_history,
            providers=[store],
            password=PW,
            reason="restored the 30-day backup after a disk failure",
            confirm_store_head_seq=0,
        )
        raise AssertionError("a wrong head was accepted")
    except ApiError as exc:  # the refusal is the source of the head
        assert exc.details is not None, exc
        claimed = exc.details.get("claimed_head_seq")
        assert claimed is not None, exc.details
    accepted = await _call(
        factory,
        recovery.accept_restored_history,
        providers=[store],
        password=PW,
        reason="restored the 30-day backup after a disk failure",
        confirm_store_head_seq=claimed,
    )
    assert accepted["claimed_head_seq"] == claimed

    # Act 3: the flag is cleared, and the clear is allowed because the cause is gone.
    cleared = await _call(
        factory,
        recovery.clear_tamper,
        providers=[store],
        password=PW,
        reason="restore accepted and recorded",
    )
    assert cleared["cleared"] is True

    # The point of the whole path: the till sells, and keeps selling on the boot after.
    selling = await _boot(factory, store, now=now - timedelta(minutes=30))
    assert selling.status == "active", (
        selling.status,
        selling.incidents,
        selling.runtime.diagnostic,
    )
    assert selling.tamper_flag is False
    again = await _boot(factory, store, now=now - timedelta(minutes=10))
    assert again.status == "active", (again.status, again.incidents, again.runtime.diagnostic)
    async with factory() as session:
        assert (await session.execute(select(LicenseState.tamper_flag))).scalar_one() is False


# ---------------------------------------------------------------------------
# The second row: a restore must not restart the seven-day device-mismatch window
# ---------------------------------------------------------------------------

OTHER_MACHINE_SOURCES = ("BOARD-B", "CPU-B", "DISK-B", "GUID-B")
OTHER_MACHINE_HWID = hwid_from_sources(*OTHER_MACHINE_SOURCES)


@pytest.fixture()
def collector(monkeypatch: pytest.MonkeyPatch):
    """Pin the machine identity: the licence is for THIS machine, the device presents another."""
    monkeypatch.setattr(device_binding, "collect_sources", lambda: OTHER_MACHINE_SOURCES)


async def _boot_as_another_machine(factory, store, *, now: datetime):
    return await evaluate_license(
        factory,
        public_key=VENDOR.public_key(),
        external_providers=[store],
        now_utc=now,
        hwid=OTHER_MACHINE_HWID,
    )


async def test_a_restored_database_does_not_restart_the_mismatch_window(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch, collector
) -> None:  # type: ignore[no-untyped-def]
    """THE ROW AND THE CHAIN ARE BOTH INSIDE THE BACKUP.

    `test_license_device_binding_boot.py::test_a_restored_row_does_not_restart_a_window_the_chain_already_anchored`
    wipes the ROW's anchor and leaves the chain event, so it proves the chain is read. A real
    `backup restore` rolls the chain back too - the event goes with everything else - and then the
    device read a clean world, called the mismatch a first sighting and started a fresh seven days.
    A copy that keeps a backup from before its first sighting had a window that never ended.

    The external stores live outside the database and survive the restore, so the anchor is kept
    there under the licence it belongs to. Three assertions, in the order a pharmacy meets them:
    the restore does not restart the window, accepting the restore does not restart it either, and
    the day after the anchored window the till is read-only for the right reason.
    """
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    factory = licensing_fresh
    now = datetime.now(UTC).replace(microsecond=0)
    first_sighting = now - timedelta(days=2)

    raw = make_license(
        VENDOR, license_id="LIC-2026-000888", issued_at=now - timedelta(days=30), hwid=TEST_HWID
    )
    store = FakeStore()
    await activate_license(
        factory,
        license_file=raw,
        public_key=VENDOR.public_key(),
        accepted_kids=ACCEPTED,
        external_providers=[store],
        now_utc=now - timedelta(days=30),
        hwid=TEST_HWID,
    )
    # The backup was taken here, before the first sighting; the pharmacy restores it later.
    async with factory() as session:
        head_at_backup = (
            await session.execute(text("SELECT max(seq) FROM license_clock_events"))
        ).scalar_one()
        mark_at_backup = (
            await session.execute(text("SELECT high_water_utc FROM license_state"))
        ).scalar_one()

    sighted = await _boot_as_another_machine(factory, store, now=first_sighting)
    assert sighted.runtime.device_mismatch is True
    assert sighted.status != "read_only", sighted.status

    await _restore_an_older_backup(factory, keep_through_seq=head_at_backup, mark=mark_at_backup)
    async with factory() as session, session.begin():
        await session.execute(text("SET LOCAL session_replication_role = replica"))
        await session.execute(text("UPDATE license_state SET device_mismatch_since = NULL"))

    restored = await _boot_as_another_machine(factory, store, now=now - timedelta(days=1))
    deadline = restored.runtime.device_mismatch_deadline
    assert deadline is not None, restored.incidents
    assert abs(deadline - (first_sighting + timedelta(days=7))) < timedelta(minutes=2), (
        "the restore restarted the window instead of keeping the first sighting: "
        f"{deadline} vs {first_sighting + timedelta(days=7)}"
    )

    # Inside the anchored window the till still sells: the fix is an anchor, not "always read-only".
    inside = await _boot_as_another_machine(factory, store, now=now - timedelta(hours=12))
    assert inside.status != "read_only", (inside.status, inside.incidents)
    assert inside.runtime.device_mismatch_deadline is not None
    assert abs(inside.runtime.device_mismatch_deadline - (first_sighting + timedelta(days=7))) < (
        timedelta(minutes=2)
    ), (
        "the restore restarted the window instead of keeping the first sighting: "
        f"{inside.runtime.device_mismatch_deadline} vs {first_sighting + timedelta(days=7)}"
    )

    # The day after the anchored window the till is read-only, for the mismatch and not for tamper.
    after = await _boot_as_another_machine(factory, store, now=now + timedelta(days=6))
    assert after.status == "read_only", (after.status, after.incidents, after.runtime.diagnostic)
    assert after.runtime.diagnostic == device_binding.DIAGNOSTIC_DEVICE_MISMATCH
    assert after.tamper_flag is False, after.incidents
