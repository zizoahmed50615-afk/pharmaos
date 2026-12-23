"""Every report that states a cash figure must agree with the till, same day, same branch.

This exists because two of them did not. The sales report filed a split sale under
the word "mixed" while the Z-report split it from its payment lines, so one day's
cash had two different totals depending on which screen the pharmacist opened. A
disagreement like that is not a rounding argument - it is the reason a pharmacist
stops believing the software, and it shows up on a real till within a week.

So the agreement is a test of its own rather than an assertion inside the report's
own tests: the next report anyone adds that prints a cash number belongs in this
file, and if it disagrees with the drawer, this file goes red instead of the
counter finding out.

The day built here is deliberately mixed: cash, card, a split sale, a credit sale
(no money in the drawer), a cash refund, a cash collection of debt, and a cash
expense. Each of those moves a different report, and none of them may move the
wrong one.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import (
    cashier_service,
    expense_service,
    receivables_service,
    reporting_service,
    return_service,
    sales_service,
)
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer
from tests.drawer_support import open_drawer_for_username
from tests.test_pos_api import _seed_role_user
from tests.test_reports_m1 import _make_med


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def seller(db_session: AsyncSession, branch: Branch) -> User:
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    await open_drawer_for_username(db_session, username, branch.id)
    return (await db_session.execute(select(User).where(User.username == username))).scalar_one()


def _buckets(report: dict) -> dict[str, Decimal]:
    rows = report["by_payment_method"]
    assert isinstance(rows, list)
    return {str(r["method"]): Decimal(str(r["total"])) for r in rows}


async def test_the_sales_report_and_the_z_report_agree_on_the_days_money(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(db_session, name="عميل النقدية", credit_limit=Decimal("500.00"))
    await db_session.commit()
    today = pharmacy_today()

    cash_sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
        payment_method="cash",
    )
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
        payment_method="card",
    )
    # 25 cash + 35 card: the sale the two reports used to disagree about.
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=seller,
        payments=[
            PaymentLine(method="cash", amount=Decimal("25.00")),
            PaymentLine(method="card", amount=Decimal("35.00")),
        ],
    )
    # No money in the drawer at all.
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=seller,
        customer_id=customer.id,
        payments=[PaymentLine(method="credit")],
    )
    await db_session.commit()

    # Money that is NOT sales: a refund out of the drawer, a debt collection, an expense.
    item_id = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i").bindparams(i=cash_sale.id)
        )
    ).scalar_one()
    await return_service.create_return(
        db_session,
        actor=seller,
        original_invoice_id=cash_sale.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()
    await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("10.00"),
        method="cash",
    )
    await expense_service.create_expense(
        db_session,
        actor=seller,
        branch_id=branch.id,
        expense_category_id=await _expense_category(db_session),
        amount=Decimal("5.00"),
        expense_date=today,
        description="أدوات نظافة",
        payment_method="cash",
    )
    await db_session.commit()

    sales = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    buckets = _buckets(sales)

    drawer_cash = Decimal(str(z["cash_in_session"]["total"])) + Decimal(
        str(z["cash_outside_sessions"]["total"])
    )
    drawer_card = Decimal(str(z["card_in_session"]["total"])) + Decimal(
        str(z["card_outside_sessions"]["total"])
    )
    assert buckets["cash"] == drawer_cash, (
        "the sales report and the Z-report disagree about the day's cash: "
        f"{buckets['cash']} vs {drawer_cash}"
    )
    assert buckets["card"] == drawer_card, (
        "the sales report and the Z-report disagree about the day's card takings: "
        f"{buckets['card']} vs {drawer_card}"
    )

    # The other direction: money that is not a sale must not land in a sales bucket.
    assert Decimal(str(z["refunds_cash"]["total"])) == Decimal("30.00")
    assert Decimal(str(z["collections_cash"]["total"])) == Decimal("10.00")
    assert Decimal(str(z["expenses_cash"]["total"])) == Decimal("5.00")
    assert buckets["cash"] == Decimal("30.00") + Decimal(
        "25.00"
    ), "a refund, a collection or an expense changed the day's sales cash"

    # And the headline totals agree, so a pharmacist reading either screen sees one day.
    summary = sales["summary"]
    assert isinstance(summary, dict)
    assert Decimal(str(summary["gross_sales"])) == Decimal(str(z["total_sales"]))
    assert Decimal(str(summary["refunds_total"])) == Decimal(str(z["total_refunds"]))
    assert Decimal(str(summary["net_sales"])) == Decimal(str(z["net_total_sales"]))


async def _expense_category(db_session: AsyncSession) -> uuid.UUID:
    row = (
        await db_session.execute(
            text("INSERT INTO expense_categories (name_ar) VALUES (:n) RETURNING id").bindparams(
                n=f"تنظيف {uuid.uuid4().hex[:6]}"
            )
        )
    ).scalar_one()
    return row


async def test_the_till_and_the_report_agree_on_the_new_tenders(
    db_session: AsyncSession, branch: Branch, seller: User
) -> None:
    """Wallet and bank transfer: the two tenders that arrived with 20261222000300.

    The cash and card comparison above is what makes the sales report's tender split trustworthy.
    Wallet and bank transfer are new, and their till figures were classified in
    tests/test_reports_reconcile_till.py as stated-but-not-compared; this is the comparison, so
    those rows can say what they mean. A sale paid by wallet and one paid by bank transfer, one
    drawer for the day: each till figure equals the report's bucket, and the buckets still add up
    to gross.
    """
    today = pharmacy_today()
    barcode = await _make_med(db_session, branch.id)
    for method in ("wallet", "bank_transfer"):
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=seller,
            payment_method=method,
        )
    await db_session.commit()

    sales = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    buckets = _buckets(sales)

    for method in ("wallet", "bank_transfer"):
        drawer = Decimal(str(z[f"{method}_in_session"]["total"])) + Decimal(
            str(z[f"{method}_outside_sessions"]["total"])
        )
        assert buckets[method] == drawer, (
            f"the sales report and the Z-report disagree about the day's {method}: "
            f"{buckets[method]} vs {drawer}"
        )
        assert drawer == Decimal("30.00"), f"the {method} sale did not reach the drawer"

    assert sum(buckets.values(), Decimal("0.00")) == Decimal(
        str(sales["summary"]["gross_sales"])
    ), "the tender buckets no longer add up to gross sales"
