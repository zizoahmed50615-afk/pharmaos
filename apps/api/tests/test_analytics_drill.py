"""Every figure equals the operations its drill lists.

The specification's centrepiece is that a number can be opened into what composed it. A
drill that opens a DIFFERENT set from the one the figure counted is worse than no drill: it
looks like proof. So each test here takes a figure from a report, asks the drill endpoint
for its rows, and asserts the two totals are the same number - and that the rows are the
ones expected, not an empty page that "matches" zero.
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
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import analytics_service, sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.business_day_support import issued_on
from tests.customer_support import new_customer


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


async def _make_med(db_session: AsyncSession, branch_id: uuid.UUID) -> str:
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
        trade_name=f"AnaMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء التحليل", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"624{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=med.id,
            batch_number=f"ANA-{uuid.uuid4().hex[:8]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(1000),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()
    return barcode


async def _sale(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    barcode: str,
    *,
    strips: int = 1,
    payments: list[PaymentLine] | None = None,
    customer_id: uuid.UUID | None = None,
) -> Invoice:
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(strips), barcode=barcode)],
        cashier=actor,
        payments=payments,
        customer_id=customer_id,
    )


async def test_the_executive_gross_equals_the_totals_its_drill_lists(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Two cash sales and one split sale; the figure and the drill must be the same money."""
    barcode = await _make_med(db_session, branch.id)
    await _sale(db_session, actor, branch, barcode, strips=2)  # 60.00 cash
    await _sale(db_session, actor, branch, barcode, strips=1)  # 30.00 cash
    await _sale(
        db_session,
        actor,
        branch,
        barcode,
        strips=1,
        payments=[
            PaymentLine(method="cash", amount=Decimal("10.00")),
            PaymentLine(method="card", amount=Decimal("20.00")),
        ],
    )  # 30.00 split
    await db_session.commit()

    today = pharmacy_today()
    summary = await analytics_service.executive_summary(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    figures = summary["figures"]
    assert isinstance(figures, dict)
    gross = figures["gross_sales"]["value"]
    drill_params = figures["gross_sales"]["drill"]["params"]

    drill = await analytics_service.invoice_operations(
        db_session,
        analytics_service.InvoiceFilters(
            branch_id=uuid.UUID(str(drill_params["branch_id"])),
            date_from=today,
            date_to=today,
        ),
    )
    assert drill["totals"]["gross_sales"] == gross == "120.00"
    assert drill["totals"]["invoice_count"] == figures["invoice_count"]["value"] == 3
    # The rows are real rows, not an empty page that matches a zero.
    assert len(drill["operations"]) == 3

    # The tender mix reads the lines: the split sale is 10 cash + 20 card, never "mixed".
    mix = {row["method"]: row["total"] for row in summary["tender_mix"]}
    assert mix["cash"] == "100.00" and mix["card"] == "20.00"  # 60 + 30 cash, plus the split sale's 10
    assert "mixed" not in mix


async def test_an_employees_figure_equals_the_invoices_their_drill_lists(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    await _sale(db_session, actor, branch, barcode, strips=2)
    await db_session.commit()

    today = pharmacy_today()
    report = await analytics_service.employee_performance(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    rows = [r for r in report["employees"] if r["employee_id"] == str(actor.id)]
    assert rows, "the employee who sold is missing from their own report"
    row = rows[0]
    assert row["gross_sales"] == "60.00"

    drill = await analytics_service.invoice_operations(
        db_session,
        analytics_service.InvoiceFilters(
            branch_id=branch.id, date_from=today, date_to=today, employee_id=actor.id
        ),
    )
    assert drill["totals"]["gross_sales"] == row["gross_sales"]
    assert drill["totals"]["invoice_count"] == row["invoice_count"] == 1


async def test_the_returns_figure_equals_the_credit_notes_its_drill_lists(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    from pharmaos_api.models import InvoiceItem
    from pharmaos_api.services import return_service

    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(db_session, actor, branch, barcode, strips=3)
    item = (
        await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id))
    ).scalars().first()
    assert item is not None
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[return_service.ReturnLine(invoice_item_id=item.id, quantity=Decimal(1), condition="sound")],
        refund_method="cash",
    )
    await db_session.commit()

    today = pharmacy_today()
    report = await analytics_service.returns_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    figures = report["figures"]
    assert isinstance(figures, dict)
    assert figures["return_value"]["value"] == "30.00"

    drill = await analytics_service.return_operations(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    assert drill["totals"]["return_value"] == figures["return_value"]["value"]
    assert drill["totals"]["return_count"] == figures["return_count"]["value"] == 1
    assert len(drill["operations"]) == 1
    assert drill["operations"][0]["invoice_id"] == str(invoice.id)


async def test_the_debt_figure_equals_the_customer_balances_it_reports(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A 60.00 credit sale and a 20.00 collection: 40.00 outstanding, one partial debtor."""
    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(
        db_session, name=f"عميل {uuid.uuid4().hex[:6]}", credit_limit=Decimal("500.00")
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_branches (customer_id, branch_id) VALUES (:c, :b) "
            "ON CONFLICT DO NOTHING"
        ).bindparams(c=customer.id, b=branch.id)
    )
    await db_session.commit()
    await _sale(
        db_session,
        actor,
        branch,
        barcode,
        strips=2,
        payments=[PaymentLine(method="credit", amount=None)],
        customer_id=customer.id,
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries "
            "(branch_id, customer_id, entry_type, business_day, amount, method, created_by) "
            "VALUES (:b, :c, 'collection', :d, -20.00, 'cash', :u)"
        ).bindparams(b=branch.id, c=customer.id, d=pharmacy_today(), u=actor.id)
    )
    await db_session.commit()

    today = pharmacy_today()
    report = await analytics_service.debt_report(
        db_session, branch_id=branch.id, as_of=today, date_from=today, date_to=today
    )
    totals = report["totals"]
    assert isinstance(totals, dict)
    assert totals["outstanding"] == "40.00"
    assert totals["collections_total"] == "20.00"
    customers = report["customers"]
    assert isinstance(customers, list) and len(customers) == 1
    assert customers[0]["outstanding"] == "40.00"
    assert customers[0]["status"] == "partial"
    assert customers[0]["buckets"]["0_30"] == "40.00"

    # The collection figure opens into the ledger entries behind it.
    ledger = await analytics_service.ledger_operations(
        db_session,
        branch_id=branch.id,
        date_from=today,
        date_to=today,
        entry_type="collection",
    )
    assert ledger["totals"]["amount_total"] == "-20.00"
    assert ledger["totals"]["entry_count"] == 1


async def test_the_invoice_detail_shows_the_tenders_the_lines_and_the_returns(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    from pharmaos_api.models import InvoiceItem
    from pharmaos_api.services import return_service

    barcode = await _make_med(db_session, branch.id)
    invoice = await _sale(
        db_session,
        actor,
        branch,
        barcode,
        strips=2,
        payments=[
            PaymentLine(method="cash", amount=Decimal("30.00")),
            PaymentLine(method="card", amount=Decimal("30.00")),
        ],
    )
    item = (
        await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id))
    ).scalars().first()
    assert item is not None
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[return_service.ReturnLine(invoice_item_id=item.id, quantity=Decimal(1), condition="sound")],
        refund_method="cash",
    )
    await db_session.commit()

    detail = await analytics_service.invoice_detail(db_session, invoice_id=invoice.id)
    assert detail["total"] == "60.00"
    assert {t["method"] for t in detail["tenders"]} == {"cash", "card"}
    assert len(detail["lines"]) == 1
    assert len(detail["returns"]) == 1
    assert detail["returns"][0]["total"] == "30.00"
