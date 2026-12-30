"""20261230001000 - a fix to a migration is a new migration.

This proves the new stem reaches the databases the edit could not: the ones that applied the
edited file before it was edited, and so never received the guard.

THE DEFECT THIS CLOSES. `20261230000100` was edited after it was created (99d1e6f added
`cash_movements` to its arrays). The runner keys its ledger on the file stem, so every database that
had already applied that stem never ran the edited file and never will. The edit fixed the databases
that had not migrated yet and silently missed every one that had.

WHAT THIS ASSERTS, in the shape of the database that was missed: the guards on `cash_movements` are
dropped to reproduce a database from before the edit, the new migration is applied, and the guard is
there afterwards - for every table in the family, not only the one the edit touched. Then it is
applied a second time, because a migration that is not idempotent is a migration that fails on the
databases it most needs to reach.
"""

import os
import pathlib

import psycopg2

MIGRATION = (
    pathlib.Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20261230001000_the_guard_reaches_the_databases_the_edit_missed.sql"
)

FAMILY = (
    "supplier_ledger_entries",
    "returns",
    "return_items",
    "cash_sessions",
    "expenses",
    "cash_movements",
)


def _dsn() -> str:
    """The database this run is measuring, exactly as the runner would see it."""
    dsn = os.environ.get("TEST_DATABASE_URL")
    assert dsn, "TEST_DATABASE_URL is required: this test applies a migration"
    return dsn


def _run(sql: str) -> None:
    """Apply SQL the way the migration runner does: several statements, one connection."""
    with psycopg2.connect(_dsn()) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(sql)


def _guard_state(table: str) -> set[str]:
    with psycopg2.connect(_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT tgname FROM pg_trigger WHERE tgrelid = (%s)::regclass AND NOT tgisinternal",
            (table,),
        )
        return {row[0] for row in cur.fetchall()}


def test_the_new_migration_guards_the_databases_the_edit_missed() -> None:
    # A database from before the edit: the cash_movements pair is absent.
    _run("DROP TRIGGER IF EXISTS trg_cash_movements_no_update ON cash_movements")
    _run("DROP TRIGGER IF EXISTS trg_cash_movements_no_delete ON cash_movements")
    # Other triggers may live on the table; what must be absent is the family's pair.
    absent = _guard_state("cash_movements")
    assert "trg_cash_movements_no_update" not in absent, "fixture did not reproduce the gap"
    assert "trg_cash_movements_no_delete" not in absent

    sql = MIGRATION.read_text(encoding="utf-8")
    _run(sql)

    for table in FAMILY:
        names = _guard_state(table)
        assert f"trg_{table}_no_update" in names, f"{table} has no update guard after the migration"
        assert f"trg_{table}_no_delete" in names, f"{table} has no delete guard after the migration"

    # And it is safe on a database that already has them: applying it again changes nothing.
    _run(sql)
    for table in FAMILY:
        assert f"trg_{table}_no_delete" in _guard_state(table)


def test_the_triggers_are_present_and_enabled_not_merely_created() -> None:
    """A trigger can exist and be disabled; `tgenabled` is what says it will fire.

    The FIRING itself is asserted by `test_the_six_money_tables_are_append_only.py`, which builds a
    real movement and watches the UPDATE raise - on a database that now includes this migration.
    Asserting it twice would be two tests of one fact; asserting presence without `tgenabled` would
    be a test that a disabled trigger passes.
    """
    _run("DROP TRIGGER IF EXISTS trg_cash_movements_no_delete ON cash_movements")
    _run(MIGRATION.read_text(encoding="utf-8"))

    with psycopg2.connect(_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT tgname, tgenabled FROM pg_trigger"
            " WHERE tgrelid = (%s)::regclass AND NOT tgisinternal",
            ("cash_movements",),
        )
        state = dict(cur.fetchall())
    assert state.get("trg_cash_movements_no_delete") == "O", state
    assert state.get("trg_cash_movements_no_update") == "O", state
