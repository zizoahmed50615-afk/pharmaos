"""A split sale is money in two places, and the sales report must say so.

The model: `invoices.payment_method` is a one-word summary ("cash", "card",
"credit", "store_credit", or "mixed"), and the `payments` ledger carries one row
per tender. A sale of 60.00 paid 25.00 cash and 35.00 on the card is stored as
payment_method='mixed' plus two payment rows.

The defect these tests pin: the sales report grouped by that one word, so the
whole 60.00 landed in a bucket called "mixed" and the report could not answer
"how much cash did we take today" - while the Z-report, on the same day, split
the same sale correctly from the payment lines. Two reports, one day, two
different cash figures. The report now splits a mixed sale from its tenders, the
same way the Z-report does, and these tests hold the two figures equal.

The invariant every test ends on: the buckets add up to gross_sales. A
breakdown that does not add up to its own total is worse than no breakdown.

The same invariant is what caught the second half of this query's defect. The head
total was summed as `invoices.total` over a join to `invoice_items`, so every line
of a sale counted the invoice again: a 90.00 sale of three items reported 270.00,
while the buckets and the daily trend - both read from invoices alone - said 90.00.
A pharmacy sells more than one item per sale all day, so the figure was wrong on
almost every real day and right only on the days the tests happened to build, where
one sale was one line. `test_a_sale_with_three_lines_is_one_invoice_at_its_own_money`
is that day.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import cashier_service, reporting_service, sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_reports_m1 import _make_med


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


async def _report(db_session: AsyncSession, branch: Branch) -> dict:
    today = pharmacy_today()
    return await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )


def _buckets(report: dict) -> dict[str, dict]:
    rows = report["by_payment_method"]
    assert isinstance(rows, list)
    return {str(r["method"]): r for r in rows}


def _buckets_with_money(report: dict) -> set[str]:
    """The tenders that took money. The breakdown states a zero for every tender the product
    accepts, so "which tenders did this day use" is the non-zero set, not the key set."""
    return {m for m, b in _buckets(report).items() if Decimal(str(b["total"])) != Decimal("0.00")}


def _bucket_total(report: dict) -> Decimal:
    rows = report["by_payment_method"]
    assert isinstance(rows, list)
    return sum((Decimal(str(r["total"])) for r in rows), Decimal("0.00"))


async def test_a_split_sale_reports_cash_and_card_not_the_word_mixed(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        payments=[
            PaymentLine(method="cash", amount=Decimal("25.00")),
            PaymentLine(method="card", amount=Decimal("35.00")),
        ],
    )
    await db_session.commit()

    report = await _report(db_session, branch)
    summary = report["summary"]
    assert isinstance(summary, dict)
    assert summary["gross_sales"] == "60.00"
    assert summary["invoice_count"] == 1, "one sale is one invoice, however many tenders it took"
    assert report["mixed_invoice_count"] == 1

    buckets = _buckets(report)
    assert "mixed" not in buckets, (
        "a split sale is still bucketed under the word mixed, so the report cannot say how "
        f"much cash the day took: {buckets}"
    )
    assert buckets["cash"]["total"] == "25.00"
    assert buckets["card"]["total"] == "35.00"
    assert _bucket_total(report) == Decimal("60.00"), "the breakdown must add up to gross_sales"


async def test_the_sales_report_and_the_z_report_agree_on_a_split_sale(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The two reports of one day must not disagree about the day's cash."""
    barcode = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=actor,
        payments=[
            PaymentLine(method="cash", amount=Decimal("20.00")),
            PaymentLine(method="card", amount=Decimal("40.00")),
        ],
    )
    await db_session.commit()

    report = await _report(db_session, branch)
    buckets = _buckets(report)
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert z["cash_in_session"]["total"] == buckets["cash"]["total"], (
        "the Z-report and the sales report disagree about the day's cash: "
        f"{z['cash_in_session']['total']} vs {buckets['cash']['total']}"
    )
    assert z["card_in_session"]["total"] == buckets["card"]["total"], (
        "the Z-report and the sales report disagree about the day's card takings: "
        f"{z['card_in_session']['total']} vs {buckets['card']['total']}"
    )


