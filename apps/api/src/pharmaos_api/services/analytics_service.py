"""Analytics read models (phase 6) — every figure with the operations that compose it.

The reports in `reporting_service` answer "what was the number". This module answers the
next question the owner asks: "which operations is that number made of" — and it answers it
from the SAME query builder, so a figure and its drill-down cannot disagree.

Three rules, all of them learned from defects in this codebase:

1. THE DAY IS `business_day`. It is recorded when the document is issued (migration
   20261221000600) and it is the day the Z-report reports. `created_at` is a timestamp; a
   document issued at 00:10 into a drawer opened the day before belongs to the earlier day,
   and every figure here files it there.

2. THE TENDER SPLIT IS THE PAYMENT LINES. A split sale stores 'mixed' on the invoice and its
   real methods on its `payments` rows (`cashier_service.day_report` has always read them).
   A figure that groups invoices by `payment_method` reports 0.00 cash for a sale that took
   cash, and the drawer will not reconcile.

3. A FIGURE CARRIES ITS DRILL. Every figure the executive summary states returns a `drill`
   object naming the endpoint and the filters that list its operations, and the totals that
   endpoint returns are asserted equal to the figure in `tests/test_analytics_drill.py`.
   A figure nobody can open is a figure nobody can defend.

Read-only: GET routes, no writes, no audit actions (decision D7 of the reporting design).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode

_ZERO = Decimal("0.00")
MAX_RANGE_DAYS = 1100
DEFAULT_PAGE = 50
MAX_PAGE = 200

#: Dimensions a figure can be broken down by. Whitelisted because the name is interpolated
#: into a GROUP BY; a request value never is.
Breakdown = Literal["employee", "customer", "product", "branch", "method", "day", "month"]

_BREAKDOWN_SQL: dict[str, str] = {
    "employee": "i.created_by",
    "customer": "i.customer_id",
    "branch": "i.branch_id",
    "method": "i.payment_method",
    "day": "i.business_day",
    "month": "date_trunc('month', i.business_day)::date",
}


def _q2(value: object) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _validate(date_from: dt.date, date_to: dt.date) -> None:
    if date_from > date_to:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="date_from must be on or before date_to."
        )
    if (date_to - date_from).days >= MAX_RANGE_DAYS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Date range is too long (maximum {MAX_RANGE_DAYS} days).",
        )


@dataclass(frozen=True)
class InvoiceFilters:
    """The filters a figure and its drill-down share.

    One object for both sides is the point: the figure is the drill's aggregate, and the
    drill is the figure's rows. A filter added here reaches both or neither.
    """

    branch_id: uuid.UUID
    date_from: dt.date
    date_to: dt.date
    employee_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    medication_id: uuid.UUID | None = None
    payment_method: str | None = None
    status: str | None = None
    extra: dict[str, object] = field(default_factory=dict)

    def where(self) -> tuple[str, dict[str, object]]:
        """The invoice-side predicate, always with the branch and the business-day range."""
        clauses = [
            "i.branch_id = :b",
            "NOT i.is_deleted",
            "i.business_day >= :f",
            "i.business_day <= :t",
        ]
        params: dict[str, object] = {"b": self.branch_id, "f": self.date_from, "t": self.date_to}
        if self.status is not None:
            clauses.append("i.status = :status")
            params["status"] = self.status
        else:
            clauses.append("i.status = 'completed'")
        if self.employee_id is not None:
            clauses.append("i.created_by = :emp")
            params["emp"] = self.employee_id
        if self.customer_id is not None:
            clauses.append("i.customer_id = :cust")
            params["cust"] = self.customer_id
        if self.payment_method is not None:
            # The tender rule: a single-method invoice answers by its own column, a split
            # one only answers by a line that used the method.
            clauses.append(
                "(i.payment_method = :method OR (i.payment_method = 'mixed' AND EXISTS ("
                " SELECT 1 FROM payments p WHERE p.invoice_id = i.id AND NOT p.is_deleted"
                " AND p.method = :method AND p.amount > 0)))"
            )
            params["method"] = self.payment_method
        if self.medication_id is not None:
            clauses.append(
                "EXISTS (SELECT 1 FROM invoice_items ii WHERE ii.invoice_id = i.id"
                " AND NOT ii.is_deleted AND ii.medication_id = :med)"
            )
            params["med"] = self.medication_id
        return " AND ".join(clauses), params


def _drill(kind: str, params: dict[str, object]) -> dict[str, object]:
    """How to open a figure: the endpoint and the filters, ready to put in a query string."""
    clean = {
        k: (v.isoformat() if isinstance(v, dt.date) else str(v)) for k, v in params.items() if v
    }
    path = {
        "invoice": "invoices",
        "return": "returns",
        "collection": "ledger",
        "ledger": "ledger",
    }.get(kind, "invoices")
    return {
        "kind": kind,
        "endpoint": f"/api/v1/reports/analytics/operations/{path}",
        "params": clean,
    }


def _figure(value: object, kind: str, params: dict[str, object]) -> dict[str, object]:
    return {"value": value, "drill": _drill(kind, params)}


# --------------------------------------------------------------------------------------
# Operations: the rows every invoice figure is made of
# --------------------------------------------------------------------------------------


async def invoice_operations(
    session: AsyncSession,
    filters: InvoiceFilters,
    *,
    skip: int = 0,
    limit: int = DEFAULT_PAGE,
    sort: str = "business_day",
    direction: str = "desc",
) -> dict[str, object]:
    """The invoices behind a figure, one page at a time, with totals for the WHOLE set.

    `totals` is computed over the filtered set, not the page: a drill that summed only the
    rows on screen would "match" a figure by accident on a small day and disagree on a real
    one. The page is for reading; the totals are for proving the figure.
    """
    where, params = filters.where()
    capped = min(max(limit, 1), MAX_PAGE)
    offset = max(skip, 0)
    # Sort columns are chosen from a fixed set: the value never reaches SQL as text.
    order = {
        "business_day": "i.business_day",
        "total": "i.total",
        "invoice_number": "i.invoice_number",
        "created_at": "i.created_at",
    }.get(sort, "i.business_day")
    descending = direction != "asc"
    # TWO LITERALS, CHOSEN HERE. The direction is not a value from the request: it selects one
    # of these two words, and both are constants of the SQL grammar rather than data.
    direction_sql = "DESC" if descending else "ASC"

    totals_row = (
        await session.execute(
            text(f"""
                SELECT COUNT(*) AS n,
                       COALESCE(SUM(i.total), 0) AS total,
                       COALESCE(SUM(i.discount_amount), 0) AS discount,
                       COUNT(*) FILTER (WHERE i.status = 'cancelled') AS cancelled,
                       COALESCE((
                           SELECT SUM(r.total) FROM returns r
                           WHERE r.branch_id = :b AND NOT r.is_deleted
                             AND r.business_day >= :f AND r.business_day <= :t
                       ), 0) AS refunds
                FROM invoices i
                WHERE {where}
                """).bindparams(**params)  # noqa: S608 (where is built from constants)
        )
    ).one()

    rows = (
        await session.execute(
            text(f"""
                SELECT i.id, i.invoice_number, i.business_day, i.created_at, i.total,
                       i.discount_amount, i.status, i.payment_method, i.customer_id,
                       ds.full_name AS customer_name,
                       i.created_by, u.full_name AS employee_name,
                       i.cash_session_id,
                       (SELECT COUNT(*) FROM returns r
                         WHERE r.original_invoice_id = i.id AND NOT r.is_deleted) AS return_count,
                       (SELECT COALESCE(SUM(r.total), 0) FROM returns r
                         WHERE r.original_invoice_id = i.id AND NOT r.is_deleted) AS returned_total
                FROM invoices i
                LEFT JOIN customers c ON c.id = i.customer_id
                LEFT JOIN data_subjects ds ON ds.id = c.subject_id
                LEFT JOIN users u ON u.id = i.created_by
                WHERE {where}
                ORDER BY {order} {direction_sql}, i.id
                OFFSET :off LIMIT :lim
                """).bindparams(**params, off=offset, lim=capped)  # noqa: S608
        )
    ).all()

    return {
        "date_from": filters.date_from.isoformat(),
        "date_to": filters.date_to.isoformat(),
        "filters": {
            "employee_id": str(filters.employee_id) if filters.employee_id else None,
            "customer_id": str(filters.customer_id) if filters.customer_id else None,
            "medication_id": str(filters.medication_id) if filters.medication_id else None,
            "payment_method": filters.payment_method,
            "status": filters.status or "completed",
        },
        "totals": {
            "invoice_count": int(totals_row[0]),
            "gross_sales": str(_q2(totals_row[1])),
            "discount_total": str(_q2(totals_row[2])),
            "cancelled_count": int(totals_row[3]),
            # A net figure opened here must be able to state net: the drill subtracts the
            # same window's returns, so the panel is not showing gross under a net label.
            "refunds_total": str(_q2(totals_row[4])),
            "net_sales": str(_q2(Decimal(str(totals_row[1])) - Decimal(str(totals_row[4])))),
        },
        "pagination": {"skip": offset, "limit": capped, "total": int(totals_row[0])},
        "operations": [
            {
                "id": str(r[0]),
                "invoice_number": r[1],
                "business_day": r[2].isoformat(),
                "created_at": r[3].isoformat(),
                "total": str(_q2(r[4])),
                "discount_amount": str(_q2(r[5])),
                "status": r[6],
                "payment_method": r[7],
                "customer_id": str(r[8]) if r[8] else None,
                "customer_name": r[9],
                "employee_id": str(r[10]) if r[10] else None,
                "employee_name": r[11],
                "cash_session_id": str(r[12]) if r[12] else None,
                "return_count": int(r[13]),
                "returned_total": str(_q2(r[14])),
            }
            for r in rows
        ],
    }


async def invoice_detail(session: AsyncSession, *, invoice_id: uuid.UUID) -> dict[str, object]:
    """One invoice with everything that composed it: lines, tenders, customer, returns.

    This is the last step of every drill that ends at a document, and it is built from the
    documents themselves rather than from a report-side copy: the lines are the sale lines,
    the tenders are the `payments` rows (so a split sale shows each method), and the returns
    are the credit notes that name this invoice.
    """
    head = (
        await session.execute(
            text("""
                SELECT i.id, i.invoice_number, i.business_day, i.created_at, i.status,
                       i.subtotal, i.discount_amount, i.tax_amount, i.total, i.payment_method,
                       i.customer_id, ds.full_name, ds.phone,
                       i.created_by, u.full_name, i.cash_session_id
                FROM invoices i
                LEFT JOIN customers c ON c.id = i.customer_id
                LEFT JOIN data_subjects ds ON ds.id = c.subject_id
                LEFT JOIN users u ON u.id = i.created_by
                WHERE i.id = :id AND NOT i.is_deleted
                """).bindparams(id=invoice_id)
        )
    ).one_or_none()
    if head is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="Unknown invoice.")

    lines = (
        await session.execute(
            text("""
                SELECT ii.id, ii.medication_id, m.trade_name, m.trade_name_ar,
                       ii.qty_smallest, ii.unit_price, ii.line_total, ii.tax_amount,
                       ii.unit_cost, ii.line_no
                FROM invoice_items ii
                JOIN medications m ON m.id = ii.medication_id
                WHERE ii.invoice_id = :id AND NOT ii.is_deleted
                ORDER BY ii.line_no NULLS LAST, ii.created_at, ii.id
                """).bindparams(id=invoice_id)
        )
    ).all()

    tenders = (
        await session.execute(
            text("""
                SELECT p.method, p.amount, p.reference, p.cash_session_id
                FROM payments p
                WHERE p.invoice_id = :id AND NOT p.is_deleted
                ORDER BY p.created_at, p.id
                """).bindparams(id=invoice_id)
        )
    ).all()

    returns = (
        await session.execute(
            text("""
                SELECT r.id, r.return_number, r.business_day, r.total, r.refund_method,
                       r.reason, r.created_by, u.full_name,
                       e.new_invoice_id, ni.invoice_number AS new_invoice_number
                FROM returns r
                LEFT JOIN users u ON u.id = r.created_by
                LEFT JOIN exchanges e ON e.return_id = r.id
                LEFT JOIN invoices ni ON ni.id = e.new_invoice_id
                WHERE r.original_invoice_id = :id AND NOT r.is_deleted
                ORDER BY r.business_day, r.created_at, r.id
                """).bindparams(id=invoice_id)
        )
    ).all()

    return {
        "id": str(head[0]),
        "invoice_number": head[1],
        "business_day": head[2].isoformat(),
        "created_at": head[3].isoformat(),
        "status": head[4],
        "subtotal": str(_q2(head[5])),
        "discount_amount": str(_q2(head[6])),
        "tax_amount": str(_q2(head[7])),
        "total": str(_q2(head[8])),
        "payment_method": head[9],
        "customer": (
            {"id": str(head[10]), "name": head[11], "phone": head[12]} if head[10] else None
        ),
        "employee": {"id": str(head[13]) if head[13] else None, "name": head[14]},
        "cash_session_id": str(head[15]) if head[15] else None,
        "lines": [
            {
                "id": str(r[0]),
                "medication_id": str(r[1]),
                "name": r[2],
                "name_ar": r[3],
                "qty_smallest": str(r[4]),
                "unit_price": str(_q2(r[5])),
                "line_total": str(_q2(r[6])),
                "tax_amount": str(_q2(r[7])),
                "unit_cost": str(r[8]),
                "line_no": r[9],
            }
            for r in lines
        ],
        "tenders": [
            {
                "method": r[0],
                "amount": str(_q2(r[1])),
                "reference": r[2],
                "cash_session_id": str(r[3]) if r[3] else None,
            }
            for r in tenders
        ],
        "returns": [
            {
                "id": str(r[0]),
                "return_number": r[1],
                "business_day": r[2].isoformat(),
                "total": str(_q2(r[3])),
                "refund_method": r[4],
                "reason": r[5],
                "employee_id": str(r[6]) if r[6] else None,
                "employee_name": r[7],
                "exchange_invoice_id": str(r[8]) if r[8] else None,
                "exchange_invoice_number": r[9],
            }
            for r in returns
        ],
    }


# --------------------------------------------------------------------------------------
# The executive summary
# --------------------------------------------------------------------------------------


async def _tender_mix(session: AsyncSession, filters: InvoiceFilters) -> list[dict[str, object]]:
    """Takings by tender, from the payment lines (rule 2)."""
    where, params = filters.where()
    rows = (
        await session.execute(
            text(f"""
                SELECT method, COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total
                FROM (
                    SELECT i.payment_method AS method, i.total AS amount
                    FROM invoices i
                    WHERE {where} AND i.payment_method <> 'mixed'
                    UNION ALL
                    SELECT p.method, p.amount
                    FROM payments p
                    JOIN invoices i ON i.id = p.invoice_id
                    WHERE {where} AND i.payment_method = 'mixed'
                      AND NOT p.is_deleted AND p.amount > 0
                ) t
                GROUP BY method
                ORDER BY total DESC, method
                """).bindparams(**params)  # noqa: S608 (where is built from constants)
        )
    ).all()
    return [{"method": r[0], "count": int(r[1]), "total": str(_q2(r[2]))} for r in rows]


async def executive_summary(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
) -> dict[str, object]:
    """The owner's day, week or month: money, debt, returns, people, stock.

    Every money figure that is made of invoices carries the `drill` that lists them, built
    from the same `InvoiceFilters` this function aggregates. The figures made of returns or
    of ledger entries say so in their drill `kind`, because those are different operations
    and a drill that opened invoices for a refund figure would be a lie with a link on it.
    """
    _validate(date_from, date_to)
    filters = InvoiceFilters(branch_id=branch_id, date_from=date_from, date_to=date_to)
    where, params = filters.where()

    sales_row = (
        await session.execute(
            text(f"""
                SELECT COUNT(*) AS n,
                       COALESCE(SUM(i.total), 0) AS gross,
                       COALESCE(SUM(i.discount_amount), 0) AS discount,
                       COALESCE(SUM(i.tax_amount), 0) AS tax
                FROM invoices i
                WHERE {where}
                """).bindparams(**params)  # noqa: S608
        )
    ).one()
    gross = Decimal(str(sales_row[1]))
    invoice_count = int(sales_row[0])

    refunds_row = (
        await session.execute(
            text("""
                SELECT COUNT(*) AS n, COALESCE(SUM(r.total), 0) AS total
                FROM returns r
                WHERE r.branch_id = :b AND NOT r.is_deleted
                  AND r.business_day >= :f AND r.business_day <= :t
                """).bindparams(**params)
        )
    ).one()
    refunds_total = Decimal(str(refunds_row[1]))
    net = gross - refunds_total

    collections_rows = (
        await session.execute(
            text("""
                SELECT method, COUNT(*) AS n, COALESCE(-SUM(amount), 0) AS total
                FROM customer_ledger_entries
                WHERE branch_id = :b AND NOT is_deleted AND entry_type = 'collection'
                  AND business_day >= :f AND business_day <= :t
                GROUP BY method
                ORDER BY total DESC
                """).bindparams(**params)
        )
    ).all()
    collections_total = sum((Decimal(str(r[2])) for r in collections_rows), _ZERO)

    debt_row = (
        await session.execute(
            text("""
                SELECT COALESCE(SUM(balance), 0), COUNT(*)
                FROM (
                    SELECT customer_id, SUM(amount) AS balance
                    FROM customer_ledger_entries
                    WHERE branch_id = :b AND NOT is_deleted
                    GROUP BY customer_id
                    HAVING SUM(amount) > 0
                ) d
                """).bindparams(b=branch_id)
        )
    ).one()

    stock_row = (
        await session.execute(
            text("""
                SELECT COUNT(*) FILTER (WHERE cached_quantity <= 0) AS out_of_stock,
                       COUNT(*) FILTER (WHERE cached_quantity > 0
                                          AND min_stock_level IS NOT NULL
                                          AND cached_quantity <= min_stock_level) AS low_stock,
                       COUNT(*) AS skus
                FROM branch_inventory
                WHERE branch_id = :b AND NOT is_deleted
                """).bindparams(b=branch_id)
        )
    ).one()

    employee_rows = (
        await session.execute(
            text(f"""
                SELECT i.created_by, u.full_name, COUNT(*) AS n,
                       COALESCE(SUM(i.total), 0) AS total
                FROM invoices i
                LEFT JOIN users u ON u.id = i.created_by
                WHERE {where}
                GROUP BY i.created_by, u.full_name
                ORDER BY total DESC
                LIMIT 10
                """).bindparams(**params)  # noqa: S608
        )
    ).all()

    customers_row = (
        await session.execute(
            text(f"""
                SELECT COUNT(DISTINCT i.customer_id) AS customers,
                       COALESCE(AVG(i.total), 0) AS avg_ticket
                FROM invoices i
                WHERE {where} AND i.customer_id IS NOT NULL
                """).bindparams(**params)  # noqa: S608
        )
    ).one()

    base = {
        "branch_id": str(branch_id),
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
    }
    drill_params = {"branch_id": branch_id, "date_from": date_from, "date_to": date_to}
    return {
        **base,
        "basis": "vat_inclusive",
        "figures": {
            "gross_sales": _figure(str(_q2(gross)), "invoice", drill_params),
            "invoice_count": _figure(invoice_count, "invoice", drill_params),
            "average_invoice": _figure(
                str(_q2(gross / invoice_count)) if invoice_count else "0.00",
                "invoice",
                drill_params,
            ),
            "discount_total": _figure(str(_q2(sales_row[2])), "invoice", drill_params),
            "refunds_total": _figure(
                str(_q2(refunds_total)), "return", {**drill_params}
            ),
            "refund_count": _figure(int(refunds_row[0]), "return", {**drill_params}),
            "net_sales": _figure(str(_q2(net)), "invoice", drill_params),
            "collections_total": _figure(
                str(_q2(collections_total)),
                "collection",
                {**drill_params, "entry_type": "collection"},
            ),
            "outstanding_debt": _figure(
                str(_q2(debt_row[0])),
                "ledger",
                {**drill_params, "balance": "true"},
            ),
            "debtor_count": _figure(
                int(debt_row[1]), "ledger", {**drill_params, "balance": "true"}
            ),
        },
        "tender_mix": await _tender_mix(session, filters),
        "collections_by_method": [
            {"method": r[0], "count": int(r[1]), "total": str(_q2(r[2]))} for r in collections_rows
        ],
        "employees": [
            {
                "employee_id": str(r[0]) if r[0] else None,
                "name": r[1],
                "invoice_count": int(r[2]),
                "gross_sales": str(_q2(r[3])),
                "drill": _drill("invoice", {**drill_params, "employee_id": r[0]}),
            }
            for r in employee_rows
        ],
        "customers": {
            "buying_customers": int(customers_row[0]),
            "average_ticket": str(_q2(customers_row[1])),
        },
        "inventory": {
            "skus": int(stock_row[2]),
            "out_of_stock": int(stock_row[0]),
            "low_stock": int(stock_row[1]),
        },
    }


# --------------------------------------------------------------------------------------
# Employees
# --------------------------------------------------------------------------------------


async def employee_performance(
    session: AsyncSession, *, branch_id: uuid.UUID, date_from: dt.date, date_to: dt.date
) -> dict[str, object]:
    """What each employee did with money in the window, in one table.

    Sales and discounts come from the invoices they wrote; returns from the credit notes
    they executed (`returns.created_by`); collections from the ledger entries they wrote;
    cancellations from the invoices they moved to cancelled (`updated_by`). Four sources,
    one row per person, and every row carries the drill that lists each part.
    """
    _validate(date_from, date_to)
    params: dict[str, object] = {"b": branch_id, "f": date_from, "t": date_to}

    sales = (
        await session.execute(
            text("""
                SELECT created_by AS uid, COUNT(*) AS n, COALESCE(SUM(total), 0) AS gross,
                       COALESCE(SUM(discount_amount), 0) AS discount,
                       COALESCE(AVG(total), 0) AS avg_ticket
                FROM invoices
                WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'
                  AND business_day >= :f AND business_day <= :t
                GROUP BY created_by
                """).bindparams(**params)
        )
    ).all()
    refunds = (
        await session.execute(
            text("""
                SELECT created_by AS uid, COUNT(*) AS n, COALESCE(SUM(total), 0) AS total
                FROM returns
                WHERE branch_id = :b AND NOT is_deleted
                  AND business_day >= :f AND business_day <= :t
                GROUP BY created_by
                """).bindparams(**params)
        )
    ).all()
    collections = (
        await session.execute(
            text("""
                SELECT created_by AS uid, COUNT(*) AS n, COALESCE(-SUM(amount), 0) AS total
                FROM customer_ledger_entries
                WHERE branch_id = :b AND NOT is_deleted AND entry_type = 'collection'
                  AND business_day >= :f AND business_day <= :t
                GROUP BY created_by
                """).bindparams(**params)
        )
    ).all()
    cancelled = (
        await session.execute(
            text("""
                SELECT updated_by AS uid, COUNT(*) AS n, COALESCE(SUM(total), 0) AS total
                FROM invoices
                WHERE branch_id = :b AND NOT is_deleted AND status = 'cancelled'
                  AND business_day >= :f AND business_day <= :t
                GROUP BY updated_by
                """).bindparams(**params)
        )
    ).all()

    ids = {r[0] for r in sales} | {r[0] for r in refunds} | {r[0] for r in collections} | {
        r[0] for r in cancelled
    }
    names: dict[object, str] = {}
    if ids:
        name_rows = (
            await session.execute(
                text("SELECT id, full_name FROM users WHERE id = ANY(:ids)").bindparams(
                    ids=[i for i in ids if i is not None]
                )
            )
        ).all()
        names = {r[0]: r[1] for r in name_rows}

    def _by(rows: list[tuple]) -> dict[object, tuple[int, Decimal]]:
        return {r[0]: (int(r[1]), Decimal(str(r[2]))) for r in rows}

    by_sales = {
        r[0]: (int(r[1]), Decimal(str(r[2])), Decimal(str(r[3])), Decimal(str(r[4])))
        for r in sales
    }
    by_refunds = _by(refunds)
    by_collections = _by(collections)
    by_cancelled = _by(cancelled)

    rows: list[dict[str, object]] = []
    for uid in ids:
        n, gross, discount, avg_ticket = by_sales.get(uid, (0, _ZERO, _ZERO, _ZERO))
        refund_n, refund_total = by_refunds.get(uid, (0, _ZERO))
        coll_n, coll_total = by_collections.get(uid, (0, _ZERO))
        cancel_n, cancel_total = by_cancelled.get(uid, (0, _ZERO))
        rows.append(
            {
                "employee_id": str(uid) if uid else None,
                "name": names.get(uid),
                "invoice_count": n,
                "gross_sales": str(_q2(gross)),
                "average_sale": str(_q2(avg_ticket)) if n else "0.00",
                "discount_total": str(_q2(discount)),
                "return_count": refund_n,
                "returns_total": str(_q2(refund_total)),
                "collection_count": coll_n,
                "collections_total": str(_q2(coll_total)),
                "cancelled_count": cancel_n,
                "cancelled_total": str(_q2(cancel_total)),
                "drill": _drill(
                    "invoice",
                    {"branch_id": branch_id, "date_from": date_from, "date_to": date_to,
                     "employee_id": uid},
                ),
            }
        )
    rows.sort(key=lambda r: (Decimal(str(r["gross_sales"])), str(r["name"] or "")), reverse=True)
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "totals": {
            "gross_sales": str(_q2(sum((Decimal(str(r["gross_sales"])) for r in rows), _ZERO))),
            "returns_total": str(_q2(sum((Decimal(str(r["returns_total"])) for r in rows), _ZERO))),
            "collections_total": str(
                _q2(sum((Decimal(str(r["collections_total"])) for r in rows), _ZERO))
            ),
            "invoice_count": sum(int(r["invoice_count"]) for r in rows),
        },
        "employees": rows,
    }


# --------------------------------------------------------------------------------------
# Returns
# --------------------------------------------------------------------------------------


async def returns_report(
    session: AsyncSession, *, branch_id: uuid.UUID, date_from: dt.date, date_to: dt.date
) -> dict[str, object]:
    """Returns over the window: how many, how much, of what, by whom, why, and exchanges."""
    _validate(date_from, date_to)
    params: dict[str, object] = {"b": branch_id, "f": date_from, "t": date_to}
    window = (
        "r.branch_id = :b AND NOT r.is_deleted "
        "AND r.business_day >= :f AND r.business_day <= :t"
    )

    summary = (
        await session.execute(
            text(f"""
                SELECT COUNT(*) AS n, COALESCE(SUM(r.total), 0) AS total,
                       COALESCE(SUM(r.exchange_credit), 0) AS exchange_credit
                FROM returns r WHERE {window}
                """).bindparams(**params)  # noqa: S608
        )
    ).one()
    by_method = (
        await session.execute(
            text(f"""
                SELECT r.refund_method, COUNT(*) AS n, COALESCE(SUM(r.total), 0) AS total
                FROM returns r WHERE {window} GROUP BY r.refund_method ORDER BY total DESC
                """).bindparams(**params)  # noqa: S608
        )
    ).all()
    # WHO PERFORMED IT and WHO AUTHORIZED IT are two questions, and the report keeps them
    # apart instead of blending them into one "person" (20261223000600). `created_by` is the
    # performer; `approved_by` is a SEPARATE approval and is NULL when the performer acted
    # under their own `sales.return` - the normal case, not a missing approval. So the two
    # lists do not add up to the total, and the remainder is stated as its own row.
    by_executor = (
        await session.execute(
            text(f"""
                SELECT r.created_by, u.full_name, COUNT(*) AS n,
                       COALESCE(SUM(r.total), 0) AS total,
                       COALESCE(SUM(r.total - r.exchange_credit), 0) AS refund_paid
                FROM returns r LEFT JOIN users u ON u.id = r.created_by
                WHERE {window} GROUP BY r.created_by, u.full_name ORDER BY total DESC, n DESC
                """).bindparams(**params)  # noqa: S608
        )
    ).all()
    by_approver = (
        await session.execute(
            text(f"""
                SELECT r.approved_by, u.full_name, COUNT(*) AS n,
                       COALESCE(SUM(r.total), 0) AS total,
                       COALESCE(SUM(r.total - r.exchange_credit), 0) AS refund_paid
                FROM returns r JOIN users u ON u.id = r.approved_by
                WHERE {window} AND r.approved_by IS NOT NULL
                GROUP BY r.approved_by, u.full_name ORDER BY total DESC, n DESC
                """).bindparams(**params)  # noqa: S608
        )
    ).all()
    self_authorized = (
        await session.execute(
            text(f"""
                SELECT COUNT(*) AS n, COALESCE(SUM(r.total), 0) AS total,
                       COALESCE(SUM(r.total - r.exchange_credit), 0) AS refund_paid
                FROM returns r WHERE {window} AND r.approved_by IS NULL
                """).bindparams(**params)  # noqa: S608
        )
    ).one()
    # A voided credit note is a soft-deleted row, and the figures above leave it out. This is
    # what they left out, so the report says it rather than leaving it to be discovered.
    excluded = (
        await session.execute(
            text("""
                SELECT COUNT(*) AS n, COALESCE(SUM(r.total), 0) AS total
                FROM returns r
                WHERE r.branch_id = :b AND r.is_deleted
                  AND r.business_day >= :f AND r.business_day <= :t
                """).bindparams(**params)
        )
    ).one()
    # TWO RANKINGS, because they answer two questions. Money: which product costs the most in
    # credit notes. Stocking: which product comes back most often - and that one carries the
    # reason, because "stop stocking it" needs a why. Both aggregate the whole filtered set;
    # the LIMIT applies to the ranking, never to the aggregate.
    top_products_by_value = (
        await session.execute(
            text("""
                SELECT ri.medication_id, m.trade_name, m.trade_name_ar,
                       COUNT(*) AS n,
                       COALESCE(SUM(ri.qty_smallest), 0) AS qty,
                       COALESCE(SUM(ri.line_total), 0) AS value
                FROM return_items ri JOIN returns r ON r.id = ri.return_id
                JOIN medications m ON m.id = ri.medication_id
                WHERE r.branch_id = :b AND NOT r.is_deleted
                  AND r.business_day >= :f AND r.business_day <= :t
                  AND NOT ri.is_deleted
                GROUP BY ri.medication_id, m.trade_name, m.trade_name_ar
                ORDER BY value DESC, n DESC LIMIT 10
                """).bindparams(**params)
        )
    ).all()
    top_products_by_count = (
        await session.execute(
            text("""
                SELECT ri.medication_id, m.trade_name, m.trade_name_ar,
                       COUNT(*) AS n,
                       COALESCE(SUM(ri.qty_smallest), 0) AS qty,
                       COALESCE(SUM(ri.line_total), 0) AS value
                FROM return_items ri JOIN returns r ON r.id = ri.return_id
                JOIN medications m ON m.id = ri.medication_id
                WHERE r.branch_id = :b AND NOT r.is_deleted
                  AND r.business_day >= :f AND r.business_day <= :t
                  AND NOT ri.is_deleted
                GROUP BY ri.medication_id, m.trade_name, m.trade_name_ar
                ORDER BY n DESC, value DESC LIMIT 10
                """).bindparams(**params)
        )
    ).all()
    # The reason behind each of the most-returned products. Grouped in the database, reduced
    # here: the dominant STATED reason is named with how many lines carried it, and the lines
    # with no reason are counted separately rather than folded into it.
    reason_rows: list[tuple] = []
    count_ids = [row[0] for row in top_products_by_count]
    if count_ids:
        reason_params = {**params, **{f"m{i}": mid for i, mid in enumerate(count_ids)}}
        placeholders = ", ".join(f":m{i}" for i in range(len(count_ids)))
        reason_rows = (
            await session.execute(
                text(f"""
                    SELECT ri.medication_id,
                           COALESCE(NULLIF(BTRIM(r.reason), ''), '(not stated)') AS reason,
                           COUNT(*) AS n
                    FROM return_items ri JOIN returns r ON r.id = ri.return_id
                    WHERE {window} AND NOT ri.is_deleted
                      AND ri.medication_id IN ({placeholders})
                    GROUP BY 1, 2 ORDER BY 1, n DESC, 2
                    """).bindparams(**reason_params)  # noqa: S608
            )
        ).all()

    def _reason_of(medication_id: object) -> tuple[str | None, int, int]:
        rows = [row for row in reason_rows if row[0] == medication_id]
        stated = [row for row in rows if row[1] != "(not stated)"]
        unstated = next((int(row[2]) for row in rows if row[1] == "(not stated)"), 0)
        if not stated:
            return None, 0, unstated
        return str(stated[0][1]), int(stated[0][2]), unstated
    by_reason = (
        await session.execute(
            text(f"""
                SELECT COALESCE(NULLIF(BTRIM(r.reason), ''), '(not stated)') AS reason,
                       COUNT(*) AS n, COALESCE(SUM(r.total), 0) AS total
                FROM returns r WHERE {window}
                GROUP BY 1 ORDER BY n DESC LIMIT 20
                """).bindparams(**params)  # noqa: S608
        )
    ).all()
    by_condition = (
        await session.execute(
            text(f"""
                SELECT COALESCE(ri.condition, '(not recorded)') AS condition,
                       COUNT(*) AS n, COALESCE(SUM(ri.qty_smallest), 0) AS qty
                FROM return_items ri JOIN returns r ON r.id = ri.return_id
                WHERE {window} AND NOT ri.is_deleted
                GROUP BY 1 ORDER BY n DESC
                """).bindparams(**params)  # noqa: S608
        )
    ).all()
    exchanges = (
        await session.execute(
            text("""
                SELECT COUNT(*), COALESCE(SUM(e.return_total), 0), COALESCE(SUM(e.new_total), 0)
                FROM exchanges e
                JOIN returns r ON r.id = e.return_id
                WHERE r.branch_id = :b AND NOT r.is_deleted AND NOT e.is_deleted
                  AND r.business_day >= :f AND r.business_day <= :t
                """).bindparams(**params)
        )
    ).one()

    def _product(row: tuple) -> dict[str, object]:
        reason, reason_count, reason_unstated = _reason_of(row[0])
        return {
            "medication_id": str(row[0]),
            "name": row[1],
            "name_ar": row[2],
            "count": int(row[3]),
            "qty_smallest": str(row[4]),
            "value": str(_q2(row[5])),
            "reason": reason,
            "reason_count": reason_count,
            "reason_unstated": reason_unstated,
        }

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "figures": {
            "return_count": _figure(
                int(summary[0]),
                "return",
                {"branch_id": branch_id, "date_from": date_from, "date_to": date_to},
            ),
            "return_value": _figure(
                str(_q2(summary[1])),
                "return",
                {"branch_id": branch_id, "date_from": date_from, "date_to": date_to},
            ),
        },
        "summary": {
            "return_count": int(summary[0]),
            "return_value": str(_q2(summary[1])),
            "exchange_credit": str(_q2(summary[2])),
            "exchange_count": int(exchanges[0]),
            "exchange_return_value": str(_q2(exchanges[1])),
            "exchange_new_value": str(_q2(exchanges[2])),
        },
        "by_refund_method": [
            {"method": r[0], "count": int(r[1]), "total": str(_q2(r[2]))} for r in by_method
        ],
        "by_executor": [
            {
                "employee_id": str(r[0]) if r[0] else None,
                "name": r[1],
                "count": int(r[2]),
                "total": str(_q2(r[3])),
                "refund_paid": str(_q2(r[4])),
                "drill": _drill(
                    "return",
                    {
                        "branch_id": branch_id,
                        "date_from": date_from,
                        "date_to": date_to,
                        "employee_id": r[0],
                        "role": "executor",
                    },
                ),
            }
            for r in by_executor
        ],
        "by_approver": [
            {
                "employee_id": str(r[0]),
                "name": r[1],
                "count": int(r[2]),
                "total": str(_q2(r[3])),
                "refund_paid": str(_q2(r[4])),
                "drill": _drill(
                    "return",
                    {
                        "branch_id": branch_id,
                        "date_from": date_from,
                        "date_to": date_to,
                        "employee_id": r[0],
                        "role": "approver",
                    },
                ),
            }
            for r in by_approver
        ],
        "self_authorized": {
            "count": int(self_authorized[0]),
            "total": str(_q2(self_authorized[1])),
            "refund_paid": str(_q2(self_authorized[2])),
        },
        "top_products_by_value": [_product(r) for r in top_products_by_value],
        "top_products_by_count": [_product(r) for r in top_products_by_count],
        "excluded": {
            "voided_count": int(excluded[0]),
            "voided_value": str(_q2(excluded[1])),
        },
        "by_reason": [
            {"reason": r[0], "count": int(r[1]), "total": str(_q2(r[2]))} for r in by_reason
        ],
        "by_condition": [
            {"condition": r[0], "count": int(r[1]), "qty_smallest": str(r[2])} for r in by_condition
        ],
    }


async def return_operations(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    employee_id: uuid.UUID | None = None,
    role: Literal["executor", "approver"] = "executor",
    skip: int = 0,
    limit: int = DEFAULT_PAGE,
) -> dict[str, object]:
    """The credit notes behind a returns figure, with totals for the whole set.

    `role` says which of the two employee figures this drill opens: the notes the person
    PERFORMED (`created_by`) or the notes they AUTHORIZED (`approved_by`). Two different
    sets, so a drill that ignored it would open the wrong rows and still look like proof.
    """
    if role not in ("executor", "approver"):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown returns role.")
    params: dict[str, object] = {"b": branch_id, "f": date_from, "t": date_to}
    where = (
        "r.branch_id = :b AND NOT r.is_deleted "
        "AND r.business_day >= :f AND r.business_day <= :t"
    )
    if employee_id is not None:
        where += " AND r.approved_by = :emp" if role == "approver" else " AND r.created_by = :emp"
        params["emp"] = employee_id
    capped = min(max(limit, 1), MAX_PAGE)
    offset = max(skip, 0)
    totals = (
        await session.execute(
            text(f"SELECT COUNT(*), COALESCE(SUM(r.total), 0) FROM returns r WHERE {where}")  # noqa: S608 - fragment is an internal allowlist; every value is bound
            .bindparams(**params)  # noqa: S608
        )
    ).one()
    rows = (
        await session.execute(
            text(f"""
                SELECT r.id, r.return_number, r.business_day, r.original_invoice_id,
                       i.invoice_number, r.total, r.refund_method, r.reason, r.created_by,
                       u.full_name, r.customer_id, ds.full_name AS customer_name,
                       e.new_invoice_id, ni.invoice_number AS new_invoice_number
                FROM returns r
                JOIN invoices i ON i.id = r.original_invoice_id
                LEFT JOIN users u ON u.id = r.created_by
                LEFT JOIN customers c ON c.id = r.customer_id
                LEFT JOIN data_subjects ds ON ds.id = c.subject_id
                LEFT JOIN exchanges e ON e.return_id = r.id
                LEFT JOIN invoices ni ON ni.id = e.new_invoice_id
                WHERE {where}
                ORDER BY r.business_day DESC, r.created_at DESC, r.id
                OFFSET :off LIMIT :lim
                """).bindparams(**params, off=offset, lim=capped)  # noqa: S608
        )
    ).all()
    return {
        "totals": {"return_count": int(totals[0]), "return_value": str(_q2(totals[1]))},
        "pagination": {"skip": offset, "limit": capped, "total": int(totals[0])},
        "operations": [
            {
                "id": str(r[0]),
                "return_number": r[1],
                "business_day": r[2].isoformat(),
                "invoice_id": str(r[3]),
                "invoice_number": r[4],
                "total": str(_q2(r[5])),
                "refund_method": r[6],
                "reason": r[7],
                "employee_id": str(r[8]) if r[8] else None,
                "employee_name": r[9],
                "customer_id": str(r[10]) if r[10] else None,
                "customer_name": r[11],
                "exchange_invoice_id": str(r[12]) if r[12] else None,
                "exchange_invoice_number": r[13],
            }
            for r in rows
        ],
    }


# --------------------------------------------------------------------------------------
# Debt
# --------------------------------------------------------------------------------------

#: Age buckets in days, oldest last. The boundary is the LOWER bound of each bucket.
_AGE_BUCKETS = ((0, "0_30"), (31, "31_60"), (61, "61_90"), (91, "90_plus"))


async def debt_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    as_of: dt.date,
    date_from: dt.date,
    date_to: dt.date,
) -> dict[str, object]:
    """Who owes what, how old it is, and what was collected.

    THE ALLOCATION RULE, STATED BECAUSE THE DATABASE DOES NOT RECORD IT: a collection is
    written against the customer, not against the invoice it settles
    (`customer_ledger_entries.invoice_id` is NULL on a collection on account). Ageing
    therefore allocates each customer's settlements to their credit sales OLDEST FIRST, in
    document order, which is the convention the debts phase uses. Any other rule - newest
    first, pro rata - would produce different bucket totals from the same ledger, so the
    report says which one it used instead of presenting the result as a recorded fact.

    `settled` is every negative entry: collections AND the relief a return gives back to a
    credit sale. Both reduce what the customer owes, so both settle.
    """
    _validate(date_from, date_to)

    rows = (
        await session.execute(
            text("""
                WITH credit AS (
                    SELECT e.customer_id, e.id, e.business_day, e.amount, e.invoice_id,
                           SUM(e.amount) OVER (
                               PARTITION BY e.customer_id
                               ORDER BY e.business_day, e.created_at, e.id
                           ) AS cum
                    FROM customer_ledger_entries e
                    WHERE e.branch_id = :b AND NOT e.is_deleted
                      AND e.entry_type = 'credit_sale' AND e.amount > 0
                ), settled AS (
                    SELECT customer_id, COALESCE(-SUM(amount), 0) AS amount
                    FROM customer_ledger_entries
                    WHERE branch_id = :b AND NOT is_deleted AND amount < 0
                    GROUP BY customer_id
                ), allocated AS (
                    SELECT c.customer_id, c.business_day, c.amount, c.cum,
                           c.cum - c.amount AS prev_cum, COALESCE(s.amount, 0) AS settled
                    FROM credit c
                    LEFT JOIN settled s ON s.customer_id = c.customer_id
                )
                SELECT a.customer_id, ds.full_name, ds.phone,
                       SUM(a.amount) AS credit_total,
                       MAX(a.settled) AS settled_total,
                       SUM(LEAST(a.amount, GREATEST(0, a.cum - a.settled))
                           - LEAST(a.amount, GREATEST(0, a.prev_cum - a.settled))) AS outstanding,
                       SUM(CASE WHEN :as_of - a.business_day BETWEEN 0 AND 30
                                THEN LEAST(a.amount, GREATEST(0, a.cum - a.settled))
                                   - LEAST(a.amount, GREATEST(0, a.prev_cum - a.settled))
                                ELSE 0 END) AS b_0_30,
                       SUM(CASE WHEN :as_of - a.business_day BETWEEN 31 AND 60
                                THEN LEAST(a.amount, GREATEST(0, a.cum - a.settled))
                                   - LEAST(a.amount, GREATEST(0, a.prev_cum - a.settled))
                                ELSE 0 END) AS b_31_60,
                       SUM(CASE WHEN :as_of - a.business_day BETWEEN 61 AND 90
                                THEN LEAST(a.amount, GREATEST(0, a.cum - a.settled))
                                   - LEAST(a.amount, GREATEST(0, a.prev_cum - a.settled))
                                ELSE 0 END) AS b_61_90,
                       SUM(CASE WHEN :as_of - a.business_day > 90
                                THEN LEAST(a.amount, GREATEST(0, a.cum - a.settled))
                                   - LEAST(a.amount, GREATEST(0, a.prev_cum - a.settled))
                                ELSE 0 END) AS b_90_plus,
                       MIN(a.business_day) FILTER (
                           WHERE LEAST(a.amount, GREATEST(0, a.cum - a.settled))
                               - LEAST(a.amount, GREATEST(0, a.prev_cum - a.settled)) > 0
                       ) AS oldest_open
                FROM allocated a
                JOIN customers c ON c.id = a.customer_id
                JOIN data_subjects ds ON ds.id = c.subject_id
                GROUP BY a.customer_id, ds.full_name, ds.phone
                ORDER BY outstanding DESC, ds.full_name
                """).bindparams(b=branch_id, as_of=as_of)
        )
    ).all()

    collections = (
        await session.execute(
            text("""
                SELECT method, COUNT(*) AS n, COALESCE(-SUM(amount), 0) AS total
                FROM customer_ledger_entries
                WHERE branch_id = :b AND NOT is_deleted AND entry_type = 'collection'
                  AND business_day >= :f AND business_day <= :t
                GROUP BY method ORDER BY total DESC
                """).bindparams(b=branch_id, f=date_from, t=date_to)
        )
    ).all()

    customers: list[dict[str, object]] = []
    totals = {name: _ZERO for _, name in _AGE_BUCKETS}
    outstanding_total = _ZERO
    for r in rows:
        outstanding = _q2(r[5])
        credit_total = _q2(r[3])
        if outstanding <= 0 and credit_total <= 0:
            continue
        if outstanding <= 0:
            status = "settled"
        elif outstanding < credit_total:
            status = "partial"
        else:
            status = "open"
        buckets = {
            name: str(_q2(r[6 + i])) for i, (_, name) in enumerate(_AGE_BUCKETS)
        }
        for _, name in _AGE_BUCKETS:
            totals[name] += Decimal(str(_q2(r[6 + [n for _, n in _AGE_BUCKETS].index(name)])))
        outstanding_total += outstanding
        customers.append(
            {
                "customer_id": str(r[0]),
                "name": r[1],
                "phone": r[2],
                "credit_total": str(credit_total),
                "settled_total": str(_q2(r[4])),
                "outstanding": str(outstanding),
                "status": status,
                "oldest_open_day": r[10].isoformat() if r[10] else None,
                "age_days": (as_of - r[10]).days if r[10] else None,
                "buckets": buckets,
            }
        )

    return {
        "as_of": as_of.isoformat(),
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "allocation": (
            "collections settle credit sales oldest-document-first "
            "(the ledger records no invoice on a collection)"
        ),
        "totals": {
            "outstanding": str(_q2(outstanding_total)),
            "overdue": str(_q2(totals["31_60"] + totals["61_90"] + totals["90_plus"])),
            "buckets": {name: str(_q2(v)) for name, v in totals.items()},
            "debtor_count": len(customers),
            "open_count": sum(1 for c in customers if c["status"] == "open"),
            "partial_count": sum(1 for c in customers if c["status"] == "partial"),
            "settled_count": sum(1 for c in customers if c["status"] == "settled"),
            "collections_total": str(_q2(sum((Decimal(str(r[2])) for r in collections), _ZERO))),
        },
        "collections_by_method": [
            {"method": r[0], "count": int(r[1]), "total": str(_q2(r[2]))} for r in collections
        ],
        "customers": customers,
    }


async def ledger_operations(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    entry_type: str | None = None,
    method: str | None = None,
    customer_id: uuid.UUID | None = None,
    balance: bool = False,
    skip: int = 0,
    limit: int = DEFAULT_PAGE,
) -> dict[str, object]:
    """The ledger entries behind a collections or debt figure.

    `balance` switches the meaning from a flow to a stock: one row per customer with a
    positive balance as of `date_to`, and `totals.amount_total` equal to the outstanding
    figure. A balance opened as a window sum is a category error, not a rounding one: the
    ledger's window contains credit sales and collections that cancel out, while the
    balance is everything the customer still owes.
    """
    if balance:
        return await _customer_balances(
            session, branch_id=branch_id, as_of=date_to, skip=skip, limit=limit
        )
    params: dict[str, object] = {"b": branch_id, "f": date_from, "t": date_to}
    where = (
        "e.branch_id = :b AND NOT e.is_deleted "
        "AND e.business_day >= :f AND e.business_day <= :t"
    )
    if entry_type is not None:
        where += " AND e.entry_type = :etype"
        params["etype"] = entry_type
    if method is not None:
        where += " AND e.method = :method"
        params["method"] = method
    if customer_id is not None:
        where += " AND e.customer_id = :cust"
        params["cust"] = customer_id
    capped = min(max(limit, 1), MAX_PAGE)
    offset = max(skip, 0)
    totals = (
        await session.execute(
            text(
                "SELECT COUNT(*), COALESCE(SUM(e.amount), 0), "  # noqa: S608 - fragment is an internal allowlist; every value is bound
                "COALESCE(-SUM(e.amount) FILTER (WHERE e.entry_type = 'collection'), 0) "
                f"FROM customer_ledger_entries e WHERE {where}"
            )
            .bindparams(**params)  # noqa: S608
        )
    ).one()
    rows = (
        await session.execute(
            text(f"""
                SELECT e.id, e.business_day, e.entry_type, e.amount, e.method,
                       e.customer_id, ds.full_name, e.invoice_id, i.invoice_number,
                       e.return_id, e.created_by, u.full_name, e.note
                FROM customer_ledger_entries e
                JOIN customers c ON c.id = e.customer_id
                JOIN data_subjects ds ON ds.id = c.subject_id
                LEFT JOIN invoices i ON i.id = e.invoice_id
                LEFT JOIN returns r ON r.id = e.return_id
                LEFT JOIN users u ON u.id = e.created_by
                WHERE {where}
                ORDER BY e.business_day DESC, e.created_at DESC, e.id
                OFFSET :off LIMIT :lim
                """).bindparams(**params, off=offset, lim=capped)  # noqa: S608
        )
    ).all()
    return {
        "totals": {
            "entry_count": int(totals[0]),
            "amount_total": str(_q2(totals[1])),
            # Collections are stated as money collected, which is the figure's own sign;
            # the signed ledger sum would show a collections figure as a negative.
            "collected_total": str(_q2(totals[2])),
        },
        "pagination": {"skip": offset, "limit": capped, "total": int(totals[0])},
        "operations": [
            {
                "id": str(r[0]),
                "business_day": r[1].isoformat(),
                "entry_type": r[2],
                "amount": str(_q2(r[3])),
                "method": r[4],
                "customer_id": str(r[5]),
                "customer_name": r[6],
                "invoice_id": str(r[7]) if r[7] else None,
                "invoice_number": r[8],
                "return_id": str(r[9]) if r[9] else None,
                "employee_id": str(r[10]) if r[10] else None,
                "employee_name": r[11],
                "note": r[12],
            }
            for r in rows
        ],
    }


async def _customer_balances(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    as_of: dt.date,
    skip: int = 0,
    limit: int = DEFAULT_PAGE,
) -> dict[str, object]:
    """One row per customer who still owes money, as of a date. The composition of
    `outstanding_debt`, and the count behind `debtor_count`."""
    capped = min(max(limit, 1), MAX_PAGE)
    offset = max(skip, 0)
    rows = (
        await session.execute(
            text("""
                SELECT e.customer_id, ds.full_name, ds.phone, SUM(e.amount) AS bal
                FROM customer_ledger_entries e
                JOIN customers c ON c.id = e.customer_id
                JOIN data_subjects ds ON ds.id = c.subject_id
                WHERE e.branch_id = :b AND NOT e.is_deleted
                  AND e.business_day <= :as_of
                GROUP BY e.customer_id, ds.full_name, ds.phone
                HAVING SUM(e.amount) > 0
                ORDER BY bal DESC, ds.full_name
                OFFSET :off LIMIT :lim
                """).bindparams(b=branch_id, as_of=as_of, off=offset, lim=capped)
        )
    ).all()
    totals_row = (
        await session.execute(
            text("""
                SELECT COUNT(*), COALESCE(SUM(bal), 0) FROM (
                    SELECT e.customer_id, SUM(e.amount) AS bal
                    FROM customer_ledger_entries e
                    WHERE e.branch_id = :b AND NOT e.is_deleted
                      AND e.business_day <= :as_of
                    GROUP BY e.customer_id
                    HAVING SUM(e.amount) > 0
                ) d
                """).bindparams(b=branch_id, as_of=as_of)
        )
    ).one()
    return {
        "totals": {
            "entry_count": int(totals_row[0]),
            "amount_total": str(_q2(totals_row[1])),
            "collected_total": str(_q2(totals_row[1])),
        },
        "pagination": {"skip": offset, "limit": capped, "total": int(totals_row[0])},
        "operations": [
            {
                "id": str(r[0]),
                "business_day": as_of.isoformat(),
                "entry_type": "balance",
                "amount": str(_q2(r[3])),
                "method": None,
                "customer_id": str(r[0]),
                "customer_name": r[1],
                "invoice_id": None,
                "invoice_number": None,
                "return_id": None,
                "employee_id": None,
                "employee_name": None,
                "note": r[2],
            }
            for r in rows
        ],
    }
