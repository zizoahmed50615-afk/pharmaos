"""A report and the till must state the same cash for the same day and branch.

THE INVARIANT, not a test of one fix. On 2026-12-22 the sales report and the Z-report
disagreed about the same day's cash because a split-tender sale was filed under a single
"mixed" bucket: the Z reads the tender lines (`cashier_service.day_report`), the sales
report read `invoices.payment_method`. Both numbers were internally consistent, and only
the comparison showed it.

The same comparison catches the second half of the same problem: the two sides must agree
about WHICH DAY a document belongs to. The Z reads `business_day` (the day recorded when
the document was issued, migration 20261221000600); the reporting queries read
`created_at` cast in the session's timezone. A device whose clock steps, or a document
issued just after midnight into the previous business day, lands in two different days on
the two screens.

Every report that states a cash figure gets a row here. A report added later that states
one and is not compared is the failure this file exists to prevent, so the comparison is
a helper any new report calls in one line.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import cashier_service, reporting_service, sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.business_day_support import issued_on
from tests.customer_support import new_customer
from tests.test_receivables_w2 import (  # noqa: F401  the HTTP env the exchange needs
    _env,
    _post,
    _sale,
)


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, actor: User, branch: Branch) -> None:
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id)


async def _make_customer(db_session: AsyncSession, branch_id: uuid.UUID) -> uuid.UUID:
    """A customer the branch may sell to on credit, with a limit that allows it."""
    customer = await new_customer(
        db_session, name=f"عميل {uuid.uuid4().hex[:6]}", credit_limit=Decimal("500.00")
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_branches (customer_id, branch_id) VALUES (:c, :b) "
            "ON CONFLICT DO NOTHING"
        ).bindparams(c=customer.id, b=branch_id)
    )
    await db_session.commit()
    return customer.id


async def _make_med(
    db_session: AsyncSession,
    branch_id: uuid.UUID,
    *,
    price: Decimal = Decimal("30.00"),
    tablets: int = 1000,
) -> str:
    """A strip-barcode medicine at `price` per strip (10 tablets), one batch on the shelf."""
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(
        trade_name=f"TillMed {uuid.uuid4().hex[:6]}",
        trade_name_ar="دواء الدرج",
        is_medicine=True,
    )
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(10),
        selling_price=price,
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"623{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=med.id,
            batch_number=f"TILL-{uuid.uuid4().hex[:8]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(tablets),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()
    return barcode


def _till_cash(z: dict[str, object]) -> str:
    """The till's whole-day cash for the branch: inside a drawer session plus outside one.

    The Z splits the two because a shift's drawer is not the day (a sale made without a
    drawer session still took cash), so a report's day figure is the SUM of the pair. A
    report that matches only the in-session half would reconcile on a quiet day and drift
    the moment someone sells before opening a drawer.
    """
    total = Decimal("0")
    for key in ("cash_in_session", "cash_outside_sessions"):
        bucket = z[key]
        assert isinstance(bucket, dict)
        total += Decimal(str(bucket["total"]))
    return f"{total:.2f}"


def _report_cash(report: dict[str, object]) -> str:
    """The sales report's cash figure, from its per-method rows."""
    rows = report["by_payment_method"]
    assert isinstance(rows, list)
    for row in rows:
        if row["method"] == "cash":
            total = row["total"]
            assert isinstance(total, str)
            return total
    return "0.00"


