"""A restore must not erase the durable facts that live outside the database.

The licence high-water mark is mirrored to a file in the pgdata directory exactly
so an older backup cannot un-expire a licence
(``pharmaos_api/licensing/highwater.py``). The cluster-level restore moves every
non-internal entry of pgdata into ``.pgdata.previous`` and deletes that rollback
point after a successful promotion, so the file only survives if the restore puts
it back deliberately. This test drives a real restore and reads the file after.
"""

import asyncio
import socket
from pathlib import Path

import asyncpg
import pytest

from pharmaos_api.licensing import highwater
from pharmaos_api.migrations_runner import run_migrations
from pharmaos_api.security import keystore
from pharmaos_api.services import backup_service
from tests.test_backup_restore_cluster import (
    _DB_PASSWORD,
    _PG_AVAILABLE,
    _PG_SKIP_REASON,
    _seed_live,
)

pytestmark = pytest.mark.skipif(not _PG_AVAILABLE, reason=_PG_SKIP_REASON)

# A high-water the restored snapshot cannot carry: if the restore loses the file,
# the effective mark falls back to whatever the restored database says.
_MARK = "2031-07-01T00:00:00+00:00"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run(coro: object) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


def test_restore_keeps_the_licence_high_water_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pharmaos_api.services.backup_service import (
        _init_staging,
        _pg_ctl_start,
        _wait_ready,
    )

    port = _free_port()

    def dsn(db: str) -> str:
        return backup_service._dsn("pharmaos", _DB_PASSWORD, port, db)

    monkeypatch.setattr(keystore, "get_db_password", lambda: _DB_PASSWORD)

    live_dir = tmp_path / "pgdata"
    live_dir.mkdir()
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

        backup_file = backup_service.create_backup(tmp_path, database_url=dsn("pharmaos"))

        mark_file = highwater.path(live_dir)
        mark_file.write_text(_MARK, encoding="utf-8")
        assert highwater.read(live_dir) is not None

        backup_service.restore_to_cluster(
            backup_file,
            pgdata_dir=live_dir,
            live_port=port,
        )

        # The database was replaced by the snapshot; the durable mark must not be.
        assert mark_file.is_file(), "restore deleted the licence high-water file"
        assert mark_file.read_text(encoding="utf-8").strip() == _MARK
        read_back = highwater.read(live_dir)
        assert read_back is not None
        assert read_back.isoformat() == _MARK
    finally:
        backup_service._stop_cluster(live_dir, tolerate_not_running=True)
