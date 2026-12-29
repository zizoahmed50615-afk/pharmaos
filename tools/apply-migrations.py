#!/usr/bin/env python
"""Apply every PharmaOS migration to a scratch database, then the seeds.

The bash runner (packages/db/scripts/apply-migrations.sh) is the canonical one and
stays so; it cannot run on Windows, which is where the product ships and where the
local loop has to work. Same semantics on purpose:

  - one transaction per file, so a half-applied migration cannot exist;
  - the same _pharmaos_migrations tracking table, so a rerun skips what is applied;
  - the seeds run on every invocation, because they are code-defined and idempotent;
  - UTF-8 end to end. The bash script pins PGCLIENTENCODING because Windows psql
    double-encodes Arabic when its output is redirected. Here the file is read as
    UTF-8 in Python and sent as text, so there is no client codepage to get wrong.

Usage: python tools/apply-migrations.py --database-url postgresql://... --repo-root .
"""
from __future__ import annotations

import argparse
import asyncio
import pathlib
import sys

import asyncpg

TRACKING_TABLE = """
CREATE TABLE IF NOT EXISTS _pharmaos_migrations (
  version     TEXT PRIMARY KEY,
  applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


async def apply(database_url: str, repo_root: pathlib.Path) -> int:
    migrations_dir = repo_root / "supabase" / "migrations"
    seeds_dir = repo_root / "packages" / "db" / "seeds"
    files = sorted(migrations_dir.glob("*.sql"))
    if not files:
        print(f"no migrations found under {migrations_dir}", file=sys.stderr)
        return 1

    # asyncpg wants a plain postgresql:// DSN, not the SQLAlchemy +asyncpg form.
    dsn = database_url.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    applied = 0
    skipped = 0
    try:
        await conn.execute(TRACKING_TABLE)
        for path in files:
            version = path.stem
            hit = await conn.fetchval(
                "SELECT 1 FROM _pharmaos_migrations WHERE version = $1", version
            )
            if hit:
                skipped += 1
                continue
            sql = path.read_text(encoding="utf-8")
            # One transaction per file: a migration that fails leaves nothing behind.
            async with conn.transaction():
                await conn.execute(sql)
                await conn.execute(
                    "INSERT INTO _pharmaos_migrations(version) VALUES ($1)", version
                )
            print(f"apply  : {version}")
            applied += 1

        if seeds_dir.is_dir():
            for seed in sorted(seeds_dir.glob("*.sql")):
                await conn.execute(seed.read_text(encoding="utf-8"))
                print(f"seed   : {seed.name}")
    finally:
        await conn.close()

    print(f"OK: {applied} applied, {skipped} already applied, {len(files)} total")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--repo-root", default=".")
    args = parser.parse_args()
    return asyncio.run(apply(args.database_url, pathlib.Path(args.repo_root).resolve()))


if __name__ == "__main__":
    raise SystemExit(main())
