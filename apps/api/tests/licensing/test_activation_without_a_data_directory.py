"""Activation on a machine whose data directory does not exist yet.

A fresh machine has no PHARMAOS_DATA_DIR until something creates it, and the first activation is exactly
when the dev keystore is first written. `_dev_set` called mkdir() without parents=True, so that first write
raised FileNotFoundError and the activation route answered E-SYS-001 500 - a stack trace where a licensing
answer belongs. The store now creates its own path, and this test proves it by activating against a path
that does not exist and has no parent either.
"""

from datetime import UTC, datetime, timedelta

from pharmaos_api.licensing.activation import activate_license
from pharmaos_api.licensing.external_stores import ExternalStoreProvider
from pharmaos_api.security import keystore
from tests.licensing.helpers import TEST_HWID, TEST_KID, make_license, make_vendor_key

VENDOR = make_vendor_key()
ACCEPTED = frozenset({TEST_KID})


class FakeStore(ExternalStoreProvider):
    def __init__(self) -> None:
        self.name = "fake"
        self._data: bytes | None = None

    def read_raw(self) -> bytes | None:
        return self._data

    def write_raw(self, data: bytes) -> None:
        self._data = data


async def test_activation_creates_a_missing_data_directory(  # type: ignore[no-untyped-def]
    licensing_fresh, tmp_path, monkeypatch
) -> None:
    absent = tmp_path / "absent" / "deeper"
    monkeypatch.setattr(keystore, "_DEV_STORE_DIR", absent)
    monkeypatch.setattr(keystore, "durable_clock_key_path", lambda: absent / "licence-clock.key")
    assert not absent.exists(), "the fixture must start from a path that does not exist"

    now = datetime.now(UTC)
    raw = make_license(VENDOR, license_id="LIC-2026-000900", issued_at=now - timedelta(minutes=1))
    result = await activate_license(
        licensing_fresh,
        license_file=raw,
        public_key=VENDOR.public_key(),
        accepted_kids=ACCEPTED,
        external_providers=[FakeStore()],
        now_utc=now,
        hwid=TEST_HWID,
    )

    assert result.status == "active"
    assert absent.is_dir(), "the store must have created the directory it writes into"
