"""Profitability reproduces from the documents, including a price change mid-day.

CORRECT FIGURES, stated before reading the report:
  revenue  = what the customer was charged, net of VAT and of any discount, minus
             what credit notes gave back
  COGS     = the cost each sold unit carried AT THE MOMENT OF THE SALE, minus the
             cost of units returned (which is the cost they were sold at)
  profit   = revenue - COGS

The trap is the second one: a batch's purchase_price is a mutable column. If the
report reads it instead of the frozen per-line cost, a repricing today rewrites
yesterday's profit.

This test builds the day through the product's own paths, then recomputes both
figures from the invoices and credit notes with a different expression, and
asserts the report agrees to the piastre.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import (
    cashier_service,
    inventory_service,
    reporting_service,
    return_service,
    sales_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _make_pos_med
from tests.test_receivables_w2 import actor, branch  # noqa: F401


def _d(value: object) -> Decimal:
    return Decimal(str(value))


async def test_profit_reproduces_from_the_documents_across_a_price_change(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    actor = await db_session.get(  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
        User, uuid.UUID(seeded_user["id"])
    )  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("0")
    )
    ids = await _make_pos_med(db_session)

    # 2 strips at a cost of 5.00 each, sold at the catalog price.
    first_lot = f"PL-{uuid.uuid4().hex[:6]}"
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=first_lot,
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("20"),
        purchase_price=Decimal("5.0000"),
    )
    await db_session.commit()

    # BOTH SALES IN THIS FILE ARE BELOW COST, by construction: the lots cost 5.00 and 9.00 and the
    # shelf price does not move. That is the arithmetic the test needs - profit reproduced from the
    # documents across a cost change - and the below-cost guard, which arrived after it, refuses the
    # sale before the arithmetic runs. Each line is acknowledged, which is what a cashier would tap.
    first = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=ids["barcode"], acknowledge_below_cost=True)],
        cashier=actor,
    )
    # AND THE LOT THE FIRST SALE CAME FROM IS REPRICED AFTER THE FACT - a cost
    # correction typed in tonight, not a new delivery. Yesterday's COGS must not
    # move: the sale froze its cost when it happened.
    await db_session.execute(
        text(
            "UPDATE medication_batches SET purchase_price = 9.0000"
            " WHERE batch_number = :n AND branch_id = :b"
        ),
        {"n": first_lot, "b": branch.id},
    )
    await db_session.commit()

    # THE SUPPLIER'S PRICE MOVES between two sales: a new delivery at 9.00. The
    # first lot is exhausted by the first sale, so the second sale draws the new
    # one - and the first invoice must keep its 5.00.
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"PL2-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=400),
        quantity=Decimal("20"),
        purchase_price=Decimal("9.0000"),
    )
    await db_session.commit()
    # THE SECOND SALE IS BELOW COST, DELIBERATELY. The shelf price did not move when the new
    # delivery arrived at 9.00, so this line sells for less than its stock cost - which is exactly
    # the case the below-cost guard names, and the guard fires here because the test predates it.
    # The acknowledgement is what a cashier would tap: this test is about profit reproducing from
    # the documents across a price change, not about the guard, and without the flag it never
    # reaches the arithmetic it is named for.
    second = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=ids["barcode"], acknowledge_below_cost=True)],
        cashier=actor,
    )
    # and one unit of the FIRST sale comes back
    item = (
        (
            await db_session.execute(
                text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
                {"i": first.id},
            )
        )
        .scalars()
        .first()
    )
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=first.id,
        lines=[
            return_service.ReturnLine(invoice_item_id=item, quantity=Decimal(1), condition="sound")
        ],
        refund_method="cash",
    )
    await db_session.commit()

    # --- the documents' own figures, computed independently ------------------
    rev_row = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(subtotal * CASE WHEN total + discount_amount = 0 THEN 1"
                "            ELSE total / (total + discount_amount) END), 0)"
                " FROM invoices WHERE branch_id = :b AND NOT is_deleted"
                "   AND status = 'completed' AND CAST(created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).scalar_one()
    ret_row = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(subtotal), 0) FROM returns"
                " WHERE branch_id = :b AND NOT is_deleted AND CAST(created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).scalar_one()
    cogs_row = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(ii.qty_smallest * ii.unit_cost), 0)"
                " FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id"
                " WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'"
                "   AND NOT ii.is_deleted AND CAST(i.created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).scalar_one()
    ret_cogs_row = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(ri.qty_smallest * ri.unit_cost), 0)"
                " FROM return_items ri JOIN returns r ON r.id = ri.return_id"
                " WHERE r.branch_id = :b AND NOT r.is_deleted AND NOT ri.is_deleted"
                "   AND CAST(r.created_at AS date) = :d"
            ),
            {"b": branch.id, "d": pharmacy_today()},
        )
    ).scalar_one()

    revenue = _d(rev_row) - _d(ret_row)
    cogs = _d(cogs_row) - _d(ret_cogs_row)

    report = await reporting_service.profit_loss_report(
        db_session,
        branch_id=branch.id,
        date_from=pharmacy_today(),
        date_to=pharmacy_today(),
        granularity="day",
    )
    summary = report.get("summary", report)
    shown = {
        "revenue_expected": revenue,
        "cogs_expected": cogs,
        "profit_expected": revenue - cogs,
        "report": {
            k: v for k, v in summary.items() if "revenue" in k or "cogs" in k or "profit" in k
        },
    }

    assert _d(summary["net_revenue"]) == revenue, f"revenue broke\n{shown}"
    assert _d(summary["cogs_sold"]) == _d(cogs_row), f"COGS sold broke\n{shown}"
    assert _d(summary["cogs_returned"]) == _d(ret_cogs_row), f"COGS returned broke\n{shown}"
    assert _d(summary["net_cogs"]) == cogs, f"net COGS broke\n{shown}"
    assert _d(summary["gross_profit"]) == revenue - cogs, f"profit broke\n{shown}"

    # The price change must not have rewritten the FIRST sale's cost: each invoice
    # carries the cost frozen when it was sold (5.00 for the first, 9.00 for the
    # second), and the returned unit carries the cost it was sold at.
    per_invoice = (
        await db_session.execute(
            text(
                "SELECT i.id, MIN(ii.unit_cost), MAX(ii.unit_cost) FROM invoices i"
                " JOIN invoice_items ii ON ii.invoice_id = i.id"
                " WHERE i.branch_id = :b AND NOT i.is_deleted GROUP BY i.id"
            ),
            {"b": branch.id},
        )
    ).all()
    costs = {str(r[0]): (_d(r[1]), _d(r[2])) for r in per_invoice}
    assert costs[str(first.id)] == (Decimal("5.0000"), Decimal("5.0000")), costs
    assert costs[str(second.id)] == (Decimal("9.0000"), Decimal("9.0000")), costs
    print("\nPROFIT\n" + "\n".join(f"  {k:16} {v}" for k, v in shown.items() if k != "report"))


# --- 5.12: stock loss is its own line in the P&L ------------------------------------------


async def test_an_expired_box_reduces_profit_by_what_it_cost(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A written-off box leaves the shelf and returns nothing - and the P&L says so.

    Before 5.12 the loss reduced no line at all, so a month of expiry looked exactly like a month
    of good trading. It is valued at the BATCH's cost - what the pharmacy paid for those units -
    not at today's replacement price.
    """
    actor = await db_session.get(  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
        User, uuid.UUID(seeded_user["id"])
    )  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    ids = await _make_pos_med(db_session)
    batch_number = f"WO-{uuid.uuid4().hex[:6]}"
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=batch_number,
        expiry_date=pharmacy_today() + dt.timedelta(days=400),
        quantity=Decimal("10"),
        purchase_price=Decimal("7.50"),
    )
    batch_id = (
        await db_session.execute(
            text(
                "SELECT id FROM medication_batches" " WHERE branch_id = :b AND batch_number = :n"
            ).bindparams(b=branch.id, n=batch_number)
        )
    ).scalar_one()

    before = await reporting_service.profit_loss_report(
        db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )
    # The lot is made past its date first: the expired write-off refuses a lot that has not reached
    # it, and that refusal is the guard working. Both causes are `expiry_writeoff` movements and the
    # P&L line covers both.
    await db_session.execute(
        text("UPDATE medication_batches SET expiry_date = CURRENT_DATE - 1 WHERE id = :id"),
        {"id": batch_id},
    )
    await db_session.commit()
    await inventory_service.write_off_expired(
        db_session,
        actor=actor,
        batch_id=batch_id,
        quantity=Decimal("4"),
        reason="انتهاء الصلاحية",
    )
    after = await reporting_service.profit_loss_report(
        db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )

    # 4 units at the batch's 7.50 = 30.00, and it lands on the line the owner reads.
    assert _d(after["summary"]["stock_loss"]) - _d(before["summary"]["stock_loss"]) == Decimal(
        "30.00"
    )
    # And it REDUCES the profit rather than sitting beside it: the same 30.00 out of operating
    # profit, all else equal.
    assert _d(before["summary"]["operating_profit"]) - _d(
        after["summary"]["operating_profit"]
    ) == Decimal("30.00")


