"""Plan ٣.٢ — an invoice has ONE day, in every report.

THE DEFECT: the inspection bundle filtered on `created_at::date` while every report the owner
reads filters on `business_day`. Those are two different questions - one is the instant the row
was written in the database session's zone, the other is the pharmacy day recorded on the
document - and they disagree exactly when it matters: a sale rung up just after midnight, or
after the device's clock stepped, lands on two days in two documents that are supposed to agree.

WHAT IS ASSERTED: a document issued for yesterday's shift (its `business_day` is yesterday, its
row was written now) appears on YESTERDAY in the sales report, in the Z report and in the
inspection bundle, and on today in none of them.
"""

import csv
import datetime as dt
import io
import uuid
import zipfile
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import (
    cashier_service,
    inventory_service,
    reporting_service,
    sales_service,
    tax_bundle_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.business_day_support import issued_on


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع ي {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def owner(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, owner: User, branch: Branch) -> None:
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, owner, branch.id)


async def _stocked_item(db_session: AsyncSession, branch: Branch, owner: User) -> str:
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(
        trade_name=f"Day {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("20.00"),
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
        expiry_date=pharmacy_today() + dt.timedelta(days=400),
        quantity=Decimal("20"),
        purchase_price=Decimal("10.00"),
    )
    return barcode


def _rows(payload: bytes, name: str) -> list[list[str]]:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        content = archive.read(name)
    return list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))


async def test_a_sale_after_midnight_is_yesterday_in_every_report(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    barcode = await _stocked_item(db_session, branch, owner)
    today = pharmacy_today()
    yesterday = today - dt.timedelta(days=1)

    # The row is written NOW; the document belongs to yesterday's shift.
    with issued_on(yesterday):
        sale = await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal("1"))],
            cashier=owner,
        )
        await db_session.commit()
    assert sale.business_day == yesterday

    # 1) The report the owner reads.
    report = await reporting_service.sales_report(
        db_session, branch_id=branch.id, date_from=yesterday, date_to=yesterday
    )
    assert report["summary"]["invoice_count"] == 1, "the sales report lost yesterday's sale"

    # 2) The Z report for that day.
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=yesterday)
    assert z["invoice_count"] == 1

    # 3) The inspection bundle, which used to read the row's created_at instead.
    payload_yesterday, _ = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=yesterday, date_to=yesterday
    )
    rows = _rows(payload_yesterday, "sales_register.csv")
    assert [row[0] for row in rows[1:]] == [
        sale.invoice_number
    ], "the bundle did not put yesterday's shift on yesterday"
    assert rows[1][1] == yesterday.isoformat(), "the register prints the document's own day"

    payload_today, _ = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    assert (
        _rows(payload_today, "sales_register.csv")[1:] == []
    ), "the bundle put yesterday's shift on today as well"