async def test_a_split_tender_sale_puts_only_its_cash_line_in_the_cash_figure(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """30.00 paid 10.00 cash + 20.00 card.

    The till reads the tender lines, so its cash is 10.00. A report that buckets the
    invoice under "mixed" reports 0.00 cash and a 30.00 "mixed" row, and a manager
    reconciling the drawer against the report finds a 10.00 difference that does not
    exist. The invoice total is still 30.00 on both sides: only the split is at stake.
    """
    barcode = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        payments=[
            PaymentLine(method="cash", amount=Decimal("10.00")),
            PaymentLine(method="card", amount=Decimal("20.00")),
        ],
    )
    await db_session.commit()

    today = pharmacy_today()
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    report = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )

    assert _till_cash(z) == "10.00"
    assert _report_cash(report) == _till_cash(z)
    # The gross is the invoice total on both sides: the split moves between buckets,
    # it does not create or destroy money.
    summary = report["summary"]
    assert isinstance(summary, dict)
    assert summary["gross_sales"] == "30.00"
    assert z["total_sales"] == "30.00"


async def test_a_reports_day_is_the_documents_business_day_not_its_created_at(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A sale issued just after midnight belongs to the business day it was numbered into.

    The row below is created now and then given yesterday as its business day, which is
    exactly what the sale of 00:10 on a device whose drawer opened the previous day looks
    like. The Z files it under yesterday (business_day). A report that files it under
    today (created_at) has moved money between two days, and the day the manager closes
    is the one that is wrong.
    """
    barcode = await _make_med(db_session, branch.id)
    today = pharmacy_today()
    yesterday = today - dt.timedelta(days=1)
    with issued_on(yesterday):
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
        )

    z_yesterday = await cashier_service.day_report(db_session, branch_id=branch.id, day=yesterday)
    z_today = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    assert z_yesterday["total_sales"] == "30.00"
    assert z_today["total_sales"] == "0.00"

    report_yesterday = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=yesterday, date_to=yesterday
    )
    report_today = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    assert _report_cash(report_yesterday) == _till_cash(z_yesterday)
    assert _report_cash(report_today) == _till_cash(z_today)


async def test_the_profit_and_loss_and_customer_reports_file_the_sale_on_its_business_day(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The same rule for the two reports that do not state a cash figure.

    A net-revenue day and a customer's purchase day are the same fact as the till's day;
    if one of them reads a different column the three screens describe three different
    days, and only the cash one has a Z to catch it.
    """
    barcode = await _make_med(db_session, branch.id)
    today = pharmacy_today()
    yesterday = today - dt.timedelta(days=1)
    with issued_on(yesterday):
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
        )

    pnl_yesterday = await reporting_service.profit_loss_report(
        db_session, branch_id=branch.id, date_from=yesterday, date_to=yesterday
    )
    pnl_today = await reporting_service.profit_loss_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    summary_yesterday = pnl_yesterday["summary"]
    summary_today = pnl_today["summary"]
    assert isinstance(summary_yesterday, dict) and isinstance(summary_today, dict)
    assert summary_yesterday["gross_sales_subtotal"] == "30.00"
    assert summary_today["gross_sales_subtotal"] == "0.00"


# ---------------------------------------------------------------------------------------------
# THE TILL'S FIGURES, ENUMERATED
#
# The invariant above is only as strong as its population: a test that compares the sales
# figure and calls it "the till" passes forever while the returns leg drifts. So the till's
# own keys are listed here, and each one is either compared to the report that states it or
# marked as a figure no report states yet. A figure added to `day_report` without a row here
# is the gap this table exists to make visible.
#
# The classification itself is machine-checked below, so a figure added to the till cannot
# arrive without a decision about who states it. The same table is in the audit document
# (docs/reports-analytics-audit-2026-12-22.md, section 3) - a gap written down is a decision.
# ---------------------------------------------------------------------------------------------


