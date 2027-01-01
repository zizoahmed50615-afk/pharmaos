"""Reporting & analytics read models (Phase 3).

P3-M1 — sales reports (daily / monthly / annual).
P3-M4 — profit & loss analytics (COGS from the batch, margins, operating net).
P3-M5 — supplier performance + customer analytics.

Design (approved decisions):
- D2 — every report is an ON-DEMAND SQL aggregation (no snapshot/rollup tables);
  covering indexes (idx_invoices_branch_created) keep the daily report within the
  < 3s budget (CLAUDE.md perf targets). Introduce caching only if a report misses
  the target.
- Reports are READ-ONLY: no writes, no audit actions (D7). Every report is
  branch-scoped and filtered by a LOCAL-DAY date range over `business_day` — the
  day recorded on the document when it was issued (migration 20261221000600),
  which is also the day the Z-report reports (cashier_service.day_report). A date
  range is therefore an inclusive pair of plain DATE bounds and no timezone is
  involved: the row already knows which day it belongs to.
- D3 — COGS basis is the unit cost FROZEN on each sale line at sale time
  (invoice_items.unit_cost, copied from the batch's purchase_price by
  sales_service). It is a snapshot, not a join to the batch: a later correction
  of a batch's purchase_price (PATCH /inventory/batches/{id}) therefore can never
  rewrite the cost of invoices already sold, closed periods included.
  line_total is VAT-INCLUSIVE (sales_service), so per-line NET revenue is
  line_total − tax_amount — the exact decomposition invoices.subtotal is derived
  from. Returns (credit notes) net out symmetrically: returns.subtotal reduces
  revenue, and return_items.unit_cost is copied from the ORIGINAL sale line
  (return_service), so returned cost uses exactly the unit cost the sale was
  costed at.

Money is Decimal end to end, quantized to 2 places and returned as STRINGS in the
envelope (never floats). Quantities (smallest unit) are Numeric(12,3).
"""

import csv
import datetime as dt
import io
import uuid
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.services.csv_safe import csv_safe

_ZERO = Decimal("0.00")

#: Every way money can arrive, from the `payments.method` CHECK (20261222000300). A breakdown
#: built only from the rows that happened cannot answer "was there no wallet takings, or no
#: wallet support?" - a missing bucket and an empty one look the same. So the breakdown is
#: stated for every tender the product accepts, and a tender with no sales is a stated zero.
TENDER_METHODS: tuple[str, ...] = (
    "cash",
    "card",
    "wallet",
    "bank_transfer",
    "store_credit",
    "credit",
    "exchange",
)

#: Every way a refund can leave, from the `returns.refund_method` CHECK. `credit` and
#: `exchange` are not refund methods: a return on account cancels debt instead of paying it,
#: and it is reported as `refunds_debt_relief`, not as a tender.
REFUND_METHODS: tuple[str, ...] = ("cash", "card", "wallet", "bank_transfer", "store_credit")
_GRANULARITIES = frozenset({"day", "week", "month", "year"})
# Longest date range a report accepts (~3 years). A single pharmacy never needs more
# in one call, and it bounds the trend rows and the work a request can trigger.
# Shared with the inventory movement / expiry-waste reports.
MAX_REPORT_RANGE_DAYS = 1100
# Hard cap on rows in a CSV export (top rows by spend / value are kept).
CSV_MAX_ROWS = 10_000


def _paid_ratio(alias: str = "") -> str:
    """SQL fraction of an invoice that was actually PAID after its discount.

    The line rows carry ``subtotal + tax_amount`` (the sale writes every line net
    of the concession it took off the VAT-reducing base) and the customer paid
    ``total``, so the ratio is ``total / (subtotal + tax_amount)`` in every era
    and under both readings of the loyalty switch. The previous form inferred the
    era from ``subtotal + tax == total``, which is false for an invoice carrying
    BOTH a manual discount and a loyalty redemption once the switch is off, and
    it refunded those invoices short. Clamped at 1: a credit note never pays back
    more than the customer paid."""
    a = f"{alias}." if alias else ""
    return (
        f"(CASE WHEN {a}subtotal + {a}tax_amount > 0 "
        f"THEN LEAST(1, {a}total / ({a}subtotal + {a}tax_amount)) ELSE 1 END)"
    )


def _bucket_ts(column: str, gran: str) -> str:
    """SQL bucket (a local DATE) of a timestamptz column. `gran` is whitelisted by
    _validate, never user text. Weeks start on SATURDAY (Egypt): shifting by two
    days makes date_trunc's Monday start land on Saturday."""
    if gran == "week":
        return f"(date_trunc('week', {column} + interval '2 days') - interval '2 days')::date"
    return f"date_trunc('{gran}', {column})::date"


def _bucket_date(column: str, gran: str) -> str:
    """Same as _bucket_ts for a plain DATE column (expense_date)."""
    if gran == "week":
        return (
            f"(date_trunc('week', {column}::timestamp + interval '2 days') "
            f"- interval '2 days')::date"
        )
    return f"date_trunc('{gran}', {column})::date"


def _csv_pct(value: object) -> str:
    """A rate column for the CSV: two decimals, or empty when the rate is unknown.

    The API sends rates as numbers, and a number printed straight into a CSV turns 100.00 into
    100.0 - which is the column losing a decimal, not the export tidying up. This is the one
    place the two decimals are the output's business, so it is the one place they are applied.
    """
    if value is None:
        return ""
    return f"{float(cast('float', value)):.2f}"


def _q2(value: object) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q3(value: object) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _validate(date_from: dt.date, date_to: dt.date, granularity: str) -> str:
    if date_from > date_to:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="date_from must be on or before date_to."
        )
    if (date_to - date_from).days >= MAX_REPORT_RANGE_DAYS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Date range is too long (maximum {MAX_REPORT_RANGE_DAYS} days).",
        )
    if granularity not in _GRANULARITIES:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown granularity.")
    return granularity


