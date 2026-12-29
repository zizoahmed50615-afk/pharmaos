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


async def _close_the_drawer(
    db_session: AsyncSession, actor: User, branch: Branch
) -> CashSession:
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
