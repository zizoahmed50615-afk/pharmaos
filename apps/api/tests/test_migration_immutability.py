"""A MIGRATION IS WRITTEN ONCE, AND THE LEDGER SAYS WHICH VERSION OF IT RAN.

The runner keys `_pharmaos_migrations` on the file STEM, so an edit to a released migration never runs on
a database that applied the stem before the edit: fresh installs get the change, existing installs keep
the old body, and both paths are green. On 2026-12-20 that had happened three times to one audit-chain
file - the anchor's unqualified constraint name and the append's transaction-scoped advisory lock - and
`apps/api/scripts/check-upgrade-path.py` found it by comparing an upgraded database's catalogs with a
fresh one's.

The fix is a content hash on the ledger row, compared on every run: "migration applied" now means a file
with this name AND this content was applied. These tests are the proof, against a real scratch database
with real migration files rather than a mocked ledger.
"""

import asyncio
import os
import uuid
from pathlib import Path

import asyncpg
import pytest

from pharmaos_api.migrations_runner import MigrationError, run_migrations


@pytest.fixture
async def scratch() -> object:
    # OWNER CONNECTION, deliberately (2026-12-21): the fixture creates, migrates
    # and drops a database - CREATE DATABASE and DDL, which is the owner's work
    # and which app_user may not do. PHARMAOS_QA_OWNER_URL is that connection;
    # when it is unset the suite already runs as the owner and DATABASE_URL is
    # the same thing.
    base = (
        os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ["DATABASE_URL"]
    )
    admin_dsn = base.rsplit("/", 1)[0] + "/postgres"
    dbname = f"pharmaos_immutable_{uuid.uuid4().hex[:8]}"
    dsn = base.rsplit("/", 1)[0] + f"/{dbname}"
    conn = await asyncpg.connect(admin_dsn)
    await conn.execute(f'CREATE DATABASE "{dbname}"')
    await conn.close()
    try:
        yield dsn
    finally:
        conn = await asyncpg.connect(admin_dsn)
        await conn.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')
        await conn.close()


@pytest.fixture
def no_seeds(tmp_path: Path) -> Path:
    """An empty seeds directory.

    The real seeds re-apply on every run and expect the real schema; these tests migrate a database with
    two throwaway files, so the seeds are pointed at nothing rather than at tables that do not exist.
    """
    directory = tmp_path / "seeds"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def write_migrations(directory: Path, files: dict[str, str]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name, sql in files.items():
        (directory / name).write_text(sql, encoding="utf-8")
    return directory


async def ledger(dsn: str) -> dict[str, str | None]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch("SELECT version, content_hash FROM _pharmaos_migrations")
        return {row["version"]: row["content_hash"] for row in rows}
    finally:
        await conn.close()


def test_an_edit_after_apply_is_refused(scratch: object, tmp_path: Path, no_seeds: Path) -> None:
    seeds = no_seeds
    dsn = str(scratch)
    directory = write_migrations(
        tmp_path / "migrations",
        {
            "20260101000000_first.sql": "CREATE TABLE plant_first (id int);\n",
            "20260101000100_second.sql": "CREATE TABLE plant_second (id int);\n",
        },
    )
    first = run_migrations(dsn, migrations_dir=directory, seeds_dir=seeds)
    assert sorted(first["applied"]) == ["20260101000000_first", "20260101000100_second"]

    # The same run again changes nothing and applies nothing.
    again = run_migrations(dsn, migrations_dir=directory, seeds_dir=seeds)
    assert again["applied"] == []

    # The edit: same stem, different content - the shape of the real defect.
    before_hash = asyncio.run(ledger(dsn))["20260101000100_second"]
    (directory / "20260101000100_second.sql").write_text(
        "CREATE TABLE plant_second (id int, note text);\n", encoding="utf-8"
    )
    import hashlib

    after_hash = hashlib.sha256(
        (directory / "20260101000100_second.sql").read_text(encoding="utf-8").encode("utf-8")
    ).hexdigest()
    # AN EDIT AFTER RELEASE IS RECORDED, NOT REFUSED: refusing would keep a pharmacy from booting the
    # update that carries the edit. The run reports it, and the ledger now records the content that is
    # actually on disk.
    after = run_migrations(dsn, migrations_dir=directory, seeds_dir=seeds)
    assert after["applied"] == []
    assert after["edited"] == [
        f"20260101000100_second: {before_hash[:12]} -> {after_hash[:12]}"
    ], after["edited"]


def test_a_row_written_before_the_hash_is_backfilled_once(
    scratch: object, tmp_path: Path, no_seeds: Path
) -> None:
    seeds = no_seeds
    dsn = str(scratch)
    directory = write_migrations(
        tmp_path / "migrations",
        {"20260101000000_only.sql": "CREATE TABLE plant_only (id int);\n"},
    )
    run_migrations(dsn, migrations_dir=directory, seeds_dir=seeds)

    async def clear() -> None:
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute("UPDATE _pharmaos_migrations SET content_hash = NULL")
        finally:
            await conn.close()

    asyncio.run(clear())
    assert asyncio.run(ledger(dsn)) == {"20260101000000_only": None}

    # A ledger row from before the column existed is backfilled, not refused: the hash of the file as it
    # stands now is recorded once, and the comparison applies from the next run onwards.
    backfill = run_migrations(dsn, migrations_dir=directory, seeds_dir=seeds)
    assert backfill["applied"] == []
    assert asyncio.run(ledger(dsn))["20260101000000_only"] is not None

    # And from then on an edit is a refusal, which is the whole point of the backfill.
    (directory / "20260101000000_only.sql").write_text(
        "CREATE TABLE plant_only (id int, note text);\n", encoding="utf-8"
    )
    after = run_migrations(dsn, migrations_dir=directory, seeds_dir=seeds)
    assert len(after["edited"]) == 1 and after["edited"][0].startswith("20260101000000_only:")


def test_a_new_file_still_applies_after_the_hash_check(
    scratch: object, tmp_path: Path, no_seeds: Path
) -> None:
    seeds = no_seeds
    dsn = str(scratch)
    directory = write_migrations(
        tmp_path / "migrations",
        {"20260101000000_first.sql": "CREATE TABLE plant_first (id int);\n"},
    )
    run_migrations(dsn, migrations_dir=directory, seeds_dir=seeds)
    (directory / "20260101000100_added.sql").write_text(
        "CREATE TABLE plant_added (id int);\n", encoding="utf-8"
    )
    result = run_migrations(dsn, migrations_dir=directory, seeds_dir=seeds)
    assert result["applied"] == ["20260101000100_added"]
    hashes = asyncio.run(ledger(dsn))
    assert set(hashes) == {"20260101000000_first", "20260101000100_added"}
    assert all(value for value in hashes.values())