async def sales_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    granularity: str = "day",
    top_limit: int = 10,
) -> dict[str, object]:
    """A branch's sales over an inclusive local-day range.

    Prices are VAT-inclusive (P2-M6): `total` is what the customer paid, `tax_amount`
    is the VAT extracted from it, `subtotal` is net-of-VAT. Refunds come from the
    returns credit-note ledger (by refund_method), so net_sales = gross − refunds
    mirrors the Z-report's net figure.

    THE DAY IS `business_day` (migration 20261221000600): the day recorded when the
    document was issued, which is also the day the Z reports. Reading `created_at`
    cast in the session's timezone was the old rule, and it put a sale issued just
    after midnight - or after the device's clock stepped - on a different day than
    the drawer that took its cash.

    THE TENDER SPLIT IS THE PAYMENT LINES, not `invoices.payment_method`. A split
    sale stores "mixed" on the invoice and its real methods on its `payments` rows;
    grouping the invoice under "mixed" reported 0.00 cash for a sale that took 10.00
    cash, while the Z - which reads the lines - said 10.00. The rule is the Z's rule
    (cashier_service.day_report): single-method invoices from the invoice, mixed ones
    from their lines, so the two surfaces cannot disagree about the same day.
    """
    gran = _validate(date_from, date_to, granularity)
    # SQL fragments built once from the whitelisted granularity (constants, not input).
    bucket_created = _bucket_date("business_day", gran)
    paid_i = _paid_ratio("i")
    p: dict[str, object] = {
        "b": branch_id,
        "f": date_from,
        "t": date_to,
    }

    # 1) The invoice set's own totals and the tax provenance, from the SAME statement
    # snapshot. The money is summed over `sold`, which holds ONE ROW PER INVOICE, and the
    # item join lives in its own CTE so it can set the rate flags without reaching the
    # money rows. This is not decoration: summing `invoices.total` over a join to
    # `invoice_items` counts the invoice once per line it sold, so a 90.00 sale of three
    # items reported 270.00 while the tender buckets and the daily trend - both read from
    # invoices alone - said 90.00, and the report contradicted itself on one page.
    # Incomplete is contagious: applying a current profile or promoting just the known
    # sales would hide the gap.
    head = (await session.execute(text("""
                WITH sold AS (
                    SELECT id, payment_method, total, subtotal, discount_amount, tax_amount,
                           tax_profile_resolved
                    FROM invoices
                    WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'
                      AND business_day >= :f AND business_day <= :t
                ), rates AS (
                    SELECT BOOL_OR(s.tax_profile_resolved IS NOT TRUE
                                   OR ii.id IS NULL) AS incomplete,
                           BOOL_OR(ii.tax_rate > 0) AS has_positive_rate
                    FROM sold s
                    LEFT JOIN invoice_items ii ON ii.invoice_id = s.id AND NOT ii.is_deleted
                )
                SELECT (SELECT COUNT(*) FROM sold)                          AS n,
                       (SELECT COALESCE(SUM(total), 0) FROM sold)           AS total,
                       (SELECT COALESCE(SUM(subtotal), 0) FROM sold)        AS subtotal,
                       (SELECT COALESCE(SUM(discount_amount), 0) FROM sold) AS discount,
                       (SELECT COALESCE(SUM(tax_amount), 0) FROM sold)      AS tax,
                       (SELECT COUNT(*) FROM sold WHERE payment_method = 'mixed') AS mixed_n,
                       r.incomplete, r.has_positive_rate
                FROM rates r
                """).bindparams(**p))).one()

    gross = _q2(Decimal(str(head.total)))
    subtotal_total = _q2(Decimal(str(head.subtotal)))
    discount_total = _q2(Decimal(str(head.discount)))
    tax_total = _q2(Decimal(str(head.tax)))
    invoice_count = int(head.n)
    # How many sales in the range were split across tenders. The buckets below are money,
    # so one split sale sits in two of them and their counts do not add up to
    # `invoice_count`; this is the number that explains the difference.
    mixed_invoice_count = int(head.mixed_n)

    # 2) The tender split. A single-method invoice counts once under its own method; a
    # split invoice counts once per tender line, because that is what each drawer and
    # card terminal actually took. `n` therefore counts INVOICES for a single method
    # and TENDER LINES for the methods a split sale used - the same meaning the Z gives
    # it, so a reader comparing the two screens is comparing like with like.
    pm_rows = (await session.execute(text("""
                SELECT method, COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total
                FROM (
                    SELECT payment_method AS method, total AS amount
                    FROM invoices
                    WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'
                      AND payment_method <> 'mixed'
                      AND business_day >= :f AND business_day <= :t
                    UNION ALL
                    SELECT p.method, p.amount
                    FROM payments p
                    JOIN invoices i ON i.id = p.invoice_id
                    WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
                      AND i.payment_method = 'mixed' AND NOT p.is_deleted AND p.amount > 0
                      AND i.business_day >= :f AND i.business_day <= :t
                ) t
                GROUP BY method
                ORDER BY method
                """).bindparams(**p))).all()

    pm_seen = {str(r[0]): r for r in pm_rows}
    by_payment: list[dict[str, object]] = [
        {
            "method": method,
            "count": int(pm_seen[method][1]) if method in pm_seen else 0,
            "total": str(_q2(pm_seen[method][2])) if method in pm_seen else str(_ZERO),
        }
        for method in TENDER_METHODS
    ]

    if invoice_count == 0:
        tax_rate_status = "not_applicable"
    elif head.incomplete is not False:
        tax_rate_status = "unread"
    else:
        tax_rate_status = "configured" if head.has_positive_rate else "exempt"

    # 3) Refunds (returns credit-note ledger, by refund_method).
    #
    # A credit note is not all money out of the drawer. A return of a sale on account
    # cancels debt instead of paying it (the negative `credit` tender on the credit note),
    # and an exchange applies part of the note to the replacement sale. The till has always
    # reported the money that actually left (`refunds_cash` = the note minus that relief);
    # this report stated the note's full total under "cash", so on a 30.00 return of a
    # credit sale it claimed 30.00 left a drawer that paid nothing.
    #
    # So: `by_refund_method` is MONEY OUT per method, `refunds_debt_relief` is the part
    # that cancelled debt, and `refunds_total` stays the full credit given (net sales needs
    # it). The identity `Σ by_refund_method + refunds_debt_relief == refunds_total` is
    # asserted in the reconciliation test.
    ref_rows = (await session.execute(text("""
                SELECT r.refund_method,
                       COUNT(*) AS n,
                       COALESCE(SUM(r.total), 0) AS total,
                       COALESCE(SUM(COALESCE(rel.credit_amt, 0)), 0) AS relief,
                       COUNT(*) FILTER (WHERE COALESCE(rel.credit_amt, 0) > 0) AS relief_n,
                       COALESCE(SUM(COALESCE(rel.exchange_amt, 0)), 0) AS exchange,
                       COUNT(*) FILTER (WHERE COALESCE(rel.exchange_amt, 0) > 0) AS exchange_n
                FROM returns r
                LEFT JOIN (
                    -- TWO MOVEMENTS, TWO COLUMNS. `credit` cancels debt and no money moves;
                    -- `exchange` keeps the money and moves goods. Summed together they made one
                    -- line called debt_relief that was true of only one of them - a row whose
                    -- label was narrower than its population, in a money report, which is worse
                    -- figure because a reader trusts the label.
                    SELECT return_id,
                           -SUM(amount) FILTER (WHERE method = 'credit') AS credit_amt,
                           -SUM(amount) FILTER (WHERE method = 'exchange') AS exchange_amt
                    FROM payments
                    WHERE method IN ('credit', 'exchange') AND return_id IS NOT NULL
                      AND NOT is_deleted
                    GROUP BY return_id
                ) rel ON rel.return_id = r.id
                WHERE r.branch_id = :b AND NOT r.is_deleted
                  AND r.business_day >= :f AND r.business_day <= :t
                GROUP BY r.refund_method
                ORDER BY r.refund_method
                """).bindparams(**p))).all()
    ref_seen = {str(r[0]): r for r in ref_rows}
    by_refund: list[dict[str, object]] = []
    refunds_total = _ZERO
    refund_count = 0
    relief_total = _ZERO
    relief_count = 0
    exchange_total = _ZERO
    exchange_count = 0
    for method in REFUND_METHODS:
        r = ref_seen.get(method)
        if r is None:
            by_refund.append({"method": method, "count": 0, "total": str(_ZERO)})
            continue
        n = int(r[1])
        note_total = Decimal(str(r[2]))
        relief = Decimal(str(r[3]))
        exchange = Decimal(str(r[5]))
        by_refund.append(
            {"method": method, "count": n, "total": str(_q2(note_total - relief - exchange))}
        )
        refunds_total += note_total
        relief_total += relief
        relief_count += int(r[4])
        exchange_total += exchange
        exchange_count += int(r[6])
        refund_count += n
    # THE TABLE MUST ADD UP TO THE FIGURE ABOVE IT. A return of a sale on account cancels
    # debt instead of paying it, so it sits in no method's money-out column; left out, the
    # table showed a slice (2,027.00 above a 20.27 row). It is its own row, named for what
    # it is, so the rows sum to `refunds_total`.
    if relief_total != _ZERO:
        by_refund.append(
            {"method": "debt_relief", "count": relief_count, "total": str(_q2(relief_total))}
        )
    # THE EXCHANGE IS ITS OWN LINE, because it is its own movement: the note was applied to a
    # replacement sale, so the money stayed in the drawer and the goods moved. Its label says so.
    if exchange_total != _ZERO:
        by_refund.append(
            {
                "method": "exchange_applied",
                "count": exchange_count,
                "total": str(_q2(exchange_total)),
            }
        )

    # 3b) SETTLEMENTS: days that changed after they were announced (plan ٣.٤/٣.٥).
    # A cancellation performed after its drawer was counted takes its invoice out of this
    # report - the invoice is no longer `completed` - so without this block the period would
    # simply read smaller than the number printed at that day's close, with nothing to explain
    # it. Each settlement is a numbered document on the day it moves; `as_announced` is what
    # the day said when it closed, `settlements_total` is what moved it, and the difference is
    # the live figure above.
    settlement_rows = (await session.execute(text(f"""
                SELECT {bucket_created} AS bucket,
                       COUNT(*)                     AS n,
                       COALESCE(-SUM(c.total), 0)     AS total,
                       COALESCE(-SUM(c.tax_amount), 0) AS tax
                FROM invoice_cancellations c
                WHERE c.branch_id = :b AND NOT c.is_deleted
                  AND c.settlement_number IS NOT NULL
                  AND c.business_day >= :f AND c.business_day <= :t
                GROUP BY bucket
                ORDER BY bucket
                """).bindparams(**p))).all()  # noqa: S608 (gran is whitelisted)
    settlements_by_bucket = {
        r[0].isoformat(): (int(r[1]), _q2(Decimal(str(r[2]))), _q2(Decimal(str(r[3]))))
        for r in settlement_rows
    }
    settlements_total = sum((v[1] for v in settlements_by_bucket.values()), _ZERO)
    settlements_count = sum((v[0] for v in settlements_by_bucket.values()), 0)

    # 4) Time trend, bucketed by the requested granularity. `granularity` is
    # validated against a whitelist (_validate) and the bucket expression is a
    # constant fragment built from it — no request value is ever interpolated.
    trend_rows = (await session.execute(text(f"""
                SELECT {bucket_created} AS bucket,
                       COUNT(*)                AS n,
                       COALESCE(SUM(total), 0) AS total
                FROM invoices
                WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'
                  AND business_day >= :f AND business_day <= :t
                GROUP BY bucket
                ORDER BY bucket
                """).bindparams(**p))).all()  # noqa: S608 (gran is whitelisted)
    trend_by_bucket = {
        r[0].isoformat(): {"count": int(r[1]), "total": _q2(Decimal(str(r[2])))} for r in trend_rows
    }
    # A day whose every invoice was cancelled afterwards has no row in the query above and a
    # settlement row below: it must still appear, or the change it carries is invisible.
    for bucket_key in settlements_by_bucket:
        trend_by_bucket.setdefault(bucket_key, {"count": 0, "total": _ZERO})
    trend = []
    for bucket_key in sorted(trend_by_bucket):
        row = trend_by_bucket[bucket_key]
        settled_n, settled_total, settled_tax = settlements_by_bucket.get(
            bucket_key, (0, _ZERO, _ZERO)
        )
        trend.append(
            {
                "bucket": bucket_key,
                "count": row["count"],
                "total": str(_q2(row["total"])),
                "settlements_count": settled_n,
                "settlements_total": str(settled_total),
                "settlements_tax": str(settled_tax),
                # What the bucket said when it closed: the live figure plus what moved it.
                # Decimal(str(...)) because the bucket dict is typed dict[str, object] and the
                # subtraction is what the typing ratchet named; the value is a Decimal at runtime.
                "total_as_announced": str(_q2(Decimal(str(row["total"])) - settled_total)),
            }
        )

    # 5) Top items by revenue over the range (join items -> invoices for the filter).
    top_items: list[dict[str, object]] = []
    if top_limit > 0:
        top_rows = (await session.execute(text(f"""
                    SELECT ii.medication_id, m.trade_name, m.trade_name_ar,
                           COALESCE(SUM(ii.qty_smallest), 0) AS qty,
                           COALESCE(SUM(ii.line_total * {paid_i}), 0) AS revenue
                    FROM invoice_items ii
                    JOIN invoices i   ON i.id = ii.invoice_id
                    JOIN medications m ON m.id = ii.medication_id
                    WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
                      AND i.business_day >= :f AND i.business_day <= :t
                    GROUP BY ii.medication_id, m.trade_name, m.trade_name_ar
                    ORDER BY revenue DESC, qty DESC
                    LIMIT :lim
                    """).bindparams(**p, lim=top_limit))).all()  # noqa: S608 (constant fragment)
        top_items = [
            {
                "medication_id": str(r[0]),
                "name": r[1],
                "name_ar": r[2],
                "qty_smallest": str(_q3(r[3])),
                "revenue": str(_q2(r[4])),
            }
            for r in top_rows
        ]

    net = gross - refunds_total
    avg_invoice = _q2(gross / invoice_count) if invoice_count else _ZERO

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "granularity": gran,
        # Every money figure here is VAT-INCLUSIVE and AFTER the loyalty discount
        # (top_items revenue included, so the items reconcile with gross_sales).
        "basis": "vat_inclusive",
        "summary": {
            "gross_sales": str(_q2(gross)),
            "subtotal": str(_q2(subtotal_total)),
            "discount_total": str(_q2(discount_total)),
            "tax_total": str(_q2(tax_total)),
            "tax_rate_status": tax_rate_status,
            "refunds_total": str(_q2(refunds_total)),
            "refunds_debt_relief": str(_q2(relief_total)),
            "refunds_exchange_applied": str(_q2(exchange_total)),
            "net_sales": str(_q2(net)),
            # THE DAYS THAT CHANGED AFTER THEY CLOSED (plan ٣.٤/٣.٥). Negative totals: a
            # cancellation removes from the day it belonged to, and it does so through a
            # numbered document rather than by making the figure smaller on its own.
            "settlements_total": str(_q2(settlements_total)),
            "settlements_count": settlements_count,
            "gross_sales_as_announced": str(_q2(gross - settlements_total)),
            "invoice_count": invoice_count,
            "refund_count": refund_count,
            "avg_invoice": str(avg_invoice),
        },
        # A split sale is money in two places: the buckets above are the money, and this
        # is the count that says why their counts do not add up to `invoice_count`.
        "mixed_invoice_count": mixed_invoice_count,
        "by_payment_method": by_payment,
        "by_refund_method": by_refund,
        "trend": trend,
        "top_items": top_items,
    }


