"""Plan ٣.٤ / ٣.٥ — a cancellation after the close is a numbered settlement.

THE DECISION THE PLAN TOOK, implemented rather than re-opened: the cash effect of a cancellation
returns to the DOCUMENT's day, and the announced total of that day does not change without a
document that names the difference and carries a number.

WHAT WAS WRONG, measured before the change:

* `_reverse_tenders` resolved the OPEN drawer, so a cancellation the morning after the count took
  the cash out of a shift that never sold the item, while the shift that did was closed;
* the invoice then dropped out of every report (they read `status = 'completed'`), so yesterday's
  total quietly became a different number from the one printed at its close.

WHAT IS ASSERTED HERE: the reversal lands on the invoice's own drawer; today's drawer is not
touched; the cancellation carries a `CXL-` number and the day it settles; and the Z report, the
sales report and the inspection bundle each print the settlement as its own line, so the day reads
"announced X, settled -Y, now X-Y" instead of just being smaller.
"""

import csv
import io
import uuid
import zipfile
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import (
    Branch,
    CashSession,
    InvoiceCancellation,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Payment,
    User,
)
from pharmaos_api.services import (
    cancellation_service,
    cashier_service,
    inventory_service,
    reporting_service,
    sales_service,
    tax_bundle_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع س {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def seller(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def manager(db_session: AsyncSession) -> User:
    """A second person holding sales.cancel, so the cancellation is not self-approved."""
    from tests.test_invoice_cancellation import _join, _person

    return await _person(db_session, role_code="branch_manager")


async def _stocked_item(db_session: AsyncSession, branch: Branch, owner: User) -> str:
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(trade_name=f"Cxl {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True)
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    barcode = f"629{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=barcode))
    await db_session.commit()
    await inventory_service.receive_stock(
        db_session,
        actor=owner,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + __import__("datetime").timedelta(days=400),
        quantity=Decimal("20"),
        purchase_price=Decimal("10.00"),
    )
    return barcode


async def _sell(db_session: AsyncSession, branch: Branch, owner: User, barcode: str) -> object:
    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal("1"))],
        cashier=owner,
    )
    await db_session.commit()
    return sale


async def _close_the_drawer(db_session: AsyncSession, branch: Branch, owner: User) -> CashSession:
    session = await cashier_service.get_open_session(
        db_session, branch_id=branch.id, cashier_id=owner.id
    )
    assert session is not None
    summary = await cashier_service.session_summary(db_session, session)
    await cashier_service.close_session(
        db_session,
        actor=owner,
        cash_session=session,
        counted_cash=Decimal(str(summary["expected_cash"])),
    )
    await db_session.commit()
    return session


async def test_a_cancellation_after_the_close_names_what_it_moved(
    db_session: AsyncSession, branch: Branch, seller: User, manager: User
) -> None:
    from tests.test_invoice_cancellation import _join

    await _join(db_session, manager, branch)
    await open_drawer(db_session, seller, branch.id)

    barcode = await _stocked_item(db_session, branch, seller)
    sale = await _sell(db_session, branch, seller, barcode)
    closed = await _close_the_drawer(db_session, branch, seller)

    # A new shift opens the next morning; the cancellation must not touch it.
    todays_drawer = await open_drawer(db_session, seller, branch.id)

    result = await cancellation_service.cancel_invoice(
        db_session,
        actor=manager,
        invoice_id=sale.id,
        reason="فاتورة مكررة، العميل لم يستلم",
    )
    await db_session.commit()

    # 1) The document that names the change, with a number, on the day it changes.
    assert result["settlement_number"] is not None
    assert str(result["settlement_number"]).startswith("CXL-")
    assert result["settled_business_day"] == sale.business_day.isoformat()
    row = (
        await db_session.execute(
            select(InvoiceCancellation).where(InvoiceCancellation.invoice_id == sale.id)
        )
    ).scalar_one()
    assert row.settlement_number == result["settlement_number"]
    assert row.business_day == sale.business_day
    assert row.total == sale.total
    assert row.subtotal == sale.subtotal
    assert row.tax_amount == sale.tax_amount

    # 2) The cash went back to the day that took it, and today's drawer was not touched.
    reversal = (
        await db_session.execute(
            select(Payment).where(
                Payment.invoice_id == sale.id, Payment.reverses_payment_id.is_not(None)
            )
        )
    ).scalar_one()
    assert reversal.cash_session_id == closed.id, (
        "the reversal left a drawer that never sold the item"
    )
    on_todays = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM payments WHERE cash_session_id = :s AND invoice_id = :i"
            ),
            {"s": todays_drawer.id, "i": sale.id},
        )
    ).scalar_one()
    assert int(on_todays) == 0, "the cancellation took cash out of today's shift"

    # 3) The Z report of that day prints the settlement beside what it announced.
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=sale.business_day)
    assert z["settlements"]["count"] == 1
    assert Decimal(str(z["settlements"]["total"])) == -Decimal(str(sale.total))
    assert Decimal(str(z["total_sales"])) == Decimal("0.00"), "the invoice left the day's sales"
    assert Decimal(str(z["total_sales_as_announced"])) == Decimal(str(sale.total))

    # 4) The sales report for the period says the same thing.
    report = await reporting_service.sales_report(
        db_session,
        branch_id=branch.id,
        date_from=sale.business_day,
        date_to=sale.business_day,
    )
    assert report["summary"]["settlements_count"] == 1
    assert Decimal(str(report["summary"]["settlements_total"])) == -Decimal(str(sale.total))
    assert Decimal(str(report["summary"]["gross_sales_as_announced"])) == Decimal(str(sale.total))
    assert report["trend"][0]["settlements_count"] == 1

    # 5) And the inspection bundle lists it, so a period that shrank says why.
    payload, _ = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=sale.business_day, date_to=sale.business_day
    )
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        register = list(
            csv.reader(io.StringIO(archive.read("settlements_register.csv").decode("utf-8-sig")))
        )
    assert register[0][0] == "settlement_number"
    assert [r[0] for r in register[1:]] == [row.settlement_number]


async def test_a_cancellation_while_the_day_is_open_settles_nothing(
    db_session: AsyncSession, branch: Branch, seller: User, manager: User
) -> None:
    """Nothing was announced, so there is nothing to settle and no number is spent."""
    from tests.test_invoice_cancellation import _join

    await _join(db_session, manager, branch)
    await open_drawer(db_session, seller, branch.id)
    barcode = await _stocked_item(db_session, branch, seller)
    sale = await _sell(db_session, branch, seller, barcode)

    result = await cancellation_service.cancel_invoice(
        db_session,
        actor=manager,
        invoice_id=sale.id,
        reason="خطأ في الصنف",
    )
    await db_session.commit()
    assert result["settlement_number"] is None
    row = (
        await db_session.execute(
            select(InvoiceCancellation).where(InvoiceCancellation.invoice_id == sale.id)
        )
    ).scalar_one()
    assert row.settlement_number is None and row.business_day is None

    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=sale.business_day)
    assert z["settlements"]["count"] == 0
    assert Decimal(str(z["total_sales_as_announced"])) == Decimal(str(z["total_sales"]))
