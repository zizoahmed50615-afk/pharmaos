"""The period lock (plan ٥.٣): one branch, one calendar month, signed or not.

THE GAP THIS FILLS. `cashier_service.document_day_is_closed` answers "was this DAY counted and
announced?" - a drawer closes every night. Nothing answered the larger question: "was this MONTH
reported?" A month whose P&L has been read and filed is a number somebody relied on, and a row
dated into it afterwards changes that number with no document saying it did.

WHAT THIS SERVICE OWNS, and what it deliberately does not:

* `close_period` signs a month. It refuses while a drawer of that month is still open, because a
  month cannot be signed while a shift in it is still counting.
* `reopen_period` makes a signed month writable again, and requires a reason. The database refuses
  a reopen with no reason; this refuses it earlier with a sentence a person can act on.
* `period_is_closed` is the question the EXPENSE write path asks before it dates a row, and
  the only one that asks it today. The other documents a person can date - a sale, a
  purchase, a supplier payment, a drawer movement - are dated by the day rule (3.7) and by
  `pharmacy_today()` in their own services, and the ledger (part 11, M5) extends this same
  table to them. Until it does, this lock covers the document 5.3 names. The sentence here
  says that much and no more, because a docstring that claims a guard the tree does not have
  is the defect this whole row exists to remove.
* `unclosed_past_periods` is the answer to "is this lock decoration?" - it names every ended month
  that holds expenses and was never signed. A lock nobody uses is invisible; this makes it visible.

The ledger (part ١١, M5) extends this same table to every document. This module locks the one
document 5.3 names - the expense - and the reversal path is left alone on purpose: a reversal is
the correcting entry, it carries the original's own date, and the database's trigger recognises it
by `reverses_expense_id`.
"""

import calendar
import datetime as dt
import uuid
from typing import TypedDict

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import AccountingPeriod, User
from pharmaos_api.services import audit_service


def month_span(day: dt.date) -> tuple[dt.date, dt.date]:
    """The calendar month `day` falls in, first and last day."""
    start = day.replace(day=1)
    last = calendar.monthrange(start.year, start.month)[1]
    return start, start.replace(day=last)


async def period_for(
    session: AsyncSession, *, branch_id: uuid.UUID, day: dt.date
) -> AccountingPeriod | None:
    start, _ = month_span(day)
    return (
        await session.execute(
            select(AccountingPeriod).where(
                AccountingPeriod.branch_id == branch_id,
                AccountingPeriod.period_start == start,
            )
        )
    ).scalar_one_or_none()


async def period_is_closed(session: AsyncSession, *, branch_id: uuid.UUID, day: dt.date) -> bool:
    """Was the month containing `day` signed? One query, and no row means open."""
    start, _ = month_span(day)
    status = (
        await session.execute(
            select(AccountingPeriod.status).where(
                AccountingPeriod.branch_id == branch_id,
                AccountingPeriod.period_start == start,
            )
        )
    ).scalar_one_or_none()
    return status == "closed"


async def close_period(
    session: AsyncSession, *, actor: User, branch_id: uuid.UUID, day: dt.date
) -> AccountingPeriod:
    """Sign the month containing `day` for one branch.

    Refuses while a drawer of that month is still open: a month cannot be reported while a shift
    inside it is still counting, and closing it anyway would announce a total that is about to
    change.
    """
    start, end = month_span(day)
    open_drawers = (
        await session.execute(
            text(
                "SELECT count(*) FROM cash_sessions"
                " WHERE branch_id = :b AND status = 'open'"
                "   AND business_day BETWEEN :s AND :e"
            ),
            {"b": branch_id, "s": start, "e": end},
        )
    ).scalar_one()
    if open_drawers:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                f"{start:%Y-%m} still has {open_drawers} open drawer(s). A month is signed after "
                "its drawers are counted: close the shift, then close the month."
            ),
        )

    period = await period_for(session, branch_id=branch_id, day=day)
    if period is None:
        period = AccountingPeriod(
            branch_id=branch_id,
            period_start=start,
            period_end=end,
            status="open",
            created_by=actor.id,
            updated_by=actor.id,
        )
        session.add(period)
        await session.flush()

    if period.status == "closed":
        return period

    period.status = "closed"
    period.closed_at = dt.datetime.now(dt.UTC)
    period.closed_by = actor.id
    period.updated_by = actor.id
    await session.flush()
    # THE ACT, IN THE TRAIL, not only the state of the row. The period row says a month is closed
    # and who signed it; the audit line says when the act happened and is read by the same trail as
    # every other money decision. A period row is a record of a period, not of the act.
    await audit_service.record(
        session,
        AuditAction.PERIOD_CLOSED,
        actor=actor,
        branch_id=branch_id,
        entity_type="accounting_period",
        entity_id=period.id,
        metadata={
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "closed_at": period.closed_at.isoformat(),
        },
    )
    return period


