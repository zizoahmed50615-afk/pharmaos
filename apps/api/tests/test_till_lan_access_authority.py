"""The LAN admission switch: the database is the authority, the device file a mirror.

What this proves, and why it needs its own file: the switch was a JSON file, and
`read_lan_access` read five kinds of damage as `enabled`. `apply()` re-derives
admission from it on every apply - an ordinary till sync included - so one bad
byte re-admitted every counter at the edge, and `till.lan_access_changed` is only
written by the administrator's own action, so the re-admission left no row. The
control moved and the product could not tell.

Each case below states the damage, the resulting admission, and the audit row it
leaves:

  * a valid file with LAN access off      -> off, no recovery row (nothing moved)
  * one byte truncated                    -> off, recovered_from_unreadable_state
  * garbage bytes                         -> off, recovered_from_unreadable_state
  * chmod 000                             -> off, recovered_from_unreadable_state
  * deleted                               -> off, recovered_from_missing_state
  * a readable file that disagrees        -> the database's value,
                                             recovered_from_stale_state

And the two cases where the database has no value yet, which are the only ones
where anything is inferred:

  * a damaged file, never configured      -> enabled (the default), stated in the
                                             database and audited
  * a valid file from an older install    -> the file's value, seeded into the
                                             database once and kept
  * no file at all, first install         -> OFF, recorded, logged once

The first-install default is off, and that is a decision rather than an accident of
code order. "On" on a device nobody configured cannot admit anybody - there is no
allowlist, so `apply()` refuses to write a config at all - so it only declares the LAN
surface open while leaving the device without the file that would serve it. Closed is
the only default that cannot widen exposure, and it is what the installer's
till-gateway step and the acceptance gate's TG.7a already describe.

The last test renders the edge config twice from the SAME corrupt file with only
the database value differing, which is the diff that shows admission comes from
the authority rather than from the damage.

Design: docs/multi-till-lan-design-ar.md §6.
"""

import json
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import Settings
from pharmaos_api.db import get_session_factory
from pharmaos_api.models import Branch
from pharmaos_api.services import installation_state, till_gateway_service
from tests.device_state_support import clear_lan_access, clear_tills
from tests.test_printing_m9 import branch
from tests.test_till_gateway_sync import (  # noqa: F401  (fixtures used by name)
    RecordingReloader,
    _admin_login,
    _name_a_till,
    _read,
    _write,
    gateway,
    pki,
)
from tests.test_till_printers import TILL_TWO, _till_two_headers

# pytest resolves fixtures by name, so a test signature may take `branch` as a
# parameter; naming it here keeps that from reading as a redefinition.
REEXPORTED_FIXTURES = (branch, gateway, pki)

TILL_ONE = "127.0.0.1"

#: What each kind of damage is, and what the service must call it.
DAMAGE = {
    "truncated": ("invalid", "recovered_from_unreadable_state"),
    "garbage": ("invalid", "recovered_from_unreadable_state"),
    "chmod_000": ("unreadable", "recovered_from_unreadable_state"),
    "deleted": ("missing", "recovered_from_missing_state"),
}


@pytest.fixture(autouse=True)
async def _clean_device_state(gateway: Settings) -> AsyncIterator[None]:
    """The switch is device configuration on a SHARED test database.

    A CONFIGURED DEVICE IS THE STARTING POINT, because that is what these tests are
    about: the first-install default is OFF, and a test that wants admission has to
    begin from a device an administrator has set up. The tests that mean "never
    configured" say so themselves with _reset_switch. The mirror is written with the
    row so the two agree - a row without a mirror is the "artefact came loose" case and
    would add a recovery audit row that has nothing to do with the test.
    """

    async def _clear() -> None:
        async with get_session_factory()() as session:
            await session.execute(text("UPDATE till_printers SET till_id = NULL"))
            await clear_tills(session)
            await session.execute(text("DELETE FROM till_printers"))
            await clear_lan_access(session)
            await installation_state.set_values(session, {"till_lan_access": "enabled"})
            await session.commit()
        till_gateway_service.write_lan_state_file(True, gateway)

    await _clear()
    yield
    await _clear()


def _state_file(settings: Settings) -> Path:
    return till_gateway_service.lan_state_path(settings)


def _config_file(settings: Settings) -> Path:
    return Path(str(settings.till_caddyfile_path))


