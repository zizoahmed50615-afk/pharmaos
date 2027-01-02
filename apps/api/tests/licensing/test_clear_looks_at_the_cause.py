"""Clearing the flag looks at whether its cause is gone, and accepting damage is its own act.

Found on a real server: POST /license/tamper/clear returned 200, the API restarted, and the
device was flagged again. clear_tamper reset the flag, the anomaly count and the status and
looked at nothing else, so a cause it never read (a store the device remembers syncing and
now cannot find; a chain that fails verification) re-flagged the device at the next boot.
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from pharmaos_api.errors import ApiError
from pharmaos_api.licensing import recovery
from pharmaos_api.licensing.state import evaluate_license
from pharmaos_api.models import LicenseState
from pharmaos_api.security.passwords import hash_password
from tests.licensing.helpers import make_vendor_key
from tests.licensing.test_license_state import FakeStore

PW = "Sup3r@dmin!"


def _actor():
    return SimpleNamespace(
        id=uuid.uuid4(), username="mgr", password_hash=hash_password(PW), branch_id=None
    )


async def _boot(factory, store, now=None):
    return await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[store],
        now_utc=now or datetime.now(UTC),
    )


async def _flagged(factory, *, damage_chain=False, wipe=True):
    store = FakeStore()
    await _boot(factory, store)
    await _boot(factory, store)
    if wipe:
        store._data = None
    if damage_chain:
        async with factory() as s, s.begin():
            await s.execute(text("ALTER TABLE license_clock_events DISABLE TRIGGER USER"))
            await s.execute(
                text(
                    "UPDATE license_clock_events SET ref='x' "
                    "WHERE seq=(SELECT min(seq) FROM license_clock_events)"
                )
            )
            await s.execute(text("ALTER TABLE license_clock_events ENABLE TRIGGER USER"))
    out = await _boot(factory, store)
    assert out.status == "tamper"
    return store


async def _call(factory, fn, **kw):
    async with factory() as s:
        await s.execute(text("SET LOCAL session_replication_role = replica"))
        return await fn(
            s,
            actor=_actor(),
            session_factory=factory,
            external_providers=kw.pop("providers"),
            **kw,
        )


async def test_a_clearance_survives_the_next_boot_when_a_store_was_wiped(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store = await _flagged(f)
    res = await _call(
        f, recovery.clear_tamper, providers=[store], password=PW, reason="store replaced"
    )
    assert res["cleared"] is True
    again = await _boot(f, store)
    assert again.status != "tamper", again.incidents
    assert again.tamper_flag is False


async def test_the_clear_refuses_while_the_chain_fails_verification(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store = await _flagged(f, damage_chain=True, wipe=False)
    with pytest.raises(ApiError) as e:
        await _call(f, recovery.clear_tamper, providers=[store], password=PW, reason="disk error")
    assert e.value.details["cause"] == "chain"
    assert e.value.details["first_bad_seq"] == 1
    assert e.value.details["failure"] == "hash_mismatch"
    async with f() as s:
        assert (await s.execute(select(LicenseState.tamper_flag))).scalar_one() is True


async def test_accepting_damage_is_its_own_act_and_records_what_was_accepted(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store = await _flagged(f, damage_chain=True, wipe=False)
    # wrong confirmation: nothing changes
    with pytest.raises(ApiError) as e:
        await _call(
            f,
            recovery.accept_damaged_history,
            providers=[store],
            password=PW,
            reason="disk error",
            confirm_first_bad_seq=7,
        )
    assert e.value.details["cause"] == "confirmation_mismatch"
    # wrong password: nothing changes
    with pytest.raises(ApiError):
        await _call(
            f,
            recovery.accept_damaged_history,
            providers=[store],
            password="nope",
            reason="disk error",
            confirm_first_bad_seq=1,
        )
    res = await _call(
        f,
        recovery.accept_damaged_history,
        providers=[store],
        password=PW,
        reason="disk error on 12 Dec",
        confirm_first_bad_seq=1,
    )
    assert res["accepted_seq_from"] == 1 and res["failure"] == "hash_mismatch"
    async with f() as s:
        meta = (
            await s.execute(
                text(
                    "select metadata from audit_logs where action='license.damaged_history_accepted'"  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
                )
            )
        ).scalar_one()
        # the flag is NOT cleared by accepting
        assert (await s.execute(select(LicenseState.tamper_flag))).scalar_one() is True
    assert meta["first_bad_seq"] == 1 and meta["failure"] == "hash_mismatch"
    assert meta["accepted_seq_to"] >= meta["accepted_seq_from"]
    assert meta["reason"] == "disk error on 12 Dec"
    # now the clear finds a chain that verifies, and the device stays cleared
    await _call(f, recovery.clear_tamper, providers=[store], password=PW, reason="accepted damage")
    again = await _boot(f, store)
    assert again.status != "tamper", again.incidents


async def test_accepting_damage_refuses_when_there_is_no_damage(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store = await _flagged(f)  # a wiped store, chain intact
    with pytest.raises(ApiError):
        await _call(
            f,
            recovery.accept_damaged_history,
            providers=[store],
            password=PW,
            reason="r",
            confirm_first_bad_seq=1,
        )


async def test_the_clear_refuses_rather_than_half_succeed_without_the_key(
    licensing_fresh, keystore_per_test, monkeypatch
) -> None:
    f = licensing_fresh
    store = await _flagged(f)
    monkeypatch.setattr("pharmaos_api.security.keystore.get_clock_hmac_key", lambda: None)
    with pytest.raises(ApiError) as e:
        await _call(f, recovery.clear_tamper, providers=[store], password=PW, reason="r")
    assert e.value.details["cause"] == "key_unavailable"
    async with f() as s:
        assert (await s.execute(select(LicenseState.tamper_flag))).scalar_one() is True


# --- a restored older backup: the database is behind the stored records ----------------------


async def _restore_older_backup(factory, store):
    """Chain grows, the store follows it, then the database goes back to an older state."""
    from pharmaos_api.licensing import chain as chain_mod
    from pharmaos_api.licensing.event import LicenseClockEventV1
    from pharmaos_api.security.keystore import get_clock_hmac_key

    key = get_clock_hmac_key()
    now = datetime.now(UTC)
    async with factory() as s:
        before_head = (
            await s.execute(text("select max(seq) from license_clock_events"))
        ).scalar_one()
    for i in range(3):
        await chain_mod.append_clock_event(
            factory,
            clock_key=key,
            event=LicenseClockEventV1(
                event_type="boot_seen",
                origin="boot",
                observed_at=now,
                high_water_utc=now,
                ref=f"later-{i}",
                anomaly_count=0,
            ),
        )
    await _boot(factory, store)  # the store is rewritten to the newer head
    async with factory() as s, s.begin():  # ... and then the backup is restored
        await s.execute(text("ALTER TABLE license_clock_events DISABLE TRIGGER USER"))
        await s.execute(text("DELETE FROM license_clock_events WHERE seq > :h"), {"h": before_head})
        await s.execute(text("ALTER TABLE license_clock_events ENABLE TRIGGER USER"))
    return before_head


async def test_a_restored_older_backup_flags_the_device_and_the_clear_refuses(
    licensing_fresh, keystore_per_test
) -> None:
    """The reproduction, measured: this is what a pharmacy meets after restoring a backup."""
    f = licensing_fresh
    store = FakeStore()
    await _boot(f, store)
    await _boot(f, store)
    await _restore_older_backup(f, store)
    out = await _boot(f, store)
    assert out.status == "tamper"
    assert any(ref.endswith(":truncated_tail") for _, ref in out.incidents), out.incidents
    with pytest.raises(ApiError) as e:
        await _call(f, recovery.clear_tamper, providers=[store], password=PW, reason="restored")
    assert e.value.details["cause"] == "store_ahead_of_chain"
    assert e.value.details["claimed_head_seq"] > e.value.details["db_head_seq"]


async def test_accepting_a_restored_history_reseals_the_store_and_records_both_heads(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store = FakeStore()
    await _boot(f, store)
    await _boot(f, store)
    await _restore_older_backup(f, store)
    await _boot(f, store)
    with pytest.raises(ApiError) as e:
        await _call(
            f,
            recovery.accept_restored_history,
            providers=[store],
            password=PW,
            reason="restored from backup",
            confirm_store_head_seq=1,
        )
    assert e.value.details["cause"] == "confirmation_mismatch"
    claimed = e.value.details["claimed_head_seq"]
    with pytest.raises(ApiError):
        await _call(
            f,
            recovery.accept_restored_history,
            providers=[store],
            password="nope",
            reason="restored from backup",
            confirm_store_head_seq=claimed,
        )
    res = await _call(
        f,
        recovery.accept_restored_history,
        providers=[store],
        password=PW,
        reason="restored from backup of 12 Dec",
        confirm_store_head_seq=claimed,
    )
    assert res["entries_not_in_database"] == claimed - res["database_head_seq"] > 0
    async with f() as s:
        meta = (
            await s.execute(
                text(
                    "select metadata from audit_logs where action='license.restored_history_accepted'"  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
                )
            )
        ).scalar_one()
        assert (await s.execute(select(LicenseState.tamper_flag))).scalar_one() is True
    assert meta["stores"][0]["claimed_head_seq"] == claimed
    assert meta["database_head_seq"] == res["database_head_seq"]
    assert meta["entries_not_in_database"] == res["entries_not_in_database"]
    assert meta["reason"] == "restored from backup of 12 Dec"
    await _call(f, recovery.clear_tamper, providers=[store], password=PW, reason="accepted restore")
    again = await _boot(f, store)
    assert again.status != "tamper", again.incidents


async def test_a_corrupt_store_is_not_accepted_here_and_nothing_changes(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store = FakeStore()
    await _boot(f, store)
    await _boot(f, store)
    store._data = b"not a record"
    with pytest.raises(ApiError) as e:
        await _call(
            f,
            recovery.accept_restored_history,
            providers=[store],
            password=PW,
            reason="r",
            confirm_store_head_seq=1,
        )
    assert e.value.details["cause"] == "store_corrupt"
    assert store._data == b"not a record"
