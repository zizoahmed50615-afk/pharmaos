"""The first licence file a device receives activates it.

The other half of the first-run defect (test_license_first_run_foreign_store.py pins the boot
that accuses a fresh install). A device that came up flagged refuses the customer's first file
and accepts the second, because activation keeps a persisted flag when it has no
MAC-verified store to weigh against it, and only the activation itself re-signs that store.
So the customer is sent a file, told it did not work, and sent another.

THIS IS THE CUSTOMER'S OWN ORDER: install, the service starts (a boot), then the operator
imports the file that arrived by email. The sibling test boots the fresh device once and stops
there; this one carries on to the file, which is the part a pharmacy actually experiences.

TWO DATABASES for the same reason as the sibling test: this is a fresh install, and a shared
database would hand installation B the incidents of installation A.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pharmaos_api.licensing.activation import activate_license
from pharmaos_api.licensing.external_stores import PosixStateStore
from pharmaos_api.licensing.state import evaluate_license
from pharmaos_api.security import keystore
from tests.licensing.helpers import TEST_HWID, TEST_KID, make_license, make_vendor_key

VENDOR = make_vendor_key()
ACCEPTED_KIDS = frozenset({TEST_KID})


def _now() -> datetime:
    return datetime.now(UTC)


def _install(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> None:
    """One installation: its own data dir, its own durable key file, its own keystore. The
    external store is the one thing two installations share, which is the defect."""
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(keystore, "_DEV_STORE_DIR", data_dir / "devkeys")
    monkeypatch.setattr(keystore, "durable_clock_key_path", lambda: data_dir / "licence-clock.key")


async def _boot(factory, store: PosixStateStore, now: datetime):  # type: ignore[no-untyped-def]
    # hwid is passed for the same reason the running device passes its own: the licence is
    # bound to this machine, and a boot that does not know its identity would report a device
    # mismatch that has nothing to do with the defect under test.
    return await evaluate_license(
        factory,
        public_key=VENDOR.public_key(),
        external_providers=[store],
        now_utc=now,
        hwid=TEST_HWID,
    )


async def _activate(factory, store: PosixStateStore, license_file: bytes, now: datetime):  # type: ignore[no-untyped-def]
    return await activate_license(
        factory,
        license_file=license_file,
        public_key=VENDOR.public_key(),
        accepted_kids=ACCEPTED_KIDS,
        external_providers=[store],
        now_utc=now,
        hwid=TEST_HWID,
    )


async def test_the_first_licence_file_a_device_receives_activates_it(
    licensing_fresh,  # type: ignore[no-untyped-def]
    licensing_second_db,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """THE RED. One file, the first one the customer is ever sent, has to be enough."""
    store = PosixStateStore(path=tmp_path / "xdg")  # one store, both installations
    now = _now()

    # --- the installation that came before: an ordinary first boot, which seeds the store
    _install(monkeypatch, tmp_path / "install-a")
    assert (await _boot(licensing_fresh, store, now)).status == "unlicensed"

    # --- the customer's fresh device. The service comes up on it before any licence exists,
    # which is the first boot the sibling test measures.
    _install(monkeypatch, tmp_path / "install-b")
    install_b = licensing_second_db.use()
    first_boot = await _boot(install_b, store, now)

    # --- the first file the device is ever given, imported by the operator who received it
    first_file = make_license(
        VENDOR, license_id="LIC-2026-000001", issued_at=now - timedelta(minutes=1)
    )
    await _activate(install_b, store, first_file, now)
    boot = await _boot(install_b, store, now)

    assert boot.status == "active", (
        "the first licence file a device receives must leave it active, with no second file "
        f"and no manual clear; it answered {boot.status} with {boot.incidents}. The device's "
        f"first boot, before any file, answered {first_boot.status} with {first_boot.incidents}"
    )
