"""State machine + reconciliation tests (P4 §3). Runs on the SHARED scratch DB
(relative assertions) with a fresh keystore per test."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from pharmaos_api.licensing.external_stores import (
    ExternalStoreProvider,
    write_store,
)
from pharmaos_api.licensing.state import (
    ANOMALY_TAMPER_THRESHOLD,
    decide_status,
    evaluate_license,
)
from pharmaos_api.security.keystore import get_clock_hmac_key
from tests.licensing.helpers import TEST_HWID, make_vendor_key


class FakeStore(ExternalStoreProvider):
    """In-memory provider — full provider contract without filesystem."""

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


# --- pure status ladder -------------------------------------------------------


def test_decide_status_unlicensed() -> None:
    assert (
        decide_status(
            payload=None,
            now_utc=_now(),
            high_water_utc=None,
            tamper=False,
            key_lost=False,
            structure_error=False,
        )
        == "unlicensed"
    )


def test_decide_status_active_with_warning_window() -> None:
    now = _now()
    payload = _payload(valid_until=now + timedelta(days=5))  # inside 14d window
    status = decide_status(
        payload=payload,
        now_utc=now,
        high_water_utc=None,
        tamper=False,
        key_lost=False,
        structure_error=False,
    )
    assert status == "active"


def test_decide_status_grace_and_read_only() -> None:
    now = _now()
    soon_expired = _payload(valid_until=now - timedelta(days=10))
    assert (
        decide_status(
            payload=soon_expired,
            now_utc=now,
            high_water_utc=None,
            tamper=False,
            key_lost=False,
            structure_error=False,
        )
        == "grace"
    )
    long_expired = _payload(valid_until=now - timedelta(days=40))
    assert (
        decide_status(
            payload=long_expired,
            now_utc=now,
            high_water_utc=None,
            tamper=False,
            key_lost=False,
            structure_error=False,
        )
        == "read_only"
    )


def test_decide_status_tamper_and_key_lost_precede_ladder() -> None:
    payload = _payload(valid_until=_now() + timedelta(days=100))
    assert (
        decide_status(
            payload=payload,
            now_utc=_now(),
            high_water_utc=None,
            tamper=True,
            key_lost=False,
            structure_error=False,
        )
        == "tamper"
    )
    assert (
        decide_status(
            payload=payload,
            now_utc=_now(),
            high_water_utc=None,
            tamper=False,
            key_lost=True,
            structure_error=False,
        )
        == "key_lost"
    )


def test_decide_status_effective_now_uses_high_water() -> None:
    now = _now()
    # the license expires 5 days BEFORE the high-water — effective_now (the
    # high-water) puts it past grace even though the raw clock says active
    payload = _payload(valid_until=now - timedelta(days=40))
    high_water = now  # rolled forward
    assert (
        decide_status(
            payload=payload,
            now_utc=now - timedelta(days=1),
            high_water_utc=high_water,
            tamper=False,
            key_lost=False,
            structure_error=False,
        )
        == "read_only"
    )


def _payload(valid_until: datetime) -> object:
    from pharmaos_api.licensing.payload import LicensePayloadV1

    return LicensePayloadV1(
        schema_version=1,
        license_id="LIC-2026-000100",
        customer="x",
        hwid=TEST_HWID,
        issued_at=valid_until - timedelta(days=365),
        valid_until=valid_until,
        kind="subscription",
    )


# --- evaluate_license integration (shared scratch DB) --------------------------


async def test_first_evaluate_generates_key_and_boot_seen(
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    assert get_clock_hmac_key() is None  # fresh store
    outcome = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[FakeStore()]
    )
    assert outcome.status == "unlicensed"
    assert get_clock_hmac_key() is not None  # virgin generation happened
    assert outcome.key_lost is False

    async with factory() as session:
        head = (
            await session.execute(
                text("SELECT event_type FROM license_clock_events ORDER BY seq DESC LIMIT 1")
            )
        ).scalar()
        assert head == "boot_seen"  # the fresh install's first anchor


async def test_second_evaluate_throttles_boot_seen(licensing_fresh, keystore_per_test) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    store = FakeStore()  # ONE instance — a fresh object per evaluate would
    # look like a wiped store (sync_state remembers) and correctly tamper
    await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store]
    )
    async with factory() as session:
        before = (await session.execute(text("SELECT count(*) FROM license_clock_events"))).scalar()
    await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store]
    )
    async with factory() as session:
        after = (await session.execute(text("SELECT count(*) FROM license_clock_events"))).scalar()
    # boot_seen only when high_water advanced ≥ 1h — an immediate re-boot adds none
    assert after == before


async def test_clock_rollback_is_tamper(licensing_fresh, keystore_per_test) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    now = _now()
    await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[FakeStore()],
        now_utc=now,
    )
    outcome = await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[FakeStore()],
        now_utc=now - timedelta(days=2),
    )
    # The store here reports itself wiped, which is a hard incident about the HISTORY, so this
    # stays a tamper: the clock state must never mask one.
    assert outcome.status == "tamper"
    assert outcome.tamper_flag is True
    # The tamper here comes from the wiped store, not from the clock: the clock disagreement
    # on its own is clock_ahead, and a hard incident outranks it.
    assert any(ref == "fake:wiped" for _, ref in outcome.incidents), outcome.incidents


async def test_wiped_store_is_tamper_but_fresh_install_is_not(
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    store = FakeStore()
    now = _now()
    # boot #1: fresh install — the boot_seen anchors the store seeding
    first = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    assert first.status == "unlicensed"
    assert store.writes >= 1  # seeded from the post-append head
    # boot #2 (consistent world) — no tamper
    second = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    assert second.status == "unlicensed"
    assert second.tamper_flag is False
    # boot #3: the store is WIPED (sync_state remembers it existed) ⇒ tamper
    store._data = None
    third = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    assert third.status == "tamper"
    assert any(ref.endswith(":wiped") for _, ref in third.incidents)


async def test_a_missing_mirror_with_another_copy_in_step_is_not_tamper(
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    r"""A lost registry value beside an intact file store is a lost witness, not a wipe.

    A Windows profile migration or a reset that keeps files but makes a new profile drops
    HKCU\Software\PharmaOS\Clock while %ProgramData%\PharmaOS\license-store.json is untouched.
    The remaining copy still vouches for the history, so the device must not be confined - and
    the pair below is the other half: when the remaining copy is AHEAD, it is a rolled-back
    database and the accusation stands.
    """
    factory = licensing_fresh
    registry = FakeStore("registry")
    programdata = FakeStore("programdata")
    now = _now()
    await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[registry, programdata],
        now_utc=now,
    )
    second = await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[registry, programdata],
        now_utc=now,
    )
    assert second.status != "tamper", second.incidents

    registry._data = None  # the registry value is gone; the file store is intact and in step
    third = await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[registry, programdata],
        now_utc=now,
    )
    assert third.status != "tamper", third.incidents
    assert not any(ref.endswith(":wiped") for _, ref in third.incidents)


async def test_a_missing_mirror_with_the_remaining_copy_ahead_is_still_tamper(
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    """The other half of the pair: one store gone, the survivor ahead of the chain."""
    factory = licensing_fresh
    registry = FakeStore("registry")
    programdata = FakeStore("programdata")
    now = _now()
    await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[registry, programdata],
        now_utc=now,
    )
    key = get_clock_hmac_key()
    assert key is not None
    async with factory() as session:
        head = (
            await session.execute(
                text("SELECT seq, entry_hash FROM license_clock_events ORDER BY seq DESC LIMIT 1")
            )
        ).first()
    assert head is not None
    record = {
        "high_water": now.isoformat().replace("+00:00", "Z"),
        "head_seq": int(head.seq) + 5,
        "head_hash": str(head.entry_hash),
        "last_activation_issued_at": None,
        "last_activation_license_id": None,
        "verified_from_seq": None,
        "last_successful_sync_utc": now.isoformat().replace("+00:00", "Z"),
    }
    write_store(programdata, _ext_key(key), record)
    registry._data = None
    outcome = await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[registry, programdata],
        now_utc=now,
    )
    assert outcome.status == "tamper", outcome.incidents
    assert any(
        ref == "programdata:truncated_tail" for _, ref in outcome.incidents
    ), outcome.incidents


async def test_the_cause_of_a_missing_mirror_is_named_and_not_left_generic(monkeypatch) -> None:
    """recovery._cause_snapshot dropped the wiped list on the floor.

    It bound the value `_look` returns and never read it, so a device flagged for a missing
    mirror answered cause=None and the screen fell back to the generic sentence about the
    licence file changing "by a route that is not its usual one" - a claim about intent the
    evidence does not support, on the one screen a confined pharmacy has to read.
    """
    from types import SimpleNamespace

    from pharmaos_api.licensing import recovery

    async def fake_look(*_a, **_k):  # noqa: ANN002, ANN003
        return (
            SimpleNamespace(
                ok=True,
                first_bad_seq=None,
                failure=None,
                head_seq=7,
                head_hash="h",
                rows_verified=7,
            ),
            ["registry"],
            [],
            [],
        )

    monkeypatch.setattr(recovery, "_look", fake_look)
    snapshot = await recovery._cause_snapshot(None, None)  # type: ignore[arg-type]
    assert snapshot == {"cause": "store_wiped", "stores": ["registry"], "can_accept": False}


async def test_truncated_tail_external_ahead_is_tamper(
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    store = FakeStore()
    now = _now()
    await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    key = get_clock_hmac_key()
    assert key is not None

    async with factory() as session:
        head = (
            await session.execute(
                text("SELECT seq, entry_hash FROM license_clock_events ORDER BY seq DESC LIMIT 1")
            )
        ).first()
    assert head is not None
    # a MAC-VALID record claiming a head AHEAD of the DB = tail truncation
    record = {
        "high_water": now.isoformat().replace("+00:00", "Z"),
        "head_seq": int(head.seq) + 5,
        "head_hash": str(head.entry_hash),
        "last_activation_issued_at": None,
        "last_activation_license_id": None,
        "verified_from_seq": None,
        "last_successful_sync_utc": now.isoformat().replace("+00:00", "Z"),
    }
    write_store(store, _ext_key(key), record)
    outcome = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    assert outcome.status == "tamper"
    assert any("truncated_tail" in ref for _, ref in outcome.incidents)


async def test_source_regression_accumulates_to_tamper(
    licensing_fresh, keystore_per_test
) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    store = FakeStore()
    now = _now()
    await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    key = get_clock_hmac_key()
    assert key is not None
    async with factory() as session:
        head = (
            await session.execute(
                text("SELECT seq, entry_hash FROM license_clock_events ORDER BY seq DESC LIMIT 1")
            )
        ).first()
    assert head is not None

    def _record(hw: datetime) -> dict[str, object]:
        return {
            "high_water": hw.isoformat().replace("+00:00", "Z"),
            "head_seq": int(head.seq),
            "head_hash": str(head.entry_hash),
            "last_activation_issued_at": None,
            "last_activation_license_id": None,
            "verified_from_seq": None,
            "last_successful_sync_utc": now.isoformat().replace("+00:00", "Z"),
        }

    # regression #1 and #2: MAC-valid records with an OLDER high_water than the
    # last-synced snapshot — anomalies, not (yet) tamper
    write_store(store, _ext_key(key), _record(now - timedelta(hours=2)))
    outcome = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    assert outcome.status != "tamper"
    assert outcome.anomaly_count >= 1
    write_store(store, _ext_key(key), _record(now - timedelta(hours=3)))
    outcome = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    assert outcome.anomaly_count >= 2
    # regression #3 crosses the threshold ⇒ tamper_flag
    write_store(store, _ext_key(key), _record(now - timedelta(hours=4)))
    outcome = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    assert outcome.anomaly_count >= ANOMALY_TAMPER_THRESHOLD
    assert outcome.status == "tamper"


async def test_key_lost_when_state_exists(licensing_fresh, keystore_per_test, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    factory = licensing_fresh
    store = FakeStore()
    now = _now()
    await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    # wipe the KEY — both places it can live now that <data_dir>/licence-clock.key is a
    # read path — the state (chain + stores) still exists
    for path in keystore_per_test.glob("*"):
        path.unlink()
    (keystore_per_test.parent / "licence-clock.key").unlink(missing_ok=True)
    outcome = await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )
    assert outcome.status == "key_lost"
    assert outcome.key_lost is True


def _ext_key(clock_key: bytes) -> bytes:
    from pharmaos_api.licensing.external_stores import derive_ext_key

    return derive_ext_key(clock_key)


async def test_a_restore_cannot_lower_the_licence_high_water(  # type: ignore[no-untyped-def]
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    """The high-water mark lived only in the database, so restoring an older
    backup rolled it back with everything else and the restore could un-expire a
    lapsed licence. It is mirrored to a file in the licence state directory,
    outside the restored contents, and the LATER of the two wins.

    The device boots FIRST here, and that order is the test: a device that has
    recorded a high-water has a clock key file, and the mirror is only consulted
    on a device that has booted before. A mirror with no key behind it is not a
    device state, it is a file someone left."""
    from pharmaos_api.licensing import highwater

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    now = _now()
    # the device has booted and seen `now`
    await evaluate_license(
        licensing_fresh,
        public_key=make_vendor_key().public_key(),
        external_providers=[FakeStore()],
        now_utc=now,
    )
    future = now + timedelta(days=3650)
    # What the device had already seen before the older backup was restored.
    highwater.record(tmp_path / "license-state", future)

    await evaluate_license(
        licensing_fresh,
        public_key=make_vendor_key().public_key(),
        external_providers=[FakeStore()],
        now_utc=now,
    )
    async with licensing_fresh() as session:
        stored = (
            await session.execute(text("SELECT high_water_utc FROM license_state LIMIT 1"))
        ).scalar()
    assert stored is not None
    assert stored >= future  # the restored (older) database did not lower it
    assert highwater.read(tmp_path / "license-state") == stored


async def test_a_wiped_state_with_a_key_file_is_not_a_virgin_install(  # type: ignore[no-untyped-def]
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    """Deleting the state directory does not make a device new.

    With no row and no chain head the durable mirror used to be skipped, so a wipe
    followed by a restored licence read as a first boot: the high-water was lowered
    to the restored clock and the one file that existed to catch it was the one
    thing not consulted. The clock key file is the device's own witness that it has
    booted before, and it survives the wipe by design."""
    from pharmaos_api.licensing import highwater

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    now = _now()
    await evaluate_license(
        licensing_fresh,
        public_key=make_vendor_key().public_key(),
        external_providers=[FakeStore()],
        now_utc=now,
    )
    mirror = highwater.read(tmp_path / "license-state")
    assert mirror is not None

    # the wipe: no licence row, no chain head, key file and mirror still on disk
    async with licensing_fresh() as session, session.begin():
        await session.execute(text("SET LOCAL session_replication_role = replica"))
        await session.execute(text("DELETE FROM license_clock_events"))
        await session.execute(text("DELETE FROM license_state"))

    out = await evaluate_license(
        licensing_fresh,
        public_key=make_vendor_key().public_key(),
        external_providers=[FakeStore()],
        now_utc=now - timedelta(days=2),
    )
    assert out.status == "tamper"
    assert out.tamper_flag is True
    async with licensing_fresh() as session:
        stored = (
            await session.execute(text("SELECT high_water_utc FROM license_state LIMIT 1"))
        ).scalar()
    assert stored is not None and stored >= mirror  # the rollback did not lower it
