"""F-10 — the tax inspection bundle.

The bundle is evidence, so the tests check what an inspector would: the totals on
the manifest are the period's VAT, every file's hash matches the file that is in
the zip, the sales register holds exactly the completed invoices of the period,
and running it twice gives the same numbers (a re-derivable report is the whole
point of keeping it).
"""

import csv
import datetime as dt
import hashlib
import io
import json
import uuid
import zipfile
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Medication, MedicationBarcode, MedicationPackaging, User
from pharmaos_api.services import inventory_service, sales_service, tax_bundle_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, owner, branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, owner, branch.id)


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def owner(db_session: AsyncSession, seeded_user: dict) -> User:
    from sqlalchemy import select

    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _stocked_item(db_session: AsyncSession, branch: Branch, owner: User) -> str:
    unit_id = (await db_session.execute(text("SELECT id FROM units LIMIT 1"))).scalar_one()
    med = Medication(
        trade_name=f"Tax {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=True
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("10.00"),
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
        purchase_price=Decimal("5.00"),
    )
    return barcode


def _members(payload: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _rows(content: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))


async def test_the_bundle_carries_the_periods_vat_and_proves_its_own_files(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    barcode = await _stocked_item(db_session, branch, owner)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal("3"), barcode=barcode)],
        cashier=owner,
    )

    payload, filename = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )
    assert filename.startswith("tax-bundle_") and filename.endswith(".zip")

    members = _members(payload)
    # RETURNS ARE THEIR OWN REGISTER AND THE RATES ARE SEPARATED (plan ٣.٣ / ٣.٩), and a day
    # that changed after its close says so in a register of its own (plan ٣.٤/٣.٥).
    assert set(members) == {
        "README.txt",
        "manifest.json",
        "purchases_register.csv",
        "returns_register.csv",
        "sales_register.csv",
        "settlements_register.csv",
        "vat_by_rate.csv",
        "vat_summary.csv",
    }

    manifest = json.loads(members["manifest.json"])
    # The period's own numbers, stated on the manifest rather than left to be
    # recomputed by hand.
    expected_vat = (
        await db_session.execute(
            text("""
                SELECT COALESCE(SUM(tax_amount), 0) FROM invoices
                WHERE branch_id = :b AND NOT is_deleted AND status = 'completed'
                  AND business_day = CURRENT_DATE
                """),
            {"b": branch.id},
        )
    ).scalar_one()
    assert Decimal(manifest["totals"]["output_vat"]) == expected_vat
    assert manifest["totals"]["invoices"] == 1
    assert manifest["period"] == {
        "from": pharmacy_today().isoformat(),
        "to": pharmacy_today().isoformat(),
    }

    # Every hash on the manifest is the hash of the file actually in the zip.
    for entry in manifest["files"]:
        content = members[entry["name"]]
        assert entry["sha256"] == hashlib.sha256(content).hexdigest()
        assert entry["bytes"] == len(content)


async def test_the_sales_register_holds_the_invoices_of_the_period(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    barcode = await _stocked_item(db_session, branch, owner)
    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal("2"), barcode=barcode)],
        cashier=owner,
    )
    payload, _ = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )
    rows = _rows(_members(payload)["sales_register.csv"])
    assert rows[0][0] == "invoice_number"
    numbers = [row[0] for row in rows[1:]]
    assert sale.invoice_number in numbers


async def test_the_same_period_gives_the_same_numbers_twice(
    db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    barcode = await _stocked_item(db_session, branch, owner)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal("1"), barcode=barcode)],
        cashier=owner,
    )
    first, _ = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )
    second, _ = await tax_bundle_service.build_bundle(
        db_session, branch_id=branch.id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )
    a = json.loads(_members(first)["manifest.json"])["totals"]
    b = json.loads(_members(second)["manifest.json"])["totals"]
    assert a == b


async def test_a_backwards_period_is_refused(db_session: AsyncSession, branch: Branch) -> None:
    with pytest.raises(ApiError) as bad:
        await tax_bundle_service.build_bundle(
            db_session,
            branch_id=branch.id,
            date_from=pharmacy_today(),
            date_to=pharmacy_today() - dt.timedelta(days=1),
        )
    assert bad.value.code == ErrorCode.VALIDATION_FAILED


async def test_an_unknown_branch_is_refused(db_session: AsyncSession) -> None:
    with pytest.raises(ApiError):
        await tax_bundle_service.build_bundle(
            db_session, branch_id=uuid.uuid4(), date_from=pharmacy_today(), date_to=pharmacy_today()
        )


async def test_the_endpoint_returns_a_zip(
    client, db_session: AsyncSession, branch: Branch, owner: User
) -> None:
    """The route a person clicks: a downloadable zip, not JSON."""
    from pharmaos_api.security.passwords import hash_password

    role = (await db_session.execute(text("SELECT id FROM roles WHERE code = 'super_admin'"))).one()
    username = f"tax_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name="مالك",
            password_hash=hash_password("Sup3r@dmin!"),
            role_id=role[0],
        )
    )
    await db_session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "Sup3r@dmin!"}
    )
    assert login.status_code == 200, login.text

    response = await client.get(
        "/api/v1/reports/tax-inspection-bundle",
        params={
            "branch_id": str(branch.id),
            "date_from": pharmacy_today().isoformat(),
            "date_to": pharmacy_today().isoformat(),
        },
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert "tax-bundle_" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert "manifest.json" in archive.namelist()
