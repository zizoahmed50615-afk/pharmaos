"""A migration is one transaction, and the runner can see every one of them.

`migrations_runner.py` applies each file inside a transaction of its own - "one
transaction per file, so a half-applied migration cannot exist" - and `tools/apply-
migrations.py` says the same. That guarantee is not made by the runner alone: a
`COMMIT;` or `BEGIN;` inside a migration file ends the runner's transaction early, and
everything after it applies outside the wrapper, so a file that fails halfway leaves
the schema between two versions with the tracking row unwritten. Nothing else checks
for that, because a migration that runs successfully leaves no evidence of the
boundary it broke.

The second half is the loader. `_load_migrations` globs `*.sql` in ONE directory and
sorts by filename. A file placed in a subdirectory, named with an upper-case
extension, or named so that it does not match the ordering convention is simply not
applied - and a migration that was never applied is indistinguishable, from the
product's side, from one that was.

Mutation: adding `COMMIT;` to any migration fails with the file and the line; a .sql
file in supabase/migrations/archive/ fails the loader assertion; renaming a file to
`20261218000100_Add-Thing.sql` fails the naming assertion.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO / "supabase/migrations"

NAME = re.compile(r"^\d{14}_[a-z0-9_]+\.sql$")
# `END;` is deliberately NOT in this list: it closes a PL/pgSQL block inside
# `CREATE FUNCTION ... $$ BEGIN ... END; $$`, which is the normal shape of half the
# functions in this schema. The statement that ends the runner's transaction is
# COMMIT (or an explicit BEGIN/ROLLBACK), and those are what is refused.
TRANSACTION_CONTROL = re.compile(
    r"^\s*(BEGIN|COMMIT|ROLLBACK|START\s+TRANSACTION)\s*;", re.IGNORECASE
)


def _files() -> list[Path]:
    return sorted(path for path in MIGRATIONS.rglob("*.sql") if path.is_file())


def test_the_migrations_directory_is_the_one_the_runner_uses() -> None:
    assert MIGRATIONS.is_dir(), f"no migrations directory at {MIGRATIONS.relative_to(REPO)}"
    files = _files()
    assert len(files) >= 100, f"found only {len(files)} migrations"


def test_every_migration_is_picked_up_by_the_loader() -> None:
    """`glob('*.sql')` is the loader's whole rule, so anything it misses is dead."""

    loader = sorted(MIGRATIONS.glob("*.sql"))
    on_disk = _files()
    missed = sorted(str(path.relative_to(REPO)) for path in set(on_disk) - set(loader))
    assert not missed, "migrations the runner never loads: " + ", ".join(missed)


def test_every_migration_is_named_for_its_order() -> None:
    bad = [path.name for path in _files() if not NAME.match(path.name)]
    assert not bad, "migration names outside YYYYMMDDHHMMSS_slug.sql: " + ", ".join(bad)


def test_every_migration_is_one_transaction() -> None:
    offenders: list[str] = []
    for path in _files():
        text = path.read_text(encoding="utf-8")
        assert text.strip(), f"{path.name} is empty"
        assert "\x00" not in text, f"{path.name} contains a NUL byte"
        for number, line in enumerate(text.splitlines(), start=1):
            if TRANSACTION_CONTROL.match(line):
                offenders.append(f"{path.relative_to(REPO)}:{number} {line.strip()}")
    assert not offenders, (
        "migration files carry their own transaction control, which ends the runner's: "
        + "; ".join(offenders)
    )