def _margin_pct(profit: Decimal, revenue: Decimal) -> float | None:
    """Margin percent as a number, or None when there is no revenue to express a margin
    against (an empty range, or fully refunded sales).

    A number, like every other rate in this API. The two decimals a report shows are the
    client's to render - `formatPercent` does it - and the CSV export formats its own
    columns to two decimals. Carrying the string here instead would make one type mean two
    things across the API: the catalog coverage rates are floats, and a client that reads
    rates from both surfaces would be parsing one of them.

    The division is done in Decimal and rounded to two places BEFORE the conversion, so the
    float carries the same value the string used to and 33.335 cannot round differently on
    the two sides. Null rather than zero because a margin against no revenue is unknown.
    """
    if revenue == 0:
        return None
    return float(_q2(profit / revenue * 100))


async def profit_loss_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    granularity: str = "day",
    top_limit: int = 10,
) -> dict[str, object]:
    """A branch's profit & loss over an inclusive local-day range.

    P&L chain (per the approved D3 basis): net revenue = Σ invoices.subtotal
    (net of VAT) scaled by the paid ratio total/(total+discount) so the loyalty
    redemption discount reduces revenue pro rata − Σ returns.subtotal (credit
    notes, which already carry the discounted refund); COGS = Σ
    invoice_items.qty_smallest × invoice_items.unit_cost (the frozen sale-time
    cost) − the same product over return_items; gross profit = net revenue − net
    COGS; operating profit = gross profit − expenses (by expense_date, a local
    DATE — no time-of-day semantics). Margins are per-row profit/revenue, None where revenue is 0.

    Every aggregation follows the same access pattern as sales_report: a branch
    equality plus an inclusive `business_day` window, served by
    ix_invoices_branch_business_day / ix_returns_branch_business_day, so the daily
    P&L sits inside the same < 3s budget as the daily sales report.
    """
    gran = _validate(date_from, date_to, granularity)
    # SQL fragments built once from the whitelisted granularity (constants, not input).
    bucket_created = _bucket_date("business_day", gran)
    bucket_i_created = _bucket_date("i.business_day", gran)
    bucket_r_created = _bucket_date("r.business_day", gran)
    bucket_expense = _bucket_date("expense_date", gran)
    paid = _paid_ratio()
    paid_i = _paid_ratio("i")
    p: dict[str, object] = {
        "b": branch_id,
        "f": date_from,
        "t": date_to,
    }

    def _bucket(row: Sequence[object]) -> str:
        return cast("dt.date", row[0]).isoformat()

    # 1) Sales revenue per bucket (also the summary's revenue side): subtotal is
    #    net of VAT; refunded credit notes are subtracted from it (query 2).
    sales_rows = (await session.execute(text(f"""
                SELECT {bucket_created} AS bucket,
                       COUNT(*)                  AS n,
                       COALESCE(SUM(subtotal * {paid}), 0) AS subtotal
                FROM invoices
                WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'
                  AND business_day >= :f AND business_day <= :t
                GROUP BY bucket
                """).bindparams(**p))).all()  # noqa: S608 (constant fragments)
    sales_by_bucket = {_bucket(r): (int(r[1]), Decimal(str(r[2]))) for r in sales_rows}

    # 2) Refunds per bucket (returns credit-note ledger).
    refund_rows = (await session.execute(text(f"""
                SELECT {bucket_created} AS bucket,
                       COUNT(*)                  AS n,
                       COALESCE(SUM(subtotal), 0) AS subtotal
                FROM returns
                WHERE branch_id = :b AND NOT is_deleted
                  AND business_day >= :f AND business_day <= :t
                GROUP BY bucket
                """).bindparams(**p))).all()  # noqa: S608 (constant fragments)
    refunds_by_bucket = {_bucket(r): (int(r[1]), Decimal(str(r[2]))) for r in refund_rows}

    # 3) COGS of sold goods per bucket: each invoice_item is a BATCH SLICE that
    #    froze the unit cost it was sold at (invoice_items.unit_cost, D3).
    cogs_rows = (await session.execute(text(f"""
                SELECT {bucket_i_created} AS bucket,
                       COALESCE(SUM(ii.qty_smallest * ii.unit_cost), 0) AS cogs
                FROM invoice_items ii
                JOIN invoices i ON i.id = ii.invoice_id
                WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
                  AND NOT ii.is_deleted
                  AND i.business_day >= :f AND i.business_day <= :t
                GROUP BY bucket
                """).bindparams(**p))).all()  # noqa: S608 (constant fragments)
    sold_cogs_by_bucket = {_bucket(r): Decimal(str(r[1])) for r in cogs_rows}

    # 4) COGS given back per bucket: return_items.unit_cost is copied from the
    #    ORIGINAL sale line (return_service), so the returned units cost exactly
    #    what the original sale costed them at.
    ret_cogs_rows = (await session.execute(text(f"""
                SELECT {bucket_r_created} AS bucket,
                       COALESCE(SUM(ri.qty_smallest * ri.unit_cost), 0) AS cogs
                FROM return_items ri
                JOIN returns r ON r.id = ri.return_id
                WHERE r.branch_id = :b AND NOT r.is_deleted AND NOT ri.is_deleted
                  AND r.business_day >= :f AND r.business_day <= :t
                GROUP BY bucket
                """).bindparams(**p))).all()  # noqa: S608 (constant fragments)
    returned_cogs_by_bucket = {_bucket(r): Decimal(str(r[1])) for r in ret_cogs_rows}

    # 5) Expenses per bucket. expense_date is a local DATE (no timezone), so the
    #    inclusive BETWEEN needs no half-open dance.
    exp_rows = (await session.execute(text(f"""
                SELECT {bucket_expense} AS bucket,
                       COALESCE(SUM(amount), 0) AS total
                FROM expenses
                WHERE branch_id = :b AND NOT is_deleted
                  AND expense_date >= :f AND expense_date <= :t
                GROUP BY bucket
                """).bindparams(b=branch_id, f=date_from, t=date_to))).all()  # noqa: S608
    expenses_by_bucket = {_bucket(r): Decimal(str(r[1])) for r in exp_rows}

    # 5b) STOCK LOSS, AS ITS OWN LINE AND AT THE BATCH'S COST (5.12). A box that expires or is
    # written off damaged leaves the shelf and returns nothing: before this it reduced no line of
    # the P&L at all, so a month of expiry looked exactly like a month of good trading. Valued at
    # the batch's own purchase_price - the cost that batch was received at - so the loss is what the
    # pharmacy paid for it, not today's replacement price.
    #
    # THE DAY IS THE MOVEMENT'S OWN (20261229001300), recorded when it was written, not derived
    # from created_at at read time: a derived day moves when the thing it derives from moves, so
    # correcting a pharmacy's zone would re-file last month's write-offs and change a closed
    # month's P&L. The column is written by the model's default (pharmacy_today, the same rule a
    # sale uses) and backfilled once for the rows that predate it.
    # A WRITE-OFF WHOSE COST IS UNKNOWN IS NAMED, NOT FOLDED INTO ZERO. The line used to value
    # every write-off at the batch's purchase_price and COALESCE the sum to 0, so a month whose
    # only write-offs sat on unpriced batches - an opening balance with no invoice, a batch
    # received without a price - reported a stock loss of exactly zero. That is a wrong number in a
    # money report, not a missing one.
    #
    # The movement's own unit_cost is the primary source, because it is the cost at the moment
    # value moved (20270101010000); the batch price is the fallback for movements that predate the
    # column. Where the effective cost is NULL the write-off is NAMED - counted, with its quantity
    # and its batches - rather than folded into the sum as nothing.
    #
    # NULL IS NOW A STATE THE TREE CAN WRITE (20270101030000). Before that column, a lot with no
    # invoice carried 0.00 like any other price and the write-off was worth 0.00 in this sum with
    # nothing to say about it; the interim rule named a zero, which also named a genuine free lot -
    # a false alarm. Now the movement carries NULL exactly when the batch's cost_source is
    # 'unknown', and a zero a person asserted stays a zero and stays silent.
    loss_row = (await session.execute(text("""
                WITH loss AS (
                  SELECT
                    -sm.quantity_delta AS qty,
                    -- THE FALLBACK IS ONLY AS GOOD AS ITS PROVENANCE. The batch's price stands in
                    -- for a movement that predates the column only when the batch says where that
                    -- price came from; an 'unknown' batch has no price anyone recorded, and using
                    -- its figure would put a placeholder back into a money report as if it were a
                    -- cost - which is the defect this line exists to end.
                    COALESCE(
                      sm.unit_cost,
                      CASE WHEN mb.cost_source <> 'unknown' THEN mb.purchase_price END
                    ) AS cost,
                    mb.id AS batch_id
                  FROM stock_movements sm
                  JOIN medication_batches mb ON mb.id = sm.batch_id
                  WHERE sm.branch_id = :b AND NOT sm.is_deleted
                    AND sm.movement_type = 'expiry_writeoff'
                    AND sm.business_day >= :f AND sm.business_day <= :t
                )
                SELECT
                  COALESCE(
                    SUM(qty * cost) FILTER (WHERE cost IS NOT NULL),
                    0
                  ) AS valued,
                  COUNT(*) FILTER (WHERE cost IS NULL) AS unpriced_movements,
                  COALESCE(
                    SUM(qty) FILTER (WHERE cost IS NULL),
                    0
                  ) AS unpriced_quantity,
                  COUNT(DISTINCT batch_id) FILTER (WHERE cost IS NULL) AS unpriced_batches
                FROM loss
                """).bindparams(b=branch_id, f=date_from, t=date_to))).one()
    stock_loss = _q2(Decimal(str(loss_row.valued)))
    unpriced_writeoffs = {
        "movements": int(loss_row.unpriced_movements or 0),
        "quantity": str(_q2(Decimal(str(loss_row.unpriced_quantity or 0)))),
        "batches": int(loss_row.unpriced_batches or 0),
    }

    # 5c) THE DRAWER DIFFERENCES, AS THEIR OWN LINE (5.4/5.5). The frozen discrepancy on each closed
    # session was never posted anywhere: staff_service summed it, alerts raised a critical
    # alert, and
    # no report carried the money - so a pharmacy could be short every month and no figure said so.
    # Booked as an EXPENSE it would be indistinguishable from a purchase, and the first bad week
    # would read as overspending; so it is its own line beside expenses_total, computed from the
    # FROZEN discrepancy of closed sessions (never recomputed from live expected/counted values, or
    # a session closed in March would report a different number in June). Signed convention, as
    # agreed: a shortage is positive and an overage negative - «العجز موجب والزيادة سالبة».
    diff_row = (await session.execute(text("""
                SELECT COUNT(*), COALESCE(SUM(discrepancy), 0)
                FROM cash_sessions
                WHERE branch_id = :b AND NOT is_deleted AND status = 'closed'
                  AND business_day >= :f AND business_day <= :t
                """).bindparams(b=branch_id, f=date_from, t=date_to))).one()
    cash_difference_count = int(diff_row[0])
    # THE SIGN IS FLIPPED ON PURPOSE. cash_sessions.discrepancy is counted - expected, so a SHORT
    # drawer is negative there; the agreed convention for this line is the opposite - «العجز موجب
    # والزيادة سالبة», a shortage positive and an overage negative - because the owner reads it as a
    # loss. Negating here keeps the stored figure as the drawer computed it and the report in the
    # language the pharmacy agreed.
    cash_differences = _q2(-Decimal(str(diff_row[1])))

    # 6) Sold-side per-item economics (top-N by profit happens in Python after
    #    returns are netted in — SQL-side LIMIT would miss high-profit items
    #    whose gross revenue is small). Per-line net revenue is
    #    line_total − tax_amount, the exact decomposition of invoices.subtotal.
    sold_item_rows = (await session.execute(text(f"""
                SELECT ii.medication_id, m.trade_name, m.trade_name_ar, m.category_id,
                       SUM(ii.qty_smallest)              AS qty,
                       SUM((ii.line_total - ii.tax_amount) * {paid_i}) AS revenue,
                       SUM(ii.qty_smallest * ii.unit_cost) AS cogs
                FROM invoice_items ii
                JOIN invoices i ON i.id = ii.invoice_id
                JOIN medications m ON m.id = ii.medication_id
                WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
                  AND NOT ii.is_deleted
                  AND i.business_day >= :f AND i.business_day <= :t
                GROUP BY ii.medication_id, m.trade_name, m.trade_name_ar, m.category_id
                """).bindparams(**p))).all()  # noqa: S608 (constant fragments)

    ret_item_rows = (await session.execute(text("""
                SELECT ri.medication_id,
                       SUM(ri.qty_smallest)               AS qty,
                       SUM(ri.line_total - ri.tax_amount) AS refunded,
                       SUM(ri.qty_smallest * ri.unit_cost) AS cogs
                FROM return_items ri
                JOIN returns r ON r.id = ri.return_id
                WHERE r.branch_id = :b AND NOT r.is_deleted AND NOT ri.is_deleted
                  AND r.business_day >= :f AND r.business_day <= :t
                GROUP BY ri.medication_id
                """).bindparams(**p))).all()
    returned_by_med: dict[str, tuple[Decimal, Decimal, Decimal]] = {
        str(r[0]): (Decimal(str(r[1])), Decimal(str(r[2])), Decimal(str(r[3])))
        for r in ret_item_rows
    }

    # Net per-medication economics (sold minus returned), shared by the per-item
    # AND per-category views — both group the same facts under different keys.
    net_by_med: dict[str, dict[str, object]] = {}
    for r in sold_item_rows:
        net_by_med[str(r[0])] = {
            "name": r[1],
            "name_ar": r[2],
            "category_id": r[3],
            "qty": Decimal(str(r[4])),
            "revenue": Decimal(str(r[5])),
            "cogs": Decimal(str(r[6])),
        }
    for med_key, (qty, refunded, ret_cogs) in returned_by_med.items():
        entry = net_by_med.setdefault(
            med_key,
            {
                "name": None,
                "name_ar": None,
                "category_id": None,
                "qty": Decimal(0),
                "revenue": _ZERO,
                "cogs": _ZERO,
            },
        )
        entry["qty"] = cast("Decimal", entry["qty"]) - qty
        entry["revenue"] = cast("Decimal", entry["revenue"]) - refunded
        entry["cogs"] = cast("Decimal", entry["cogs"]) - ret_cogs

    # Category names for the per-category view (cheap single lookup by ids).
    cat_ids = {e["category_id"] for e in net_by_med.values() if e["category_id"]}
    cat_names: dict[str, tuple[object, object]] = {}
    if cat_ids:
        name_rows = (await session.execute(text("""
                    SELECT id, name_ar, name_en FROM categories WHERE id = ANY(:ids)
                    """).bindparams(ids=list(cat_ids)))).all()
        cat_names = {str(r[0]): (r[1], r[2]) for r in name_rows}

    # ---- per-item (top N by NET profit, returns already netted) ----
    item_rows: list[dict[str, object]] = []
    for med_key, entry in net_by_med.items():
        revenue = cast("Decimal", entry["revenue"])
        cogs = cast("Decimal", entry["cogs"])
        profit = revenue - cogs
        item_rows.append(
            {
                "medication_id": med_key,
                "name": entry["name"],
                "name_ar": entry["name_ar"],
                "qty_smallest": str(_q3(cast("Decimal", entry["qty"]))),
                "revenue": str(_q2(revenue)),
                "cogs": str(_q2(cogs)),
                "profit": str(_q2(profit)),
                "margin_percent": _margin_pct(profit, revenue),
            }
        )
    item_rows.sort(
        key=lambda row: (Decimal(str(row["profit"])), Decimal(str(row["revenue"]))),
        reverse=True,
    )
    if top_limit >= 0:
        item_rows = item_rows[:top_limit]

    # ---- per-category (medications.category_id; NULL → uncategorized) ----
    by_cat: dict[str, dict[str, Decimal]] = {}
    for entry in net_by_med.values():
        cat_id = entry["category_id"]
        key = str(cat_id) if cat_id else ""
        agg = by_cat.setdefault(key, {"revenue": _ZERO, "cogs": _ZERO})
        agg["revenue"] += cast("Decimal", entry["revenue"])
        agg["cogs"] += cast("Decimal", entry["cogs"])
    category_rows: list[dict[str, object]] = []
    for key, agg in by_cat.items():
        names = cat_names.get(key, (None, None)) if key else (None, None)
        profit = agg["revenue"] - agg["cogs"]
        category_rows.append(
            {
                "category_id": key or None,
                "name_ar": names[0],
                "name_en": names[1],
                "revenue": str(_q2(agg["revenue"])),
                "cogs": str(_q2(agg["cogs"])),
                "profit": str(_q2(profit)),
                "margin_percent": _margin_pct(profit, agg["revenue"]),
            }
        )
    category_rows.sort(key=lambda row: (row["name_ar"] is None, row["name_ar"] or ""))

    # ---- expenses by category (names joined for the UI table) ----
    exp_cat_rows = (await session.execute(text("""
                SELECT ec.id, ec.name_ar, ec.name_en,
                       COALESCE(SUM(e.amount), 0) AS total
                FROM expenses e
                JOIN expense_categories ec ON ec.id = e.expense_category_id
                WHERE e.branch_id = :b AND NOT e.is_deleted
                  AND e.expense_date >= :f AND e.expense_date <= :t
                GROUP BY ec.id, ec.name_ar, ec.name_en
                ORDER BY total DESC, ec.name_ar
                """).bindparams(b=branch_id, f=date_from, t=date_to))).all()
    by_expense_category = [
        {
            "expense_category_id": str(r[0]),
            "name_ar": r[1],
            "name_en": r[2],
            "total": str(_q2(r[3])),
        }
        for r in exp_cat_rows
    ]

    # ---- assemble summary + merged trend ----
    gross_sales_subtotal = sum((v[1] for v in sales_by_bucket.values()), _ZERO)
    refunds_subtotal = sum((v[1] for v in refunds_by_bucket.values()), _ZERO)
    cogs_sold = sum(sold_cogs_by_bucket.values(), _ZERO)
    cogs_returned = sum(returned_cogs_by_bucket.values(), _ZERO)
    expenses_total = sum(expenses_by_bucket.values(), _ZERO)

    net_revenue = gross_sales_subtotal - refunds_subtotal
    net_cogs = cogs_sold - cogs_returned
    gross_profit = net_revenue - net_cogs
    operating_profit = gross_profit - expenses_total - stock_loss - cash_differences

    invoice_count = sum(v[0] for v in sales_by_bucket.values())
    refund_count = sum(v[0] for v in refunds_by_bucket.values())

    buckets = sorted(
        set(sales_by_bucket)
        | set(refunds_by_bucket)
        | set(sold_cogs_by_bucket)
        | set(returned_cogs_by_bucket)
        | set(expenses_by_bucket)
    )
    trend: list[dict[str, object]] = []
    for b in buckets:
        revenue = sales_by_bucket.get(b, (0, _ZERO))[1] - refunds_by_bucket.get(b, (0, _ZERO))[1]
        cogs = sold_cogs_by_bucket.get(b, _ZERO) - returned_cogs_by_bucket.get(b, _ZERO)
        profit = revenue - cogs
        trend.append(
            {
                "bucket": b,
                "revenue": str(_q2(revenue)),
                "cogs": str(_q2(cogs)),
                "gross_profit": str(_q2(profit)),
                "expenses": str(_q2(expenses_by_bucket.get(b, _ZERO))),
            }
        )

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "granularity": gran,
        # NET OF VAT and AFTER the loyalty discount (profit is measured on revenue
        # excluding VAT). The sales report is VAT-inclusive; see its `basis`.
        "basis": "net_of_vat_after_discount",
        "summary": {
            "gross_sales_subtotal": str(_q2(gross_sales_subtotal)),
            "refunds_subtotal": str(_q2(refunds_subtotal)),
            "net_revenue": str(_q2(net_revenue)),
            "cogs_sold": str(_q2(cogs_sold)),
            "cogs_returned": str(_q2(cogs_returned)),
            "net_cogs": str(_q2(net_cogs)),
            "gross_profit": str(_q2(gross_profit)),
            "gross_margin_percent": _margin_pct(gross_profit, net_revenue),
            "expenses_total": str(_q2(expenses_total)),
            # WHAT LEFT THE SHELF WITHOUT SELLING (5.12): expiry and damage at the movement's
            # own cost where it was recorded, the batch's price where it was not, and NAMED where
            # neither exists - never a zero that reads like a month with no loss.
            "stock_loss": str(stock_loss),
            **(
                {
                    "stock_loss_unpriced_writeoffs": unpriced_writeoffs,
                    # THE FLAG GOES ON THE FIGURE THAT INHERITED THE GAP, NOT ONLY ON THE INPUT.
                    # stock_loss is a SUM over the rows that could be priced, so an unpriced
                    # write-off is ignored by it and the number reads healthy while being smaller
                    # than the truth. operating_profit is computed from that number
                    # (gross_profit - expenses_total - stock_loss - cash_differences), so it is
                    # higher than the truth by the same unknown amount - and a reader who reads
                    # the profit line and not the loss line would never know.
                    "operating_profit_excludes_unpriced_writeoffs": True,
                    "stock_loss_note": (
                        f"{unpriced_writeoffs['movements']} write-off movement(s) in this range "
                        "carry no recorded cost - no unit_cost on the movement, and no purchase "
                        "price the batch can vouch for - so they add nothing to stock_loss and "
                        "operating_profit is higher than the truth by an unknown amount: the stock "
                        "left the shelf and its value is not in the books"
                    ),
                }
                if unpriced_writeoffs["movements"]
                else {}
            ),
            # NO ZERO LINE (5.4/5.5): a month with no drawer difference carries no key at all, so a
            # reader is never shown 0.00 beside the profit and left to wonder what it means.
            **({"cash_differences": str(cash_differences)} if cash_difference_count else {}),
            "cash_difference_sessions": cash_difference_count,
            "operating_profit": str(_q2(operating_profit)),
            "invoice_count": invoice_count,
            "refund_count": refund_count,
        },
        "by_expense_category": by_expense_category,
        "by_category": category_rows,
        "top_items": item_rows,
        "trend": trend,
    }


