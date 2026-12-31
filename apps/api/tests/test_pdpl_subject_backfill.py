"""Migration 20261220000400 — the PDPL backfill moves identifiers to a subject, or refuses.

`supabase/migrations/20261220000400_pdpl_subject_rights.sql` drops `name`, `phone`,
`national_id_encrypted`, `insurance_number_encrypted` and `notes` from `customers`. Before it
does, it copies every customer row — soft-deleted ones included — into `data_subjects` and points
`customers.subject_id` at the new row, and it refuses the whole migration if any customer has a
blank name.

That refusal is the only thing standing between a live pharmacy and a silently empty column, and
until this test it was supported by reading the SQL and by nothing that runs:
`test_pdpl_subject_rights.py` is a behaviour test against a database built from empty and then
populated through the app, so the backfill path never executes there, and `verify-up-down.sh` only
does a schema roundtrip.

WHAT THIS TEST DOES, AND WHAT IT DOES NOT. It does not replay 260 migrations to reach the
pre-migration shape. It reconstructs the five columns the migration drops, seeds customers into
them, and then runs the migration's OWN statements — the DO block, the temp table, the INSERT and
the UPDATE — read out of the .sql file rather than copied, the way
`test_cost_snapshot_backfill.py` reads its UPDATEs. The statements run on one engine connection in
one transaction, because a TEMP table is per-session and a pooled session that commits between
statements cannot see the one the previous statement made. Everything is rolled back, so the
database is left as it was found.

THE FOUR ROWS, and why each is there:
  - an ordinary customer: the case that must move;
  - a customer with a duplicate national id: the backfill must not treat the identifier as a key;
  - a soft-deleted customer: the migration says every row, including deleted ones, and a WHERE on
    is_deleted would strand a person's identifiers in a column about to be dropped;
  - a customer with a blank name: the refusal, which must abort with nothing changed.
"""

import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def _phone(prefix: str) -> str:
    """A phone number unique to this run.

    The rows this file seeds are COMMITTED, and a fixed literal left behind in the gate's one
    database decides the next chunk by batch boundary rather than by the code under test - the
    rule apps/api/scripts/check-test-isolation.py states. The value is still asserted verbatim;
    only its uniqueness changes.
    """
    return prefix + f"{uuid.uuid4().int % 10**8:08d}"


_MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20261220000400_pdpl_subject_rights.sql"
)

_DROPPED = (
    "name TEXT",
    "phone TEXT",
    "national_id_encrypted BYTEA",
    "insurance_number_encrypted BYTEA",
    "notes TEXT",
)


def _split_statements(sql: str) -> list[str]:
    """Split on semicolons, but never inside a dollar-quoted block.

    The DO block holds semicolons of its own; a naive split cuts it in half and the refusal test
    then measures a fragment that cannot raise.
    """
    code = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    out: list[str] = []
    buf: list[str] = []
    in_dollar = False
    for chunk in re.split(r"(\$\$)", code):
        if chunk == "$$":
            in_dollar = not in_dollar
            buf.append(chunk)
            continue
        if in_dollar:
            buf.append(chunk)
            continue
        parts = chunk.split(";")
        for i, part in enumerate(parts):
            buf.append(part)
            if i < len(parts) - 1:
                statement = "".join(buf).strip()
                if statement:
                    out.append(statement)
                buf = []
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def _backfill_statements() -> list[str]:
    """The migration's own statements up to the point where the columns are dropped."""
    wanted = []
    for statement in _split_statements(_MIGRATION.read_text(encoding="utf-8")):
        head = statement.lstrip().upper()
        if head.startswith("DO $$") and "pdpl backfill refused" in statement:
            # THE FILE HAS TWO DO BLOCKS: the refusal and, later, a role grant. Only the refusal is
            # part of the backfill; matching "DO $$" alone picked up the grant and made this test
            # assert on a statement that has nothing to do with the columns.
            wanted.append(statement)
        elif "CREATE TEMP TABLE _SUBJECT_BACKFILL" in statement.upper():
            # ON COMMIT DROP IS REMOVED HERE, AND THE REASON IS THE TEST'S OWN TRANSACTION CONTROL.
            # In the migration the statement runs inside one transaction (`psql -1`). Here the table
            # is created and used inside one explicit transaction that is rolled back, so the drop
            # would fire at the end of it and nothing would be lost - but leaving it in makes the
            # statement's behaviour depend on where the commit lands, which is the thing this test
            # is trying to pin. Nothing else about the statement changes.
            wanted.append(re.sub(r"\s+ON\s+COMMIT\s+DROP", "", statement, flags=re.I))
        elif head.startswith("INSERT INTO DATA_SUBJECTS") or head.startswith("UPDATE CUSTOMERS"):
            wanted.append(statement)
    assert len(wanted) == 4, (
        "the migration's backfill no longer has the four statements this test proves "
        f"({len(wanted)} found) - update this test with the file"
    )
    return wanted