async def reopen_period(
    session: AsyncSession, *, actor: User, period: AccountingPeriod, reason: str
) -> AccountingPeriod:
    """Make a signed month writable again, with the reason on the record.

    The alternative - a flag an administrator can flip - is a month that was reported becoming
    writable with nobody's name on the decision. The reason is the document for that decision.
    """
    if period.status != "closed":
        raise ApiError(ErrorCode.VALIDATION_FAILED, 409, message="That period is not closed.")
    if len(reason.strip()) < 5:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "Reopening a closed month needs a reason of at least five characters: it is the "
                "only record of why a figure that was reported became writable again."
            ),
        )
    period.status = "open"
    period.reopened_at = dt.datetime.now(dt.UTC)
    period.reopened_by = actor.id
    period.reopen_reason = reason.strip()[:500]
    period.updated_by = actor.id
    await session.flush()
    # A reopen is the decision that a figure somebody reported may change again, and the reason is
    # the document for it. It belongs in the trail beside every other money decision.
    await audit_service.record(
        session,
        AuditAction.PERIOD_REOPENED,
        actor=actor,
        branch_id=period.branch_id,
        entity_type="accounting_period",
        entity_id=period.id,
        metadata={
            "period_start": period.period_start.isoformat(),
            "period_end": period.period_end.isoformat(),
            "reopen_reason": period.reopen_reason,
        },
    )
    return period


class UnclosedPeriod(TypedDict):
    """One ended month that holds expenses and was never signed.

    Typed rather than `dict[str, object]` because the caller does arithmetic on `expenses`, and an
    `object` there is a type checker's way of saying the reader cannot know what it holds.
    """

    period_start: dt.date
    period_end: dt.date
    expenses: int


async def unclosed_past_periods(
    session: AsyncSession, *, branch_id: uuid.UUID, today: dt.date
) -> list[UnclosedPeriod]:
    """Every ended month that holds expenses and was never signed.

    The answer to "is this lock decoration?". Open-by-default is the right default - an automatic
    close would refuse the owner's own backlog and declare a month reported that nobody read - but
    only if the months nobody signed are visible. On the day a pharmacy first opens the period
    screen it sees every month it traded and never signed, which is the true state.
    """
    current_start, _ = month_span(today)
    rows = (
        await session.execute(
            text("""
                SELECT date_trunc('month', e.expense_date)::date AS month_start,
                       count(*) AS rows_held
                  FROM expenses e
                 WHERE e.branch_id = :b
                   AND e.expense_date < :current
                 GROUP BY 1
                 ORDER BY 1
                """),
            {"b": branch_id, "current": current_start},
        )
    ).all()
    if not rows:
        return []

    signed = set(
        (
            await session.execute(
                select(AccountingPeriod.period_start).where(
                    AccountingPeriod.branch_id == branch_id,
                    AccountingPeriod.status == "closed",
                )
            )
        )
        .scalars()
        .all()
    )
    unclosed: list[UnclosedPeriod] = []
    for month_start, rows_held in rows:
        if month_start in signed:
            continue
        _, month_end = month_span(month_start)
        unclosed.append(
            {
                "period_start": month_start,
                "period_end": month_end,
                "expenses": int(rows_held),
            }
        )
    return unclosed


async def count_closed_periods(session: AsyncSession, *, branch_id: uuid.UUID) -> int:
    """How many months this branch has signed. Used by the screen and by the gate's report."""
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(AccountingPeriod)
                .where(
                    AccountingPeriod.branch_id == branch_id,
                    AccountingPeriod.status == "closed",
                )
            )
        ).scalar_one()
    )
