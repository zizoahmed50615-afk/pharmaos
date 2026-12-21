"""A fresh database built from the migrations matches what the code writes to.

This is the gate for the failure that hid under every green suite today: the
reset script migrated a database from a different checkout, applied 111 of 119
migrations, reported success, and left the schema missing supplier_ledger_entries
and six columns. Every test was green because the test database had been migrated
incrementally and was ahead of what a fresh install produces - and a fresh install
is exactly what the first pharmacy does.

So: build one from the migrations, then compare it against the models and against
the tables the migrations themselves create. Sync on purpose - run_migrations owns
its event loop.
"""

from __future__ import annotations

import os
import uuid

import asyncpg
import pytest

from pharmaos_api.migrations_runner import run_migrations

pytestmark = pytest.mark.skipif(
    os.environ.get("TEST_DATABASE_URL") is None,
    reason="needs TEST_DATABASE_URL to know which cluster to build a database on",
)


def test_a_freshly_migrated_database_has_every_table_and_column_the_code_uses() -> None:
    import asyncio
    import importlib.util
    from pathlib import Path

    # Loaded by path: scripts/ is not a package, and making it one to satisfy an
    # import would be a change to the product for a test's convenience.
    script = Path(__file__).resolve().parents[1] / "scripts" / "check-schema-parity.py"
    spec = importlib.util.spec_from_file_location("check_schema_parity", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    missing_schema = module.missing_schema
    default_migrations_dir = module.default_migrations_dir

    name = f"pharmaos_parity_{uuid.uuid4().hex[:8]}"
    # OWNER CONNECTION, deliberately (2026-12-21): the test creates a database and
    # migrates it, which is CREATE DATABASE and DDL - the owner's work by
    # definition. PHARMAOS_QA_OWNER_URL is that connection; when it is unset the
    # suite already runs as the owner and TEST_DATABASE_URL is the same thing.
    base = (
        os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip()
        or os.environ["TEST_DATABASE_URL"]
    )
    dsn = base.rsplit("/", 1)[0] + "/" + name
    admin = base.rsplit("/", 1)[0] + "/postgres"

    async def create() -> None:
        conn = await asyncpg.connect(admin)
        try:
            await conn.execute(f'CREATE DATABASE "{name}"')
        finally:
            await conn.close()

    async def drop() -> None:
        conn = await asyncpg.connect(admin)
        try:
            await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            await conn.close()

    asyncio.run(create())
    try:
        out = run_migrations(dsn)
        assert out.get("applied"), "no migrations applied to the fresh database"
        missing_tables, missing_columns = asyncio.run(missing_schema(dsn, default_migrations_dir()))
        assert missing_tables == [], f"fresh database is missing tables: {missing_tables}"
        assert missing_columns == [], f"fresh database is missing columns: {missing_columns}"
    finally:
        asyncio.run(drop())
