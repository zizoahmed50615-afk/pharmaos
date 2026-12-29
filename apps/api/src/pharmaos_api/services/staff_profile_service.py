"""The employee page: every section one manager reads about one person.

WHY THIS IS A SEPARATE MODULE. `staff_service.summary` was written when the page was three sections
over documents the product already recorded. The enterprise phase adds six, and a single function
that grows to nine sections is a function nobody can review. The rule the existing module set —
read facts, invent none — carries over unchanged; what is new is the shape of the answer.

FOUR ROLES, NEVER ONE FIELD (specification §4.3). The person who CREATED an operation, the person
who PERFORMED it, the person who APPROVED it and the person who RECEIVED the money are different
people, and the tree already keeps them apart: `invoices.created_by` is the seller,
`payments.created_by` is whoever took the tender, `returns.approved_by` /
`invoice_cancellations.approved_by` / `discount_approvals.approved_by` are the approvers. This
module reads each of those columns for its own section rather than collapsing them into "the
employee's activity", because a cashier who took the money for a pharmacist's sale did the work and
did not make the sale.

MONEY IS A STRING WITH A CURRENCY OR IT IS NOT SHOWN. Every amount here is formatted from the
column's own two decimals and carries the branch's currency code. A figure without a unit is the
defect this product has paid for twice.

THE FAIRNESS CAVEAT IS PART OF THE NUMBERS, not a footnote (owner's rule in §4.6: sales total alone
is not a fair measure). `analytics.comparison` carries what the figures were earned in — shifts,
days worked, the branches, the window — and `comparison_note` says in one sentence what comparing
two people on this page does and does not mean. It is returned with the totals, so a screen that
renders the ranking cannot render it without having the sentence in hand.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.money import to_piastre

#: How many rows a list section carries. The totals above them are the aggregate; a thousand-row
#: list is a report with an export, not a page.
RECENT_LIMIT = 20
#: Top products by revenue in the analytics section.
TOP_PRODUCTS = 5

_PERIODS = {"day", "week", "month"}


def _allowed(allowed: frozenset[uuid.UUID] | None) -> list[uuid.UUID] | None:
    """The caller's branches as the array the SQL compares against, or None for no boundary.

    None is not "no rows": it is the owner, who holds every branch. Written once so no section
    invents its own spelling of the same boundary.
    """
    return sorted(allowed) if allowed is not None else None


def money(value: Any, currency: str | None) -> dict[str, Any]:
    """A figure and its unit, or an explicit absence.

    `None` for the amount means the source had nothing to sum (no rows) — which is a different
    statement from a sum of zero, and the screen has to be able to say which.
    """
    if value is None:
        return {"amount": None, "currency_code": currency}
    return {"amount": f"{Decimal(value):.2f}", "currency_code": currency}


async def overview(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    employment: dict[str, Any],
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """The top of the page: who this is, what they may do, since when, and what they have done.

    `last_activity_at` is the newest of three facts the tree keeps (a sign-in, an audited act, a
    document they wrote). Reading one of them would answer "last seen" with a lie: a pharmacist who
    never signs out but sells all day has not been idle since their last login.

    Every counter is read inside the caller's branches. An audit row with no branch is an
    account-level act (a sign-in), and it stays in `last_activity_at`: hiding it would answer
    "last seen" with a date that is wrong rather than one that is narrow.
    """
    counters = (
        await session.execute(
            text("""
                SELECT
                  (SELECT count(*) FROM invoices i
                    WHERE i.created_by = :u AND NOT i.is_deleted
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR i.branch_id = ANY(CAST(:allowed AS uuid[])))) AS invoices,
                  (SELECT count(*) FROM returns r
                    WHERE r.created_by = :u AND NOT r.is_deleted
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR r.branch_id = ANY(CAST(:allowed AS uuid[])))) AS returns,
                  (SELECT count(*) FROM invoice_cancellations c
                    WHERE c.cancelled_by = :u
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR c.branch_id = ANY(CAST(:allowed AS uuid[])))) AS cancellations,
                  (SELECT count(*) FROM cash_sessions s
                    WHERE s.cashier_id = :u AND NOT s.is_deleted
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR s.branch_id = ANY(CAST(:allowed AS uuid[])))) AS drawers,
                  (SELECT max(a.created_at) FROM audit_logs a
                    WHERE a.actor_user_id = :u
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR a.branch_id IS NULL
                           OR a.branch_id = ANY(CAST(:allowed AS uuid[])))) AS last_audit,
                  (SELECT max(i.created_at) FROM invoices i
                    WHERE i.created_by = :u AND NOT i.is_deleted
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR i.branch_id = ANY(CAST(:allowed AS uuid[])))) AS last_invoice
            """),
            {"allowed": _allowed(allowed), "u": user_id},
        )
    ).one()

    return {
        "employment": employment,
        "counters": {
            "invoices": int(counters.invoices),
            "returns": int(counters.returns),
            "cancellations": int(counters.cancellations),
            "drawers": int(counters.drawers),
        },
        "last_activity_at": _latest(counters.last_audit, counters.last_invoice),
    }


def _latest(*values: Any) -> str | None:
    present = [value for value in values if value is not None]
    if not present:
        return None
    return max(present).isoformat()


async def sales_history(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    start: dt.date,
    end: dt.date,
    limit: int = RECENT_LIMIT,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """Every sale this person made, with what a manager checks a sale for.

    `paid` is the sum of the invoice's own tender rows (reversals excluded, because a reversal is
    accounted against the payment it names), `due` is what is still owed on it, and
    `net_of_discount` is the lines' value after the concession but before tax — three different
    questions that a single `total` column cannot answer.
    """
    rows = (
        await session.execute(
            text("""
                SELECT i.id, i.invoice_number, i.business_day, i.created_at, i.status,
                       i.subtotal, i.discount_amount, i.tax_amount, i.total, i.currency_code,
                       i.payment_method, i.customer_id, ds.full_name AS customer_name,
                       (SELECT count(*) FROM invoice_items ii
                         WHERE ii.invoice_id = i.id AND NOT ii.is_deleted) AS line_count,
                       (SELECT COALESCE(sum(p.amount), 0) FROM payments p
                         WHERE p.invoice_id = i.id AND NOT p.is_deleted
                           AND p.reverses_payment_id IS NULL) AS paid,
                       (SELECT COALESCE(sum(r.total), 0) FROM returns r
                         WHERE r.original_invoice_id = i.id AND NOT r.is_deleted) AS returned,
                       EXISTS (SELECT 1 FROM invoice_cancellations ic
                                WHERE ic.invoice_id = i.id) AS cancelled
                  FROM invoices i
                  LEFT JOIN customers c ON c.id = i.customer_id
                  LEFT JOIN data_subjects ds ON ds.id = c.subject_id
                 WHERE i.created_by = :u AND NOT i.is_deleted
                   AND i.business_day >= :f AND i.business_day <= :t
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR i.branch_id = ANY(CAST(:allowed AS uuid[])))
                 ORDER BY i.created_at DESC, i.id
                 LIMIT :limit
            """),
            {
                "u": user_id,
                "f": start,
                "t": end,
                "limit": limit,
                "allowed": sorted(allowed) if allowed is not None else None,
            },
        )
    ).all()

    totals = (
        await session.execute(
            text("""
                SELECT count(*) AS n,
                       COALESCE(sum(i.total), 0) AS total,
                       COALESCE(sum(i.discount_amount), 0) AS discount
                  FROM invoices i
                 WHERE i.created_by = :u AND NOT i.is_deleted
                   AND i.business_day >= :f AND i.business_day <= :t
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR i.branch_id = ANY(CAST(:allowed AS uuid[])))
            """),
            {
                "u": user_id,
                "f": start,
                "t": end,
                "allowed": sorted(allowed) if allowed is not None else None,
            },
        )
    ).one()

    return {
        "count": int(totals.n),
        "total": str(totals.total),
        "discount_total": str(totals.discount),
        "rows": [
            {
                "id": str(row.id),
                "invoice_number": row.invoice_number,
                "business_day": row.business_day.isoformat(),
                "created_at": row.created_at.isoformat(),
                # The document's effective state: a cancellation is its own record, so the
                # invoice's own status stays 'completed' only when nobody undid it.
                "state": (
                    "cancelled"
                    if row.cancelled
                    else ("partly_returned" if row.returned else row.status)
                ),
                "customer": (
                    {"id": str(row.customer_id), "name": row.customer_name}
                    if row.customer_id
                    else None
                ),
                "line_count": int(row.line_count),
                "subtotal": str(row.subtotal),
                "discount_amount": str(row.discount_amount),
                "tax_amount": str(row.tax_amount),
                "net_of_discount": str(Decimal(row.subtotal) - Decimal(row.discount_amount)),
                "total": str(row.total),
                "paid": str(row.paid),
                "due": str(Decimal(row.total) - Decimal(row.paid)),
                "returned_total": str(row.returned),
                "payment_method": row.payment_method,
                "currency_code": row.currency_code,
            }
            for row in rows
        ],
    }


async def financial_activity(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    start: dt.date,
    end: dt.date,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """The four roles, each read from the column that actually records it.

    Each of the four is read inside the caller's branches, so a relief pharmacist's takings at
    another shop do not appear on a manager's page as this branch's money.
    """
    created = (
        await session.execute(
            text("""
                SELECT p.method, COALESCE(sum(p.amount), 0) AS amount, count(*) AS n
                  FROM payments p
                  JOIN invoices i ON i.id = p.invoice_id
                 WHERE i.created_by = :u AND NOT p.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR i.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND p.reverses_payment_id IS NULL
                   AND i.business_day >= :f AND i.business_day <= :t
                 GROUP BY p.method ORDER BY p.method
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).all()

    performed = (
        await session.execute(
            text("""
                SELECT COALESCE(sum(p.amount), 0) AS amount, count(*) AS n
                  FROM payments p
                  JOIN returns r ON r.id = p.return_id
                 WHERE r.created_by = :u AND NOT p.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR r.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND r.business_day >= :f AND r.business_day <= :t
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).one()

    received = (
        await session.execute(
            text("""
                SELECT p.method, COALESCE(sum(p.amount), 0) AS amount, count(*) AS n
                  FROM payments p
                 WHERE p.created_by = :u AND NOT p.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR p.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND p.created_at::date >= :f AND p.created_at::date <= :t
                 GROUP BY p.method ORDER BY p.method
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).all()

    collected = (
        await session.execute(
            text("""
                SELECT COALESCE(sum(-l.amount), 0) AS amount, count(*) AS n
                  FROM customer_ledger_entries l
                 WHERE l.created_by = :u AND NOT l.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR l.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND l.entry_type = 'collection'
                   AND l.business_day >= :f AND l.business_day <= :t
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).one()

    approved = (
        await session.execute(
            text("""
                SELECT
                  (SELECT count(*) FROM invoice_cancellations c
                    WHERE c.approved_by = :u
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR c.branch_id = ANY(CAST(:allowed AS uuid[])))
                      AND c.cancelled_at::date >= :f
                      AND c.cancelled_at::date <= :t) AS cancellations,
                  (SELECT COALESCE(sum(c.total), 0) FROM invoice_cancellations c
                    WHERE c.approved_by = :u
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR c.branch_id = ANY(CAST(:allowed AS uuid[])))
                      AND c.cancelled_at::date >= :f
                      AND c.cancelled_at::date <= :t) AS cancel_total,
                  (SELECT count(*) FROM returns r
                    WHERE r.approved_by = :u AND NOT r.is_deleted
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR r.branch_id = ANY(CAST(:allowed AS uuid[])))
                      AND r.business_day >= :f
                      AND r.business_day <= :t) AS returns,
                  (SELECT count(*) FROM discount_approvals d
                    WHERE d.approved_by = :u AND NOT d.is_deleted
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR d.branch_id = ANY(CAST(:allowed AS uuid[])))
                      AND d.created_at::date >= :f AND d.created_at::date <= :t) AS discounts
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).one()

    currency = (
        await session.execute(
            text(
                "SELECT currency_code FROM branches WHERE NOT is_deleted "
                "AND (CAST(:allowed AS uuid[]) IS NULL OR id = ANY(CAST(:allowed AS uuid[]))) "
                "ORDER BY name LIMIT 1"
            ),
            {"allowed": _allowed(allowed)},
        )
    ).scalar_one_or_none()

    return {
        "currency_code": currency,
        # Who made the sale and took its money, by tender.
        "created": {
            "by_method": [
                {"method": row.method, **money(row.amount, currency), "count": int(row.n)}
                for row in created
            ]
        },
        # Who paid money out: refunds on the credit notes this person wrote.
        "performed": {
            "refunds": {**money(performed.amount, currency), "count": int(performed.n)},
            "collections": {**money(collected.amount, currency), "count": int(collected.n)},
        },
        # Who took the money at the counter, whoever sold the goods.
        "received": {
            "by_method": [
                {"method": row.method, **money(row.amount, currency), "count": int(row.n)}
                for row in received
            ]
        },
        # Who authorized somebody else's act.
        "approved": {
            "cancellations": {
                "count": int(approved.cancellations),
                **money(approved.cancel_total, currency),
            },
            "returns": {"count": int(approved.returns)},
            "discounts": {"count": int(approved.discounts)},
        },
    }


