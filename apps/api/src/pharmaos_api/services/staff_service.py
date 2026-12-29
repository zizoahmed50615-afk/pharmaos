"""Everything about one employee, in one read.

THE PAGE THIS SERVES answers a manager's questions about a person, not about a document: what did
they sell and when, which drawers did they open and close and did the money agree, what did they
refund, and what are they allowed to do. Every one of those is already in the database - the seller
of an invoice is `invoices.created_by`, the drawer is `cash_sessions.cashier_id`, the credit note is
`returns.created_by` - so this module is a READ over facts the product already records. It adds no
column and invents no field.

TWO SECTIONS DEPEND ON THE IAM PATCH and are absent when it is not in the tree: the effective
permission list (including DENY rows) and `can_manage`. They are read through
`services.iam.authorization_service` and `services.iam.can_manage`, which are the one definition of
"may this person do X" and "may I manage this person" - a second implementation here would be a
second answer, and the two would drift the first time either changed. Until that patch lands the
summary answers with `iam: false` and those two keys missing, rather than with a guess.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, CashSession, Invoice, Return, User, UserBranch
from pharmaos_api.services import employment_service, staff_profile_service
from pharmaos_api.services.user_service import safe_get_user_phone
from pharmaos_api.timeutil import pharmacy_today

#: How many of each document the page carries. A manager scanning a person's day needs the recent
#: ones, not every one: the totals above them are the aggregate, and a thousand-row list is a
#: report, which is a different screen with its own export.
RECENT_LIMIT = 20

#: The default window when the caller names none. Ninety days answers "what has this person been
#: doing" without pretending to be the lifetime record, and the page says the window it used.
DEFAULT_WINDOW_DAYS = 90

try:  # pragma: no cover - the branch that runs depends on which tree this is
    from pharmaos_api.services.iam import authorization_service as iam_authorization
    from pharmaos_api.services.iam import can_manage as iam_can_manage

    IAM_AVAILABLE = True
except ImportError:  # the IAM patch (834d67e5) is not in this tree
    iam_can_manage = None  # type: ignore[assignment]
    iam_authorization = None  # type: ignore[assignment]
    IAM_AVAILABLE = False


def _scoped(model: type, conditions: list, allowed: frozenset[uuid.UUID] | None) -> list:
    """The caller's conditions, plus the branch boundary when the caller has one.

    `allowed is None` is the global case (super_admin) and adds nothing; an empty set adds a
    condition that matches nothing, which is the right answer for a caller with no branches.
    """
    if allowed is None:
        return conditions
    return [*conditions, model.branch_id.in_(allowed)]


async def _person(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = (
        await session.execute(select(User).where(User.id == user_id, User.is_deleted.is_(False)))
    ).scalar_one_or_none()
    if user is None:
        # A SOFT-DELETED PERSON IS NOT READABLE. Their history stays in the documents, but the
        # page that answers "who is this and what are they allowed to do" has nothing true to say
        # about an account the pharmacy has removed.
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="User not found.")
    return user


async def in_scope(session: AsyncSession, user: User, allowed: frozenset[uuid.UUID] | None) -> None:
    """A person is readable only if they work in a branch the caller may reach.

    Refused as NOT_FOUND rather than PERMISSION_DENIED for the same reason branch_access refuses
    an out-of-scope entity that way: another branch's staff id must not be confirmed to exist. A
    caller with no branches reaches nobody; `allowed is None` is the global case (super_admin),
    which branch_access already owns.
    """
    if allowed is None:
        return
    if not allowed:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="User not found.")
    member = (
        await session.execute(
            select(UserBranch.user_id)
            .where(
                UserBranch.user_id == user.id,
                UserBranch.branch_id.in_(allowed),
                UserBranch.is_deleted.is_(False),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if member is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="User not found.")


async def person(
    session: AsyncSession, user_id: uuid.UUID, allowed: frozenset[uuid.UUID] | None = None
) -> User:
    """The person a page is about, or a refusal. Public because the employment routes need the
    same rule the summary uses: a soft-deleted account is not readable, and a 404 is the answer.
    A person outside the caller's branches is refused the same way, so the employment routes
    cannot answer "who is this" for another branch either."""
    user = await _person(session, user_id)
    await in_scope(session, user, allowed)
    return user


def window(date_from: dt.date | None, date_to: dt.date | None) -> tuple[dt.date, dt.date]:
    """The page's window, public so the timeline and analytics routes use the same default."""
    return _window(date_from, date_to)


