"""A person's page must not scan the table that only grows.

Every money row already records the person who did it (invoices.created_by,
returns.created_by, cash_sessions.cashier_id,
customer_ledger_entries.created_by). Until 20261222000100 none of those columns
was indexed, so "what did this cashier sell / take back / collect, in this
range" read the whole table and filtered afterwards.

Two things are held here, and they are different claims:

1. the index exists and leads with (person, day) - the shape the read filters
   on, in that order. Read from pg_indexes against the shipped table;
2. the planner reaches for a person-leading index for the statement the read
   runs, on a population this test owns.

The second claim is a claim about a population, so the test builds its own. A
temp table carries the shipped index definitions (LIKE ... INCLUDING ALL, the
partial person indexes included) and none of the rows the rest of the suite
leaves behind: the shared database carries other tests' rows, so a business_day
window over it is not a population - the plan would be a statement about
whatever else happened to be there, and a fixture that manufactures the
correlation that defeats its own assertion looks exactly like a planner problem.

The seeded population is the one the read exists for, in shape: many sellers on
one branch's day, so a person's day is a small slice of a branch's day rather
than the whole of it. The person key is spread with a modulus coprime to the
day modulus for that reason - if one seller owned the day, the branch index
would return the same rows as the person index and the choice between them
would stop meaning anything.

The assertion is the property, not the index name: whichever index the planner
picks, its leading column must be the person. That accepts both correct shapes
(the partial (person, day) index and a plain one), refuses the branch index, and
survives a rename. The branch index is named explicitly as its own claim too,
because "a person index was chosen" and "the branch index was not" are two
different things to be wrong about.

The rows are built through SQL rather than the services on purpose: this is a
test about the index, and a service path would make it fail for reasons that
are not the index.
"""

import datetime as dt
import re
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_SEEDED = 4000
_DAYS = 40
_PERSONS = 37  # coprime with _DAYS, so no person owns a day
_DAY = dt.date(2026, 3, 1)
_PROBE = "ix_probe_{table}"
# The seed, as plain statements: the person key is spread with a modulus coprime to the day
# modulus, and every identity is derived from the run's own suffix, so two runs cannot collide.
_SEED_INVOICES = (
    "INSERT INTO ix_probe_invoices (branch_id, invoice_number, business_day, currency_code, "
    "subtotal, total, payment_method, created_by, customer_id) "
    "SELECT :b, 'IX-' || g, CAST(:d AS date) + (g % :days), 'EGP', 10, 10, 'cash', "
    "(CAST(:sfx AS text) || '-0000-4000-8000-' || lpad((g % :persons)::text, 12, '0'))::uuid, "
    "(CAST(:sfx AS text) || '-0001-4000-8000-' || lpad((g % :persons)::text, 12, '0'))::uuid "
    "FROM generate_series(1, :n) g"
)
_SEED_RETURNS = (
    "INSERT INTO ix_probe_returns (branch_id, original_invoice_id, return_number, business_day, "
    "currency_code, subtotal, total, refund_method, created_by) "
    "SELECT :b, :i, 'IXR-' || g, CAST(:d AS date) + (g % :days), 'EGP', 5, 5, 'cash', "
    "(CAST(:sfx AS text) || '-0000-4000-8000-' || lpad((g % :persons)::text, 12, '0'))::uuid "
    "FROM generate_series(1, :n) g"
)
_SEED_CASH_SESSIONS = (
    "INSERT INTO ix_probe_cash_sessions (branch_id, cashier_id, status, business_day, closed_at, "
    "expected_cash, counted_cash) "
    "SELECT :b, "
    "(CAST(:sfx AS text) || '-0000-4000-8000-' || lpad((g % :persons)::text, 12, '0'))::uuid, "
    "'closed', CAST(:d AS date) + (g % :days), NOW(), 0, 0 "
    "FROM generate_series(1, :n) g"
)
_SEED_LEDGER = (
    "INSERT INTO ix_probe_customer_ledger_entries (branch_id, customer_id, entry_type, amount, "
    "invoice_id, business_day, created_by) "
    "SELECT :b, "
    "(CAST(:sfx AS text) || '-0001-4000-8000-' || lpad((g % :persons)::text, 12, '0'))::uuid, "
    "'credit_sale', 5, :i, CAST(:d AS date) + (g % :days), "
    "(CAST(:sfx AS text) || '-0000-4000-8000-' || lpad((g % :persons)::text, 12, '0'))::uuid "
    "FROM generate_series(1, :n) g"
)

