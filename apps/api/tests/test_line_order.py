"""A printed receipt prints its lines in the order the cashier rang them up.

The defect this covers: a sale writes all its lines in one transaction, where NOW() is the
transaction's start time, so every line shares created_at to the microsecond and the order
came from the database's own tie-break. Ordering by id afterwards made it repeat but did
not make it the cart order - and a receipt whose lines are in an arbitrary order is a
document the customer holds, while a return that cites a line by its place on it cites a
place nobody stored.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, InvoiceItem, Medication, MedicationBatch, User
from pharmaos_api.services import sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.pos_catalog_support import make_pos_med
from tests.test_pos_api import _login, _seed_role_user


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so "this cashier may
    sell here" and "every user may touch every branch" are indistinguishable, and an
    explicit membership would collide with the shim's own row. Each test states the
    memberships it needs; the isolation assertions then mean what they say.
    """


async def _ring_one(db_session: AsyncSession, branch_id: uuid.UUID) -> tuple[str, str]:
    """A stocked medication and the name the receipt will print for it."""
    ids = await make_pos_med(db_session)
    db_session.add(
        MedicationBatch(
            branch_id=branch_id,
            medication_id=uuid.UUID(ids["med_id"]),
            batch_number=f"L-{uuid.uuid4().hex[:6]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=365),
            quantity=Decimal(10),
            purchase_price=Decimal("2.00"),
        )
    )
    await db_session.commit()
    med = (
        await db_session.execute(
            select(Medication).where(Medication.id == uuid.UUID(ids["med_id"]))
        )
    ).scalar_one()
    return ids["barcode"], med.trade_name_ar or med.trade_name


async def test_a_three_line_sale_prints_in_cart_order(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """The lines come back in the order they were added, in the rows and on the paper.

    Two assertions, because they fail for different reasons: line_no is what the sale
    recorded, and the printed order is what the receipt did with it. A receipt that
    ordered by id would pass the first and fail the second whenever the random UUIDs
    happen to disagree with the cart.
    """
    username = await _seed_role_user(db_session, "cashier", branch.id)
    cashier = (await db_session.execute(select(User).where(User.username == username))).scalar_one()
    await open_drawer(db_session, cashier, branch.id)
    await _login(client, username)

    first = await _ring_one(db_session, branch.id)
    second = await _ring_one(db_session, branch.id)
    third = await _ring_one(db_session, branch.id)

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(quantity=Decimal(1), barcode=first[0]),
            SaleLine(quantity=Decimal(1), barcode=second[0]),
            SaleLine(quantity=Decimal(1), barcode=third[0]),
        ],
        cashier=cashier,
    )
    await db_session.commit()

    items = list(
        (
            await db_session.execute(
                select(InvoiceItem)
                .where(InvoiceItem.invoice_id == invoice.id)
                .order_by(InvoiceItem.line_no)
            )
        )
        .scalars()
        .all()
    )
    assert [item.line_no for item in items] == [1, 2, 3]

    receipt = await client.get(f"/api/v1/pos/invoices/{invoice.id}/receipt")
    assert receipt.status_code == 200, receipt.text
    printed = [line["name"] for line in receipt.json()["data"]["lines"]]
    assert printed == [first[1], second[1], third[1]]