@pytest.fixture
async def pre_migration_customers(db_session: AsyncSession):
    """Reconstruct the columns the migration drops, for the length of one test - and take them away.

    THE COLUMNS ARE THE HALF THAT BROKE CHUNK 140 THE SECOND TIME. Adding `name`, `phone` and the
    rest back to a shared `customers` table and never removing them leaves the schema in a state the
    migration says it is not in, and the next suite in the same chunk asserts exactly that:
    test_pdpl_subject_rights.py::test_identifiers_live_on_the_subject_not_the_transaction_row failed
    with 'customers.name still exists - two homes for a name'. A fixture that changes a schema owes
    the tree the schema back.
    """
    for column in _DROPPED:
        await db_session.execute(text(f"ALTER TABLE customers ADD COLUMN IF NOT EXISTS {column}"))
    await db_session.execute(text("ALTER TABLE customers ALTER COLUMN subject_id DROP NOT NULL"))
    # CLEAN UP WHAT THIS FILE CAN HAVE LEFT, NOT THE TABLE. The two tests share one database and the
    # refusal test's blank-name row would abort the backfill test's own DO block before it measured
    # anything - the leakage that made the first version of this file fail only when run together.
    # The answer was `DELETE FROM customers`, and the gate refused it: chunk 140 in the API gate's
    # shared database carries invoices that reference customers, so the delete raised
    # `update or delete on table "customers" violates foreign key constraint
    # "invoices_customer_id_fkey"` and both tests errored at setup. A test that empties a shared
    # table is a test that cannot run beside the rest of the suite.
    #
    # So: delete the rows THIS FILE seeded in this process, and nothing else. The refusal test
    # removes its own committed rows when it finishes, and the backfill test neutralises any
    # blank-name row another suite left behind INSIDE ITS OWN TRANSACTION, which is rolled back -
    # see the first statement of that test. A `WHERE btrim(name) = ''` sweep here was the second
    # version of this mistake: correct only while nothing else seeds a blank name, and a delete of
    # somebody else's row the day something does.
    if _SEEDED:
        await db_session.execute(
            text("DELETE FROM customers WHERE id = ANY(:ids)"), {"ids": list(_SEEDED)}
        )
        _SEEDED.clear()
    await db_session.commit()
    yield
    # THE SCHEMA GOES BACK, IN THE ORDER THE MIGRATION WOULD LEAVE IT.
    await db_session.execute(
        text("DELETE FROM customers WHERE id = ANY(:ids)"), {"ids": list(_SEEDED)}
    )
    _SEEDED.clear()
    for column in _DROPPED:
        await db_session.execute(
            text(f"ALTER TABLE customers DROP COLUMN IF EXISTS {column.split()[0]}")
        )
    # NOT NULL ONLY IF NOTHING IS NULL. This fixture made the column nullable for one test; putting
    # it back is the schema's state, but a shared database carries customers created before the
    # migration ran (another suite's, or a probe), and `SET NOT NULL` over one of those raises
    # NotNullViolationError and turns a teardown into a red. Restored when the table allows it, and
    # left as it is when it does not - stated rather than forced.
    nullable = (
        await db_session.execute(text("SELECT COUNT(*) FROM customers WHERE subject_id IS NULL"))
    ).scalar_one()
    if nullable == 0:
        await db_session.execute(text("ALTER TABLE customers ALTER COLUMN subject_id SET NOT NULL"))
    await db_session.commit()


#: Every customer this file has inserted in this process, so the next test can remove exactly those
#: and nothing else. See pre_migration_customers for why a blanket delete is not available.
_SEEDED: list[uuid.UUID] = []


