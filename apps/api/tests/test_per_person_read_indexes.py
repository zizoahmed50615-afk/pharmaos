"""A person's page must not scan the table that only grows.

Every money row already records the person who did it (invoices.created_by,
returns.created_by, cash_sessions.cashier_id,
customer_ledger_entries.created_by). Until 20261222000100 none of those columns
was indexed, so "what did this cashier sell / take back / collect, in this
range" read the whole table and filtered afterwards.

Two things are held here, and they are different claims:

1. the index exists and leads with (person, day) - the shape the read filters
   on, in that order;
2. the planner reaches for THAT index for the exact statement the read runs, on
   a table with enough rows for the choice to be a real one.

The second is why this file seeds 4,000 rows per table inside the test's own
transaction and rolls them back at teardown: a plan taken on a three-row table
proves nothing (on an empty table the planner picked idx_returns_branch for a
seller query and was not wrong), and a seeded row could never be deleted
afterwards - invoices, returns and customer_ledger_entries are append-only by
trigger, so a committed seed would be permanent test pollution.

The rows are seeded through SQL rather than the services on purpose: this is a
test about the index, and a service path would make it fail for reasons that are
not the index.
"""

import datetime as dt
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_SEEDED = 4000
_DAY = dt.date(2026, 3, 1)


async def _seed(session: AsyncSession) -> dict[str, object]:
    """Two sellers, 4,000 rows each table, one customer. Never committed."""
    branch_id = (
        await session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES (:n, 'EG', 'EGP') RETURNING id"
            ).bindparams(n=f"IX probe {uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()
    seller_a = (
        await session.execute(
            text(
                "INSERT INTO users (username, full_name, password_hash) "
                "VALUES (:u, 'IX One', 'x') RETURNING id"
            ).bindparams(u=f"ixprobe1-{uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()
    seller_b = (
        await session.execute(
            text(
                "INSERT INTO users (username, full_name, password_hash) "
                "VALUES (:u, 'IX Two', 'x') RETURNING id"
            ).bindparams(u=f"ixprobe2-{uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()
    customer_id = (
        await session.execute(
            text(
                "WITH s AS (INSERT INTO data_subjects (full_name) VALUES ('IX Customer') "
                "RETURNING id) "
                "INSERT INTO customers (subject_id) SELECT id FROM s RETURNING id"
            )
        )
    ).scalar_one()

    # A seller's day is 1/400th of their own rows: the selective case the index exists for.
    await session.execute(
        text(
            "INSERT INTO invoices (branch_id, invoice_number, business_day, currency_code, "
            "subtotal, total, payment_method, created_by) "
            "SELECT :b, 'IX-' || g, CAST(:d AS date) + (g % 400), 'EGP', 10, 10, 'cash', "
            "CASE WHEN g % 2 = 0 THEN CAST(:a AS uuid) ELSE CAST(:c AS uuid) END "
            "FROM generate_series(1, :n) g"
        ).bindparams(b=branch_id, a=seller_a, c=seller_b, n=_SEEDED, d=_DAY),
    )
    invoice_id = (
        await session.execute(
            text("SELECT id FROM invoices WHERE branch_id = :b LIMIT 1").bindparams(b=branch_id)
        )
    ).scalar_one()
    await session.execute(
        text(
            "INSERT INTO returns (branch_id, original_invoice_id, return_number, business_day, "
            "currency_code, subtotal, total, refund_method, created_by) "
            "SELECT :b, :i, 'IXR-' || g, CAST(:d AS date) + (g % 400), 'EGP', 5, 5, 'cash', "
            "CASE WHEN g % 2 = 0 THEN CAST(:a AS uuid) ELSE CAST(:c AS uuid) END "
            "FROM generate_series(1, :n) g"
        ).bindparams(b=branch_id, i=invoice_id, a=seller_a, c=seller_b, n=_SEEDED, d=_DAY),
    )
    await session.execute(
        text(
            "INSERT INTO cash_sessions (branch_id, cashier_id, status, business_day, closed_at, "
            "expected_cash, counted_cash) "
            "SELECT :b, CASE WHEN g % 2 = 0 THEN CAST(:a AS uuid) ELSE CAST(:c AS uuid) END, "
            "'closed', CAST(:d AS date) + (g % 400), NOW(), 0, 0 "
            "FROM generate_series(1, :n) g"
        ).bindparams(b=branch_id, a=seller_a, c=seller_b, n=_SEEDED, d=_DAY),
    )
    await session.execute(
        text(
            "INSERT INTO customer_ledger_entries (branch_id, customer_id, entry_type, amount, "
            "invoice_id, business_day, created_by) "
            "SELECT :b, :cust, 'credit_sale', 5, :i, CAST(:d AS date) + (g % 400), "
            "CASE WHEN g % 2 = 0 THEN CAST(:a AS uuid) ELSE CAST(:c AS uuid) END "
            "FROM generate_series(1, :n) g"
        ).bindparams(
            b=branch_id, cust=customer_id, i=invoice_id, a=seller_a, c=seller_b, n=_SEEDED, d=_DAY
        ),
    )
    for table in ("invoices", "returns", "cash_sessions", "customer_ledger_entries"):
        await session.execute(text(f"ANALYZE {table}"))
    return {"branch": branch_id, "a": seller_a, "b": seller_b, "customer": customer_id}


# (index name, leading columns, the read it must serve, the bind name of the person key)
_CASES = [
    (
        "ix_invoices_seller_day",
        "(created_by, business_day)",
        "SELECT id FROM invoices WHERE created_by = :person AND business_day >= CAST(:f AS date) "
        "AND business_day < CAST(:t AS date) AND NOT is_deleted",
        "a",
    ),
    (
        "ix_returns_seller_day",
        "(created_by, business_day)",
        "SELECT id FROM returns WHERE created_by = :person AND business_day >= CAST(:f AS date) "
        "AND business_day < CAST(:t AS date) AND NOT is_deleted",
        "a",
    ),
    (
        "ix_cash_sessions_cashier_day",
        "(cashier_id, business_day)",
        "SELECT id FROM cash_sessions WHERE cashier_id = :person "
        "AND business_day >= CAST(:f AS date) AND business_day < CAST(:t AS date)",
        "a",
    ),
    (
        "ix_customer_ledger_entries_collector_day",
        "(created_by, business_day)",
        "SELECT id FROM customer_ledger_entries WHERE created_by = :person "
        "AND business_day >= CAST(:f AS date) AND business_day < CAST(:t AS date) "
        "AND NOT is_deleted",
        "a",
    ),
    (
        "ix_invoices_customer_day",
        "(customer_id, business_day)",
        "SELECT id FROM invoices WHERE customer_id = :person "
        "AND business_day >= CAST(:f AS date) AND business_day < CAST(:t AS date) "
        "AND NOT is_deleted",
        "customer",
    ),
]


async def test_each_person_index_leads_with_person_and_day(db_session: AsyncSession) -> None:
    for name, columns, _, _ in _CASES:
        definition = (
            await db_session.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = :n"), {"n": name}
            )
        ).scalar_one_or_none()
        assert definition is not None, f"{name} is missing: a person's page will scan the table"
        assert columns in definition, f"{name} does not lead with {columns}: {definition}"


async def test_the_planner_reaches_for_each_index_on_a_populated_table(
    db_session: AsyncSession,
) -> None:
    seeded = await _seed(db_session)
    for name, _, sql, who in _CASES:
        plan = " ".join(
            row[0]
            for row in (
                await db_session.execute(
                    text(f"EXPLAIN {sql}").bindparams(
                        person=seeded[who],
                        f=_DAY,
                        t=_DAY + dt.timedelta(days=1),
                    )
                )
            ).all()
        )
        assert name in plan, (
            f"{name} is not reached for its own read on {_SEEDED} rows, so a person's "
            f"page still scans: {plan}"
        )


async def test_a_sellers_day_is_read_without_scanning_every_sale(
    db_session: AsyncSession,
) -> None:
    """The count the index exists to make cheap: one seller, one day, out of 4,000."""
    seeded = await _seed(db_session)
    count = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM invoices WHERE created_by = :p "
                "AND business_day = CAST(:d AS date) AND NOT is_deleted"
            ).bindparams(p=seeded["a"], d=_DAY)
        )
    ).scalar_one()
    # g runs 1..4000 and the day is (g % 400), so exactly 4000/400 = 10 rows land on _DAY -
    # and every one of them is seller A, because g % 400 = 0 is always even.
    assert count == _SEEDED // 400, (
        f"the seeded seller/day holds {count} rows, not {_SEEDED // 400}: the plan test "
        "above is not measuring the selective case it claims"
    )
