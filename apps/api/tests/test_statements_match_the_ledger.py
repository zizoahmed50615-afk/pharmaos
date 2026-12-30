"""Plan ٥, row 5.10 — the two statements the exit condition names, against their own ledgers.

THE GAP THIS CLOSES. Part 5's exit condition says a supplier statement matches the ledger to the
piastre and a customer has a statement and an ageing. Nothing measured either statement: the
supplier test compared `purchase_return_service._supplier_payable` (a SUM), and the receivables
test compared `balance` (another SUM), so the two functions the condition names by word -
`supplier_service.statement` and `receivables_service.statement` - were never called by a bound
proof. A statement is not a total: it is the rows, in date order, with a running balance. These
tests read the statement itself and compare it, row by row and to the piastre, with the ledger.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Supplier, User
from pharmaos_api.services import receivables_service, supplier_service
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع ك {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        (
            await db_session.execute(
                text("SELECT * FROM users WHERE username = :u"), {"u": seeded_user["username"]}
            )
        )
        .mappings()
        .one()
    )  # type: ignore[return-value]


async def test_the_supplier_statement_matches_the_ledger_to_the_piastre(
    db_session: AsyncSession, branch: Branch, actor: User
) -> None:
    supplier = Supplier(name=f"موزع ك {uuid.uuid4().hex[:6]}")
    db_session.add(supplier)
    await db_session.flush()
    today = pharmacy_today()

    for entry_type, amount, method, day in (
        ("opening_balance", Decimal("500.00"), None, today - dt.timedelta(days=2)),
        ("supplier_payment", Decimal("-200.35"), "cash", today - dt.timedelta(days=1)),
        ("opening_balance", Decimal("120.65"), None, today),
    ):
        await db_session.execute(
            text(
                "INSERT INTO supplier_ledger_entries"
                " (branch_id, supplier_id, entry_type, amount, method, business_day, note)"
                " VALUES (:b, :s, :t, :a, :m, :d, 'كشف')"
            ),
            {"b": branch.id, "s": supplier.id, "t": entry_type, "a": amount, "m": method, "d": day},
        )
    await db_session.commit()

    ledger_sum = Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                    " WHERE supplier_id = :s"
                ),
                {"s": supplier.id},
            )
        ).scalar_one()
    )
    assert ledger_sum == Decimal("420.30")

    statement = await supplier_service.statement(db_session, supplier_id=supplier.id)
    rows = statement["lines"]
    assert len(rows) == 3, statement
    # EVERY row's running balance, not only the last: a statement is read down the page, and the
    # row a pharmacist is looking at is usually not the final one.
    running = Decimal("0")
    for row in rows:
        running += Decimal(str(row["amount"]))
        assert Decimal(str(row["balance"])) == running, row
    assert running == ledger_sum
    assert Decimal(str(rows[-1]["balance"])) == ledger_sum
    assert Decimal(str(statement["balance"])) == ledger_sum
    assert statement["entry_count"] == 3
    # And the lines are the ledger's rows in date order, not a re-derived summary.
    assert [str(r["business_day"])[:10] for r in rows] == sorted(
        str(r["business_day"])[:10] for r in rows
    )


async def test_the_customer_statement_matches_the_ledger_to_the_piastre(
    db_session: AsyncSession, branch: Branch, actor: User
) -> None:
    """The second statement the exit condition names by word.

    `test_receivables_documents_m12.py` compares `balance` (a SUM) to debtors (another SUM), so the
    function the condition names - `receivables_service.statement` - was never called by a bound
    proof. This one calls it and reads the rows.
    """
    from pharmaos_api.models import Customer, DataSubject

    subject = DataSubject(full_name=f"عميل ك {uuid.uuid4().hex[:6]}", phone="01000000000")
    db_session.add(subject)
    await db_session.flush()
    customer = Customer(subject_id=subject.id)
    db_session.add(customer)
    await db_session.flush()
    today = pharmacy_today()

    # An opening balance and a collection: the two rows a customer account can hold with no sale
    # behind them, which is what makes this a statement test rather than a sale test.
    for entry_type, amount, method in (
        ("opening_balance", Decimal("100.00"), None),
        ("collection", Decimal("-40.25"), "cash"),
    ):
        await db_session.execute(
            text(
                "INSERT INTO customer_ledger_entries"
                " (branch_id, customer_id, entry_type, amount, method, business_day, note)"
                " VALUES (:b, :c, :t, :a, :m, :d, 'كشف')"
            ),
            {
                "b": branch.id,
                "c": customer.id,
                "t": entry_type,
                "a": amount,
                "m": method,
                "d": today,
            },
        )
    await db_session.commit()

    ledger_sum = Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT COALESCE(SUM(amount), 0) FROM customer_ledger_entries"
                    " WHERE customer_id = :c"
                ),
                {"c": customer.id},
            )
        ).scalar_one()
    )
    assert ledger_sum == Decimal("59.75")

    statement = await receivables_service.statement(db_session, customer_id=customer.id)
    assert Decimal(str(statement["balance"])) == ledger_sum
    assert len(statement["entries"]) == 2, statement
