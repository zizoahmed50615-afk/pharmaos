"""The two report layers must state the same day.

`reporting_service` (the /reports screen) and `analytics_service` (the /analytics screen)
compute gross sales, refunds, net and invoice count from two separate SQL builders. Nothing
compared them, which is how D1 (a split-tender sale filed under one "mixed" bucket) and D2
(`created_at` instead of `business_day`) each survived: both numbers were internally
consistent and only the comparison showed the difference.

This test seeds one business day with the two shapes that break a head total:

  * a MULTI-LINE sale, because a head aggregate joined to the line table counts the invoice
    once per line it sold;
  * a MIXED-TENDER sale, because a tender figure read from the invoice column puts the whole
    sale under "mixed" and reports 0.00 for the drawer.

Then it asserts both layers against each other AND against figures computed by hand here.
A test that only compares the two implementations would pass if both were wrong the same way.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import analytics_service, reporting_service, sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer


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
    await open_drawer(db_session, actor, branch.id)


async def _make_med(db_session: AsyncSession, branch_id: uuid.UUID, price: str) -> str:
    from sqlalchemy import text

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
        trade_name=f"CrossMed {uuid.uuid4().hex[:6]}",
        trade_name_ar="دواء التقاطع",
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
        selling_price=Decimal(price),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"626{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=med.id,
            batch_number=f"CRS-{uuid.uuid4().hex[:8]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(1000),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()
    return barcode


async def test_both_report_layers_state_the_same_day_as_arithmetic_says(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    # A multi-line sale: 2 strips at 30.00 + 1 strip at 30.00 = 90.00 across TWO lines.
    first = await _make_med(db_session, branch.id, "30.00")
    second = await _make_med(db_session, branch.id, "30.00")
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(quantity=Decimal(2), barcode=first),
            SaleLine(quantity=Decimal(1), barcode=second),
        ],
        cashier=actor,
    )
    # A mixed-tender sale: 30.00, 10.00 cash + 20.00 card.
    third = await _make_med(db_session, branch.id, "30.00")
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=third)],
        cashier=actor,
        payments=[
            PaymentLine(method="cash", amount=Decimal("10.00")),
            PaymentLine(method="card", amount=Decimal("20.00")),
        ],
    )
    await db_session.commit()

    # What the operations say, worked by hand: 90.00 + 30.00 over two invoices, no returns.
    expected_gross = "120.00"
    expected_count = 2
    expected_refunds = "0.00"
    expected_net = "120.00"

    today = pharmacy_today()
    sales = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    execu = await analytics_service.executive_summary(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )

    assert sales["summary"]["gross_sales"] == expected_gross, "reports screen head total"
    assert sales["summary"]["invoice_count"] == expected_count, "reports screen head count"
    assert sales["summary"]["refunds_total"] == expected_refunds
    assert sales["summary"]["net_sales"] == expected_net

    figures = execu["figures"]
    assert figures["gross_sales"]["value"] == expected_gross, "analytics screen head total"
    assert figures["invoice_count"]["value"] == expected_count, "analytics screen head count"
    assert figures["refunds_total"]["value"] == expected_refunds
    assert figures["net_sales"]["value"] == expected_net

    # And the two layers against each other, which is the identity nothing asserted before.
    assert sales["summary"]["gross_sales"] == figures["gross_sales"]["value"]
    assert sales["summary"]["invoice_count"] == figures["invoice_count"]["value"]
    assert sales["summary"]["refunds_total"] == figures["refunds_total"]["value"]
    assert sales["summary"]["net_sales"] == figures["net_sales"]["value"]

    # The tender split is the tender lines on both sides, never a "mixed" bucket.
    assert {r["method"] for r in sales["by_payment_method"]} >= {"cash", "card"}
    assert "mixed" not in {r["method"] for r in sales["by_payment_method"]}
    assert {r["method"] for r in execu["tender_mix"]} >= {"cash", "card"}
    assert "mixed" not in {r["method"] for r in execu["tender_mix"]}
