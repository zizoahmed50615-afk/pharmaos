"""Per-customer analytics (spec section 5.6), read off the records that already exist.

WHY THERE IS NO SUMMARY TABLE. Every figure here is an aggregate over the customer's own
invoices, credit notes, ledger rows and sale lines. A stored "customer stats" table would be a
second answer to the same question, and the day it drifts from the ledger nobody can tell which
one is wrong. The cost is a handful of indexed aggregates on a page a pharmacist opens for one
person; the benefit is that every number can be traced to the rows that make it.

NO FIGURE IS SUMMED FROM A PAGED READ. The lesson from the profile's balance - the sum of the
newest hundred ledger rows, wrong for a busy customer - is applied here as a rule: every total is
computed by the database over the whole filtered set, never by adding up a list the API happened
to fetch.

WHAT CANNOT BE COMPUTED, AND IS SAID RATHER THAN APPROXIMATED:

* "on-time payment" (the spec's الالتزام بالسداد) needs a due date. Nothing in the schema stores
  one: an invoice has a business day, a credit sale has no terms, a collection has no promise
  date. What CAN be said honestly is the share of credit charged that has since been collected
  (`settled_share`). Those are different questions and the response does not merge them.
* "most purchased medicine by quantity" across DIFFERENT medicines is not a number: 30 tablets
  and 30 millilitres are not comparable, and adding them would invent a unit. The rankings are
  by value and by times bought, both comparable; the quantity total stays inside one medicine,
  where it means something.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.money import to_piastre
from pharmaos_api.services.customer_service import _scope_clause, medication_rankings

#: How many medicines a "top" list carries. A screen shows five; more is a report.
TOP_N = 5
#: Weekday names, Sunday first: the pharmacy week here starts on Sunday.
_WEEKDAYS = ("الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت")
_MONTHS = (
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "سبتمبر",
    "أكتوبر",
    "نوفمبر",
    "ديسمبر",
)


def _medicine_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "medication_id": row["medication_id"],
        "name": row["name"],
        "times_purchased": row["times_purchased"],
        "value_total": row["value_total"],
        "quantity_smallest_total": row["quantity_smallest_total"],
        "smallest_unit": row["smallest_unit"],
        "last_purchased_at": row["last_purchased_at"],
    }


async def analytics(
    session: AsyncSession,
    customer_id: uuid.UUID,
    *,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """One customer's figures. The caller has already decided a history may be read."""
    scope, params = _scope_clause("i.branch_id", allowed_branch_ids)
    cid = str(customer_id)

    sales = (
        (
            await session.execute(
                text(
                    "SELECT count(*) FILTER (WHERE i.status = 'completed') AS completed, "  # noqa: S608 - constant SQL, every value bound
                    "       count(*) FILTER (WHERE i.status = 'cancelled') AS cancelled, "
                    "       COALESCE(SUM(i.total) FILTER (WHERE i.status = 'completed'), 0) "
                    "           AS gross, "
                    "       count(DISTINCT i.business_day) "
                    "           FILTER (WHERE i.status = 'completed') AS visit_days, "
                    "       min(i.created_at) FILTER (WHERE i.status = 'completed') AS first_at, "
                    "       max(i.created_at) FILTER (WHERE i.status = 'completed') AS last_at, "
                    # THE CURRENCY TRAVELS WITH THE FIGURES, read from the sales themselves: a
                    # screen that formats an amount without knowing its currency is guessing.
                    "       (array_agg(i.currency_code ORDER BY i.created_at DESC, i.id DESC))[1] "
                    "           AS currency_code "
                    "FROM invoices i "
                    f"WHERE i.customer_id = :cid AND i.is_deleted = FALSE{scope}"  # noqa: S608 - scope is an internal branch allowlist; every value is bound
                ),
                {"cid": cid, **params},
            )
        )
        .mappings()
        .one()
    )

    # The credit notes that belong to this customer, in the two indexed halves the profile uses:
    # directly, or through the invoice they credit. One OR would read every credit note ever
    # issued, which is the reason the halves exist.
    ret_scope, ret_params = _scope_clause("r.branch_id", allowed_branch_ids)
    via_scope, via_params = _scope_clause("i2.branch_id", allowed_branch_ids)
    returns = (
        (
            await session.execute(
                text(
                    "SELECT count(*) AS returns, COALESCE(SUM(r.total), 0) AS returned "  # noqa: S608 - constant SQL, every value bound
                    "FROM returns r "
                    f"WHERE r.is_deleted = FALSE AND (r.customer_id = :cid{ret_scope}"  # noqa: S608 - internal allowlist, values bound
                    " OR r.original_invoice_id IN ("
                    "SELECT i2.id FROM invoices i2 WHERE i2.customer_id = :cid "
                    f"AND i2.is_deleted = FALSE{via_scope}))"  # noqa: S608 - internal allowlist, values bound
                ),
                {"cid": cid, **ret_params, **via_params},
            )
        )
        .mappings()
        .one()
    )

    ledger = (
        (
            await session.execute(
                text(
                    "SELECT COALESCE(SUM(amount), 0) AS balance, "
                    "       COALESCE(SUM(amount) FILTER (WHERE entry_type IN "
                    "           ('credit_sale', 'opening_balance') AND amount > 0), 0) AS charged, "
                    "       COALESCE(-SUM(amount) FILTER (WHERE entry_type = 'collection'), 0) "
                    "           AS collected, "
                    "       max(created_at) FILTER (WHERE entry_type = 'collection') "
                    "           AS last_payment_at, "
                    "       count(*) FILTER (WHERE entry_type = 'collection') AS payments "
                    "FROM customer_ledger_entries "
                    "WHERE customer_id = :cid AND is_deleted = FALSE"
                ),
                {"cid": cid},
            )
        )
        .mappings()
        .one()
    )

    # TWO LITERALS, NOT ONE .format(). The A03 gate refuses SQL text assembled by .format(), and
    # rightly: the pattern that begins with a harmless bucket name ends with a caller's string.
    # The bucket is the only difference between the two reads, so it is spelled out twice.
    by_weekday = (
        (
            await session.execute(
                text(
                    "SELECT EXTRACT(DOW FROM i.created_at)::int AS bucket, count(*) AS visits, "  # noqa: S608 - constant SQL, every value bound
                    "       COALESCE(SUM(i.total), 0) AS spend "
                    "FROM invoices i WHERE i.customer_id = :cid AND i.is_deleted = FALSE "
                    f"AND i.status = 'completed'{scope} GROUP BY 1 ORDER BY 3 DESC, 1"  # noqa: S608 - internal allowlist, values bound
                ),
                {"cid": cid, **params},
            )
        )
        .mappings()
        .all()
    )
    by_month = (
        (
            await session.execute(
                text(
                    "SELECT EXTRACT(MONTH FROM i.created_at)::int AS bucket, count(*) AS visits, "  # noqa: S608 - constant SQL, every value bound
                    "       COALESCE(SUM(i.total), 0) AS spend "
                    "FROM invoices i WHERE i.customer_id = :cid AND i.is_deleted = FALSE "
                    f"AND i.status = 'completed'{scope} GROUP BY 1 ORDER BY 3 DESC, 1"  # noqa: S608 - internal allowlist, values bound
                ),
                {"cid": cid, **params},
            )
        )
        .mappings()
        .all()
    )

    # THE RANKINGS ARE ORDERED BY THE DATABASE OVER EVERYTHING THEY BOUGHT, not by sorting a page
    # of the newest hundred medicines. The two lists come from one statement so the screen cannot
    # pair a value ranking from one moment with a times ranking from another.
    rankings = await medication_rankings(
        session, customer_id, allowed_branch_ids=allowed_branch_ids, top_n=TOP_N
    )
    top_by_value = rankings["by_value"]
    top_by_times = rankings["by_times"]

    gross = Decimal(sales["gross"])
    returned = Decimal(returns["returned"])
    net = to_piastre(gross - returned)
    completed = int(sales["completed"])
    charged = Decimal(ledger["charged"])
    collected = Decimal(ledger["collected"])
    visit_days = int(sales["visit_days"])

    average_invoice = to_piastre(net / completed) if completed else None
    # Frequency is measured between VISIT DAYS, not between invoices: a customer who comes once
    # and buys three things has one visit, and calling that "every three minutes" would be a lie.
    days_between = None
    if visit_days > 1 and sales["first_at"] is not None and sales["last_at"] is not None:
        span = (sales["last_at"] - sales["first_at"]).days
        days_between = round(span / (visit_days - 1), 1)
    settled_share = to_piastre(min(collected / charged, Decimal(1)) * 100) if charged > 0 else None

    return {
        "customer_id": str(customer_id),
        # The currency every amount below is in. Read from the sales; a pharmacy with no
        # sales yet falls back to the configured default rather than to a guess.
        "currency_code": sales["currency_code"] or "EGP",
        "relationship": {
            "first_purchase_at": sales["first_at"].isoformat() if sales["first_at"] else None,
            "last_purchase_at": sales["last_at"].isoformat() if sales["last_at"] else None,
            "visit_days": visit_days,
            "invoices": completed,
            "cancelled_invoices": int(sales["cancelled"]),
            "average_days_between_visits": days_between,
        },
        "spending": {
            "gross": str(to_piastre(gross)),
            "returned": str(to_piastre(returned)),
            "net": str(net),
            "average_invoice": str(average_invoice) if average_invoice is not None else None,
        },
        "returns": {"count": int(returns["returns"]), "value": str(to_piastre(returned))},
        "account": {
            "balance": str(to_piastre(Decimal(ledger["balance"]))),
            "credit_charged": str(to_piastre(charged)),
            "collected": str(to_piastre(collected)),
            "payments": int(ledger["payments"]),
            "last_payment_at": (
                ledger["last_payment_at"].isoformat() if ledger["last_payment_at"] else None
            ),
            "settled_share": str(settled_share) if settled_share is not None else None,
        },
        "rhythm": {
            "busiest_weekday": (
                {
                    "weekday": int(by_weekday[0]["bucket"]),
                    "label": _WEEKDAYS[int(by_weekday[0]["bucket"])],
                    "visits": int(by_weekday[0]["visits"]),
                }
                if by_weekday
                else None
            ),
            "busiest_month": (
                {
                    "month": int(by_month[0]["bucket"]),
                    "label": _MONTHS[int(by_month[0]["bucket"]) - 1],
                    "visits": int(by_month[0]["visits"]),
                }
                if by_month
                else None
            ),
        },
        "top_medicines_by_value": [_medicine_row(row) for row in top_by_value],
        "top_medicines_by_times": [_medicine_row(row) for row in top_by_times],
        "not_computable": [
            {
                "metric": "on_time_payment",
                "reason": (
                    "No due date is stored for a credit sale or a collection, so whether a "
                    "payment was late cannot be answered from these records. settled_share says "
                    "how much of the credit was collected, which is a different question."
                ),
            },
            {
                "metric": "quantity_ranked_medicines",
                "reason": (
                    "Quantities are counted in each medicine's smallest unit, so 30 tablets and "
                    "30 millilitres cannot be ranked against each other. These rankings are by "
                    "value and by times bought, which are comparable."
                ),
            },
        ],
    }