def _window(date_from: dt.date | None, date_to: dt.date | None) -> tuple[dt.date, dt.date]:
    """The window the totals cover, and it is always explicit rather than implied by a clock.

    Defaults to the last ninety days ending today. `date_to` is inclusive: a manager asking for
    "today" means the day that is still running, and an exclusive end would answer with nothing.
    """
    today = pharmacy_today()
    end = date_to or today
    start = date_from or (end - dt.timedelta(days=DEFAULT_WINDOW_DAYS - 1))
    if start > end:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"date_from ({start}) is after date_to ({end}).",
        )
    return start, end


async def _branches(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, object]]:
    rows = (
        await session.execute(
            select(Branch.id, Branch.name)
            .join(UserBranch, UserBranch.branch_id == Branch.id)
            .where(
                UserBranch.user_id == user_id,
                UserBranch.is_deleted.is_(False),
                Branch.is_deleted.is_(False),
            )
            .order_by(Branch.name)
        )
    ).all()
    return [{"id": str(row.id), "name": row.name} for row in rows]


async def _sales(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    start: dt.date,
    end: dt.date,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, object]:
    """What they sold, what it came to, and the average invoice.

    THE AVERAGE IS AVERAGE INVOICE VALUE, not a basket: total sales value divided by the number of
    invoices in the window. It is labelled that way on the page because a manager reading "average
    basket" would be reading a different number (value per customer transaction) that nobody has
    asked for and this query does not compute.
    """
    total, count = (
        await session.execute(
            select(func.coalesce(func.sum(Invoice.total), 0), func.count(Invoice.id)).where(
                *_scoped(
                    Invoice,
                    [
                        Invoice.created_by == user_id,
                        Invoice.is_deleted.is_(False),
                        Invoice.business_day >= start,
                        Invoice.business_day <= end,
                    ],
                    allowed,
                )
            )
        )
    ).one()

    recent = (
        await session.execute(
            select(
                Invoice.id,
                Invoice.invoice_number,
                Invoice.business_day,
                Invoice.total,
                Invoice.payment_method,
                Invoice.status,
            )
            .where(
                *_scoped(
                    Invoice,
                    [
                        Invoice.created_by == user_id,
                        Invoice.is_deleted.is_(False),
                        Invoice.business_day >= start,
                        Invoice.business_day <= end,
                    ],
                    allowed,
                )
            )
            .order_by(Invoice.business_day.desc(), Invoice.created_at.desc(), Invoice.id.desc())
            .limit(RECENT_LIMIT)
        )
    ).all()

    # A ZERO COUNT IS NOT A DIVISION BY ZERO. A person who sold nothing has no average, and the
    # page must say that rather than print 0.00 as though it were measured.
    average = (total / count) if count else None

    return {
        "count": int(count),
        "total": str(total),
        "average_invoice": str(round(average, 2)) if average is not None else None,
        "recent": [
            {
                "id": str(row.id),
                "invoice_number": row.invoice_number,
                "business_day": row.business_day.isoformat(),
                "total": str(row.total),
                "payment_method": row.payment_method,
                "status": row.status,
            }
            for row in recent
        ],
    }


async def _drawers(
    session: AsyncSession, *, user_id: uuid.UUID, allowed: frozenset[uuid.UUID] | None = None
) -> dict[str, object]:
    """The shifts they opened and closed, with the money as it was counted at the time.

    `discrepancy` is frozen at close (the column's own contract), so this is the figure the drawer
    reported that night - not a number recomputed now from documents that may since have changed.
    """
    rows = (
        await session.execute(
            select(
                CashSession.id,
                CashSession.business_day,
                CashSession.opened_at,
                CashSession.closed_at,
                CashSession.opening_float,
                CashSession.expected_cash,
                CashSession.counted_cash,
                CashSession.discrepancy,
                CashSession.status,
            )
            .where(
                *_scoped(
                    CashSession,
                    [CashSession.cashier_id == user_id, CashSession.is_deleted.is_(False)],
                    allowed,
                )
            )
            .order_by(CashSession.opened_at.desc(), CashSession.id.desc())
            .limit(RECENT_LIMIT)
        )
    ).all()

    differences = [row.discrepancy for row in rows if row.discrepancy is not None]
    return {
        "count": len(rows),
        "open_now": any(row.status == "open" for row in rows),
        # The sum of the recorded differences, so a manager sees the pattern rather than adding
        # twenty numbers by eye. Null when no session has been closed yet: no data is not zero.
        "total_difference": str(sum(differences)) if differences else None,
        "sessions": [
            {
                "id": str(row.id),
                "business_day": row.business_day.isoformat(),
                "opened_at": row.opened_at.isoformat(),
                "closed_at": row.closed_at.isoformat() if row.closed_at else None,
                "opening_float": str(row.opening_float),
                "expected_cash": str(row.expected_cash) if row.expected_cash is not None else None,
                "counted_cash": str(row.counted_cash) if row.counted_cash is not None else None,
                "difference": str(row.discrepancy) if row.discrepancy is not None else None,
                "status": row.status,
            }
            for row in rows
        ],
    }