async def test_single_tender_sales_still_come_from_the_invoice(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The fix must not change what a plain cash or card sale reports."""
    barcode = await _make_med(db_session, branch.id)
    for method in ("cash", "card"):
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
            cashier=actor,
            payment_method=method,
        )
    await db_session.commit()

    report = await _report(db_session, branch)
    buckets = _buckets(report)
    assert _buckets_with_money(report) == {"cash", "card"}
    assert buckets["cash"]["total"] == "30.00" and buckets["cash"]["count"] == 1
    assert buckets["card"]["total"] == "30.00" and buckets["card"]["count"] == 1
    assert report["mixed_invoice_count"] == 0
    assert _bucket_total(report) == Decimal("60.00")


async def test_a_sale_with_three_lines_is_one_invoice_at_its_own_money(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """One sale of three items at 30.00 is 90.00, not three sales of 90.00.

    The head total was summed over invoices joined to their lines, so the invoice was
    counted once per line: gross_sales said 270.00 and invoice_count said 3, on the same
    page where the tender buckets and the trend said 90.00 and 1. The join is only there
    to read the tax rate, so it now lives in its own CTE and never touches the money.
    """
    barcodes = [await _make_med(db_session, branch.id) for _ in range(3)]
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=b) for b in barcodes],
        cashier=actor,
        payment_method="cash",
    )
    await db_session.commit()

    report = await _report(db_session, branch)
    summary = report["summary"]
    assert isinstance(summary, dict)
    assert summary["invoice_count"] == 1, "one sale is one invoice, however many lines it has"
    assert (
        summary["gross_sales"] == "90.00"
    ), "three lines of 30.00 on one invoice is 90.00; a head total counted per line is 270.00"
    assert summary["avg_invoice"] == "90.00"
    assert _bucket_total(report) == Decimal("90.00")

    trend = report["trend"]
    assert isinstance(trend, list)
    assert sum((Decimal(str(p["total"])) for p in trend), Decimal("0.00")) == Decimal(
        "90.00"
    ), "the trend and the head total are the same money, so they cannot disagree"


async def test_the_head_total_equals_the_sum_of_the_buckets_on_a_mixed_day(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A day of one plain sale and one split sale, where every figure has to agree.

    The plain sale is two lines of 30.00 paid cash (60.00). The split sale is one line of
    30.00 paid 12.00 cash and 18.00 on the card. So the day took 90.00: 72.00 cash and
    18.00 card, over two invoices, one of which was split. The buckets are MONEY, so the
    split sale appears in two of them; `mixed_invoice_count` is what explains why their
    counts (three tenders) are not the invoice count (two).
    """
    plain = [await _make_med(db_session, branch.id) for _ in range(2)]
    split = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=b) for b in plain],
        cashier=actor,
        payment_method="cash",
    )
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=split)],
        cashier=actor,
        payments=[
            PaymentLine(method="cash", amount=Decimal("12.00")),
            PaymentLine(method="card", amount=Decimal("18.00")),
        ],
    )
    await db_session.commit()

    report = await _report(db_session, branch)
    summary = report["summary"]
    assert isinstance(summary, dict)
    assert summary["gross_sales"] == "90.00"
    assert summary["invoice_count"] == 2
    assert report["mixed_invoice_count"] == 1

    buckets = _buckets(report)
    assert _buckets_with_money(report) == {
        "cash",
        "card",
    }, "a split sale is tenders, not a bucket called mixed"
    assert buckets["cash"]["total"] == "72.00"
    assert buckets["card"]["total"] == "18.00"
    assert _bucket_total(report) == Decimal(summary["gross_sales"]), (
        "the breakdown and the head total are the same money: "
        f"{_bucket_total(report)} vs {summary['gross_sales']}"
    )
    assert Decimal(summary["net_sales"]) == Decimal(summary["gross_sales"])


async def test_every_tender_the_product_accepts_has_a_bucket(
    db_session: AsyncSession, branch: Branch, actor: User
) -> None:
    """A breakdown of the tenders has to be a breakdown of ALL of them.

    A bucket list built from the rows that happened cannot answer "did we take no wallet money,
    or does the report not know about wallets?" - a missing bucket and an empty one look the
    same on the screen. So the breakdown states every tender the product accepts, and a tender
    with no sales is a stated zero. This is the gate: a new tender type landing in the enum
    without a line in this report is red here, not a note someone has to notice.
    """
    barcode = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=actor,
        payment_method="wallet",
    )
    await db_session.commit()

    report = await _report(db_session, branch)
    assert set(_buckets(report)) == set(reporting_service.TENDER_METHODS)
    assert _buckets(report)["wallet"]["total"] == "30.00"
    # A tender that took nothing is present and zero, not absent.
    assert _buckets(report)["bank_transfer"] == {
        "method": "bank_transfer",
        "count": 0,
        "total": "0.00",
    }
    # The invariant holds for a wallet sale, which is the point: it held for cash and card
    # only because those were the two tenders the old tests seeded.
    assert _bucket_total(report) == Decimal(str(report["summary"]["gross_sales"]))
    assert {str(r["method"]) for r in report["by_refund_method"]} == set(
        reporting_service.REFUND_METHODS
    )