def _damage(path: Path, kind: str) -> None:
    """Do to the mirror exactly what the break test did to the real file."""
    if kind == "truncated":
        raw = path.read_bytes()
        path.write_bytes(raw[: len(raw) // 2])
        return
    if kind == "garbage":
        path.write_bytes(b"\x00\xff not json at all \x00")
        return
    if kind == "chmod_000":
        os.chmod(path, 0o000)
        return
    if kind == "deleted":
        path.unlink()
        return
    raise AssertionError(f"unknown damage {kind!r}")


async def _newest_lan_audit(session: AsyncSession) -> dict | None:
    """The newest `till.lan_access_changed` row, as the ledger kept it."""
    raw = (
        await session.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE action = 'till.lan_access_changed' "
                "ORDER BY created_at DESC, chain_seq DESC NULLS LAST LIMIT 1"
            )
        )
    ).scalar_one_or_none()
    if raw is None:
        return None
    return json.loads(raw) if isinstance(raw, str) else raw


async def _lan_audit_count(session: AsyncSession) -> int:
    """How many `till.lan_access_changed` rows the ledger holds.

    The shared test database keeps every row every test wrote, so "no row was
    written" is a difference, never an emptiness.
    """
    return int(
        (
            await session.execute(
                text("SELECT count(*) FROM audit_logs WHERE action = 'till.lan_access_changed'")
            )
        ).scalar_one()
    )


async def _stored_switch(session: AsyncSession) -> str | None:
    return (
        await session.execute(
            text("SELECT value FROM installation_state WHERE key = :key"),
            {"key": "till_lan_access"},
        )
    ).scalar_one_or_none()


async def _reset_switch(session: AsyncSession, settings: Settings) -> None:
    """Put the device back to "no switch was ever configured": no row, no file.

    Naming a till through the API applies the gateway, which seeds the default, so
    a test that wants the first-install state has to say so explicitly.
    """
    await clear_lan_access(session)
    await session.commit()
    _state_file(settings).unlink(missing_ok=True)


async def _turn_lan_access_off(client, csrf: str, branch_id: str) -> None:
    off = await client.post(
        "/api/v1/tills/lan-access",
        headers={"X-CSRF-Token": csrf},
        json={"enabled": False},
    )
    assert off.status_code == 200, off.text


# ---------------------------------------------------------------------------
# the five kinds of damage
# ---------------------------------------------------------------------------


async def test_a_valid_file_with_lan_access_off_serves_nobody(
    client,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, str],
    gateway: Settings,
) -> None:
    """The control works: off in, nobody admitted out, and no recovery row -
    nothing was recovered, an administrator decided it."""
    csrf = await _admin_login(client, seeded_user)
    await _name_a_till(client, csrf, str(branch.id))
    await _turn_lan_access_off(client, csrf, str(branch.id))

    reloader = RecordingReloader()
    state = await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)

    assert state.lan_access is False
    assert state.addresses == ()
    assert till_gateway_service.parse_admitted(_read(_config_file(gateway))) is None
    audit = await _newest_lan_audit(db_session)
    assert audit is not None
    assert audit["cause"] == "set"
    assert audit["enabled"] is False
    assert await _stored_switch(db_session) == "disabled"


@pytest.mark.parametrize("kind", sorted(DAMAGE))
async def test_damage_to_the_mirror_never_re_admits_the_tills(
    kind: str,
    client,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, str],
    gateway: Settings,
) -> None:
    """The defect, closed: the same five damages, and every one of them now
    leaves admission where the database put it - with a row saying the file came
    loose, so the recovery is not silent either."""
    state_file, cause = DAMAGE[kind]
    csrf = await _admin_login(client, seeded_user)
    await _name_a_till(client, csrf, str(branch.id))
    await _turn_lan_access_off(client, csrf, str(branch.id))

    mirror = _state_file(gateway)
    assert json.loads(_read(mirror))["lan_access"] == "disabled"
    _damage(mirror, kind)

    reloader = RecordingReloader()
    state = await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)

    if kind == "chmod_000" and os.name == "nt":
        # WINDOWS HAS NO POSIX PERMISSION BITS. chmod 000 leaves the file readable, so this
        # damage cannot be produced on this platform and the unreadable-mirror case is not
        # observable here. What is still worth asserting, and all this branch asserts, is
        # that the service does not invent a recovery it never needed: the mirror reads, the
        # admission stays where the database put it, the edge is not reloaded, and the audit
        # row says the switch was set rather than that the file came loose.
        assert _read(mirror)
        assert state.lan_access is False
        assert state.addresses == ()
        assert state.applied is False
        assert not reloader.calls
        assert await _stored_switch(db_session) == "disabled"
        audit = await _newest_lan_audit(db_session)
        assert audit is not None
        assert audit["cause"] == "set", audit
        assert audit["enabled"] is False
        return

    # 1. the resulting admission: nobody, not everybody. Before the fix this same
    #    apply re-derived admission from the damaged file, rewrote the config to
    #    admit every till and reloaded the edge; now the config it renders is the
    #    one already on disk, so nothing moves and no till is re-admitted.
    assert state.lan_access is False
    assert state.addresses == ()
    assert state.applied is False
    assert state.reason == "the config is unchanged"
    assert not reloader.calls
    assert till_gateway_service.parse_admitted(_read(_config_file(gateway))) is None

    # 2. the mirror was regenerated from the database, not interpreted
    assert json.loads(_read(mirror))["lan_access"] == "disabled"
    assert await _stored_switch(db_session) == "disabled"

    # 3. the audit row the recovery leaves, naming the cause
    audit = await _newest_lan_audit(db_session)
    assert audit is not None
    assert audit["enabled"] is False
    assert audit["cause"] == cause
    assert audit["state_file"] == state_file