async def _returns(
    session: AsyncSession, *, user_id: uuid.UUID, start: dt.date, end: dt.date
) -> dict[str, object]:
    rows = (
        await session.execute(
            select(
                Return.id,
                Return.return_number,
                Return.business_day,
                Return.total,
                Return.reason,
            )
            .where(
                Return.created_by == user_id,
                Return.is_deleted.is_(False),
                Return.business_day >= start,
                Return.business_day <= end,
            )
            .order_by(Return.business_day.desc())
            .limit(RECENT_LIMIT)
        )
    ).all()
    total = sum((row.total for row in rows), start=0)
    return {
        "count": len(rows),
        "total": str(total),
        "recent": [
            {
                "id": str(row.id),
                "return_number": row.return_number,
                "business_day": row.business_day.isoformat(),
                "total": str(row.total),
                "reason": row.reason,
            }
            for row in rows
        ],
    }


async def _permissions(session: AsyncSession, user: User) -> list[dict[str, object]] | None:
    """What this person effectively holds, including what is denied and why.

    `None` means the IAM backbone is not in this tree. It is deliberately not an empty list: "no
    permissions" and "cannot answer yet" are different statements, and a page that renders the
    first when it means the second tells a manager a person can do nothing.
    """
    if not IAM_AVAILABLE:
        return None
    items = await iam_authorization.get_effective_permissions(session, user)
    return [
        {
            "code": item.code,
            "granted": item.granted,
            "source": item.source,
            "role_granted": item.role_granted,
            "effect": item.effect,
            "expires_at": item.expires_at.isoformat() if item.expires_at else None,
            "risk_level": item.risk_level,
            "requires_step_up": item.requires_step_up,
            "scope": item.scope,
        }
        for item in items
    ]


async def summary(
    session: AsyncSession,
    *,
    actor: User,
    user_id: uuid.UUID,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, object]:
    """One person, everything the page shows, in one round trip."""
    user = await _person(session, user_id)
    await in_scope(session, user, allowed)
    start, end = _window(date_from, date_to)

    can_manage = None
    if IAM_AVAILABLE:
        can_manage = await iam_can_manage(session, actor, user)

    employment = await employment_service.get(session, user.id)
    return {
        "profile": {
            "id": str(user.id),
            "username": user.username,
            "full_name": user.full_name,
            "phone": safe_get_user_phone(user),
            "role": user.role.code if user.role is not None else None,
            "role_name": user.role.name_ar if user.role is not None else None,
            "is_active": user.is_active,
            "created_at": user.created_at.isoformat(),
            "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
            "branches": await _branches(session, user.id),
        },
        # The job record (20261223000400), separate from the account: hire date, job title,
        # status, and the history of how the status got here.
        "employment": employment,
        # The six sections of the enterprise employee page (specification §4B), each read from the
        # column that records it. `timeline` is its own paged endpoint because it is unbounded.
        "overview": await staff_profile_service.overview(
            session, user_id=user.id, employment=employment, allowed=allowed
        ),
        "sales_history": await staff_profile_service.sales_history(
            session, user_id=user.id, start=start, end=end, allowed=allowed
        ),
        "financial_activity": await staff_profile_service.financial_activity(
            session, user_id=user.id, start=start, end=end, allowed=allowed
        ),
        "returns_and_cancellations": await staff_profile_service.returns_and_cancellations(
            session, user_id=user.id, start=start, end=end, allowed=allowed
        ),
        "analytics": await staff_profile_service.analytics(
            session, user_id=user.id, start=start, end=end, allowed=allowed
        ),
        "sessions": await staff_profile_service.sessions(session, user_id=user.id, allowed=allowed),
        "window": {"date_from": start.isoformat(), "date_to": end.isoformat()},
        "sales": await _sales(session, user_id=user.id, start=start, end=end, allowed=allowed),
        "drawers": await _drawers(session, user_id=user.id, allowed=allowed),
        "returns": await _returns(session, user_id=user.id, start=start, end=end),
        "permissions": await _permissions(session, user),
        "management": {"can_manage": can_manage},
        "iam": IAM_AVAILABLE,
    }
