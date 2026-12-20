"""No migration may carry its own transaction control.

The runner wraps every migration in ONE transaction (apply-migrations.sh with
`psql -1`, migrations_runner.py with `conn.transaction()`), which is what makes a
failed migration leave nothing behind. A file with its own `BEGIN; ... COMMIT;`
silently breaks that: psql warns "there is already a transaction in progress",
the file's COMMIT ends the runner's transaction early, and a failure in the second
half leaves the first half committed - the one outcome a migration must never
produce. 20261220000500_privacy_permission_codes.sql did exactly that, on the file
that decides who may erase personal data.

This gate reads every migration and fails on a top-level transaction statement.
Statements inside a DO block or a function body are indented and are not matched.
"""

import re
from pathlib import Path

import pytest

_MIGRATIONS = Path(__file__).resolve().parents[3] / "supabase" / "migrations"
#: `END;` is deliberately absent: it is the normal end of every DO block and
#: function body, and it is not transaction control on its own.
_TXN = re.compile(r"^(BEGIN|COMMIT|ROLLBACK|START\s+TRANSACTION)\s*;", re.IGNORECASE)


def _offending_lines(sql: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for number, line in enumerate(sql.splitlines(), start=1):
        if line[:1].isspace():
            continue  # inside a function body or a DO block
        if _TXN.match(line.strip()):
            found.append((number, line.strip()))
    return found


def test_no_migration_manages_its_own_transaction() -> None:
    files = sorted(_MIGRATIONS.glob("*.sql"))
    assert len(files) > 100, f"only {len(files)} migrations found under {_MIGRATIONS}"
    offenders: dict[str, list[tuple[int, str]]] = {}
    for path in files:
        found = _offending_lines(path.read_text(encoding="utf-8"))
        if found:
            offenders[path.name] = found
    assert not offenders, (
        "migrations with their own transaction control (the runner already provides "
        f"one; a COMMIT here makes the file non-atomic): {offenders}"
    )


@pytest.mark.parametrize(
    "sql,expected",
    [
        ("BEGIN;\nSELECT 1;\nCOMMIT;\n", 2),
        ("DO $$\nBEGIN\n  SELECT 1;\nEND $$;\n", 0),
        ("-- BEGIN; in a comment is not a statement\nSELECT 1;\n", 0),
    ],
)
def test_the_gate_recognises_transaction_control(sql: str, expected: int) -> None:
    assert len(_offending_lines(sql)) == expected