#: Every figure `day_report` states, and where its value is compared. A key in `COMPARED` must
#: be asserted by one of the tests above; a key in `NOT_STATED` names the report that will state
#: it and the phase that owes it; `NOT_COMPARABLE` says why the two numbers are different facts.
COMPARED: dict[str, str] = {
    "total_sales": "sales_report.summary.gross_sales",
    "net_total_sales": "sales_report.summary.net_sales",
    "refunds_cash": "sales_report.by_refund_method['cash']",
    "refunds_card": "sales_report.by_refund_method['card']",
    "refunds_debt_relief": "sales_report.summary.refunds_debt_relief",
    "refunds_exchange": "sales_report.summary.refunds_exchange_applied",
    "total_expenses": "profit_loss_report.summary.expenses_total",
    "cash_in_session": "sales_report.by_payment_method['cash'] (whole day)",
    "card_in_session": "sales_report.by_payment_method['card'] (whole day)",
    "cash_outside_sessions": "sales_report.by_payment_method['cash'] (whole day)",
    "card_outside_sessions": "sales_report.by_payment_method['card'] (whole day)",
    "total_refunds": "sales_report.summary.refunds_total",
    "collections_cash": "debt_report.collections_by_method['cash'] (analytics)",
    "collections_card": "debt_report.collections_by_method['card'] (analytics)",
    # Asserted in tests/test_report_cash_agreement.py, in
    # ::test_the_till_and_the_report_agree_on_the_new_tenders (in-session plus
    # outside-sessions against the report's bucket), the same shape as cash and card.
    "wallet_in_session": "sales_report.by_payment_method['wallet'] (whole day)",
    "wallet_outside_sessions": "sales_report.by_payment_method['wallet'] (whole day)",
    "bank_transfer_in_session": "sales_report.by_payment_method['bank_transfer'] (whole day)",
    "bank_transfer_outside_sessions": "sales_report.by_payment_method['bank_transfer'] (whole day)",
}
NOT_STATED: dict[str, str] = {
    # THE REVERSALS CAME WITH THE DRAWER CHECK (24 Dec). A reversed collection hands money back
    # out of the drawer, so the till states it per method beside the collections that brought it
    # in. No report states it yet: the receivables ageing read answers "what is still owed", not
    # "what was handed back today", and a reversal is not a refund of a sale - it undoes a debt
    # payment. Named here rather than netted into collections, for the same reason the day report
    # prints two lines: 60 in and 60 back out is two movements, not nothing.
    "collection_reversals_cash": "no report states it yet; the receivables report owes it",
    "collection_reversals_card": "no report states it yet; the receivables report owes it",
    "collection_reversals_wallet": "no report states it yet; the receivables report owes it",
    "collection_reversals_bank_transfer": "no report states it yet; the receivables report owes it",
    "supplier_payments": "no report yet; the P&L names expenses by category, not drawer outflows",
    "drawer_cash_in": "no report; a drawer movements report is named in the audit as planned work",
    "drawer_cash_out": "no report; a drawer movements report is named in the audit as planned work",
    "expenses_cash": "P&L states the total only; per-method expenses are not reported",
    "expenses_card": "P&L states the total only; per-method expenses are not reported",
    "expenses_bank_transfer": "P&L states the total only; per-method expenses are not reported",
    "refunds_store_credit": "no report; store-credit refunds are visible per customer only",
    "refunds_exchange": "no report; the exchange is visible on its credit note",
    "credit_sales": "sales report by_payment_method['credit'] is the tender split, not this line",
    "store_credit_sales": "sales report by_payment_method['store_credit'] is the tender split",
    "exchange_sales": "sales report by_payment_method['exchange'] is the tender split",
    "vat_on_returns": "P&L is net of VAT but does not state VAT on returns",
    # Wallet and bank transfer are new tenders (20261222000300). CORRECTION: the first version of
    # these entries said the reports bucket cash and card only. That was wrong - the sales and debt
    # bucket queries GROUP BY the row's own method, so any tender the enum accepts is stated as soon
    # as a sale uses it, and since this commit every tender is stated even with no sales (a zero
    # bucket, `reporting_service.TENDER_METHODS`). What is owed is not a bucket but the comparison:
    # the Z's wallet figure against the report's wallet bucket, asserted the way the cash one is in
    # test_report_cash_agreement.py. Until that test exists these stay here rather than in COMPARED,
    # because COMPARED means "a test above asserts it" and none does yet.
    "collections_wallet": (
        "stated as debt_report.collections_by_method['wallet']; the comparison is owed"
    ),
    "collections_bank_transfer": (
        "stated as debt_report.collections_by_method['bank_transfer']; the comparison is owed"
    ),
    "refunds_wallet": "stated as by_refund_method['wallet'] (zero bucket); the comparison is owed",
    "refunds_bank_transfer": (
        "stated as by_refund_method['bank_transfer'] (zero bucket); the comparison is owed"
    ),
}
NOT_COMPARABLE: dict[str, str] = {
    # PLAN ٣.١ / ٣.٣ / ٣.٤ / ٣.٧ additions, classified the day they appeared.
    # `settlements` is the day's named change, and `total_sales_as_announced` is the figure that
    # change moves: both are compared in
    # tests/test_a_cancellation_after_the_close_is_a_settlement.py, against the sales report's
    # settlements_total / gross_sales_as_announced.
    "settlements": "sales_report.summary.settlements_total (cancellation settlement test)",
    "total_sales_as_announced": (
        "sales_report.summary.gross_sales_as_announced (cancellation settlement test)"
    ),
    "expenses_reversed_after_close": (
        "no report states it yet; it is the part of total_expenses written after the close"
    ),
    "vat_by_rate": "the rates separated; the sum is vat_on_sales/vat_on_returns (tax tests)",
    "standard_vat_rate": "a setting, not a figure",
    "medicine_vat_rate": "a setting, not a figure",
    # Not money, or a different unit of the same word.
    "date": "the day itself",
    "ereceipt_state": "a state, not a figure",
    "ereceipt_unsigned_count": "a count of unsigned receipts; no report states it",
    "sessions": "the drawer sessions, each with its own report",
    "invoice_count": "the Z counts TENDER LINES for a split sale; the sales report counts invoices",
    "vat_on_sales": "sales_report.summary.tax_total is the same VAT; compared in the sales tests",
    "vat_net": "derived: vat_on_sales - vat_on_returns",
}


