"""Wave 1 §3 - the upgrade gate against a database that is already dirty.

A pharmacy upgrading is never starting from a pristine QA database. This is the
state the gate has to survive: history written before an invariant existed, so
`ledger_subtotal_mismatches()` reports rows the migrations deliberately do not
repair.

Two things must both be true here:
  * the migrate warning fires (the operator hears about the dirty rows), and
  * the mandatory pre-upgrade backup is still taken - dirty data is a reason to
    back up, never a reason to refuse to back up.
"""

import asyncio
import contextlib
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import asyncpg
import pytest

from pharmaos_api.migrations_runner import _load_migrations, default_migrations_dir, run_migrations
from pharmaos_api.services import backup_service, upgrade_gate
from tests.drill_db_support import drill_database


def _clear_leftover_probe() -> None:
    """Delete a probe row a KILLED run left in the shared database.

    These tests plant a fake migration version in _pharmaos_migrations and drop it again
    at the end. A run killed at the shell ceiling never reaches that cleanup, and the
    leftover then fails a completely different file: test_wave1_part_b_ops saw
    "schema_version 20991231000000_wave1_probe does not start with 20261221000800".
    A test that writes to shared state must clean up, and it must also survive not being
    able to - so the next run clears what the last one could not.
    """
    import asyncio as _asyncio

    async def _clear() -> None:
        conn = await asyncpg.connect(_owner_url())
        try:
            await conn.execute("DROP TABLE IF EXISTS wave1_upgrade_probe")
            await conn.execute("DROP TABLE IF EXISTS wave1_dirty_probe")
            await conn.execute("DELETE FROM _pharmaos_migrations WHERE version LIKE '2099%'")
        finally:
            await conn.close()

    _asyncio.run(_clear())


@pytest.fixture(autouse=True)
def _no_leftover_probe() -> None:
    _clear_leftover_probe()


def _owner_url() -> str:
    """The OWNER connection (2026-12-21): this file disables triggers on invoices
    and runs a migration over a deliberately dirty database - trigger disable is
    ALTER TABLE and the migration is DDL, both the owner's work. On app_user the
    file failed with "must be owner of table invoices" before reaching its
    subject, which is what the upgrade gate does with a dirty database.
    """
    # THE FALLBACK USED TO CALL THIS FUNCTION. With PHARMAOS_QA_OWNER_URL unset - which is how
    # the suite runner exports it - that was infinite recursion, so all six tests in this file
    # died at setup and never ran an assertion under the runner. They were green only on a
    # machine that happened to export the owner URL, which is why nobody noticed that the
    # upgrade and backup path has not been exercised by the suite at all.
    owner = os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip()
    if owner:
        return owner
    # The suite runner exports TEST_DATABASE_URL and nothing else, and on a single-role QA
    # cluster the owner and the serving DSN are the same string. Falling back to it is what
    # makes these six run under the runner at all.
    fallback = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not fallback:
        raise RuntimeError(
            "no owner DSN: set PHARMAOS_QA_OWNER_URL or TEST_DATABASE_URL - this file needs the "
            "owner connection to disable triggers and run DDL"
        )
    return fallback


