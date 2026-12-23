"""A sale keeps the name it was sold under, whatever the catalogue says later.

The receipt used to print `medications.trade_name_ar or trade_name` read at PRINT time,
so correcting a medicine's name in the catalogue rewrote the paper of every sale already
made: a reprint produced a name the customer never saw, and a sales page that joined the
catalogue showed a current name against a historical sale.

These tests write a sale, rename the medicine afterwards, and then ask the two reads that
matter - the receipt and the product filter on the sales list - what they now say. The
assertion is on the SOLD name, because that is what the customer was handed.
"""

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, MedicationBarcode, User
from pharmaos_api.services import receipt_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from tests.drawer_support import open_drawer_for_username
from tests.test_pos_api import _login, _seed_role_user
from tests.test_reports_m1 import _make_med


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _user(db_session: AsyncSession, username: str) -> User:
    return (await db_session.execute(select(User).where(User.username == username))).scalar_one()


async def _seller(db_session: AsyncSession, branch: Branch) -> tuple[str, User]:
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    await open_drawer_for_username(db_session, username, branch.id)
    return username, await _user(db_session, username)


async def _sale(db_session: AsyncSession, branch: Branch, barcode: str) -> tuple[User, object]:
    username, seller = await _seller(db_session, branch)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
        payment_method="cash",
    )
    await db_session.commit()
    return seller, invoice


async def _rename(db_session: AsyncSession, barcode: str, *, name_ar: str, name: str) -> None:
    # The barcode lives on medication_barcodes, not on medications: a medicine can carry
    # several (box, strip, imported pack).
    med = (
        (
            await db_session.execute(
                select(Medication)
                .join(MedicationBarcode, MedicationBarcode.medication_id == Medication.id)
                .where(MedicationBarcode.barcode == barcode)
            )
        )
        .scalars()
        .first()
    )
    assert med is not None
    med.trade_name = name
    med.trade_name_ar = name_ar
    await db_session.commit()


async def test_the_line_records_the_name_it_was_sold_under(
    db_session: AsyncSession, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    _seller_user, invoice = await _sale(db_session, branch, barcode)

    sold = (
        (
            await db_session.execute(
                select(sales_service.InvoiceItem.sold_name).where(
                    sales_service.InvoiceItem.invoice_id == invoice.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert sold, "the sale wrote no lines"
    assert all(name for name in sold), "a line must carry the name it was sold under"
    assert len(set(sold)) == 1, "the FEFO slices of one line share one name"


async def test_a_rename_does_not_rewrite_the_receipt_of_a_past_sale(
    db_session: AsyncSession, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    _seller_user, invoice = await _sale(db_session, branch, barcode)

    before = await receipt_service.load_invoice_receipt(db_session, invoice.id)
    sold_name = before.lines[0].name

    # A UNIQUE name: medications.name_key is unique, and a fixed name collides with the
    # next test that renames a medicine to the same thing.
    await _rename(
        db_session,
        barcode,
        name_ar=f"اسم جديد {uuid.uuid4().hex[:6]}",
        name=f"A brand new name {uuid.uuid4().hex[:6]}",
    )

    after = await receipt_service.load_invoice_receipt(db_session, invoice.id)
    assert after.lines[0].name == sold_name, (
        "renaming a medicine must not change the name on a sale already made: the receipt "
        f"printed {sold_name!r} and now says {after.lines[0].name!r}"
    )


async def test_the_sales_list_filters_by_the_name_the_line_was_sold_under(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    barcode = await _make_med(db_session, branch.id)
    username, _seller_user = await _seller(db_session, branch)
    csrf = await _login(client, username)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=await _user(db_session, username),
        payment_method="cash",
    )
    await db_session.commit()

    row = (
        (
            await db_session.execute(
                select(sales_service.InvoiceItem.sold_name).where(
                    sales_service.InvoiceItem.invoice_id == invoice.id
                )
            )
        )
        .scalars()
        .first()
    )
    assert row

    found = await client.get(
        "/api/v1/pos/invoices",
        headers={"X-CSRF-Token": csrf},
        params={"branch_id": str(branch.id), "product": row[:6]},
    )
    assert found.status_code == 200, found.text
    assert [r["id"] for r in found.json()["data"]] == [str(invoice.id)]

    # The name the catalogue carries NOW does not exist on any sale: a rename cannot make
    # an old sale findable under the new name, and searching it finds nothing.
    adopted = f"Renamed after the sale {uuid.uuid4().hex[:6]}"
    await _rename(
        db_session, barcode, name_ar=f"اسم بعد البيع {uuid.uuid4().hex[:6]}", name=adopted
    )
    missing = await client.get(
        "/api/v1/pos/invoices",
        headers={"X-CSRF-Token": csrf},
        params={"branch_id": str(branch.id), "product": adopted},
    )
    assert missing.status_code == 200, missing.text
    assert missing.json()["data"] == []