async def returns_and_cancellations(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    start: dt.date,
    end: dt.date,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """What came back, what was undone, why, and who signed off on it, in the caller's branches."""
    returns = (
        await session.execute(
            text("""
                SELECT r.id, r.return_number, r.business_day, r.total, r.currency_code,
                       r.refund_method, r.reason, r.approved_by, u.username AS approved_by_username,
                       i.invoice_number,
                       (SELECT count(*) FROM return_items ri
                         WHERE ri.return_id = r.id AND NOT ri.is_deleted) AS line_count,
                       (SELECT count(*) FROM return_items ri
                         WHERE ri.return_id = r.id AND NOT ri.is_deleted
                           AND ri.condition = 'damaged') AS damaged_lines
                  FROM returns r
                  JOIN invoices i ON i.id = r.original_invoice_id
                  LEFT JOIN users u ON u.id = r.approved_by
                 WHERE r.created_by = :u AND NOT r.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR r.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND r.business_day >= :f AND r.business_day <= :t
                 ORDER BY r.created_at DESC, r.id
                 LIMIT :limit
            """),
            {
                "allowed": _allowed(allowed),
                "u": user_id,
                "f": start,
                "t": end,
                "limit": RECENT_LIMIT,
            },
        )
    ).all()

    cancellations = (
        await session.execute(
            text("""
                SELECT c.id, c.invoice_id, i.invoice_number, c.reason, c.total, c.currency_code,
                       c.cancelled_at, c.cancelled_by, c.approved_by,
                       cu.username AS cancelled_by_username, au.username AS approved_by_username
                  FROM invoice_cancellations c
                  JOIN invoices i ON i.id = c.invoice_id
                  LEFT JOIN users cu ON cu.id = c.cancelled_by
                  LEFT JOIN users au ON au.id = c.approved_by
                 WHERE (c.cancelled_by = :u OR c.approved_by = :u)
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR c.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND c.cancelled_at::date >= :f AND c.cancelled_at::date <= :t
                 ORDER BY c.cancelled_at DESC, c.id
                 LIMIT :limit
            """),
            {
                "allowed": _allowed(allowed),
                "u": user_id,
                "f": start,
                "t": end,
                "limit": RECENT_LIMIT,
            },
        )
    ).all()

    exceptional = (
        await session.execute(
            text("""
                SELECT i.id, i.invoice_number, i.business_day, i.discount_amount, i.currency_code,
                       i.manual_discount_percent, i.discount_approved_by,
                       u.username AS approved_by_username
                  FROM invoices i
                  LEFT JOIN users u ON u.id = i.discount_approved_by
                 WHERE i.created_by = :u AND NOT i.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR i.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND i.discount_amount > 0
                   AND i.business_day >= :f AND i.business_day <= :t
                 ORDER BY i.created_at DESC, i.id
                 LIMIT :limit
            """),
            {
                "allowed": _allowed(allowed),
                "u": user_id,
                "f": start,
                "t": end,
                "limit": RECENT_LIMIT,
            },
        )
    ).all()

    return {
        "returns": {
            "rows": [
                {
                    "id": str(row.id),
                    "return_number": row.return_number,
                    "business_day": row.business_day.isoformat(),
                    "invoice_number": row.invoice_number,
                    "total": str(row.total),
                    "currency_code": row.currency_code,
                    "refund_method": row.refund_method,
                    "reason": row.reason,
                    "line_count": int(row.line_count),
                    "damaged_lines": int(row.damaged_lines),
                    # NULL means the performer acted under their own sales.return: the normal
                    # case, and a different sentence from "approved by nobody".
                    "approved_by": (
                        {"id": str(row.approved_by), "username": row.approved_by_username}
                        if row.approved_by
                        else None
                    ),
                }
                for row in returns
            ]
        },
        "cancellations": {
            "rows": [
                {
                    "id": str(row.id),
                    "invoice_id": str(row.invoice_id),
                    "invoice_number": row.invoice_number,
                    "reason": row.reason,
                    "total": str(row.total),
                    "currency_code": row.currency_code,
                    "cancelled_at": row.cancelled_at.isoformat(),
                    "cancelled_by": {
                        "id": str(row.cancelled_by),
                        "username": row.cancelled_by_username,
                    },
                    "approved_by": {
                        "id": str(row.approved_by),
                        "username": row.approved_by_username,
                    },
                    # Which of the two this person was, on this row.
                    "their_role": ("performed" if row.cancelled_by == user_id else "approved"),
                }
                for row in cancellations
            ]
        },
        "exceptional_discounts": {
            "rows": [
                {
                    "invoice_id": str(row.id),
                    "invoice_number": row.invoice_number,
                    "business_day": row.business_day.isoformat(),
                    "discount_amount": str(row.discount_amount),
                    "currency_code": row.currency_code,
                    "manual_percent": (
                        str(row.manual_discount_percent)
                        if row.manual_discount_percent is not None
                        else None
                    ),
                    "approved_by": (
                        {"id": str(row.discount_approved_by), "username": row.approved_by_username}
                        if row.discount_approved_by
                        else None
                    ),
                }
                for row in exceptional
            ]
        },
    }


async def analytics(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    start: dt.date,
    end: dt.date,
    period: str = "day",
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """What the person did, what it came to, and what the figures were earned in.

    THE COMPARISON SENTENCE TRAVELS WITH THE NUMBERS. Section 4.6 of the specification says sales
    total alone is not a fair measure of performance: a cashier on a quiet Tuesday and one on the
    night before a holiday have the same job and different totals. `comparison` carries the shifts,
    the days and the branches the figures were earned in, and `comparison_note` says so in a
    sentence — returned here rather than left to the screen, because a screen that has already
    drawn the ranking will not add the caveat underneath it.

    Every figure, the trend, the top products and the branch list are read inside the caller's
    branches, so `comparison.branches` names the branches the figures were actually earned in.
    """
    if period not in _PERIODS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"period must be one of {', '.join(sorted(_PERIODS))}.",
        )

    totals = (
        await session.execute(
            text("""
                SELECT count(*) AS n,
                       COALESCE(sum(i.total), 0) AS total,
                       COALESCE(sum(i.discount_amount), 0) AS discount,
                       count(DISTINCT i.customer_id) AS customers,
                       COALESCE(sum(i.tax_amount), 0) AS tax
                  FROM invoices i
                 WHERE i.created_by = :u AND NOT i.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR i.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND i.business_day >= :f AND i.business_day <= :t
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).one()

    returns_total = (
        await session.execute(
            text("""
                SELECT count(*) AS n, COALESCE(sum(r.total), 0) AS total
                  FROM returns r
                 WHERE r.created_by = :u AND NOT r.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR r.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND r.business_day >= :f AND r.business_day <= :t
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).one()

    cancellations_total = (
        await session.execute(
            text("""
                SELECT count(*) AS n FROM invoice_cancellations c
                 WHERE c.cancelled_by = :u
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR c.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND c.cancelled_at::date >= :f AND c.cancelled_at::date <= :t
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).one()

    collections = (
        await session.execute(
            text("""
                SELECT COALESCE(sum(-l.amount), 0) AS amount, count(*) AS n
                  FROM customer_ledger_entries l
                 WHERE l.created_by = :u AND NOT l.is_deleted AND l.entry_type = 'collection'
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR l.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND l.business_day >= :f AND l.business_day <= :t
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).one()

    top_products = (
        await session.execute(
            text("""
                SELECT m.trade_name_ar, m.trade_name,
                       COALESCE(sum(ii.line_total), 0) AS revenue,
                       COALESCE(sum(ii.quantity), 0) AS quantity
                  FROM invoice_items ii
                  JOIN invoices i ON i.id = ii.invoice_id
                  JOIN medications m ON m.id = ii.medication_id
                 WHERE i.created_by = :u AND NOT i.is_deleted AND NOT ii.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR i.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND i.business_day >= :f AND i.business_day <= :t
                 GROUP BY m.trade_name_ar, m.trade_name
                 ORDER BY revenue DESC, m.trade_name
                 LIMIT :limit
            """),
            {
                "allowed": _allowed(allowed),
                "u": user_id,
                "f": start,
                "t": end,
                "limit": TOP_PRODUCTS,
            },
        )
    ).all()

    # BOUND, NOT INTERPOLATED. `period` is checked against a closed set above, but a check and the
    # query it protects are two places that can drift, and a name in SQL text is a name the database
    # cannot tell from code. `date_trunc`'s first argument is text, so a parameter is the whole fix.
    trend = (
        await session.execute(
            text("""
                SELECT date_trunc(:period, i.business_day)::date AS bucket,
                       count(*) AS n, COALESCE(sum(i.total), 0) AS total
                  FROM invoices i
                 WHERE i.created_by = :u AND NOT i.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR i.branch_id = ANY(CAST(:allowed AS uuid[])))
                   AND i.business_day >= :f AND i.business_day <= :t
                 GROUP BY 1 ORDER BY 1
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end, "period": period},
        )
    ).all()

    # WHAT THE FIGURES WERE EARNED IN. A shift is a cash session this person held; a day is a day
    # with a sale or a shift on it; the branches are where they worked.
    basis = (
        await session.execute(
            text("""
                SELECT
                  (SELECT count(*) FROM cash_sessions s
                    WHERE s.cashier_id = :u AND NOT s.is_deleted
                      AND (CAST(:allowed AS uuid[]) IS NULL
                           OR s.branch_id = ANY(CAST(:allowed AS uuid[])))
                      AND s.business_day >= :f AND s.business_day <= :t) AS shifts,
                  (SELECT count(DISTINCT d) FROM (
                      SELECT business_day AS d FROM invoices
                       WHERE created_by = :u AND NOT is_deleted
                         AND (CAST(:allowed AS uuid[]) IS NULL
                              OR branch_id = ANY(CAST(:allowed AS uuid[])))
                         AND business_day >= :f AND business_day <= :t
                      UNION
                      SELECT business_day FROM cash_sessions
                       WHERE cashier_id = :u AND NOT is_deleted
                         AND (CAST(:allowed AS uuid[]) IS NULL
                              OR branch_id = ANY(CAST(:allowed AS uuid[])))
                         AND business_day >= :f AND business_day <= :t
                   ) days) AS days_worked
            """),
            {"allowed": _allowed(allowed), "u": user_id, "f": start, "t": end},
        )
    ).one()

    branches = (
        await session.execute(
            text("""
                SELECT DISTINCT b.id, b.name
                  FROM branches b
                  JOIN user_branches ub ON ub.branch_id = b.id AND NOT ub.is_deleted
                 WHERE ub.user_id = :u AND NOT b.is_deleted
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR b.id = ANY(CAST(:allowed AS uuid[])))
                 ORDER BY b.name
            """),
            {"allowed": _allowed(allowed), "u": user_id},
        )
    ).all()

    currency = (
        await session.execute(
            text(
                "SELECT currency_code FROM branches WHERE NOT is_deleted "
                "AND (CAST(:allowed AS uuid[]) IS NULL OR id = ANY(CAST(:allowed AS uuid[]))) "
                "ORDER BY name LIMIT 1"
            ),
            {"allowed": _allowed(allowed)},
        )
    ).scalar_one_or_none()

    average = to_piastre(Decimal(totals.total) / int(totals.n)) if int(totals.n) else None

    return {
        "window": {"date_from": start.isoformat(), "date_to": end.isoformat(), "period": period},
        "currency_code": currency,
        "sales": {
            "count": int(totals.n),
            "total": str(totals.total),
            "average_invoice": str(average) if average is not None else None,
            "tax_total": str(totals.tax),
            "discount_total": str(totals.discount),
        },
        "customers_served": int(totals.customers),
        "returns": {"count": int(returns_total.n), "total": str(returns_total.total)},
        "cancellations": {"count": int(cancellations_total.n)},
        "collections": {"count": int(collections.n), "total": str(collections.amount)},
        "top_products": [
            {
                "name_ar": row.trade_name_ar,
                "name": row.trade_name,
                "revenue": str(row.revenue),
                "quantity": str(row.quantity),
            }
            for row in top_products
        ],
        "trend": [
            {"bucket": row.bucket.isoformat(), "count": int(row.n), "total": str(row.total)}
            for row in trend
        ],
        "comparison": {
            "shifts": int(basis.shifts),
            "days_worked": int(basis.days_worked),
            "branches": [{"id": str(row.id), "name": row.name} for row in branches],
        },
        # THE SENTENCE IS THE SERVER'S; ITS WORDS ARE THE DICTIONARY'S. This field used to carry the
        # English prose itself, and the screen rendered it verbatim on an Arabic page - measured in
        # the 27 Dec frames, where the analytics heading carried an English paragraph. A key keeps
        # that matters (the screen cannot soften a caveat it does not own) while letting the caveat
        # be read in the language the pharmacist chose.
        "comparison_note_key": "staff.comparison_note",
    }


async def sessions(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """What this account can act through right now.

    Two kinds of session exist in this tree and both matter to a manager switching somebody off:
    a paired mobile device (a token that keeps working until it expires or is revoked) and an open
    drawer (a till signed in as this person). Neither is "the account is enabled" — an account can
    be enabled with no session at all, and a live token outlives a password change until the token
    version moves.

    A drawer is branch-scoped like every other section. A device token is not: `device_sessions`
    has no branch, so it belongs to the person and is shown once the person is reachable - the
    route has already refused a person outside the caller's branches with a 404.
    """
    mobile = (
        await session.execute(
            text("""
                SELECT s.session_id, s.platform, s.app_version, s.issued_at, s.last_seen_at,
                       s.expires_at
                  FROM device_sessions s
                 WHERE s.user_id = :u AND s.state = 'active' AND s.expires_at > NOW()
                 ORDER BY s.last_seen_at DESC NULLS LAST, s.issued_at DESC, s.session_id DESC
            """),
            {"u": user_id},
        )
    ).all()

    drawers = (
        await session.execute(
            text("""
                SELECT s.id, s.business_day, s.opened_at, s.opening_float, s.status,
                       s.expected_cash, b.name AS branch_name
                  FROM cash_sessions s
                  JOIN branches b ON b.id = s.branch_id
                 WHERE s.cashier_id = :u AND NOT s.is_deleted AND s.status = 'open'
                   AND (CAST(:allowed AS uuid[]) IS NULL
                        OR s.branch_id = ANY(CAST(:allowed AS uuid[])))
                 ORDER BY s.opened_at DESC, s.id DESC
            """),
            {"allowed": _allowed(allowed), "u": user_id},
        )
    ).all()

    return {
        "mobile": [
            {
                "session_id": str(row.session_id),
                "platform": row.platform,
                "app_version": row.app_version,
                "issued_at": row.issued_at.isoformat() if row.issued_at else None,
                "last_seen_at": row.last_seen_at.isoformat() if row.last_seen_at else None,
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            }
            for row in mobile
        ],
        "open_drawers": [
            {
                "id": str(row.id),
                "branch_name": row.branch_name,
                "business_day": row.business_day.isoformat(),
                "opened_at": row.opened_at.isoformat(),
                "opening_float": str(row.opening_float),
                "expected_cash": str(row.expected_cash) if row.expected_cash is not None else None,
            }
            for row in drawers
        ],
        "count": len(mobile) + len(drawers),
    }