@pytest.fixture(autouse=True)
def _lock_in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dev `default_data_dir()` is the CWD, so the POSIX maintenance lock would be
    created inside the repo (apps/api/.pharmaos-maintenance.lock). Keep it in tmp:
    a test must never leave state in the working tree."""
    monkeypatch.setattr("pharmaos_api.maintenance.default_data_dir", lambda: tmp_path)


_PROBE_VERSION = "20991231000000_wave1_dirty_probe"


@pytest.fixture
def backup_dir(tmp_path: Path) -> Path:
    target = tmp_path / "backups"
    target.mkdir()
    return target


def _run_sql(sql: str, *args: object, dsn: str | None = None) -> None:
    async def _go() -> None:
        conn = await asyncpg.connect(dsn or _owner_url())
        try:
            await conn.execute(sql, *args)
        finally:
            await conn.close()

    asyncio.run(_go())


def _fetchval(sql: str, *args: object, dsn: str | None = None) -> object:
    async def _go() -> object:
        conn = await asyncpg.connect(dsn or _owner_url())
        try:
            return await conn.fetchval(sql, *args)
        finally:
            await conn.close()

    return asyncio.run(_go())


@contextlib.contextmanager
def _drill_url() -> Iterator[str]:
    """A drill database named for this run, dropped after (tests/drill_db_support.py)."""
    with drill_database("pharmaos_drill_dirty") as url:
        yield url


def _create_a_sale() -> None:
    """Ring up one sale through the product's own path.

    The schema refuses a hand-written invoice (the subtotal must equal its lines and
    every line must carry a batch allocation), so the only honest way to have an
    invoice here is the sale path itself - the same one the till uses.
    """
    asyncio.run(_create_a_sale_async())


async def _create_a_sale_async() -> None:
    from decimal import Decimal

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from pharmaos_api.models import Branch
    from pharmaos_api.services import sales_service
    from pharmaos_api.services.sales_service import SaleLine
    from tests.drawer_support import open_drawer
    from tests.test_ddi_flow import _seed_user
    from tests.test_pos_api import _make_pos_med, _stock_tablets

    url = _owner_url().replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    try:
        maker = async_sessionmaker(engine, expire_on_commit=False)
        async with maker() as session:
            branch = Branch(
                name=f"فرع dirty {uuid.uuid4().hex[:6]}",
                country_code="EG",
                currency_code="EGP",
            )
            session.add(branch)
            await session.commit()
            user, _pw = await _seed_user(session, "super_admin", branch.id)
            await open_drawer(session, user, branch.id)
            ids = await _make_pos_med(session)
            await _stock_tablets(session, branch.id, ids["med_id"], 10)
            await sales_service.create_sale(
                session,
                branch_id=branch.id,
                lines=[
                    SaleLine(
                        quantity=Decimal(1),
                        barcode=ids["barcode"],
                        packaging_id=uuid.UUID(ids["tablet_id"]),
                    )
                ],
                cashier=user,
            )
            await session.commit()
    finally:
        await engine.dispose()


def _make_a_real_mismatch() -> tuple[str, str]:
    """Dirty one invoice the way history would be dirty: written before the
    constraint trigger existed. Returns (invoice_id, original_subtotal)."""
    invoice_id = _fetchval(
        "SELECT i.id::text FROM invoices i "
        "WHERE EXISTS (SELECT 1 FROM invoice_items ii WHERE ii.invoice_id = i.id) "
        "AND i.id NOT IN (SELECT id FROM ledger_subtotal_mismatches() WHERE kind = 'invoice') "
        "ORDER BY i.created_at DESC LIMIT 1"
    )
    if invoice_id is None:
        # A clean machine has no sale, and this is the check that matters most on a
        # clean machine: a restore of real history is where a dirty ledger is found.
        # So make the sale here rather than skipping because a neighbour did not.
        _create_a_sale()
        invoice_id = _fetchval(
            "SELECT i.id::text FROM invoices i "
            "WHERE EXISTS (SELECT 1 FROM invoice_items ii WHERE ii.invoice_id = i.id) "
            "AND i.id NOT IN (SELECT id FROM ledger_subtotal_mismatches() WHERE kind = 'invoice') "
            "ORDER BY i.created_at DESC LIMIT 1"
        )
    assert invoice_id is not None, "a sale was created but no invoice with lines is readable"
    original = _fetchval("SELECT subtotal::text FROM invoices WHERE id = $1::uuid", invoice_id)
    # The constraint trigger is what keeps a *new* mismatch out; disabling it is
    # exactly the "row written before the invariant" case, not a bypass of the
    # code under test.
    # Every user trigger on the table is what keeps a NEW mismatch out, and there
    # are two of them now (the subtotal invariant and the completed-amount guard),
    # so the legacy case disables USER triggers wholesale rather than naming one.
    _run_sql("ALTER TABLE invoices DISABLE TRIGGER USER")
    try:
        _run_sql("UPDATE invoices SET subtotal = subtotal + 7 WHERE id = $1::uuid", invoice_id)
    finally:
        _run_sql("ALTER TABLE invoices ENABLE TRIGGER USER")
    return str(invoice_id), str(original)


def _heal(invoice_id: str, original: str) -> None:
    _run_sql("ALTER TABLE invoices DISABLE TRIGGER USER")
    try:
        _run_sql(
            "UPDATE invoices SET subtotal = $1::numeric WHERE id = $2::uuid", original, invoice_id
        )
    finally:
        _run_sql("ALTER TABLE invoices ENABLE TRIGGER USER")


def _mismatch_count(dsn: str | None = None) -> int:
    return int(_fetchval("SELECT count(*) FROM ledger_subtotal_mismatches()", dsn=dsn) or 0)


def test_dirty_ledger_warns_on_migrate_and_still_gets_its_backup(backup_dir: Path) -> None:
    # The QA database may already carry mismatches from earlier tests; measure
    # the baseline so this test proves its own row is the one being reported.
    baseline = _mismatch_count()
    invoice_id, original = _make_a_real_mismatch()
    try:
        assert _mismatch_count() == baseline + 1

        # 1. The migrate path reports the dirty rows instead of staying silent.
        report = run_migrations(_owner_url())
        assert int(report["ledger_mismatches"] or 0) >= baseline + 1

        # 2. A pending upgrade on the dirty database is still upgradeable: the
        #    mismatch is a warning, not a blocker.
        migrations = [*_load_migrations(default_migrations_dir()), (_PROBE_VERSION, "SELECT 1;")]
        preflight = asyncio.run(
            upgrade_gate.preflight(
                _owner_url(),
                migrations=migrations,
                backup_dir=backup_dir,
                min_free_bytes=1,
            )
        )
        assert preflight["pending"] == [_PROBE_VERSION]
        assert preflight["backup_required"] is True
        assert preflight["blockers"] == []

        # 3. The mandatory backup is taken, and it is a valid encrypted backup.
        state = upgrade_gate.ensure_pre_migration_backup(backup_dir=backup_dir, report=preflight)
        assert state is not None
        backup_file = backup_dir / str(state["backup_file"])
        assert backup_file.is_file()
        assert backup_service.verify_checksum(backup_file)
        assert upgrade_gate.last_block() is None

        # 4. The backup captured the dirty state, not a cleaned-up one: the
        #    rollback point still shows the mismatch, so a restore is honest.
        with _drill_url() as drill_url:
            backup_service.restore_drill(backup_file, drill_database_url=drill_url)
            assert _mismatch_count(dsn=drill_url) >= baseline + 1
    finally:
        _heal(invoice_id, original)

    # Healed: the QA database is back to exactly the ledger it had before.
    assert _mismatch_count() == baseline
