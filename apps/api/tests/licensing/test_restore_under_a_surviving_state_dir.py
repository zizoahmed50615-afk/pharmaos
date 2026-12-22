"""§11: a database recreated under a surviving licence state directory is a RESTORE.

The occurrence, as the customer lane wrote it up: recreating a sandbox database under a
surviving licence state directory set status `tamper`, put every business route on
E-LIC-006, and left only login and two escape routes open.

The cause is not a bug in the restore. It is the design working as intended in one
direction and not being told about it: the restore deliberately KEEPS the high-water
mirror (``test_restore_durable_state.py`` pins that), because the file exists so a restore
cannot un-expire a lapsed licence. The database's mark goes back with the backup. So after
ANY restore of an older backup the mirror is ahead of the database by design, and
`state.py` turned "the mirror is ahead" into `rollback_detected:restore:high_water`, which
is a hard incident, which is a tamper flag, which is confinement. Structural, not a
narrow window.

THE ASYMMETRY IS THE SAFETY PROPERTY, and these tests hold both directions:

* a mirror AHEAD only expires a licence early - it costs the pharmacy a support call;
* a mirror BEHIND un-expires a lapsed licence - it is the attack the file exists to stop.

So ahead is a detected restore (recorded, not confined) and behind is tamper.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from pharmaos_api.licensing.state import evaluate_license
from tests.licensing.helpers import make_vendor_key
from tests.licensing.test_license_state import FakeStore


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


async def _boot(factory, store, *, now=None):
    """One store object across boots: a fresh FakeStore per boot reads as `wiped`."""
    return await evaluate_license(
        factory,
        public_key=make_vendor_key().public_key(),
        external_providers=[store],
        now_utc=now or _now(),
    )


async def _recreate_the_database(factory) -> None:
    """The §11 shape: the rows go, the state directory stays."""
    async with factory() as session, session.begin():
        await session.execute(text("SET LOCAL session_replication_role = replica"))
        await session.execute(text("DELETE FROM license_clock_events"))
        await session.execute(text("DELETE FROM license_state"))


async def test_a_mirror_ahead_of_the_database_is_a_restore_not_a_tamper(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    """THE BREAK. Red before the fix: the customer's incident, reproduced.

    A device that has recorded a high-water mark and then boots against a database whose
    mark is behind it - the shape a restore of an older backup leaves, because the restore
    deliberately keeps the mirror. The mirror is readable, the chain is clean and nothing
    has flagged this device before, so the only true reading is "a restore happened".

    Before the fix this is `rollback_detected:restore:high_water` -> tamper_flag -> every
    business route on E-LIC-006 with only login and two escape routes open.
    """
    from pharmaos_api.licensing import highwater

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    store = FakeStore()
    now = _now()
    await _boot(licensing_fresh, store, now=now)

    # What the device had recorded before the older backup was restored over it.
    highwater.record(tmp_path / "license-state", now + timedelta(days=3650))
    out = await _boot(licensing_fresh, store, now=now)

    assert out.status != "tamper", out.incidents
    assert out.tamper_flag is False, out.incidents
    # ... and it is not silent: the restore is an incident the status surface can name.
    assert ("restore_detected", "restore:high_water") in out.incidents, out.incidents


async def test_a_mirror_moved_forward_is_a_restore_and_a_rewritten_one_is_tamper(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    """Both directions, in one place, because only one of them is safe.

    Forward: the file says the device once saw a later date than the database does. That is
    a restore of an older backup, and it can only expire the licence early.
    Back: the file says EARLIER than the database. That un-expires a lapsed licence - the
    one thing the mirror exists to prevent - so it is tamper.
    """
    from pharmaos_api.licensing import highwater

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    now = _now()

    store = FakeStore()
    # --- forward: a restore of an older backup ------------------------------
    await _boot(licensing_fresh, store, now=now)
    highwater.record(tmp_path / "license-state", now + timedelta(days=3650))
    forward = await _boot(licensing_fresh, store, now=now)
    assert forward.status != "tamper", forward.incidents
    assert ("restore_detected", "restore:high_water") in forward.incidents, forward.incidents

    # --- back: the file replaced with an older one, and REWRITTEN ------------
    # A bare older timestamp is indistinguishable from an ordinary gap between the
    # database's mark and the file (measured), so it is not evidence. A file that is
    # behind AND was written by someone who does not hold the clock key is.
    state_dir = tmp_path / "license-state"
    highwater.path(state_dir).unlink()
    highwater.path(state_dir).write_text(
        (now - timedelta(days=3650)).isoformat() + " " + "0" * 64, encoding="utf-8"
    )
    back = await _boot(licensing_fresh, store, now=now)
    assert back.status == "tamper", back.incidents
    assert back.tamper_flag is True
    assert ("rollback_detected", "mirror:forged") in back.incidents, back.incidents


async def test_a_missing_mirror_is_counted_and_not_an_instant_accusation(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    """A device that upgrades to this build has a database mark and no file yet.

    The mirror was introduced after the database mark existed, so "no file" is the normal
    state of an upgraded device on its first boot - not an accusation. It is counted
    towards the anomaly threshold (which is what reaches tamper after repeats) and the
    first boot writes the file, so the count never gets there. A file that EXISTS and is
    behind is a different case and is tamper, above.
    """
    from pharmaos_api.licensing import highwater

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    store = FakeStore()
    now = _now()
    await _boot(licensing_fresh, store, now=now)

    highwater.path(tmp_path / "license-state").unlink()
    out = await _boot(licensing_fresh, store, now=now)
    assert out.status != "tamper", out.incidents
    assert highwater.read(tmp_path / "license-state") is not None  # rewritten at boot


@pytest.mark.parametrize("direction", ["forward", "back"])
def test_the_two_directions_are_named_in_the_module(direction: str) -> None:
    """The asymmetry is a property of the code, not of these tests: it is documented."""
    import inspect

    from pharmaos_api.licensing import state as state_mod

    source = inspect.getsource(state_mod)
    assert "restore_detected" in source
    assert "mirror:forged" in source


# --- the acceptance path, without the issuer key ----------------------------
#
# A detected restore is not an accusation, and it is not silent either: the pharmacy
# accepts it with its own password and a written reason, and both marks go on the record.
# That is what makes the detection usable by someone who has no new licence file.


async def _accept(session, **over):
    from pharmaos_api.licensing import recovery
    from pharmaos_api.models import User
    from pharmaos_api.security.passwords import hash_password

    # A REAL user row: the audit entry names its actor by foreign key, so a stand-in
    # object would fail on the record rather than on the act.
    actor = User(
        username=f"mgr-{uuid.uuid4().hex[:8]}",
        full_name="مدير",
        password_hash=hash_password("Sup3r@dmin!"),
    )
    session.add(actor)
    await session.flush()
    kwargs = {
        "actor": actor,
        "password": "Sup3r@dmin!",
        "reason": "restored from the 12 Dec backup",
        "confirm_mirror_mark": over.pop("mirror_mark"),
        "confirm_database_mark": over.pop("database_mark", None),
        "commit": True,
    }
    kwargs.update(over)
    return await recovery.accept_restored_mirror(session, **kwargs)


async def test_accepting_a_restore_records_both_marks_and_re_signs_the_mirror(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    from pharmaos_api.licensing import highwater
    from pharmaos_api.security.keystore import get_clock_hmac_key

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    store = FakeStore()
    now = _now()
    await _boot(licensing_fresh, store, now=now)
    highwater.record(tmp_path / "license-state", now + timedelta(days=3650))
    await _boot(licensing_fresh, store, now=now)  # the restore is detected here

    key = get_clock_hmac_key()
    assert key is not None
    mirror, status = highwater.read_checked(tmp_path / "license-state", key)
    assert mirror is not None and status != "forged"

    async with licensing_fresh() as session:
        accepted = await _accept(session, mirror_mark=mirror.isoformat())
    assert accepted["effective_mark"] == mirror.isoformat()

    # the record: both marks and the reason, in the trail
    async with licensing_fresh() as session:
        meta = (
            await session.execute(
                text(
                    "select metadata from audit_logs"
                    " where action = 'license.restored_mirror_accepted'"
                )
            )
        ).scalar_one()
    assert meta["mirror_mark"] == mirror.isoformat()
    assert meta["reason"] == "restored from the 12 Dec backup"
    assert "database_mark" in meta

    # and the file is signed afterwards, so the next boot does not have to guess
    _, after = highwater.read_checked(tmp_path / "license-state", key)
    assert after == "valid", after


async def test_accepting_a_restore_refuses_a_wrong_password_a_blank_reason_and_a_wrong_mark(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    from pharmaos_api.licensing import highwater
    from pharmaos_api.security.keystore import get_clock_hmac_key

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    store = FakeStore()
    now = _now()
    await _boot(licensing_fresh, store, now=now)
    highwater.record(tmp_path / "license-state", now + timedelta(days=3650))
    await _boot(licensing_fresh, store, now=now)

    key = get_clock_hmac_key()
    mirror, _ = highwater.read_checked(tmp_path / "license-state", key)
    assert mirror is not None

    from pharmaos_api.errors import ApiError

    # A refusal leaves the session where the refusal happened, so each attempt gets its own.
    async with licensing_fresh() as session:
        with pytest.raises(ApiError) as wrong_pw:
            await _accept(session, mirror_mark=mirror.isoformat(), password="nope")
        assert wrong_pw.value.http_status == 403
    async with licensing_fresh() as session:
        with pytest.raises(ApiError) as blank:
            await _accept(session, mirror_mark=mirror.isoformat(), reason="   ")
        assert blank.value.http_status == 422
    async with licensing_fresh() as session:
        with pytest.raises(ApiError) as wrong_mark:
            await _accept(session, mirror_mark="1999-01-01T00:00:00+00:00")
        assert wrong_mark.value.details["cause"] == "confirmation_mismatch"


async def test_a_forged_mirror_is_not_acceptable_here(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    """A file that carries the wrong signature in the dangerous direction is not a restore.

    The acceptance path exists for a restore. A mirror written by someone who does not hold
    the clock key is a vendor matter, exactly like a corrupt store.
    """
    from pharmaos_api.licensing import highwater
    from pharmaos_api.security.keystore import get_clock_hmac_key

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    store = FakeStore()
    now = _now()
    await _boot(licensing_fresh, store, now=now)
    state_dir = tmp_path / "license-state"
    behind = (now - timedelta(days=3650)).isoformat()
    highwater.path(state_dir).write_text(behind + " " + "0" * 64, encoding="utf-8")

    key = get_clock_hmac_key()
    _, status = highwater.read_checked(state_dir, key)
    assert status == "forged"

    from pharmaos_api.errors import ApiError

    async with licensing_fresh() as session:
        with pytest.raises(ApiError) as refused:
            await _accept(session, mirror_mark=behind)
        assert refused.value.details["cause"] == "mirror_forged"


async def test_a_missing_clock_key_is_key_lost_and_not_decided_by_check_order(
    licensing_fresh, keystore_per_test, tmp_path, monkeypatch
) -> None:
    """A device with no clock key cannot verify anything, and that is its own answer.

    A restore onto a rebuilt machine can arrive without `<data_dir>/licence-clock.key`, and
    then `_key_lost_outcome` (E-LIC-008) fires before any mirror comparison. That ordering
    is correct and it is now pinned, because the alternative was considered and collapses on
    inspection: without the key you cannot tell whether the mirror is validly signed, so
    "a missing key plus a validly-signed mirror" is not an observable state. What a device
    in that condition must NOT do is call the pharmacy a tamperer or accept a restore on the
    strength of a file it cannot verify. It reports key_lost, whose cure is the licence file
    the pharmacy already has (activation rotates the key), not a new one from the issuer.
    """
    from pharmaos_api.licensing import highwater

    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    store = FakeStore()
    now = _now()
    await _boot(licensing_fresh, store, now=now)
    assert highwater.read(tmp_path / "license-state") is not None

    # the rebuilt machine: the key is gone, the mirror and the database are not
    for path in keystore_per_test.glob("*"):
        path.unlink()
    (keystore_per_test.parent / "licence-clock.key").unlink(missing_ok=True)

    out = await _boot(licensing_fresh, store, now=now)
    assert out.status == "key_lost", out.incidents
    assert out.status != "tamper"
    assert not any(kind == "restore_detected" for kind, _ in out.incidents), out.incidents