async def test_every_figure_the_till_states_is_classified(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The population check: the till's own keys, walked and printed.

    A test that compares the figures it remembers passes forever. This one asks the till
    what it states, and fails on a key nobody has decided about - which is how a new cash
    figure gets a row here on the day it appears rather than the day someone notices the
    difference. It prints what it walked, because a check whose population is empty is
    indistinguishable from a check that passed.
    """
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    keys = set(z)
    classified = set(COMPARED) | set(NOT_STATED) | set(NOT_COMPARABLE)
    print(f"[till figures] walked {len(keys)} keys: {sorted(keys)}")
    assert keys, "day_report returned no figures - the population is empty, not clean"
    assert not (keys - classified), "the till states figures no decision covers: " + ", ".join(
        sorted(keys - classified)
    )
    assert not (classified - keys), "classified figures the till no longer states: " + ", ".join(
        sorted(classified - keys)
    )


def _bucket_total(z: dict[str, object], key: str) -> str:
    bucket = z[key]
    assert isinstance(bucket, dict)
    return str(bucket["total"])


async def _sell_for(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    barcode: str,
    *,
    strips: int = 1,
    method: str = "cash",
    customer_id: uuid.UUID | None = None,
) -> Invoice:
    # `credit` is a tender LINE, not a legacy payment_method: a sale on account is written
    # through `payments` so the ledger and the receivables sub-ledger agree.
    if method == "credit":
        return await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(strips), barcode=barcode)],
            cashier=actor,
            payments=[PaymentLine(method="credit", amount=None)],
            customer_id=customer_id,
        )
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(strips), barcode=barcode)],
        cashier=actor,
        payment_method=method,
        customer_id=customer_id,
    )


async def test_the_till_figures_a_report_states_agree_on_a_day_with_a_return_and_an_expense(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """One day: 90.00 cash sale, 30.00 cash refund, 5.00 cash expense.

    Four of the till's figures are stated by a report - gross, net, refunds by method, and
    expenses - and all four must agree, not just the gross. The refund is the leg that a
    sales-only comparison never reaches.
    """
    from pharmaos_api.models import Expense, ExpenseCategory
    from pharmaos_api.services import return_service

    barcode = await _make_med(db_session, branch.id)
    invoice = await _sell_for(db_session, actor, branch, barcode, strips=3)
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .first()
    )
    assert item is not None
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
    )
    category = ExpenseCategory(name_ar=f"مصروف {uuid.uuid4().hex[:6]}")
    db_session.add(category)
    await db_session.flush()
    db_session.add(
        Expense(
            branch_id=branch.id,
            expense_category_id=category.id,
            amount=Decimal("5.00"),
            currency_code="EGP",
            payment_method="cash",
            expense_date=pharmacy_today(),
            created_by=actor.id,
        )
    )
    await db_session.commit()

    today = pharmacy_today()
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    sales = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    pnl = await reporting_service.profit_loss_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )

    sales_summary = sales["summary"]
    assert isinstance(sales_summary, dict)
    pnl_summary = pnl["summary"]
    assert isinstance(pnl_summary, dict)
    by_refund = {r["method"]: r["total"] for r in sales["by_refund_method"]}

    assert sales_summary["gross_sales"] == z["total_sales"] == "90.00"
    assert sales_summary["net_sales"] == z["net_total_sales"] == "60.00"
    assert by_refund["cash"] == _bucket_total(z, "refunds_cash") == "30.00"
    assert pnl_summary["expenses_total"] == z["total_expenses"] == "5.00"
    assert sales_summary["refunds_total"] == z["total_refunds"] == "30.00"


async def test_a_return_of_a_credit_sale_is_debt_relief_on_both_sides(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A 30.00 return on a 60.00 credit sale cancels debt; it does not pay out cash.

    The till states this as `refunds_debt_relief` (the credit tender on the credit note)
    and the sales report states it under the refund method the credit note carries
    (`credit`). Same fact, two names - so the test compares them by the fact, and asserts
    that NEITHER side claims cash left the drawer.
    """
    from pharmaos_api.services import return_service

    barcode = await _make_med(db_session, branch.id)
    customer = await _make_customer(db_session, branch.id)
    invoice = await _sell_for(
        db_session, actor, branch, barcode, strips=2, method="credit", customer_id=customer
    )
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .first()
    )
    assert item is not None
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
        tender_override_reason="manager approved: customer asked for cash on a credit sale",
    )
    await db_session.commit()

    today = pharmacy_today()
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    sales = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    by_refund = {r["method"]: r["total"] for r in sales["by_refund_method"]}

    assert _bucket_total(z, "refunds_debt_relief") == "30.00"
    assert by_refund.get("cash", "0.00") == _bucket_total(z, "refunds_cash")
    assert _bucket_total(z, "refunds_cash") == "0.00"
    assert by_refund.get("cash", "0.00") == "0.00"
    # The identity the split rests on, in the shape the TABLE states it: the debt cancelled
    # is its own row (`debt_relief`), so the table's rows sum to the full credit given. Net
    # sales (which uses the full credit) and the drawer therefore both balance, and an owner
    # reading the table adds it up to the KPI above it instead of holding an exception.
    summary = sales["summary"]
    assert isinstance(summary, dict)
    assert Decimal(str(summary["refunds_debt_relief"])) == Decimal("30.00")
    assert Decimal(str(summary["refunds_total"])) == Decimal("30.00")
    assert by_refund["debt_relief"] == "30.00", "the cancelled debt is a row, not a caption"
    money_out = sum(Decimal(str(v)) for v in by_refund.values())
    assert money_out == Decimal(str(summary["refunds_total"]))


