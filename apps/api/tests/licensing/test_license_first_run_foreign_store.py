"""A store left behind by ANOTHER installation is absent here, not a rollback.

THE DEFECT. The external clock store is machine-wide — `$XDG_STATE_HOME/pharmaos/
license-store.json` on POSIX, `%PROGRAMDATA%\\PharmaOS\\license-store.json` plus the HKCU value
on Windows — while the clock HMAC key that signs it belongs to one installation's keystore.
The store outlives the key. So a fresh installation (its own empty database, its own key)
finds the previous installation's store, fails its MAC, records `rollback_detected` with ref
`statefile:mac` and answers TAMPER — before anyone has touched the device, and before it has
ever held a licence. The first licence file the customer receives is then refused. Measured
by the capture lane on six databases with a control; this is the same thing at the
state-machine level, with the real MAC, the real chain and the real verifier.

WHY INSTALLATION B ALREADY HAS A KEY, which is the one premise worth spelling out. A device
holds a clock key without having had a clean first boot of its own: the virgin boot mints one
(`state.py`, the `set_clock_hmac_key(key_bytes)` after the keystore lookup), activation mints
one when the keystore has none, and a backup restore imports one from the backup's keys.json
(`backup_service.import_clock_key_only`) without touching the external store at all. The key
is therefore an installation fact; the store is a machine fact, and it is the store that
outlives the key. B's key below is minted with that same keystore call, because the defect is
about which key signs the store — not about how the key got there.

TWO DATABASES, and that is the whole point. The defect is about a FRESH INSTALL, so each
installation gets its own clone of the migrated template. One database shared by both data
dirs invents two incidents of its own — `chain:1`, because installation A's boot appends a
chain event B cannot verify under a different key, and `statefile:wiped`, because the shared
row remembers that A had a store — and then the result depends on which of them lands first.
With two databases the only incident either boot can produce is the one under test.

THE CONTROLS, which matter as much as the red. A fix that removes the false positive by
removing the true one is not a fix:

* a store that DOES authenticate under this installation's key and contradicts its chain (its
  head is ahead of the database) must still answer tamper;
* a store this installation synced and can no longer authenticate must still answer tamper.

Both pass on the unfixed tree and on a fixed one — they are the guard, not the red.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from pharmaos_api.licensing.external_stores import (
    PosixStateStore,
    derive_ext_key,
    read_store,
    write_store,
)
from pharmaos_api.licensing.state import evaluate_license
from pharmaos_api.models.license import LicenseState
from pharmaos_api.security import keystore
from tests.licensing.helpers import make_vendor_key

VENDOR = make_vendor_key()
STORE_INCIDENT_REF = "statefile:mac"


def _now() -> datetime:
    return datetime.now(UTC)


def _install(monkeypatch: pytest.MonkeyPatch, data_dir: Path, *, clock_key: bytes | None) -> None:
    """Point one installation at its own data dir and its own keystore.

    That is how two installations on one machine differ: the data dir (high-water mirror,
    logs) and the keystore entry belong to one installation, the external store does not.
    The dev-store fallback is the keystore here because the root conftest removes the OS
    keyring, and it sits under the installation's own directory for the same reason the real
    one is per installation: it must not be shared with the store.

    `clock_key=None` is a device that has not minted a key yet — the virgin path the product
    itself takes. A 32-byte key is a device that has one, written through the same keystore
    call the product uses.
    """
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(data_dir))
    keystore_dir = data_dir / "keystore"
    keystore_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(keystore, "_DEV_STORE_DIR", keystore_dir)
    if clock_key is not None:
        keystore.set_clock_hmac_key(clock_key)


def _boot(factory, store: PosixStateStore, now: datetime):  # type: ignore[no-untyped-def]
    return evaluate_license(
        factory,
        public_key=VENDOR.public_key(),
        external_providers=[store],
        now_utc=now,
    )


async def test_a_store_left_by_another_installation_is_not_a_rollback(
    licensing_fresh,  # type: ignore[no-untyped-def]
    licensing_second_db,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """THE RED. A fresh install, with the previous install's store still on the machine,
    must come up unlicensed — not accused of rolling back a licence it never held."""
    install_a = licensing_fresh
    install_b = licensing_second_db.session_factory()
    store = PosixStateStore(path=tmp_path / "xdg")  # one store, both installations
    now = _now()

    # --- installation A: an ordinary first boot. It mints its own clock key and the product
    # itself seeds the external store under that key.
    _install(monkeypatch, tmp_path / "install-a", clock_key=None)
    first = await _boot(install_a, store, now)
    assert first.status == "unlicensed", first.incidents
    assert store.read_raw() is not None, "A's first boot seeds the store under A's key"
    key_a = keystore.get_clock_hmac_key()
    assert key_a is not None

    # --- installation B: a fresh install on the same machine. Empty database, own data dir,
    # own key; A's store is still where the machine keeps it.
    key_b = os.urandom(32)
    _install(monkeypatch, tmp_path / "install-b", clock_key=key_b)
    assert keystore.get_clock_hmac_key() == key_b != key_a, "each installation has its own key"

    boot = await _boot(install_b, store, now)

    assert ("rollback_detected", STORE_INCIDENT_REF) not in boot.incidents, (
        "a store signed by another installation's key is ABSENT for this data dir, not "
        f"evidence of a rollback: the boot reported {boot.incidents}"
    )
    assert boot.tamper_flag is False, boot.incidents
    assert boot.status == "unlicensed", (
        "a fresh install that has never held a licence answers unlicensed; the boot answered "
        f"{boot.status} with {boot.incidents}"
    )


async def test_a_store_that_authenticates_but_contradicts_the_chain_is_still_tamper(
    licensing_fresh,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """CONTROL 1 — the true positive the accusation exists for.

    The store authenticates under THIS installation's key, so no rule about foreign stores
    may excuse it, and its head is ahead of the database: the tail was truncated. That is
    tamper, on the unfixed tree and on any fixed one.
    """
    _install(monkeypatch, tmp_path / "install-a", clock_key=None)
    store = PosixStateStore(path=tmp_path / "xdg")
    now = _now()

    settled = await _boot(licensing_fresh, store, now)
    assert settled.status == "unlicensed", settled.incidents
    clock_key = keystore.get_clock_hmac_key()
    assert clock_key is not None
    ext_key = derive_ext_key(clock_key)

    record = read_store(store, ext_key)
    assert record is not None and isinstance(record["head_seq"], int)
    # Same key, same MAC scheme, a head the database cannot have produced.
    write_store(
        store,
        ext_key,
        {**record, "head_seq": record["head_seq"] + 5, "head_hash": "00" * 32},
    )
    assert read_store(store, ext_key) is not None, "the forged record still authenticates"

    boot = await _boot(licensing_fresh, store, now)

    assert ("rollback_detected", "statefile:truncated_tail") in boot.incidents, boot.incidents
    assert boot.tamper_flag is True
    assert boot.status == "tamper"


async def test_a_store_this_installation_synced_and_cannot_authenticate_is_still_tamper(
    licensing_fresh,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """CONTROL 2 — absent-with-history is not absent-without-history.

    This installation booted, seeded the store and remembered it. The store is still there
    but no longer authenticates. Treating an unauthenticated store as absent must not
    launder that: the `wiped` rule has the sync snapshot to fire on, and the device answers
    tamper.
    """
    _install(monkeypatch, tmp_path / "install-a", clock_key=None)
    store = PosixStateStore(path=tmp_path / "xdg")
    store_path = tmp_path / "xdg" / "pharmaos" / "license-store.json"
    now = _now()

    settled = await _boot(licensing_fresh, store, now)
    assert settled.status == "unlicensed", settled.incidents
    async with licensing_fresh() as session:
        row = (await session.execute(select(LicenseState).limit(1))).scalar_one()
        assert "statefile" in dict(row.external_sync_state), "the boot remembers its store"

    # Present, but no longer this installation's to authenticate.
    store_path.write_text('{"record": {}, "mac": "' + "00" * 32 + '"}', encoding="utf-8")

    boot = await _boot(licensing_fresh, store, now)

    assert boot.tamper_flag is True, boot.incidents
    assert boot.status == "tamper"
    assert any(
        event_type == "rollback_detected" and ref.startswith("statefile")
        for event_type, ref in boot.incidents
    ), boot.incidents