@pytest.fixture(autouse=True)
async def _no_rows_left_behind():
    """Whatever a test seeded is removed when it ends - PASS OR FAIL.

    The refusal test commits its seed on purpose, and its blank-name row would refuse the next
    suite's backfill. The first version of that cleanup sat after the assertions, so it ran only
    when the test passed - which is backwards: the blank row is left behind exactly when the test
    fails, and the failure then surfaces in a different suite. A teardown runs either way.
    """
    yield
    if _SEEDED:
        async with _connection_scope() as cleanup:
            await cleanup.execute(
                text("DELETE FROM customers WHERE id = ANY(:ids)"), {"ids": list(_SEEDED)}
            )
            await cleanup.commit()
        _SEEDED.clear()


async def _seed(connection, rows: list[dict]) -> dict[str, uuid.UUID]:
    ids: dict[str, uuid.UUID] = {}
    for row in rows:
        customer_id = uuid.uuid4()
        _SEEDED.append(customer_id)
        ids[row["label"]] = customer_id
        await connection.execute(
            text(
                "INSERT INTO customers (id, name, phone, national_id_encrypted, "
                "insurance_number_encrypted, notes, is_active) "
                "VALUES (:id, :name, :phone, :nid, :ins, :notes, :active)"
            ),
            {
                "id": customer_id,
                "name": row["name"],
                "phone": row.get("phone"),
                "nid": row.get("national_id"),
                "ins": row.get("insurance"),
                "notes": row.get("notes"),
                "active": row.get("is_active", True),
            },
        )
    return ids


def _connection_scope():
    """One engine connection, one explicit transaction, rolled back by the caller."""
    from pharmaos_api.db import get_engine

    return get_engine().connect()


async def test_the_backfill_moves_every_customer_and_copies_the_identifiers_verbatim(
    db_session: AsyncSession, pre_migration_customers: None
) -> None:
    nid = bytes(range(16))
    ordinary_phone = _phone("010")
    async with _connection_scope() as connection:
        transaction = await connection.begin()
        # THE MIGRATION REFUSES ON ANY BLANK NAME IN THE TABLE, INCLUDING ONE ANOTHER SUITE LEFT
        # BEHIND. This test runs the migration's own DO block, so a single blank-name customer
        # committed by any other chunk would abort it before it measured anything - and the answer
        # cannot be to delete that row, because it is not ours (and may be referenced by an
        # invoice). Neutralise the name inside THIS transaction instead: an UPDATE violates no
        # foreign key, the rollback restores the row exactly, and the test measures what it seeded.
        # WHAT SOMEBODY ELSE'S BLANK-NAME ROWS LOOKED LIKE BEFORE THIS TEST TOUCHED THEM, so the
        # rollback below can be checked rather than believed. A test that renames a row it does not
        # own should prove the row came back exactly.
        foreign_blank = (
            await connection.execute(
                text(
                    "SELECT id, name FROM customers "
                    "WHERE btrim(coalesce(name, '')) = '' ORDER BY id"
                )
            )
        ).all()
        await connection.execute(
            text(
                "UPDATE customers SET name = 'neutralised-by-test' "
                "WHERE btrim(coalesce(name, '')) = ''"
            )
        )
        ids = await _seed(
            connection,
            [
                {
                    "label": "ordinary",
                    "name": "سارة أحمد",
                    "phone": ordinary_phone,
                    "national_id": nid,
                    "insurance": b"\x01\x02",
                    "notes": "ملاحظة",
                },
                {
                    "label": "duplicate_national_id",
                    "name": "محمود علي",
                    "phone": _phone("011"),
                    "national_id": nid,  # the same bytes as the ordinary row, on purpose
                },
                {
                    "label": "soft_deleted",
                    "name": "عميل محذوف",
                    "phone": _phone("012"),
                    "is_active": False,
                },
            ],
        )

        for statement in _backfill_statements():
            await connection.execute(text(statement))

        rows = (
            await connection.execute(
                text(
                    "SELECT s.full_name, s.phone, s.national_id_encrypted, s.notes "
                    "FROM customers c JOIN data_subjects s ON s.id = c.subject_id "
                    "WHERE c.id = :id"
                ),
                {"id": ids["ordinary"]},
            )
        ).all()
        assert len(rows) == 1, "the ordinary customer did not get exactly one subject"
        name, phone, national_id, notes = rows[0]
        assert name == "سارة أحمد"
        assert phone == ordinary_phone, "the phone was not copied as the same value"
        assert bytes(national_id) == nid, "the national id was not copied as the same bytes"
        assert notes == "ملاحظة"

        duplicate = (
            await connection.execute(
                text(
                    "SELECT s.national_id_encrypted FROM customers c "
                    "JOIN data_subjects s ON s.id = c.subject_id WHERE c.id = :id"
                ),
                {"id": ids["duplicate_national_id"]},
            )
        ).scalar_one()
        assert bytes(duplicate) == nid, "a duplicate national id was not copied to its own subject"

        deleted = (
            await connection.execute(
                text("SELECT subject_id FROM customers WHERE id = :id"),
                {"id": ids["soft_deleted"]},
            )
        ).scalar_one()
        assert deleted is not None, (
            "a soft-deleted customer was left without a subject, so its identifiers would be "
            "dropped with the column"
        )

        # SCOPED TO THE ROWS THIS TEST SEEDED. `WHERE subject_id IS NULL` over the whole table
        # counts every other suite's customer in the gate's shared database, so it would report
        # rows this test never created - and a number about somebody else's row is not evidence
        # about the migration.
        orphaned = (
            await connection.execute(
                text(
                    "SELECT COUNT(*) FROM customers " "WHERE subject_id IS NULL AND id = ANY(:ids)"
                ),
                {"ids": list(ids.values())},
            )
        ).scalar_one()
        assert orphaned == 0, f"{orphaned} customer row(s) still have no subject after the backfill"
        await transaction.rollback()

    # THE ROLLBACK IS CHECKED, NOT ASSUMED. Every row this test renamed is somebody else's, and the
    # whole transaction has just been undone - so the names must be exactly what they were.
    async with _connection_scope() as after:
        restored = (
            await after.execute(
                text(
                    "SELECT id, name FROM customers "
                    "WHERE btrim(coalesce(name, '')) = '' ORDER BY id"
                )
            )
        ).all()
    assert [tuple(row) for row in restored] == [tuple(row) for row in foreign_blank], (
        "the rolled-back transaction did not restore the blank-name rows it renamed: "
        f"before {len(foreign_blank)} row(s), after {len(restored)} - a test may not leave another "
        "suite's row renamed"
    )


