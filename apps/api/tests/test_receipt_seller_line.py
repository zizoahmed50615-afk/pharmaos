"""The paper in the customer's hand names the person who served them.

A receipt that carries an invoice number but no seller cannot be tied to a person
by anyone who was not standing at the counter: a customer query, a drawer that is
short, a return with no original invoice to hand. The seller is on every sale
(invoices.created_by) and was printed nowhere.

These tests hold the three things that make the line trustworthy: it carries the
seller's real name from the invoice, it reaches the printed stream (not just the
JSON), and it sits on its own line in the header block so a long Arabic name can
never push a money row off the 80mm paper.

There is ONE receipt, not a customer copy and a merchant copy: `build_receipt`
renders a single document. So "both copies" is satisfied by construction - the
line is on the only paper the sale produces, and a merchant copy added later
would read the same ReceiptData and get it without a second code path.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.printing.escpos import render_receipt
from pharmaos_api.services import receipt_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from tests.drawer_support import open_drawer_for_username
from tests.test_pos_api import _seed_role_user
from tests.test_reports_m1 import _make_med


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _sale(db_session: AsyncSession, branch: Branch) -> tuple[User, uuid.UUID]:
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    await open_drawer_for_username(db_session, username, branch.id)
    seller = (await db_session.execute(select(User).where(User.username == username))).scalar_one()
    barcode = await _make_med(db_session, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
    )
    await db_session.commit()
    return seller, invoice.id


async def test_the_receipt_carries_the_sellers_name(
    db_session: AsyncSession, branch: Branch
) -> None:
    seller, invoice_id = await _sale(db_session, branch)
    receipt = await receipt_service.load_invoice_receipt(db_session, invoice_id=invoice_id)
    assert receipt.seller_name == seller.full_name
    assert receipt_service.to_receipt_data(receipt).seller_name == seller.full_name


async def test_the_seller_line_reaches_the_printed_paper(
    db_session: AsyncSession, branch: Branch
) -> None:
    seller, invoice_id = await _sale(db_session, branch)
    receipt = await receipt_service.load_invoice_receipt(db_session, invoice_id=invoice_id)
    rendered = render_receipt(receipt_service.to_receipt_data(receipt), open_drawer=False)
    texts = [line.text for line in rendered.lines]
    expected = f"البائع: {seller.full_name}"
    assert expected in texts, f"the printed receipt does not name the seller: {texts}"
    # It is in the header block, right after the invoice number and its timestamp,
    # not buried at the foot of the paper.
    number_at = texts.index(f"فاتورة: {receipt.invoice_number}")
    assert texts.index(expected) == number_at + 2, (
        "the seller line is not directly under the invoice number and its timestamp: "
        f"{texts[:6]}"
    )


async def test_a_long_seller_name_takes_its_own_line_and_moves_nothing_else(
    db_session: AsyncSession, branch: Branch
) -> None:
    """80mm: the seller is a line of its own, so the money rows keep their place."""
    seller, invoice_id = await _sale(db_session, branch)
    seller.full_name = "أ.د. محمد عبد الرحمن السيد الطيب لإدارة الصيدلية والفروع"
    await db_session.commit()

    receipt = await receipt_service.load_invoice_receipt(db_session, invoice_id=invoice_id)
    with_name = render_receipt(receipt_service.to_receipt_data(receipt), open_drawer=False)
    without = receipt_service.to_receipt_data(receipt)
    without = type(without)(
        **{**without.__dict__, "seller_name": None}
    )  # the same receipt, no seller line
    baseline = render_receipt(without, open_drawer=False)

    assert len(with_name.lines) == len(baseline.lines) + 1, (
        "the seller line wrapped onto more than one line, which would push the "
        "totals down the paper"
    )
    assert [line.text for line in with_name.lines].count(f"البائع: {seller.full_name}") == 1
    # Every other line is unchanged and in the same order.
    remaining = [line.text for line in with_name.lines if not line.text.startswith("البائع:")]
    assert remaining == [line.text for line in baseline.lines]
    assert any(
        "الإجمالي" in line.text for line in with_name.lines
    ), "the total line is missing from the receipt"
