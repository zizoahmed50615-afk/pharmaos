"""A FRESH INSTALL CAN ACTIVATE, on a database the migrations built, on a non-default port.

On 2026-12-19 a fresh install could not activate. The clock-chain append built its DSN from
settings.db_host/db_port, whose defaults are 127.0.0.1:5433, while DATABASE_URL pointed at 5432.
Nothing listened on 5433, activation failed three times with failure_class=connection, and the
message named neither the host nor the port. Every lane had run against a database on the
default port, so the wall stood in front of the pilot pharmacy and nobody else.

This test is the configuration that would have caught it: a database that exists only because
the migrations were applied to it, on a port nothing else uses, activated through the product's
own activate_license. It asserts the migration ledger first, because "the tables happened to be
there" is not the same fact as "the migrations built them", and then that the device comes back
active.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from pharmaos_api.licensing.activation import activate_license
from pharmaos_api.licensing.external_stores import ExternalStoreProvider
from pharmaos_api.security import keystore
from tests.licensing.helpers import TEST_HWID, TEST_KID, make_license, make_vendor_key

VENDOR = make_vendor_key()
ACCEPTED = frozenset({TEST_KID})


class MemoryStore(ExternalStoreProvider):
    """The activation's own store, in memory: this test is about the database, not the keystore."""

    def __init__(self) -> None:
        self.name = "memory"
        self._data: bytes | None = None

    def read_raw(self) -> bytes | None:
        return self._data

    def write_raw(self, data: bytes) -> None:
        self._data = data


def _dsn() -> str:
    dsn = os.environ.get("TEST_DATABASE_URL")
    assert dsn, "TEST_DATABASE_URL is not set: this test is about a database on a non-default port"
    # The suite's URL names the psycopg2 driver; the async engine needs the asyncpg one.
    return dsn.replace("postgresql://", "postgresql+asyncpg://", 1)


async def test_the_migrations_built_this_database() -> None:
    """The ledger is the proof the database was built, not found."""
    engine = create_async_engine(_dsn())
    try:
        async with engine.connect() as conn:
            applied = (
                await conn.execute(text("SELECT count(*) FROM _pharmaos_migrations"))
            ).scalar_one()
            tables = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.tables "
                        "WHERE table_schema = 'public'"
                    )
                )
            ).scalar_one()
    finally:
        await engine.dispose()
    assert int(applied) > 100, (
        f"only {applied} migrations recorded - this is not a migrated database"
    )
    assert int(tables) > 50, (
        f"only {tables} tables in public - the migrations did not build this"
    )


async def test_a_licence_activates_against_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole path a new customer takes, on the port the gate names.

    The device's own data directory is named here rather than inherited: the activation writes the
    clock chain with the `chain_writer` credential that the migrations provision, and that
    credential lives in the device's dev store. The suite's conftest points PHARMAOS_DATA_DIR at
    its own directory, so a test that inherited it would be activating on a device whose
    credential it never wrote - the same class of mismatch as a database built by someone else's
    migrations.
    """
    device = Path(
        os.environ.get("PHARMAOS_ACTIVATION_DATA_DIR", "/tmp/qa-data-activation")  # noqa: S108
    )
    assert (device / ".pharmaos-devkeys" / "CHAIN_WRITER_PASSWORD").exists(), (
        f"no chain-writer credential under {device}: the cluster on this port was not migrated "
        "with a data directory, so activation cannot write its clock chain here"
    )
    monkeypatch.setattr(keystore, "_DEV_STORE_DIR", device / ".pharmaos-devkeys")
    engine = create_async_engine(_dsn())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    container = make_license(
        VENDOR, license_id="LIC-2026-000901", issued_at=now - timedelta(minutes=1)
    )
    try:
        result = await activate_license(
            factory,
            license_file=container,
            public_key=VENDOR.public_key(),
            accepted_kids=ACCEPTED,
            external_providers=[MemoryStore()],
            now_utc=now,
            hwid=TEST_HWID,
        )
    finally:
        await engine.dispose()

    assert result.status == "active"
    assert result.license_id == "LIC-2026-000901"
    assert result.new_activation is True