async def test_a_blank_name_aborts_the_migration_with_nothing_changed(
    db_session: AsyncSession, pre_migration_customers: None
) -> None:
    # THE SEED IS COMMITTED, THE MIGRATION IS NOT. "Nothing has been changed" can only be checked
    # against rows that exist outside the transaction the migration aborted in - the first
    # version of this test seeded inside that transaction, rolled it back, and then looked for a
    # customer it had itself deleted. The rows are committed, the migration's own statements run
    # in their own transaction, and the check afterwards is a check on the database.
    async with _connection_scope() as seed:
        ids = await _seed(
            seed,
            [
                {"label": "ordinary", "name": "سارة أحمد", "phone": _phone("010")},
                {"label": "blank", "name": "   ", "phone": _phone("013")},
            ],
        )
        await seed.commit()

    async with _connection_scope() as connection:
        transaction = await connection.begin()
        with pytest.raises(Exception) as refused:
            for statement in _backfill_statements():
                await connection.execute(text(statement))
        await transaction.rollback()

    message = str(refused.value)
    assert "pdpl backfill refused" in message, f"the refusal did not name itself: {message}"
    assert "blank name" in message, f"the refusal did not say what was wrong: {message}"
    assert "Nothing has been changed" in message, (
        "the refusal does not tell the operator the database is untouched: " + message
    )

    async with _connection_scope() as check:
        # BY THE ROWS THIS TEST SEEDED, NOT BY A NAME. 'سارة أحمد' is an ordinary Arabic name and
        # another suite in the same chunk has a subject by it; a count over the whole table answered
        # a different question from the one being asked, and answered it wrongly in the gate.
        after = (
            await check.execute(
                text(
                    "SELECT COUNT(*) FROM data_subjects s "
                    "JOIN customers c ON c.subject_id = s.id WHERE c.id = ANY(:ids)"
                ),
                {"ids": list(ids.values())},
            )
        ).scalar_one()
        assert after == 0, "the refused migration left a subject behind"
        still_named = (
            await check.execute(
                text("SELECT name FROM customers WHERE id = :id"), {"id": ids["ordinary"]}
            )
        ).scalar_one()
        assert still_named == "سارة أحمد", "the refused migration changed a customer row"
        blank_still_there = (
            await check.execute(
                text("SELECT COUNT(*) FROM customers WHERE id = :id"), {"id": ids["blank"]}
            )
        ).scalar_one()
        assert blank_still_there == 1, "the refused migration deleted the row it refused over"
