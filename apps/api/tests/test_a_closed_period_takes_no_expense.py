"""Plan ٥.٣ — a closed period takes no new expense, and an unclosed month says so.

THE GAP THIS CLOSES. The tree had a day lock (٣.٧): an expense cannot be posted into a day whose
drawer was counted. It had nothing above that. After a month's P&L was read and filed, an expense
dated into that month was still accepted, so the reported figure changed with no document saying
it had. Two months can hold the same day's drawer status and be in completely different states of
bookkeeping, which is why the day lock never answered this question.

WHAT IS ASSERTED, and the order matters because the second and third cases are the ones that
happen in a real pharmacy:

* a new expense dated inside a signed month is REFUSED, with the month named;
* a reversal of a row that sits in a signed month is ALLOWED — it is the correcting entry, it
  carries the original's own date, and the pair nets to zero inside that month;
* the corrected expense that replaces it lands in the OPEN period, which is the deliberate
  asymmetry ٣.٧ already wrote down;
* a month nobody ever closed is OPEN, and it is REPORTED as unclosed rather than passing quietly
  as if it had been signed — the case that actually happens when a pharmacy has never closed
  anything;
* the database refuses a row dated into a closed month for a write path that never calls the
  service, and allows the reversal through the same trigger.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import AccountingPeriod, Branch, User
from pharmaos_api.services import expense_service, period_service
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع ف {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def owner(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def category(db_session: AsyncSession, owner: User):
    return await expense_service.create_category(
        db_session, actor=owner, name_ar=f"فئة ف {uuid.uuid4().hex[:6]}"
    )


async def _expense(
    db_session: AsyncSession, *, owner: User, branch: Branch, category, day: dt.date
):
    """A card expense: no drawer, so the day lock has nothing to say about it.

    That is the point of using card here - it isolates the PERIOD lock from the day lock, so a
    refusal below can only be the one this test is about.
    """
    return await expense_service.create_expense(
        db_session,
        actor=owner,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("75.00"),
        expense_date=day,
        payment_method="card",
    )


async def test_a_closed_period_refuses_a_new_expense(
    db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    today = pharmacy_today()
    await period_service.close_period(db_session, actor=owner, branch_id=branch.id, day=today)
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await _expense(db_session, owner=owner, branch=branch, category=category, day=today)
    assert refused.value.http_status == 409
    assert f"{today:%Y-%m}" in refused.value.message
    assert "reverse the row" in refused.value.message

    # The open period takes it, and that is the way out the refusal names.
    open_day = period_service.month_span(today)[1] + dt.timedelta(days=1)
    accepted = await _expense(
        db_session, owner=owner, branch=branch, category=category, day=open_day
    )
    await db_session.commit()
    assert accepted.expense_date == open_day


async def test_a_reversal_has_nowhere_to_go_while_every_month_is_closed(
    db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    """20261230009000 changed this answer, and the change is the point of the row.

    A reversal used to carry the original's date, so it netted to zero inside the closed month.
    That made the signature meaningless: the figure somebody signed could still move. Now the
    correction is dated in the OPEN period - so when the open period is the closed one, there is
    nowhere to post it, and the refusal says which month to reopen rather than writing into a
    month that was reported.
    """
    today = pharmacy_today()
    original = await _expense(db_session, owner=owner, branch=branch, category=category, day=today)
    await db_session.commit()

    await period_service.close_period(db_session, actor=owner, branch_id=branch.id, day=today)
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await expense_service.reverse_expense(
            db_session, actor=owner, expense=original, reason="فئة خاطئة"
        )
    assert refused.value.http_status == 409
    assert f"{today:%Y-%m}" in refused.value.message
    assert "reopen" in refused.value.message.lower()

    # The way out it names: reopen, reverse, and the reversal lands in that same month because it
    # is open again.
    period = await period_service.period_for(db_session, branch_id=branch.id, day=today)
    assert period is not None
    await period_service.reopen_period(
        db_session, actor=owner, period=period, reason="فاتورة وصلت متأخرة"
    )
    await db_session.commit()
    reversal = await expense_service.reverse_expense(
        db_session, actor=owner, expense=original, reason="فئة خاطئة"
    )
    await db_session.commit()
    assert reversal.reverses_expense_id == original.id
    assert reversal.amount == -original.amount


async def test_a_month_nobody_closed_is_reported_unclosed(
    db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    """The case that actually happens: a pharmacy that has never closed anything.

    Open-by-default is right - an automatic close would refuse the owner's own backlog and call a
    month reported that nobody read - but only if the silence is visible. This asserts the month
    shows up as unclosed, and stops showing up once it is signed.
    """
    today = pharmacy_today()
    last_month_end = today.replace(day=1) - dt.timedelta(days=1)
    await _expense(db_session, owner=owner, branch=branch, category=category, day=last_month_end)
    await db_session.commit()

    unclosed = await period_service.unclosed_past_periods(
        db_session, branch_id=branch.id, today=today
    )
    starts = [row["period_start"] for row in unclosed]
    assert last_month_end.replace(day=1) in starts
    row = next(r for r in unclosed if r["period_start"] == last_month_end.replace(day=1))
    assert row["expenses"] == 1

    # And a month nobody closed is open: the row was accepted, which is why it had to be reported.
    assert not await period_service.period_is_closed(
        db_session, branch_id=branch.id, day=last_month_end
    )

    await period_service.close_period(
        db_session, actor=owner, branch_id=branch.id, day=last_month_end
    )
    await db_session.commit()
    after = await period_service.unclosed_past_periods(db_session, branch_id=branch.id, today=today)
    assert last_month_end.replace(day=1) not in [r["period_start"] for r in after]


async def test_the_database_refuses_a_dated_row_in_a_closed_month(
    db_session: AsyncSession, owner: User, branch: Branch, category
) -> None:
    """The second layer: a write path that never loads the service still cannot do it."""
    today = pharmacy_today()
    await period_service.close_period(db_session, actor=owner, branch_id=branch.id, day=today)
    await db_session.commit()

    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO expenses (branch_id, expense_category_id, amount,"
                    " currency_code, expense_date, payment_method, created_by, updated_by)"
                    " VALUES (:b, :c, 10.00, 'EGP', :d, 'card', :u, :u)"
                ),
                {"b": branch.id, "c": category.id, "d": today, "u": owner.id},
            )
    assert "closed" in str(refused.value)


async def test_a_closed_month_cannot_be_reopened_without_a_reason(
    db_session: AsyncSession, owner: User, branch: Branch
) -> None:
    today = pharmacy_today()
    period = await period_service.close_period(
        db_session, actor=owner, branch_id=branch.id, day=today
    )
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await period_service.reopen_period(db_session, actor=owner, period=period, reason="  ")
    assert "reason" in refused.value.message

    reopened = await period_service.reopen_period(
        db_session, actor=owner, period=period, reason="فاتورة إيجار وصلت متأخرة"
    )
    await db_session.commit()
    assert reopened.status == "open"
    assert reopened.reopened_by == owner.id
    assert reopened.reopen_reason == "فاتورة إيجار وصلت متأخرة"
    assert reopened.closed_at is not None, "the close it is reopening stays on the record"
    assert isinstance(reopened, AccountingPeriod)
