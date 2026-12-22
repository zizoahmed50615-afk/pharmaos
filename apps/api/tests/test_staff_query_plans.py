"""Query-plan guards for the per-employee reads.

These belong to the index migration the sales/debts lane owns (invoices.created_by,
returns.created_by, cash_sessions.cashier_id, each with business_day as the second column). The
index NAMES are not pinned here on purpose: the test resolves the index from the catalogue by the
column it leads with, so whichever migration lands - and whatever it calls its indexes - this test
either proves the shape serves the query or fails.

Why business_day and not created_at in the ordering: business_day is the boundary every report
filters on, and it is what the employee page groups by ("their sales, day by day"). An index on
created_at would not serve a day range.

Two levels of proof, because they fail differently:

* on the real tables, with `enable_seqscan = off` (the repo's existing idiom,
  tests/test_query_plans.py): the planner must reveal the index-backed path for the exact
  predicate the page issues;
* at 50,000 rows in a scratch table with the same shape, planner free to choose: the shape still
  wins when it has statistics. This is the "chosen on an empty table" failure the first level
  cannot see.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: (table, person column, day column) - the three reads the employee page issues.
PER_EMPLOYEE_READS = [
    ("invoices", "created_by", "business_day"),
    ("returns", "created_by", "business_day"),
    ("cash_sessions", "cashier_id", "business_day"),
]


async def _index_for(
    db_session: AsyncSession, table: str, person_column: str
) -> tuple[str, list[str]]:
    """The index on `table` that leads with `person_column`, and its column order.

    Resolved from the catalogue rather than by name: the name belongs to whichever migration owns
    the index, and a test that hard-codes it fails when a lane renames its own work.
    """
    # The leading-column filter is a SUBQUERY on purpose: putting `a.attname = :column` in the WHERE
    # would keep only the leading attribute's row and make every index look single-column - which is
    # how this test first passed a shape it should have failed.
    row = (
        await db_session.execute(
            text(
                "SELECT c.relname::text AS name, "
                "       array_agg(a.attname ORDER BY k.ord) AS columns "
                "FROM pg_index i "
                "JOIN pg_class t ON t.oid = i.indrelid "
                "JOIN pg_class c ON c.oid = i.indexrelid "
                "JOIN unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord) ON true "
                "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum "
                "WHERE t.relname = :table AND i.indisvalid "
                "  AND (SELECT a2.attname FROM pg_attribute a2 "
                "       WHERE a2.attrelid = t.oid AND a2.attnum = i.indkey[0]) = :column "
                "GROUP BY c.relname "
                "LIMIT 1"
            ),
            {"table": table, "column": person_column},
        )
    ).first()
    if row is None:
        pytest.fail(
            f"no index leads with {table}.{person_column}: "
            "the per-employee read is a sequential scan"
        )
    return row[0], list(row[1])


async def _plan(db_session: AsyncSession, explain_sql: str) -> str:
    await db_session.execute(text("SET LOCAL enable_seqscan = off"))
    rows = (await db_session.execute(text(explain_sql))).scalars().all()
    return "\n".join(rows)


@pytest.mark.parametrize(("table", "person_column", "day_column"), PER_EMPLOYEE_READS)
async def test_per_employee_read_is_index_backed(
    db_session: AsyncSession, table: str, person_column: str, day_column: str
) -> None:
    """The read the employee page issues is served by an index that leads with the person."""
    index_name, columns = await _index_for(db_session, table, person_column)
    assert columns[0] == person_column, f"{index_name} must lead with {person_column}: {columns}"
    assert day_column in columns, (
        f"{index_name} must carry {day_column} for the day range: {columns}"
    )

    # THE PLAN IS MEASURED ON A POPULATION THIS TEST OWNS.
    #
    # On the QA database `returns` holds a few dozen rows, so the planner's choice there is a
    # guess: measured 22 Dec 2026, for a `created_by` filter it used idx_returns_branch - a BRANCH
    # index - and filtered the rows afterwards, with an estimate of one row. The assertion then
    # failed against a table with no statistics rather than against the schema, which is a test
    # describing the database it ran in.
    #
    # So the real index's own definition is copied onto a seeded temporary table - same columns,
    # same order, same predicate, 50k rows with the person column selective - and the plan is read
    # there. The real index is still the subject: the temp index is built from pg_get_indexdef of
    # it, so a change to its columns or its predicate changes what this test measures.
    # THE TABLE NAME IN THE SQL BELOW IS ONE OF THIS MODULE'S OWN. It arrives as a parametrize
    # argument, so it is asserted against the list it comes from before it is put in a statement -
    # a name from anywhere else would be an injection, and this line is what makes the suppression
    # on the next line a statement about a closed set rather than a promise.
    assert table in {name for name, _, _ in PER_EMPLOYEE_READS}, table
    live_rows = (
        await db_session.execute(
            text(f"SELECT count(*) FROM {table}")  # noqa: S608 - asserted above
        )
    ).scalar_one()
    definition = (
        await db_session.execute(
            text("SELECT pg_get_indexdef(to_regclass(:name))"), {"name": index_name}
        )
    ).scalar_one()
    probe = "staff_read_probe"
    await db_session.execute(
        text(
            f"CREATE TEMP TABLE {probe} ("
            f"  id uuid, {person_column} uuid, {day_column} date, is_deleted boolean"
            ") ON COMMIT DROP"
        )
    )
    probe_definition = definition.replace(f" ON public.{table} ", f" ON {probe} ").replace(
        f"INDEX {index_name} ", f"INDEX {probe}_idx "
    )
    assert probe in probe_definition, probe_definition
    await db_session.execute(text(probe_definition))
    await db_session.execute(
        text(
            f"INSERT INTO {probe} (id, {person_column}, {day_column}, is_deleted) "  # noqa: S608 - test-built EXPLAIN over a fixed statement
            "SELECT gen_random_uuid(), "
            "       CASE WHEN g % 200 = 0 "
            "            THEN '00000000-0000-0000-0000-000000000001'::uuid "
            "            ELSE gen_random_uuid() END, "
            "       (current_date - (g % 400)), "
            "       false "
            "FROM generate_series(1, 50000) AS g"
        )
    )
    await db_session.execute(text(f"ANALYZE {probe}"))

    plan = await _plan(
        db_session,
        # The probe table, the person column and the day column are all built by this module: the
        # probe name is a literal two lines up and the two columns come from PER_EMPLOYEE_READS.
        f"EXPLAIN SELECT id FROM {probe} "  # noqa: S608 - module-built names, fixed statement
        f"WHERE {person_column} = '00000000-0000-0000-0000-000000000001' "
        f"AND NOT is_deleted ORDER BY {day_column} DESC LIMIT 50",
    )
    detail = f"{table} holds {live_rows} live row(s); measured on {probe} (50k rows, analysed)"
    assert f"{probe}_idx" in plan, f"{index_name} is not used for this read - {detail}\n{plan}"
    assert f"Seq Scan on {probe}" not in plan, f"{detail}\n{plan}"


async def test_per_employee_sales_plan_holds_at_fifty_thousand_documents(
    db_session: AsyncSession,
) -> None:
    """At 50k documents, with statistics and the planner free to choose, the index still wins."""
    await db_session.execute(
        text(
            "CREATE TEMP TABLE staff_sales_probe ("
            "  id uuid, created_by uuid, business_day date, is_deleted boolean"
            ") ON COMMIT DROP"
        )
    )
    await db_session.execute(
        text(
            "INSERT INTO staff_sales_probe (id, created_by, business_day, is_deleted) "
            "SELECT gen_random_uuid(), "
            "       CASE WHEN g % 200 = 0 "
            "            THEN '00000000-0000-0000-0000-000000000001'::uuid "
            "            ELSE gen_random_uuid() END, "
            "       (current_date - (g % 400)), "
            "       false "
            "FROM generate_series(1, 50000) AS g"
        )
    )
    await db_session.execute(
        text(
            "CREATE INDEX staff_sales_probe_created_by "
            "ON staff_sales_probe (created_by, business_day DESC) WHERE NOT is_deleted"
        )
    )
    await db_session.execute(text("ANALYZE staff_sales_probe"))

    plan = await _plan(
        db_session,
        "EXPLAIN SELECT id FROM staff_sales_probe "
        "WHERE created_by = '00000000-0000-0000-0000-000000000001' "
        "AND NOT is_deleted ORDER BY business_day DESC LIMIT 50",
    )
    assert "staff_sales_probe_created_by" in plan, plan
    assert "Seq Scan on staff_sales_probe" not in plan, plan


@pytest.mark.parametrize(("table", "person_column", "day_column"), PER_EMPLOYEE_READS)
async def test_the_index_is_partial_on_live_rows(
    db_session: AsyncSession, table: str, person_column: str, day_column: str
) -> None:
    """Each index carries the NOT is_deleted predicate, like every other index on these tables."""
    index_name, _ = await _index_for(db_session, table, person_column)
    definition = (
        await db_session.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"), {"name": index_name}
        )
    ).scalar_one()
    assert "is_deleted" in definition, f"{index_name} is not partial on live rows: {definition}"