async def test_a_mirror_that_disagrees_with_the_database_is_regenerated(
    client,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, str],
    gateway: Settings,
) -> None:
    """A readable file saying "enabled" while the database says "disabled" is not
    damage but it is not the truth either: someone edited a derived artefact, and
    the edge follows the row."""
    csrf = await _admin_login(client, seeded_user)
    await _name_a_till(client, csrf, str(branch.id))
    await _turn_lan_access_off(client, csrf, str(branch.id))

    till_gateway_service.write_lan_state_file(True, gateway)

    reloader = RecordingReloader()
    state = await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)

    assert state.lan_access is False
    assert till_gateway_service.parse_admitted(_read(_config_file(gateway))) is None
    assert json.loads(_read(_state_file(gateway)))["lan_access"] == "disabled"
    audit = await _newest_lan_audit(db_session)
    assert audit is not None
    assert audit["cause"] == "recovered_from_stale_state"
    assert audit["state_file"] == "disagrees"
    assert audit["state_file_value"] is True
    assert audit["enabled"] is False


# ---------------------------------------------------------------------------
# the cases where the database has no value yet
# ---------------------------------------------------------------------------


async def test_an_older_install_keeps_the_switch_it_had(
    client,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, str],
    gateway: Settings,
) -> None:
    """No database value, a valid file saying "disabled": the file seeds the
    authority once. A pharmacy that had turned LAN access off stays off across
    the upgrade - which is the whole point of reading the file before defaulting."""
    csrf = await _admin_login(client, seeded_user)
    await _name_a_till(client, csrf, str(branch.id))
    await _reset_switch(db_session, gateway)
    till_gateway_service.write_lan_state_file(False, gateway)
    assert await _stored_switch(db_session) is None
    before = await _lan_audit_count(db_session)

    reloader = RecordingReloader()
    state = await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)

    assert state.lan_access is False
    assert till_gateway_service.parse_admitted(_read(_config_file(gateway))) is None
    assert await _stored_switch(db_session) == "disabled"
    # Nothing moved, so nothing is recorded as a recovery: the administrator's own
    # earlier change is the row that matters.
    assert await _lan_audit_count(db_session) == before


async def test_a_damaged_file_on_an_unconfigured_device_defaults_to_enabled_and_says_so(
    client,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, str],
    gateway: Settings,
) -> None:
    """Nothing in the database, and the file is unreadable: there is no value to
    recover, so the default stands - but it is written down and audited, which is
    the difference between a stated fact and an inference from damage."""
    csrf = await _admin_login(client, seeded_user)
    await _name_a_till(client, csrf, str(branch.id))
    await _reset_switch(db_session, gateway)
    _write(_state_file(gateway), "\x00\xff not json at all")

    reloader = RecordingReloader()
    state = await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)

    assert state.lan_access is True
    assert till_gateway_service.parse_admitted(_read(_config_file(gateway))) == (TILL_ONE,)
    assert await _stored_switch(db_session) == "enabled"
    audit = await _newest_lan_audit(db_session)
    assert audit is not None
    assert audit["cause"] == "recovered_from_unreadable_state"
    assert audit["state_file"] == "invalid"
    assert audit["enabled"] is True


async def test_a_device_with_no_switch_configured_defaults_to_off_and_records_it(
    client,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, str],
    gateway: Settings,
) -> None:
    """First install: no row and no file. OFF is the default, it is recorded as a
    value rather than re-inferred on every apply, nobody is admitted, and it is not
    audited as a recovery because nothing was recovered.

    A device that was configured keeps whatever it was configured with; only the
    never-configured device is closed, which is why the damaged-file case above
    still answers enabled.
    """
    csrf = await _admin_login(client, seeded_user)
    await _name_a_till(client, csrf, str(branch.id))
    await _reset_switch(db_session, gateway)
    assert not _state_file(gateway).exists()
    assert await _stored_switch(db_session) is None
    before = await _lan_audit_count(db_session)

    reloader = RecordingReloader()
    state = await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)

    assert state.lan_access is False
    assert state.addresses == ()
    assert till_gateway_service.parse_admitted(_read(_config_file(gateway))) is None
    assert await _stored_switch(db_session) == "disabled"
    assert json.loads(_read(_state_file(gateway)))["lan_access"] == "disabled"
    assert await _lan_audit_count(db_session) == before