async def profit_loss_csv(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    granularity: str = "day",
) -> str:
    """The P&L trend as a spreadsheet-ready CSV (one row per period bucket).

    Reuses profit_loss_report as the single source of aggregation truth
    (top-items join skipped — top_limit=0). A UTF-8 BOM is prepended so Excel
    renders Arabic headers/currency correctly on double-click.
    """
    report = await profit_loss_report(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
        top_limit=0,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["period", "revenue", "cogs", "gross_profit", "expenses"])
    trend = cast("list[dict[str, object]]", report["trend"])
    for row in trend:
        writer.writerow(
            [row["bucket"], row["revenue"], row["cogs"], row["gross_profit"], row["expenses"]]
        )
    return "\ufeff" + buf.getvalue()


async def sales_report_csv(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    granularity: str = "day",
) -> str:
    """The sales trend as a spreadsheet-ready CSV (one row per period bucket).

    Reuses sales_report as the single source of aggregation truth (top-items join
    skipped — top_limit=0). A UTF-8 BOM is prepended so Excel renders Arabic
    headers/currency correctly on double-click.
    """
    report = await sales_report(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
        top_limit=0,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["period", "invoice_count", "gross_total"])
    trend = cast("list[dict[str, object]]", report["trend"])
    for row in trend:
        writer.writerow([row["bucket"], row["count"], row["total"]])
    return "\ufeff" + buf.getvalue()


