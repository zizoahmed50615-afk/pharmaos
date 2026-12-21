"""A tamper flag is persisted only together with the event that explains it.

Found on a real server: a device came back flagged after a restart with zero rows in
license_clock_events. `_evaluate` computed its incidents in memory, raised the flag,
committed it, and then appended the incidents only `if verification.ok` - so when chain
verification FAILED, which is itself the incident, every reason was discarded. A pharmacy
has neither the database access nor the tooling to find out why it is locked.

Also: a standing flag must not write an event on every boot / 900-second evaluation.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from pharmaos_api.licensing import state as state_mod
from pharmaos_api.licensing.state import evaluate_license
from pharmaos_api.models import LicenseState
from tests.licensing.helpers import make_vendor_key
from tests.licensing.test_license_state import FakeStore


async def _row(factory):
    async with factory() as s:
        return (await s.execute(select(LicenseState).limit(1))).scalar_one()


async def _hard_events(factory):
    async with factory() as s:
        return (
            (
                await s.execute(
                    text(
                        "select ref from license_clock_events "
                        "where event_type='rollback_detected' order by seq"
                    )
                )
            )
            .scalars()
            .all()
        )


async def _boot(factory, store, now):
    return await evaluate_license(
        factory, public_key=make_vendor_key().public_key(), external_providers=[store], now_utc=now
    )


async def _two_clean_boots(factory):
    store = FakeStore()
    now = datetime.now(UTC)
    await _boot(factory, store, now)
    await _boot(factory, store, now)
    return store, now


async def _damage_chain(factory):
    async with factory() as s, s.begin():
        await s.execute(text("ALTER TABLE license_clock_events DISABLE TRIGGER USER"))
        await s.execute(
            text(
                "UPDATE license_clock_events SET ref='x' "
                "WHERE seq=(SELECT min(seq) FROM license_clock_events)"
            )
        )
        await s.execute(text("ALTER TABLE license_clock_events ENABLE TRIGGER USER"))


async def test_a_failed_chain_verification_is_recorded_with_the_flag(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store, now = await _two_clean_boots(f)
    await _damage_chain(f)
    out = await _boot(f, store, now)
    assert out.status == "tamper"
    assert (await _row(f)).tamper_flag is True
    # the ref now names the comparison it made: "chain:1 (anchor=None, head=1, verified=0)"
    assert any(ref.startswith("chain:1") for ref in await _hard_events(f))


async def test_the_flag_is_not_persisted_when_its_reason_cannot_be_written(
    licensing_fresh, keystore_per_test, monkeypatch
) -> None:
    f = licensing_fresh
    store, now = await _two_clean_boots(f)

    async def boom(*a, **k):
        raise RuntimeError("chain writer role unavailable")

    monkeypatch.setattr(state_mod.chain_mod, "append_clock_event", boom)
    store._data = None  # a wiped store: a hard incident
    out = await _boot(f, store, now)
    # this boot is still gated in memory ...
    assert out.status == "tamper"
    assert out.tamper_flag is True
    # ... but no durable flag exists that no record explains
    row = await _row(f)
    assert row.tamper_flag is False
    assert row.status != "tamper"
    assert await _hard_events(f) == []


async def test_a_standing_flag_writes_one_event_not_one_per_boot(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store, now = await _two_clean_boots(f)
    store._data = None
    for i in range(10):
        out = await _boot(f, store, now + timedelta(seconds=i))
        assert out.status == "tamper"
    assert await _hard_events(f) == ["fake:wiped"]
    # a second, different cause while the flag stands is its own event
    await _damage_chain(f)
    await _boot(f, store, now + timedelta(seconds=11))
    await _boot(f, store, now + timedelta(seconds=12))
    events = await _hard_events(f)
    assert len(events) == 2, events
    assert events[0] == "fake:wiped"
    # one event for the standing flag, and the ref names the comparison it made
    assert events[1].startswith("chain:1")


async def test_a_flag_raised_again_after_a_clearance_is_recorded_again(
    licensing_fresh, keystore_per_test
) -> None:
    f = licensing_fresh
    store, now = await _two_clean_boots(f)
    store._data = None
    await _boot(f, store, now)
    assert await _hard_events(f) == ["fake:wiped"]
    # what clear_tamper does to the row (recovery.py), nothing else
    async with f() as s, s.begin():
        row = (await s.execute(select(LicenseState).limit(1))).scalar_one()
        row.tamper_flag = False
        row.anomaly_count = 0
        row.status = "active"
        row.tamper_cleared_at = datetime.now(UTC)
        row.tamper_clear_reason = "test clearance"
        # the scratch DB has no users; the FK is not what is under test here
        await s.execute(text("SET LOCAL session_replication_role = replica"))
        row.tamper_cleared_by = uuid.uuid4()
    await _boot(f, store, datetime.now(UTC))
    assert await _hard_events(f) == ["fake:wiped", "fake:wiped"]