async def test_a_running_gateway_is_reloaded_when_the_switch_is_off(
    db_session: AsyncSession,
    gateway: Settings,
) -> None:
    """A gateway that IS running has something to reload, so the same action still drops
    the allowlist at the edge. Only a device with nothing running is left alone."""
    await installation_state.set_values(db_session, {"till_lan_access": "disabled"})
    state = till_gateway_service.gateway_state_path(gateway)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"schema": 1, "phase": "running", "pid": 4242}), encoding="utf-8")

    reloader = RecordingReloader()
    result = await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)

    assert result.lan_access is False
    assert result.reloaded is True
    assert len(reloader.stops) == 1
    assert reloader.calls == []


async def test_a_device_with_no_switch_and_no_running_gateway_is_not_started(
    db_session: AsyncSession,
    gateway: Settings,
) -> None:
    """Nothing is running and the switch is off, so there is nothing to reload.

    Starting Caddy to serve a config that admits nobody would open :9443 on a device
    whose switch says closed. The acceptance gate's TG.7a asks for the opposite - LAN
    access off and the port REFUSES - so the file is written and the helper is left
    alone until an apply that admits a till.
    """
    await _reset_switch(db_session, gateway)

    state = await till_gateway_service.apply(db_session, settings=gateway, skip_reload=True)

    assert state.lan_access is False
    assert state.applied is True
    assert state.reloaded is False
    assert till_gateway_service.parse_admitted(_read(_config_file(gateway))) is None


# ---------------------------------------------------------------------------
# the diff: admission follows the database, not the file
# ---------------------------------------------------------------------------


async def test_the_rendered_edge_config_follows_the_database_not_the_corrupt_file(
    client,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, str],
    gateway: Settings,
) -> None:
    """Two renders from the SAME corrupt mirror, differing only in the database
    value. That is the diff the break test asked for: the addresses the edge
    admits are the ones the authority says, so a bad byte cannot decide them."""
    csrf = await _admin_login(client, seeded_user)
    await _name_a_till(client, csrf, str(branch.id))
    await _name_a_till(client, csrf, str(branch.id), **_till_two_headers())

    config = _config_file(gateway)
    admitting = _read(config)
    assert f"@tills remote_ip {TILL_ONE} {TILL_TWO}" in admitting

    # The same corrupt file, with the database saying "enabled": the registry's
    # addresses are admitted, and the damage changes nothing.
    await _turn_lan_access_off(client, csrf, str(branch.id))
    _damage(_state_file(gateway), "truncated")
    reloader = RecordingReloader()
    await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)
    off_render = _read(config)
    assert "@tills" not in off_render
    assert "reverse_proxy 127.0.0.1:3000" not in off_render
    # no site block, so nothing is bound: the closed state is a file that says so
    assert off_render.startswith("# THE PHARMAOS TILL GATEWAY IS DISABLED ON THIS DEVICE.")

    # Same damage, database says "enabled": the switch moves back, the file is
    # still the damaged one until the apply regenerates it.
    till_gateway_service.write_lan_state_file(False, gateway)  # keep the mirror off
    async with get_session_factory()() as session:
        await till_gateway_service._store_lan_access(session, True, gateway, write_file=False)
        await session.commit()
    _damage(_state_file(gateway), "truncated")
    reloader = RecordingReloader()
    state = await till_gateway_service.apply(db_session, settings=gateway, reloader=reloader)
    on_render = _read(config)

    assert state.lan_access is True
    assert f"@tills remote_ip {TILL_ONE} {TILL_TWO}" in on_render
    assert "reverse_proxy 127.0.0.1:3000" in on_render
    # The two renders differ in exactly the admission: a matcher and a handler, or
    # neither. Nothing else about the file depends on the switch.
    assert off_render != on_render
    assert "@tills" in on_render and "@tills" not in off_render


async def test_the_administrators_change_is_recorded_with_its_cause(
    client,
    db_session: AsyncSession,
    branch: Branch,
    seeded_user: dict[str, str],
    gateway: Settings,
) -> None:
    """One action name, two causes: an auditor filtering on
    `till.lan_access_changed` sees the deliberate changes and the recovered ones,
    and `cause` says which is which."""
    csrf = await _admin_login(client, seeded_user)
    await _name_a_till(client, csrf, str(branch.id))
    await _turn_lan_access_off(client, csrf, str(branch.id))

    audit = await _newest_lan_audit(db_session)
    assert audit is not None
    assert audit["cause"] == "set"
    assert audit["enabled"] is False
    assert await _stored_switch(db_session) == "disabled"

    # And the same row the screen reads agrees, without any API call in between.
    state = await till_gateway_service.read_lan_access(db_session, gateway)
    assert state.enabled is False
    assert state.source == "database"