# ============================== P3-M5 — suppliers ==============================
#
# Definitions (kept explicit because "fill rate" means different things):
#   * po_count / ordered_value      — NON-CANCELLED orders in range (any status):
#                                     the purchasing activity level.
#   * fill_rate / full_supply /     — computed ONLY over orders whose delivery has
#     avg_lead_time                   actually begun or finished (status in
#                                     'received' | 'partially_received'). A pending
#                                     or awaiting-receipt order says nothing about
#                                     the supplier's delivery quality yet.
#   * full_supply_rate              — share of those delivered orders that arrived
#                                     COMPLETE (status = 'received').
#   * fill_rate                     — Σ qty_received / Σ qty_ordered (line level,
#                                     smallest units) over the same orders.
#   * avg_lead_time_days            — approval → LAST purchase_in receipt movement
#                                     (stock_movements.reference_type='purchase_
#                                     order'), averaged per order that has one.


async def supplier_performance_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    limit: int = 0,
) -> dict[str, object]:
    """A branch's purchasing activity and supplier delivery performance.

    POs are filtered by ORDER_DATE (the business date, a local DATE like
    expense_date — not created_at). Reuse: the receipt moment comes from the
    append-only stock_movements ledger (reference_type='purchase_order'), NOT
    from any report-side bookkeeping. `limit` caps the ranked supplier rows
    (the ≤100 page-size convention); 0 = unlimited — the CSV export path.
    """
    _validate(date_from, date_to, "day")
    p: dict[str, object] = {"b": branch_id, "f": date_from, "t": date_to}

    # 1) Per-supplier order activity + delivered-order counts.
    po_rows = (await session.execute(text("""
                SELECT po.supplier_id, s.name,
                       COUNT(*)                                  AS po_count,
                       COALESCE(SUM(po.total), 0)                AS ordered_value,
                       COUNT(*) FILTER (WHERE po.status = 'received')            AS full_count,
                       COUNT(*) FILTER (WHERE po.status = 'partially_received')  AS partial_count
                FROM purchase_orders po
                JOIN suppliers s ON s.id = po.supplier_id
                WHERE po.branch_id = :b AND NOT po.is_deleted AND po.status <> 'cancelled'
                  AND po.order_date >= :f AND po.order_date <= :t
                GROUP BY po.supplier_id, s.name
                """).bindparams(**p))).all()

    # 2) Line-level ordered/received quantities and received value, same scope.
    line_rows = (await session.execute(text("""
                SELECT po.supplier_id,
                       COALESCE(SUM(pi.qty_ordered), 0)   AS qty_ordered,
                       COALESCE(SUM(pi.qty_received), 0)  AS qty_received,
                       COALESCE(SUM(pi.qty_received * pi.unit_cost), 0) AS received_value
                FROM purchase_orders po
                JOIN purchase_items pi ON pi.purchase_order_id = po.id
                WHERE po.branch_id = :b AND NOT po.is_deleted AND NOT pi.is_deleted
                  AND po.status IN ('received', 'partially_received')
                  AND po.order_date >= :f AND po.order_date <= :t
                GROUP BY po.supplier_id
                """).bindparams(**p))).all()
    lines_by_supplier = {str(r[0]): r for r in line_rows}

    # 3) Lead time per supplier: approval → last receipt movement for that PO.
    #    SUM + COUNT (not AVG) so the summary can compute the ORDER-WEIGHTED
    #    portfolio average instead of an average-of-supplier-averages, which a
    #    one-order supplier would dominate.
    lead_rows = (await session.execute(text("""
                SELECT po.supplier_id,
                       SUM(EXTRACT(EPOCH FROM (m.last_ts - po.approved_at)) / 86400) AS lead_sum,
                       COUNT(*) AS lead_count
                FROM purchase_orders po
                JOIN (
                    SELECT sm.reference_id AS po_id, MAX(sm.created_at) AS last_ts
                    FROM stock_movements sm
                    WHERE sm.branch_id = :b AND sm.movement_type = 'purchase_in'
                      AND sm.reference_type = 'purchase_order' AND NOT sm.is_deleted
                    GROUP BY sm.reference_id
                ) m ON m.po_id = po.id
                WHERE po.branch_id = :b AND NOT po.is_deleted
                  AND po.status IN ('received', 'partially_received')
                  AND po.approved_at IS NOT NULL
                  AND po.order_date >= :f AND po.order_date <= :t
                GROUP BY po.supplier_id
                """).bindparams(**p))).all()
    lead_by_supplier = {str(r[0]): (Decimal(str(r[1])), int(r[2])) for r in lead_rows}

    def _pct(numerator: Decimal, denominator: Decimal) -> float | None:
        """A rate as a number, null when there is nothing to divide by.

        Same rule as `_margin_pct`: rounded to two decimals in Decimal, then converted, so the
        CSV export can format 100.00 from the same value every other surface reads as a number.
        """
        return None if denominator == 0 else float(_q2(numerator / denominator * 100))

    suppliers: list[dict[str, object]] = []
    for r in po_rows:
        key = str(r[0])
        lines = lines_by_supplier.get(key)
        qty_ordered = Decimal(str(lines[1])) if lines else Decimal(0)
        qty_received = Decimal(str(lines[2])) if lines else Decimal(0)
        received_value = Decimal(str(lines[3])) if lines else Decimal(0)
        full_count = int(r[4])
        partial_count = int(r[5])
        delivered = Decimal(full_count + partial_count)
        lead_pair = lead_by_supplier.get(key)
        lead_str = (
            None
            if lead_pair is None
            else str((lead_pair[0] / Decimal(lead_pair[1])).quantize(Decimal("0.1")))
        )
        suppliers.append(
            {
                "supplier_id": key,
                "name": r[1],
                "po_count": int(r[2]),
                "ordered_value": str(_q2(r[3])),
                "received_value": str(_q2(received_value)),
                "fill_rate_percent": _pct(qty_received, qty_ordered),
                "full_supply_rate_percent": _pct(Decimal(full_count), delivered),
                "avg_lead_time_days": lead_str,
            }
        )
    suppliers.sort(key=lambda row: Decimal(str(row["ordered_value"])), reverse=True)
    suppliers = suppliers[:limit] if limit > 0 else suppliers[:CSV_MAX_ROWS]

    total_ordered = sum((Decimal(str(r[3])) for r in po_rows), _ZERO)
    total_received = sum((Decimal(str(lines[3])) for lines in lines_by_supplier.values()), _ZERO)
    full_total = sum(int(r[4]) for r in po_rows)
    partial_total = sum(int(r[5]) for r in po_rows)
    delivered_total = full_total + partial_total

    # Portfolio-wide rates: quantity-weighted fill, order-weighted full supply,
    # and an ORDER-weighted lead-time average (Σ sums / Σ counts — not an
    # average of the per-supplier averages above).
    all_qty_ordered = sum((Decimal(str(v[1])) for v in lines_by_supplier.values()), _ZERO)
    all_qty_received = sum((Decimal(str(v[2])) for v in lines_by_supplier.values()), _ZERO)
    lead_sum = sum((v[0] for v in lead_by_supplier.values()), Decimal(0))
    lead_count = sum(v[1] for v in lead_by_supplier.values())
    avg_lead = (
        str((lead_sum / Decimal(lead_count)).quantize(Decimal("0.1"))) if lead_count else None
    )

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "summary": {
            "supplier_count": len(po_rows),
            "po_count": sum(int(r[2]) for r in po_rows),
            "total_ordered_value": str(_q2(total_ordered)),
            "total_received_value": str(_q2(total_received)),
            "fill_rate_percent": _pct(all_qty_received, all_qty_ordered),
            "full_supply_rate_percent": _pct(Decimal(full_total), Decimal(delivered_total)),
            "avg_lead_time_days": avg_lead,
            "received_po_count": delivered_total,
        },
        "suppliers": suppliers,
    }