# --- 5.4/5.5: the drawer differences are their own line, signed ---------------------------


async def test_the_drawer_differences_are_one_signed_line_and_no_line_when_zero(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """One session short, one over, one exactly zero - and the line is the signed sum.

    The frozen discrepancy was never posted anywhere: staff_service summed it and alerts raised, and
    no report carried the money. Booked as an expense it would be indistinguishable from a purchase,
    so it is its own line - and a month with no difference carries NO line rather than a 0.00 one.
    """
    actor = await db_session.get(  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
        User, uuid.UUID(seeded_user["id"])
    )  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    today = pharmacy_today()

    before = await reporting_service.profit_loss_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    assert "cash_differences" not in before["summary"], "a zero month printed a line"

    async def _closed_session(counted: Decimal) -> None:
        opened = await cashier_service.open_session(
            db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("100.00")
        )
        # A SHORT DRAWER NEEDS A WRITTEN REASON to close at all - the product's own rule, and the
        # reason the difference is a recorded fact rather than a silent one.
        await cashier_service.close_session(
            db_session,
            actor=actor,
            cash_session=opened,
            counted_cash=counted,
            notes="فرق في العد",
        )

    await _closed_session(Decimal("95.00"))  # 5.00 short  -> +5.00
    await _closed_session(Decimal("103.00"))  # 3.00 over   -> -3.00
    await _closed_session(Decimal("100.00"))  # exact       -> 0.00

    after = await reporting_service.profit_loss_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    # THE SIGNED SUM, and it is the frozen discrepancy that produced it.
    assert _d(after["summary"]["cash_differences"]) - _d(
        before["summary"].get("cash_differences", "0")
    ) == Decimal("2.00")
    assert after["summary"]["cash_difference_sessions"] >= 3
    # And it REDUCES the profit: the same 2.00 out of operating profit.
    assert _d(before["summary"]["operating_profit"]) - _d(
        after["summary"]["operating_profit"]
    ) == Decimal("2.00")
