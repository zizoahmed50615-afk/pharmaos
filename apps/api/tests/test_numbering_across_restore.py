"""A restore must not reissue a document number that is already on a receipt.

`document_number_counters` is the record of what has been issued and the
allocation is `last_value + 1`. The counter lives in the database, so a restore
puts it back to the snapshot's value and the next sale is issued a number the
pharmacy has already printed. The UNIQUE index cannot stop it: the restored
snapshot no longer contains the row that carried that number, so the sale
commits and two documents share one number - one of them in a customer's hand.

The durable mark (``numbering.MARK_FILE_NAME``) is what survives: it is carried
across the cluster swap with the licence mark, and the restore raises every
counter to it. This test drives the real path - real sales through the numbering
module, a real backup, a real restore - and reads the counter afterwards.
"""

import asyncio
import socket
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from pharmaos_api.migrations_runner import run_migrations
from pharmaos_api.security import keystore
from pharmaos_api.services import backup_service, numbering
from pharmaos_api.timeutil import pharmacy_today
from tests.test_backup_restore_cluster import (
    _DB_PASSWORD,
    _PG_AVAILABLE,
    _PG_SKIP_REASON,
    _seed_live,
)

pytestmark = pytest.mark.skipif(not _PG_AVAILABLE, reason=_PG_SKIP_REASON)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run(coro: object) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


def test_restore_does_not_rewind_the_document_number_counter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pharmaos_api.services.backup_service import (
        _init_staging,
        _pg_ctl_start,
        _wait_ready,
    )

    port = _free_port()
    data_root = tmp_path / "data"
    live_dir = data_root / "pgdata"
    live_dir.mkdir(parents=True)
    # The numbering mark is written beside the cluster, so point the device data
    # root at this test's cluster (production resolves it to ProgramData).
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(data_root))

    def dsn(db: str) -> str:
        return backup_service._dsn("pharmaos", _DB_PASSWORD, port, db)

    def async_dsn(db: str) -> str:
        return "postgresql+asyncpg://" + dsn(db).split("://", 1)[1]

    monkeypatch.setattr(keystore, "get_db_password", lambda: _DB_PASSWORD)
    day = pharmacy_today()

    async def _seed_counter(dsn_url: str, branch_id: str, last_value: int) -> None:
        conn = await asyncpg.connect(dsn_url)
        try:
            await conn.execute(
                "INSERT INTO document_number_counters "
                "(branch_id, doc_type, local_day, last_value) VALUES ($1, 'invoice', $2, $3) "
                "ON CONFLICT (branch_id, doc_type, local_day) "
                "DO UPDATE SET last_value = EXCLUDED.last_value",
                branch_id,
                day,
                last_value,
            )
        finally:
            await conn.close()

    async def _counter(dsn_url: str, branch_id: str) -> int:
        conn = await asyncpg.connect(dsn_url)
        try:
            return int(
                await conn.fetchval(
                    "SELECT last_value FROM document_number_counters "
                    "WHERE branch_id = $1 AND doc_type = 'invoice' AND local_day = $2",
                    branch_id,
                    day,
                )
            )
        finally:
            await conn.close()

    async def _sell(dsn_url: str, branch_id: str) -> str:
        engine = create_async_engine(dsn_url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                number = await numbering.next_number(
                    session, branch_id=branch_id, doc_type=numbering.INVOICE, day=day
                )
                await session.commit()
                return number
        finally:
            await engine.dispose()

    try:
        _init_staging(live_dir, db_user="pharmaos", db_password=_DB_PASSWORD, port=port)
        _pg_ctl_start(live_dir, tmp_path / "pg-live.log")
        _wait_ready(port)

        async def _create_live_db() -> None:
            conn = await asyncpg.connect(dsn("postgres"))
            try:
                await conn.execute('CREATE DATABASE "pharmaos"')
            finally:
                await conn.close()

        _run(_create_live_db())
        run_migrations(dsn("pharmaos"))
        _run(_seed_live(dsn("pharmaos")))

        # Seven invoices issued before the backup.
        branch_id = str(_run(_branch(dsn("pharmaos"))))
        _run(_seed_counter(dsn("pharmaos"), branch_id, 7))
        backup_file = backup_service.create_backup(tmp_path, database_url=dsn("pharmaos"))

        # Two more sales after the backup, through the same module the sale uses:
        # numbers 8 and 9 are printed, and the durable mark records them.
        assert _run(_sell(async_dsn("pharmaos"), branch_id)) == f"INV-{day:%Y%m%d}-0008"
        assert _run(_sell(async_dsn("pharmaos"), branch_id)) == f"INV-{day:%Y%m%d}-0009"
        assert _run(_counter(dsn("pharmaos"), branch_id)) == 9

        backup_service.restore_to_cluster(backup_file, pgdata_dir=live_dir, live_port=port)

        # The database is the snapshot again (counter 7); the mark says 9.
        after = _run(_counter(dsn("pharmaos"), branch_id))
        assert after >= 9, (
            f"restore rewound the invoice counter to {after}; numbers 8 and 9 were "
            f"printed after the backup and the next allocation would reissue 8"
        )
        # And the sale after the restore is past every printed number.
        assert _run(_sell(async_dsn("pharmaos"), branch_id)) == f"INV-{day:%Y%m%d}-0010"
    finally:
        backup_service._stop_cluster(live_dir, tolerate_not_running=True)


async def _branch(dsn_url: str) -> str:
    conn = await asyncpg.connect(dsn_url)
    try:
        return str(
            await conn.fetchval(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES ('صيدلية الاختبار', 'EG', 'EGP') RETURNING id"
            )
        )
    finally:
        await conn.close()