async def supplier_performance_csv(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
) -> str:
    """The supplier performance table as CSV (one row per supplier)."""
    report = await supplier_performance_report(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "supplier",
            "po_count",
            "ordered_value",
            "received_value",
            "fill_rate_percent",
            "full_supply_rate_percent",
            "avg_lead_time_days",
        ]
    )
    suppliers = cast("list[dict[str, object]]", report["suppliers"])
    for row in suppliers:
        writer.writerow(
            [
                # Supplier names are free text created by narrower roles than the
                # reports.export audience — neutralize CSV formula injection.
                csv_safe(cast("str", row["name"])),
                row["po_count"],
                row["ordered_value"],
                row["received_value"],
                _csv_pct(row["fill_rate_percent"]),
                _csv_pct(row["full_supply_rate_percent"]),
                row["avg_lead_time_days"] or "",
            ]
        )
    return "\ufeff" + buf.getvalue()


# ============================== P3-M5 — customers ==============================
#
# RFM (simplified, MVP): the three components are reported raw —
#   R (recency)   = days since the customer's LAST completed purchase in range,
#   F (frequency) = completed invoice count in range,
#   M (monetary)  = net spend = Σ invoices.subtotal − Σ returns.subtotal
#                   (credit notes carry the original invoice's customer_id, so
#                   refunds net against the right customer).
# No arbitrary scoring buckets — the dashboard sorts by M and shows R/F/M.
# Per-customer purchase-history drill-down already exists (customer_service.
# customer_history on the /customers screen) and is deliberately NOT re-derived.


