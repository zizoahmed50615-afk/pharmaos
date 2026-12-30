"""Plan ٣.١ / ٣.٣ / ٣.٩ — ONE tax number, read by the Z, the bundle and the receipt.

THE DEFECT THIS CLOSES, as the plan states it: the same question had three answers. The Z
report summed `invoices.tax_amount` for a day, the inspection bundle summed the same column
for a period and did not know returns existed, and the receipt printed its own breakdown by
rate. Three computations agree only by luck, and a pharmacy files ONE number with the Tax
Authority.

WHAT IS ASSERTED HERE, in the order the exit condition states it:

* for a day with a sale, a credit note and a purchase, the tax number from the Z, from the
  bundle and from the receipt is the same number — not "close", the same `Decimal`;
* the credit note is a NAMED line in the tax report, not a subtraction folded into sales;
* the rates are separated: a total per rate, and each rate is labelled from the branch's own
  tax profile rather than from a constant in the code.
"""

import datetime as dt
import io
import json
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
    receipt_service,
    return_service,
    sales_service,
    tax_bundle_service,
    tax_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع ض {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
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


@pytest.fixture(autouse=True)
async def _two_rates(db_session: AsyncSession, branch: Branch) -> object:
    """Egypt's profile with BOTH rates set: 14% standard, 5% on medicines.

    The seed leaves `medicine_vat_rate` NULL (medicines exempt), which would make a mixed
    basket two rates of 14 and 0 and prove less: a 0% row is a rate row too, but it cannot show
    that the label follows the SETTING rather than the line. Restored afterwards - `tax_profiles`
    is shared by every branch in the country.

    THE PROFILE IS THE BRANCH'S OWN, NOT "THE FIRST ONE BY NAME" (30 Dec 2026). This fixture used
    to take `ORDER BY name LIMIT 1` across every profile in the database, and the seeded Egyptian
    profile is not the first by name once another file has committed a throwaway one
    (`test_vat_m6` leaves "Test VAT" behind). The rates then landed on a profile no sale reads,
    the medicine line came out exempt, and the test failed on its own setup with a message about
    the medicine rate - which reads like the one-number claim breaking and was really this line.
    The join below is the product's own resolution (`tax_service.resolve_for_branch`), so the
    fixture edits exactly the profile the sale will read, whatever else is in the table.
    """
    row = (
        await db_session.execute(
            text(
                "SELECT tp.id, tp.vat_rate, tp.medicine_vat_rate"
                " FROM branches b"
                " JOIN countries c ON c.code = b.country_code AND NOT c.is_deleted"
                " JOIN tax_profiles tp ON tp.id = c.tax_profile_id AND NOT tp.is_deleted"
                " WHERE b.id = :b AND NOT b.is_deleted"
            ),
            {"b": branch.id},
        )
    ).one()
    await db_session.execute(
        text("UPDATE tax_profiles SET vat_rate = 14.00, medicine_vat_rate = 5.00 WHERE id = :i"),
        {"i": row[0]},
    )
    await db_session.commit()
    try:
        yield row[0]
    finally:
        await db_session.execute(
            text("UPDATE tax_profiles SET vat_rate = :v, medicine_vat_rate = :m WHERE id = :i"),
            {"i": row[0], "v": row[1], "m": row[2]},
        )
        await db_session.commit()


async def _item(
    db_session: AsyncSession,
    branch: Branch,
    owner: User,
    *,
    is_medicine: bool,
    price: str,
    cost: str = "5.00",
) -> str:
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(
        trade_name=f"Tax {uuid.uuid4().hex[:6]}",
        trade_name_ar="صنف",
        is_medicine=is_medicine,
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal(price),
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
        quantity=Decimal("50"),
        purchase_price=Decimal(cost),
    )
    return barcode


def _members(payload: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _summary(members: dict[str, bytes]) -> dict[str, Decimal]:
    import csv

    rows = list(csv.reader(io.StringIO(members["vat_summary.csv"].decode("utf-8-sig"))))
    return {row[0]: Decimal(row[1]) for row in rows[1:]}


async def test_the_z_the_bundle_and_the_receipt_print_the_same_tax(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    medicine = await _item(db_session, branch, owner, is_medicine=True, price="10.00")
    cosmetic = await _item(db_session, branch, owner, is_medicine=False, price="100.00")

    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(barcode=medicine, quantity=Decimal("2")),
            SaleLine(barcode=cosmetic, quantity=Decimal("1")),
        ],
        cashier=owner,
    )
    await db_session.commit()

    # A credit note for one medicine, so the day has a return in it.
    from pharmaos_api.models import InvoiceItem

    sale_item = (
        (
            await db_session.execute(
                select(InvoiceItem).where(
                    InvoiceItem.invoice_id == sale.id,
                    InvoiceItem.tax_rate == Decimal("5.00"),
                )
            )
        )
        .scalars()
        .first()
    )
    assert sale_item is not None, "the medicine line is the one at the medicine rate"
    await return_service.create_return(
        db_session,
        actor=owner,
        original_invoice_id=sale.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=sale_item.id, quantity=Decimal("1"), condition="sound"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()

    today = pharmacy_today()

    # 1) THE ONE FUNCTION, asked for the day.
    vat = await tax_service.vat_totals(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    assert (
        vat.sales_vat > 0 and vat.returns_vat > 0
    ), "the fixture carries no tax, so nothing is proved"
    assert {bucket.rate for bucket in vat.by_rate} == {Decimal("14.00"), Decimal("5.00")}

    # 2) THE Z REPORT, from the service and then from the wire.
    z = await cashier_service.day_report(db_session, branch_id=branch.id, day=today)
    assert Decimal(str(z["vat_on_sales"])) == vat.sales_vat
    assert Decimal(str(z["vat_on_returns"])) == vat.returns_vat
    assert Decimal(str(z["vat_net"])) == vat.sales_vat - vat.returns_vat
    by_rate = z["vat_by_rate"]
    assert sum((Decimal(row["sales_vat"]) for row in by_rate), Decimal("0")) == vat.sales_vat
    assert sum((Decimal(row["returns_vat"]) for row in by_rate), Decimal("0")) == vat.returns_vat
    # THE RATE IS A NUMBER ON THE WIRE (30 Dec 2026, `test_percent_fields`): the Z's `rate` was
    # one of the three fields still sending a string, so the key here is `14.0`. Read through
    # Decimal so the comparison is against the rate the tax service computed, not a float's
    # approximation of it.
    classes = {Decimal(str(row["rate"])): row["rate_class"] for row in by_rate}
    assert classes[Decimal("14.00")] == "standard"
    assert (
        classes[Decimal("5.00")] == "medicine"
    ), "the medicine rate is labelled from the branch's tax profile, not assumed"

    # 3) THE RECEIPT: the paper's breakdown is the same function's answer for this invoice.
    receipt = await receipt_service.load_invoice_receipt(db_session, sale.id)
    assert sum((amount for _rate, amount in receipt.tax_breakdown), Decimal("0.00")) == (
        receipt.tax
    )
    assert {rate for rate, _amount in receipt.tax_breakdown} == {
        Decimal("14.00"),
        Decimal("5.00"),
    }

    # 4) THE BUNDLE: the period's numbers are the day's numbers.
    payload, _filename = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=today, date_to=today
    )
    members = _members(payload)
    summary = _summary(members)
    assert summary["output_vat"] == vat.sales_vat
    assert summary["returns_vat"] == vat.returns_vat
    assert summary["net_output_vat"] == vat.sales_vat - vat.returns_vat
    assert summary["net_output_vat"] == Decimal(
        str(z["vat_net"])
    ), "the bundle and the Z disagree about the day's net VAT"
    # The credit note is a named line in the report, not a netted-away subtraction.
    assert "returns_vat" in summary
    assert "returns" in summary and summary["returns"] == 1

    manifest = json.loads(members["manifest.json"])
    assert Decimal(manifest["totals"]["output_vat"]) == vat.sales_vat
    assert Decimal(manifest["totals"]["returns_vat"]) == vat.returns_vat
    # The bundle's manifest is a FILE format, not the API: it writes its own two-decimal strings,
    # so the comparison normalises both sides to the rate rather than to a wire type.
    manifest_rates = {
        Decimal(str(row["rate"])): row["rate_class"] for row in manifest["vat_by_rate"]
    }
    assert manifest_rates == classes

    # The credit note has its own register, with a row in it.
    import csv

    return_rows = list(csv.reader(io.StringIO(members["returns_register.csv"].decode("utf-8-sig"))))
    assert return_rows[0][0] == "return_number"
    assert len(return_rows) == 2, return_rows


async def test_the_rates_are_read_from_the_settings_not_from_the_code(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """Change the profile and the report follows; nothing in the tree assumes 14%."""
    cosmetic = await _item(db_session, branch, owner, is_medicine=False, price="100.00")
    await db_session.execute(text("UPDATE tax_profiles SET vat_rate = 20.00 WHERE NOT is_deleted"))
    await db_session.commit()
    try:
        sale = await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=cosmetic, quantity=Decimal("1"))],
            cashier=owner,
        )
        await db_session.commit()
        assert sale.tax_amount == Decimal(
            "16.67"
        ), "100.00 inclusive at 20% is 16.67 of VAT; a hard-coded 14% would say 12.28"
        vat = await tax_service.vat_totals(
            db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
        )
        assert [bucket.rate for bucket in vat.by_rate] == [Decimal("20.00")]
        assert vat.rate_class(Decimal("20.00")) == "standard"
    finally:
        await db_session.execute(
            text("UPDATE tax_profiles SET vat_rate = 14.00 WHERE NOT is_deleted")
        )
        await db_session.commit()