# The day a person actually owns rows on, per read: the plan is taken on a real window.
_MIN_DAY = {
    ("invoices", "created_by"): "SELECT min(business_day) FROM ix_probe_invoices "
    "WHERE created_by = :p",
    ("returns", "created_by"): "SELECT min(business_day) FROM ix_probe_returns "
    "WHERE created_by = :p",
    ("cash_sessions", "cashier_id"): "SELECT min(business_day) FROM ix_probe_cash_sessions "
    "WHERE cashier_id = :p",
    ("customer_ledger_entries", "created_by"): "SELECT min(business_day) FROM "
    "ix_probe_customer_ledger_entries WHERE created_by = :p",
    ("invoices", "customer_id"): "SELECT min(business_day) FROM ix_probe_invoices "
    "WHERE customer_id = :p",
}
_COUNT_PERSON_DAY = (
    "SELECT COUNT(*) FROM ix_probe_invoices WHERE created_by = :p AND business_day = :d"
)
_COUNT_BRANCH_DAY = (
    "SELECT COUNT(*) FROM ix_probe_invoices WHERE branch_id = :b AND business_day = :d"
)
_CHOSEN_INDEX = re.compile(r"(?:Index Scan using|Index Only Scan using|Bitmap Index Scan on) (\S+)")

# (index name, leading columns, the table, its person column, the read it must serve,
#  the bind name of the person key)
_CASES = [
    (
        "ix_invoices_seller_day",
        "(created_by, business_day)",
        "invoices",
        "created_by",
        "SELECT id FROM {table} WHERE created_by = :person AND business_day >= CAST(:f AS date) "
        "AND business_day < CAST(:to AS date) AND NOT is_deleted",
        "person",
    ),
    (
        "ix_returns_seller_day",
        "(created_by, business_day)",
        "returns",
        "created_by",
        "SELECT id FROM {table} WHERE created_by = :person AND business_day >= CAST(:f AS date) "
        "AND business_day < CAST(:to AS date) AND NOT is_deleted",
        "person",
    ),
    (
        "ix_cash_sessions_cashier_day",
        "(cashier_id, business_day)",
        "cash_sessions",
        "cashier_id",
        "SELECT id FROM {table} WHERE cashier_id = :person "
        "AND business_day >= CAST(:f AS date) AND business_day < CAST(:to AS date) "
        "AND NOT is_deleted",
        "person",
    ),
    (
        "ix_customer_ledger_entries_collector_day",
        "(created_by, business_day)",
        "customer_ledger_entries",
        "created_by",
        "SELECT id FROM {table} WHERE created_by = :person "
        "AND business_day >= CAST(:f AS date) AND business_day < CAST(:to AS date) "
        "AND NOT is_deleted",
        "person",
    ),
    (
        "ix_invoices_customer_day",
        "(customer_id, business_day)",
        "invoices",
        "customer_id",
        "SELECT id FROM {table} WHERE customer_id = :person "
        "AND business_day >= CAST(:f AS date) AND business_day < CAST(:to AS date) "
        "AND NOT is_deleted",
        "customer",
    ),
]

_TABLES = ("invoices", "returns", "cash_sessions", "customer_ledger_entries")


async def _drop_probes(session: AsyncSession) -> None:
    for table in _TABLES:
        await session.execute(text(f"DROP TABLE IF EXISTS pg_temp.{_PROBE.format(table=table)}"))


async def _own_population(session: AsyncSession) -> dict[str, object]:
    """4,000 rows per table in temp tables this test owns, then ANALYZE them.

    The temp tables are copies of the shipped ones (LIKE ... INCLUDING ALL), so
    the plan is measured against the real index definitions; they are temp, so
    the rows in them are the only rows in the population.
    """
    sfx = uuid.uuid4().hex[:8]
    person_id = uuid.UUID(f"{sfx}-0000-4000-8000-{'0' * 12}")
    customer_id = uuid.UUID(f"{sfx}-0001-4000-8000-{'0' * 12}")
    ids = {"sfx": sfx, "persons": _PERSONS}
    rows = {**ids, "d": _DAY, "days": _DAYS, "n": _SEEDED}

    branch_id = (
        await session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES (:n, 'EG', 'EGP') RETURNING id"
            ).bindparams(n=f"IX probe {sfx}")
        )
    ).scalar_one()
    await session.execute(
        text(
            "INSERT INTO users (id, username, full_name, password_hash) "
            "SELECT (CAST(:sfx AS text) || '-0000-4000-8000-' || lpad(g::text, 12, '0'))::uuid, "
            ":sfx || '-u' || g, 'IX ' || g, 'x' "
            "FROM generate_series(0, :persons - 1) g"
        ).bindparams(**ids)
    )
    await session.execute(
        text(
            "INSERT INTO data_subjects (id, full_name) "
            "SELECT (CAST(:sfx AS text) || '-0001-4000-8000-' || lpad(g::text, 12, '0'))::uuid, "
            "'IX Customer ' || g FROM generate_series(0, :persons - 1) g"
        ).bindparams(**ids)
    )
    await session.execute(
        text(
            "INSERT INTO customers (id, subject_id) "
            "SELECT (CAST(:sfx AS text) || '-0001-4000-8000-' || lpad(g::text, 12, '0'))::uuid, "
            "(CAST(:sfx AS text) || '-0001-4000-8000-' || lpad(g::text, 12, '0'))::uuid "
            "FROM generate_series(0, :persons - 1) g"
        ).bindparams(**ids)
    )

    await _drop_probes(session)
    for table in _TABLES:
        await session.execute(
            text(
                f"CREATE TEMP TABLE {_PROBE.format(table=table)} "
                f"(LIKE public.{table} INCLUDING ALL)"
            )
        )

    # One seller's day is 1/_DAYS of one branch's day: the selective case the index exists for.
    await session.execute(text(_SEED_INVOICES).bindparams(b=branch_id, **rows))
    invoice_id = (
        await session.execute(text("SELECT id FROM ix_probe_invoices LIMIT 1"))
    ).scalar_one()
    await session.execute(text(_SEED_RETURNS).bindparams(b=branch_id, i=invoice_id, **rows))
    await session.execute(text(_SEED_CASH_SESSIONS).bindparams(b=branch_id, **rows))
    await session.execute(text(_SEED_LEDGER).bindparams(b=branch_id, i=invoice_id, **rows))
    for table in _TABLES:
        await session.execute(text(f"ANALYZE {_PROBE.format(table=table)}"))
    return {"branch": branch_id, "person": person_id, "customer": customer_id}