async def customer_analytics_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    top_limit: int = 10,
    skip: int = 0,
) -> dict[str, object]:
    """A branch's customer purchasing analytics over an inclusive local-day range.

    Money is what the customer actually PAID (invoices.total / returns.total:
    VAT-inclusive, after the loyalty discount) — the same basis as the sales
    report. `top_limit` > 0 pages the ranked rows (skip/limit); 0 = the CSV path,
    capped at CSV_MAX_ROWS.

    Walk-in sales (invoice.customer_id IS NULL) have no customer to attribute
    them to and are excluded. Loyalty balances are the customers table's
    current derived balance (the ledger is the truth — a point-in-time read,
    NOT range-scoped, matching how the /customers screen displays it).
    """
    _validate(date_from, date_to, "day")
    p: dict[str, object] = {
        "b": branch_id,
        "f": date_from,
        "t": date_to,
    }

    # 1) Sales per customer (completed invoices only — same convention as the
    #    sales/P&L reports). last_purchase/recency are computed IN SQL (the
    #    ::date cast uses the session TimeZone — the same local-midnight
    #    convention as date_trunc above), never mixed with Python's clock.
    sold_rows = (await session.execute(text("""
                SELECT i.customer_id,
                       COUNT(DISTINCT i.id)   AS invoice_count,
                       COALESCE(SUM(i.total), 0) AS gross_spend,
                       MAX(i.business_day) AS last_purchase,
                       CURRENT_DATE - MAX(i.business_day) AS recency_days
                FROM invoices i
                WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
                  AND i.customer_id IS NOT NULL
                  AND i.business_day >= :f AND i.business_day <= :t
                GROUP BY i.customer_id
                """).bindparams(**p))).all()

    # 2) Refunds per customer (credit notes carry the invoice's customer_id).
    refund_rows = (await session.execute(text("""
                SELECT r.customer_id,
                       COUNT(*)                     AS refund_count,
                       COALESCE(SUM(r.total), 0) AS refunded
                FROM returns r
                WHERE r.branch_id = :b AND NOT r.is_deleted AND r.customer_id IS NOT NULL
                  AND r.business_day >= :f AND r.business_day <= :t
                GROUP BY r.customer_id
                """).bindparams(**p))).all()
    refunds_by_customer = {str(r[0]): (int(r[1]), Decimal(str(r[2]))) for r in refund_rows}
    sold_by_customer = {
        str(r[0]): (int(r[1]), Decimal(str(r[2])), cast("dt.date", r[3]), int(r[4]))
        for r in sold_rows
    }

    # 3) Customer identity + current loyalty balance.
    customer_ids = set(sold_by_customer) | set(refunds_by_customer)
    customers: dict[str, tuple[object, object, object]] = {}
    if customer_ids:
        id_rows = (await session.execute(text("""
                    SELECT c.id, s.full_name, s.phone, c.loyalty_points
                    FROM customers c JOIN data_subjects s ON s.id = c.subject_id
                    WHERE c.id = ANY(:ids)
                    """).bindparams(ids=list(customer_ids)))).all()
        customers = {str(r[0]): (r[1], r[2], r[3]) for r in id_rows}

    rows: list[dict[str, object]] = []
    for key in customer_ids:
        identity = customers.get(key, (None, None, 0))
        invoice_count, gross, last_purchase, recency = sold_by_customer.get(
            key, (0, _ZERO, None, None)
        )
        refund_count, refunded = refunds_by_customer.get(key, (0, _ZERO))
        net = gross - refunded
        rows.append(
            {
                "customer_id": key,
                "name": identity[0],
                "phone": identity[1],
                "invoice_count": invoice_count,
                "refund_count": refund_count,
                "gross_spend": str(_q2(gross)),
                "refunds_total": str(_q2(refunded)),
                "net_spend": str(_q2(net)),
                "last_purchase": None if last_purchase is None else last_purchase.isoformat(),
                "recency_days": recency,
                "loyalty_points": cast("int", identity[2]),
            }
        )
    rows.sort(
        key=lambda row: (Decimal(str(row["net_spend"])), str(row["last_purchase"] or "")),
        reverse=True,
    )
    total_customers = len(rows)
    start = max(skip, 0)
    rows = rows[start : start + top_limit] if top_limit > 0 else rows[:CSV_MAX_ROWS]

    gross_total = sum((v[1] for v in sold_by_customer.values()), _ZERO)
    refunds_total = sum((v[1] for v in refunds_by_customer.values()), _ZERO)
    net_total = gross_total - refunds_total
    customer_count = len(customer_ids)
    avg_spend = str(_q2(net_total / Decimal(customer_count))) if customer_count else None

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "basis": "vat_inclusive",
        "pagination": {"skip": max(skip, 0), "limit": top_limit, "total": total_customers},
        "summary": {
            "customer_count": customer_count,
            "invoice_count": sum(int(r[1]) for r in sold_rows),
            "refund_count": sum(v[0] for v in refunds_by_customer.values()),
            "gross_spend": str(_q2(gross_total)),
            "refunds_total": str(_q2(refunds_total)),
            "net_spend": str(_q2(net_total)),
            "avg_spend_per_customer": avg_spend,
        },
        "customers": rows,
    }


async def customer_analytics_csv(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
) -> str:
    """The customer analytics rows as CSV (one row per customer, top by spend).

    top_limit=0 means UNLIMITED here (the same convention
    supplier_performance_report documents for its CSV path) — the router's
    Query(ge=1) keeps API callers from ever sending 0, so this is a service/CSV
    concern only.
    """
    report = await customer_analytics_report(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        top_limit=0,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "customer",
            "phone",
            "invoice_count",
            "net_spend",
            "last_purchase",
            "recency_days",
            "loyalty_points",
        ]
    )
    rows = cast("list[dict[str, object]]", report["customers"])
    for row in rows:
        writer.writerow(
            [
                # Free text (any cashier can create customers; a manager exports)
                # and phones legitimately start with '+' (international format) —
                # both must be neutralized against CSV formula interpretation.
                csv_safe(cast("str", row["name"])),
                csv_safe(cast("str | None", row["phone"])),
                row["invoice_count"],
                row["net_spend"],
                row["last_purchase"],
                row["recency_days"],
                row["loyalty_points"],
            ]
        )
    return "\ufeff" + buf.getvalue()
