"""Plan ٣.٧ — the period lock on the expense.

The audit half was already done (20261226000600 + the expense audit entries): an expense is
reversed, never edited or deleted, and both rows are named in the trail. What was missing is the
PERIOD LOCK: a day whose drawers have been counted and closed has totals somebody has read, and
nothing stopped a new expense from being posted into it or a correction from rewriting it.

WHAT IS ASSERTED HERE:

* a closed day takes no new expense, and a correction of an expense that sits in one is refused
  until it is dated in the open period (the reversal pair is the ledger's own way of correcting);
* deleting a closed-day expense leaves the closed drawer's frozen figures exactly as they were;
* the audit lines stand: `expense.deleted` and `expense.corrected`, each naming the money;
* the day's Z report names the reversals written after its close, so its expense line does not
  move without something to read.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, CashSession, Expense, User
from pharmaos_api.models.audit import AuditLog
from pharmaos_api.services import cashier_service, expense_service
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع م {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def category(db_session: AsyncSession, actor: User):  # type: ignore[no-untyped-def]
    return await expense_service.create_category(
        db_session, actor=actor, name_ar=f"فئة {uuid.uuid4().hex[:6]}"
    )


async def _cash_expense(
    db_session: AsyncSession, actor: User, branch: Branch, category, amount: str  # type: ignore[no-untyped-def]
) -> Expense:
    expense = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal(amount),
        expense_date=pharmacy_today(),
        description="كهربا",
        payment_method="cash",
    )
    await db_session.commit()
    return expense


async def _close_the_drawer(db_session: AsyncSession, actor: User, branch: Branch) -> CashSession:
    session = await cashier_service.get_open_session(
        db_session, branch_id=branch.id, cashier_id=actor.id
    )
    assert session is not None
    summary = await cashier_service.session_summary(db_session, session)
    await cashier_service.close_session(
        db_session,
        actor=actor,
        cash_session=session,
        counted_cash=Decimal(str(summary["expected_cash"])),
    )
    await db_session.commit()
    return session


async def _audit_rows(
    db_session: AsyncSession, action: str, entity_id: uuid.UUID
) -> list[AuditLog]:
    return list(
        (
            await db_session.execute(
                select(AuditLog)
                .where(AuditLog.action == action, AuditLog.entity_id == entity_id)
                .order_by(AuditLog.created_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def test_a_closed_day_takes_no_new_expense(
    db_session: AsyncSession, actor: User, branch: Branch, category  # type: ignore[no-untyped-def]
) -> None:
    await open_drawer(db_session, actor, branch.id)
    await _close_the_drawer(db_session, actor, branch)

    with pytest.raises(ApiError) as refused:
        await expense_service.create_expense(
            db_session,
            actor=actor,
            branch_id=branch.id,
            expense_category_id=category.id,
            amount=Decimal("75.00"),
            expense_date=pharmacy_today(),
            payment_method="card",
        )
    assert refused.value.http_status == 409
    assert "closed" in str(refused.value.message)


async def test_deleting_a_closed_day_expense_leaves_the_drawer_frozen(
    db_session: AsyncSession, actor: User, branch: Branch, category  # type: ignore[no-untyped-def]
) -> None:
    await open_drawer(db_session, actor, branch.id, opening_float=Decimal("500.00"))
    expense = await _cash_expense(db_session, actor, branch, category, "100.00")
    closed = await _close_the_drawer(db_session, actor, branch)
    frozen = (
        closed.expected_cash,
        closed.counted_cash,
        closed.discrepancy,
        dict(closed.z_document or {}),
    )

    reversal = await expense_service.delete_expense(
        db_session, actor=actor, expense=expense, reason="اتسجلت مرتين"
    )
    await db_session.commit()

    # The reversal is a row that names what it reverses, on the same day and drawer.
    assert reversal.reverses_expense_id == expense.id
    assert reversal.amount == -expense.amount
    assert reversal.expense_date == expense.expense_date
    assert reversal.cash_session_id == expense.cash_session_id

    # The closed drawer is a record: its frozen figures did not move.
    refreshed = (
        await db_session.execute(select(CashSession).where(CashSession.id == closed.id))
    ).scalar_one()
    await db_session.refresh(refreshed)
    assert (
        refreshed.expected_cash,
        refreshed.counted_cash,
        refreshed.discrepancy,
        dict(refreshed.z_document or {}),
    ) == frozen

    # The trail stands: the deletion names the money and the reversal.
    deleted_rows = await _audit_rows(db_session, AuditAction.EXPENSE_DELETED, expense.id)
    assert len(deleted_rows) == 1
    assert deleted_rows[0].metadata_["amount"] == "100.00"
    assert deleted_rows[0].metadata_["reversal_id"] == str(reversal.id)

    # The day's Z names the reversal instead of quietly reading smaller.
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert Decimal(str(z["total_expenses"])) == Decimal("0.00")
    assert z["expenses_reversed_after_close"]["count"] == 1
    assert Decimal(str(z["expenses_reversed_after_close"]["total"])) == Decimal("-100.00")


async def test_a_correction_of_a_closed_day_expense_posts_in_the_open_period(
    db_session: AsyncSession, actor: User, branch: Branch, category  # type: ignore[no-untyped-def]
) -> None:
    """A past day can only be closed by having had a drawer: this one did, and it was counted.

    The drawer is opened under yesterday's date (the one clock a device uses), the expense is
    booked while that day is still open, and then the drawer is counted and closed. From that
    moment yesterday's expense total is a number somebody has read.
    """
    branch_id = branch.id
    yesterday = pharmacy_today() - dt.timedelta(days=1)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cashier_service, "pharmacy_today", lambda: yesterday)
        session = await cashier_service.open_session(
            db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("500.00")
        )
        await db_session.commit()

    expense = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("100.00"),
        expense_date=yesterday,
        description="كهربا",
        payment_method="cash",
    )
    await db_session.commit()
    summary = await cashier_service.session_summary(db_session, session)
    await cashier_service.close_session(
        db_session,
        actor=actor,
        cash_session=session,
        counted_cash=Decimal(str(summary["expected_cash"])),
    )
    await db_session.commit()

    expense_id = expense.id

    # Without a date in the open period the correction is refused, and nothing is written.
    with pytest.raises(ApiError) as refused:
        await expense_service.update_expense(
            db_session, actor=actor, expense=expense, changes={"amount": Decimal("150.00")}
        )
    assert refused.value.http_status == 409
    # Nothing was written: the refusal lands before the reversal, so there is no orphan entry.
    still_one = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM expenses WHERE branch_id = :b"), {"b": branch_id}
        )
    ).scalar_one()
    assert int(still_one) == 1, "a refused correction left a reversal behind"

    # Dated in the open period, the correction is the reversing pair, and the trail names both.
    await open_drawer(db_session, actor, branch_id, opening_float=Decimal("500.00"))
    expense = (
        await db_session.execute(select(Expense).where(Expense.id == expense_id))
    ).scalar_one()
    corrected = await expense_service.update_expense(
        db_session,
        actor=actor,
        expense=expense,
        changes={"amount": Decimal("150.00"), "expense_date": pharmacy_today()},
    )
    await db_session.commit()
    assert corrected.expense_date == pharmacy_today()
    assert corrected.amount == Decimal("150.00")
    corrected_rows = await _audit_rows(db_session, AuditAction.EXPENSE_CORRECTED, expense_id)
    assert len(corrected_rows) == 1
    assert corrected_rows[0].metadata_["amount_before"] == "100.00"
    assert corrected_rows[0].metadata_["amount_after"] == "150.00"
    assert corrected_rows[0].metadata_["corrected_expense_id"] == str(corrected.id)


# --- the database half, and the pair it completes ---------------------------------------------


async def test_the_database_refuses_a_closed_day_the_way_it_refuses_a_closed_month(
    db_session: AsyncSession, actor: User, branch: Branch, category
) -> None:  # type: ignore[no-untyped-def]
    """Written STRAIGHT TO THE TABLE, with no service in the path.

    THE DEFECT THIS WAS WRITTEN FROM, measured 30 Dec 2026: the month rule was doubled -
    service plus `trg_expenses_respect_the_closed_period` - and the day rule was service
    only, so a write path that never loaded `expense_service` could date an expense into a
    day whose drawer was counted and whose totals were reported, while the same row inside a
    signed month was refused by the database. The argument for doubling one applies to the
    other verbatim; the migration beside this test says so.

    Three outcomes, because a guard proved only from the refusing side is a guard that might refuse
    everything: refused on a closed day, ACCEPTED on an open one, and ACCEPTED for a reversal on a
    closed day - the exemption is part of the rule, not an accident of the test.
    """
    # TODAY, because a drawer opens on the pharmacy's today. The order matters and it is the whole
    # point: the original expense is written while the drawer is OPEN, then the drawer is
    # counted and
    # closed, and only then is the closed day asked to take a row it did not have.
    day = pharmacy_today()
    session = await open_drawer(db_session, actor, branch.id, opening_float=Decimal("100.00"))

    def insert(
        date: dt.date,
        *,
        amount: str,
        reversal_of: uuid.UUID | None = None,
        cash_session_id: uuid.UUID | None = None,
    ) -> str:
        return (
            "INSERT INTO expenses"
            " (branch_id, expense_category_id, amount, currency_code, expense_date,"
            "  payment_method, created_by, reverses_expense_id, cash_session_id, reversal_reason)"
            " VALUES (:b, :c, CAST(:a AS NUMERIC), 'EGP', :d, 'cash', :u,"
            "         CAST(:r AS uuid), CAST(:s AS uuid),"
            "         CASE WHEN CAST(:r AS uuid) IS NULL THEN NULL"
            " ELSE 'corrected for the test' END)"
        )

    params = {"b": branch.id, "c": category.id, "u": actor.id}

    # THE ORIGINAL, WRITTEN BEFORE THE CLOSE. A guard that also refused this would be refusing a row
    # that was legitimately there, so the ordering is part of what the test proves.
    await db_session.execute(
        text(insert(day, amount="10.00")).bindparams(
            **params, d=day, r=None, s=session.id, a="10.00"
        )
    )
    await db_session.commit()
    original = (
        await db_session.execute(
            text(
                "SELECT id FROM expenses WHERE branch_id = :b AND expense_date = :d"
                " AND reverses_expense_id IS NULL"
            ).bindparams(b=branch.id, d=day)
        )
    ).scalar_one()

    # The 10.00 expense left the drawer, so the count that closes it is 90.00: the drawer equation
    # the close itself enforces, not a number chosen to make the test pass.
    await cashier_service.close_session(
        db_session,
        actor=actor,
        cash_session=session,
        counted_cash=Decimal("90.00"),
    )
    await db_session.commit()

    # 1) A CLOSED DAY REFUSES A NEW ROW. Inside a savepoint, because a failed statement poisons the
    #    transaction it ran in and this test has two more writes to make.
    savepoint = await db_session.begin_nested()
    with pytest.raises(DBAPIError) as closed_day:
        await db_session.execute(
            text(insert(day, amount="10.00")).bindparams(
                **params, d=day, r=None, s=session.id, a="10.00"
            )
        )
    assert "is closed" in str(closed_day.value), closed_day.value
    await savepoint.rollback()

    # 2) THE REVERSAL IS EXEMPT ON THAT SAME CLOSED DAY - it carries the original's own
    #    date, branch, currency, category, method and drawer on purpose, and it is the only
    #    row a closed day accepts.
    await db_session.execute(
        text(insert(day, amount="-10.00", reversal_of=original)).bindparams(
            **params, d=day, r=original, s=session.id, a="-10.00"
        )
    )
    await db_session.commit()
    reversals = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM expenses"
                " WHERE branch_id = :b AND expense_date = :d AND reverses_expense_id IS NOT NULL"
            ).bindparams(b=branch.id, d=day)
        )
    ).scalar_one()
    assert int(reversals) == 1, reversals

    # 3) AN OPEN DAY STILL ACCEPTS - the same statement, one date later, with no drawer at all.
    #    Without this the guard could be refusing every insert and the test would pass on (1) alone.
    open_day = day + dt.timedelta(days=1)
    await db_session.execute(
        text(insert(open_day, amount="10.00")).bindparams(
            **params, d=open_day, r=None, s=None, a="10.00"
        )
    )
    await db_session.commit()
    landed = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM expenses WHERE branch_id = :b AND expense_date = :d"
            ).bindparams(b=branch.id, d=open_day)
        )
    ).scalar_one()
    assert int(landed) == 1, landed