async def _leading_columns(session: AsyncSession, table: str) -> dict[str, str | None]:
    """Every index on the probe table, mapped to its leading column."""
    rows = (
        await session.execute(
            text(
                "SELECT c.relname, a.attname FROM pg_index i "
                "JOIN pg_class t ON t.oid = i.indrelid "
                "JOIN pg_class c ON c.oid = i.indexrelid "
                "LEFT JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0] "
                "WHERE t.relnamespace = pg_my_temp_schema() AND t.relname = :t"
            ).bindparams(t=_PROBE.format(table=table))
        )
    ).all()
    return {row[0]: row[1] for row in rows}


async def _a_day_with_rows(
    session: AsyncSession, table: str, person_column: str, person: uuid.UUID
) -> dt.date:
    """A day the person actually owns rows on, so the plan is taken on a real window."""
    day = (
        await session.execute(text(_MIN_DAY[(table, person_column)]).bindparams(p=person))
    ).scalar_one()
    assert (
        day is not None
    ), f"{_PROBE.format(table=table)}: the seeded person owns no row, so a plan proves nothing"
    return day


async def test_each_person_index_leads_with_person_and_day(db_session: AsyncSession) -> None:
    for name, columns, _, _, _, _ in _CASES:
        definition = (
            await db_session.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = :n"), {"n": name}
            )
        ).scalar_one_or_none()
        assert definition is not None, f"{name} is missing: a person's page will scan the table"
        assert columns in definition, f"{name} does not lead with {columns}: {definition}"


async def test_the_planner_reaches_for_each_person_index_on_a_populated_table(
    db_session: AsyncSession,
) -> None:
    seeded = await _own_population(db_session)
    try:
        for name, _, table, person_column, sql, who in _CASES:
            probe = _PROBE.format(table=table)
            day = await _a_day_with_rows(db_session, table, person_column, seeded[who])
            plan = " ".join(
                row[0]
                for row in (
                    await db_session.execute(
                        text(f"EXPLAIN {sql.format(table=probe)}").bindparams(
                            person=seeded[who],
                            f=day,
                            to=day + dt.timedelta(days=1),
                        )
                    )
                ).all()
            )
            chosen = _CHOSEN_INDEX.findall(plan)
            assert chosen, (
                f"{probe} ({name}) is not read through any index on {_SEEDED} rows, so a "
                f"person's page still scans: {plan}"
            )
            leading = await _leading_columns(db_session, table)
            assert person_column in {leading.get(n) for n in chosen}, (
                f"{probe}: the read for {name} was served by "
                f"{ {n: leading.get(n) for n in chosen} }, none of which leads with "
                f"{person_column}, on {_SEEDED} rows: a person's page still scans: {plan}"
            )
            # Named separately: whichever person index was chosen, it is not the branch one.
            branch_indexes = {n for n, col in leading.items() if col == "branch_id"}
            assert not (set(chosen) & branch_indexes), (
                f"{probe}: the read for {name} was served by the branch index "
                f"{set(chosen) & branch_indexes}, which does not narrow to a person: {plan}"
            )
    finally:
        await _drop_probes(db_session)


async def test_a_persons_day_is_a_slice_of_a_branchs_day(db_session: AsyncSession) -> None:
    """The population the plan test measures on: many sellers share one branch's day.

    If one seller owned the day, the branch index would return the same rows as
    the person index and the planner's choice between them would mean nothing.
    """
    seeded = await _own_population(db_session)
    try:
        person_day = (
            await db_session.execute(text(_COUNT_PERSON_DAY).bindparams(p=seeded["person"], d=_DAY))
        ).scalar_one()
        branch_day = (
            await db_session.execute(text(_COUNT_BRANCH_DAY).bindparams(b=seeded["branch"], d=_DAY))
        ).scalar_one()
    finally:
        await _drop_probes(db_session)
    assert person_day > 0, (
        f"the seeded seller owns no row on {_DAY}: the plan test's window is empty and "
        "measures nothing"
    )
    assert person_day * 3 <= branch_day, (
        f"one seller holds {person_day} of the {branch_day} rows on {_DAY}: the seller's day "
        "is not a slice of the branch's day, so the index choice the plan test asserts is "
        "not a real one"
    )