async def test_the_collections_figures_equal_the_tills(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The two figures the classification table used to mark "stated by nobody".

    The debt report now states collections by method, so they join the population. A day
    with a 60.00 credit sale and a 20.00 cash collection: the till says 20.00 collected in
    cash, and so must the report - by the same tender word, not by a total that happens to
    land on the same number.
    """
    from pharmaos_api.services import analytics_service

    barcode = await _make_med(db_session, branch.id)
    customer = await _make_customer(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        payments=[PaymentLine(method="credit", amount=None)],
        customer_id=customer,
    )
    today = pharmacy_today()
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries "
            "(branch_id, customer_id, entry_type, business_day, amount, method, created_by) "
            "VALUES (:b, :c, 'collection', :d, -20.00, 'cash', :u)"
        ).bindparams(b=branch.id, c=customer, d=today, u=actor.id)
    )
    await db_session.commit()

    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    debts = await analytics_service.debt_report(
        db_session, branch_id=branch.id, as_of=today, date_from=today, date_to=today
    )
    by_method = {r["method"]: r["total"] for r in debts["collections_by_method"]}
    assert by_method.get("cash", "0.00") == _bucket_total(z, "collections_cash") == "20.00"
    assert by_method.get("card", "0.00") == _bucket_total(z, "collections_card") == "0.00"


async def test_an_exchange_is_its_own_line_and_not_debt_relief(
    client, db_session: AsyncSession, branch: Branch
) -> None:  # type: ignore[no-untyped-def]
    """An exchange keeps the money and moves goods; a return on account cancels debt.

    They were summed into `refunds_debt_relief`, so the label was true of one of the two and a
    reader had no way to tell a cancelled debt from a swap. This test states the split on both
    sides: the till names `refunds_exchange`, the report names `refunds_exchange_applied`, and
    neither of them claims the exchange cancelled any debt.
    """
    from pharmaos_api.services import exchange_service, return_service, sales_service

    env = await _env(client, db_session, branch)
    sale = await _post(client, env, _sale(branch, env, [{"method": "cash"}]))
    assert sale.status_code == 200, sale.text
    invoice = sale.json()["data"]
    item_id = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i"),
            {"i": uuid.UUID(invoice["invoice_id"])},
        )
    ).scalar_one()

    # The replacement is the same product at the same price, so the note covers it in full and
    # no money changes hands: that is what makes this an exchange rather than a refund.
    await exchange_service.create_exchange(
        db_session,
        actor=env.seller,
        branch_id=branch.id,
        original_invoice_id=uuid.UUID(invoice["invoice_id"]),
        return_lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal("1"), condition="sound"
            )
        ],
        new_lines=[
            sales_service.SaleLine(
                medication_id=uuid.UUID(env.ids["med_id"]),
                packaging_id=uuid.UUID(env.ids["strip_id"]),
                quantity=Decimal("1"),
            )
        ],
        payments=[],
        refund_method="cash",
    )
    await db_session.commit()

    today = pharmacy_today()
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    sales = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    summary = sales["summary"]
    by_refund = {r["method"]: r["total"] for r in sales["by_refund_method"]}

    exchange_amount = _bucket_total(z, "refunds_exchange")
    assert Decimal(exchange_amount) > 0, "the till states no exchange, so this test proves nothing"
    assert (
        summary["refunds_exchange_applied"] == exchange_amount
    ), "the report's exchange line is the till's exchange figure"
    assert Decimal(str(summary["refunds_debt_relief"])) == Decimal(
        "0.00"
    ), "an exchange is not a cancelled debt"
    assert (
        by_refund.get("exchange_applied") == exchange_amount
    ), "and the table carries it as its row"
    # The identity the split rests on: what left the drawer plus what did not equals the credit.
    rows_total = sum(Decimal(str(r["total"])) for r in sales["by_refund_method"])
    assert rows_total == Decimal(
        str(summary["refunds_total"])
    ), "the refund rows sum to the credit given, so the table reconciles on its face"
