"""OPS-02: a mixed payment, the drawer's net cash, and a retry that books nothing twice.

The roadmap's acceptance line (docs/ERP-MASTER-ROADMAP-v3-ar.md, V3-5 phase 1):

    مجموع وسائل الدفع يساوي المستحق        the payment methods sum to the amount due
    درج النقد يزيد بصافي النقد فقط         the cash drawer rises by net cash only
    لا تكرار عند retry                     a retried request does not double-post

tests/test_split_payments_w2.py already proves each of those from the ledger's side and from the
Z report's side, and this file does not repeat it. What it adds is the journey: ONE mixed sale
watched from the drawer the cashier is standing at, then the same request sent again, then a
split that does not add up - with the drawer read after every step, so "no double post" is a
statement about the till's own figure rather than about the invoice count.

What it does NOT prove: the physical drawer opening (the receipt's drawer signal is asserted in
test_split_payments_w2.py, the hardware is OPS-06), the card acquirer, and a wallet or transfer
tender - the ledger accepts six methods and this journey uses cash plus card.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Payment, User
from pharmaos_api.services import cashier_service, inventory_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _login, _make_pos_med, _seed_role_user


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع OPS-02 {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _ledger(db_session: AsyncSession, invoice_id: str) -> dict[str, Decimal]:
    rows = (
        await db_session.execute(
            select(Payment.method, Payment.amount).where(
                Payment.invoice_id == uuid.UUID(invoice_id)
            )
        )
    ).all()
    return {str(m): Decimal(a) for m, a in rows}


async def _post(
    client: httpx.AsyncClient, csrf: str, body: dict[str, object], key: str
) -> httpx.Response:
    return await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": key},
        json=body,
    )


async def test_a_mixed_sale_moves_only_its_cash_and_survives_a_retry(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    seller = (await db_session.execute(select(User).where(User.username == username))).scalar_one()

    ids = await _make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=seller,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"O2-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(200),
        purchase_price=Decimal("2.00"),
    )
    drawer = await cashier_service.open_session(
        db_session, actor=seller, branch_id=branch.id, opening_float=Decimal("100.00")
    )
    await db_session.commit()

    start = await cashier_service.session_summary(db_session, drawer)
    assert start["expected_cash"] == "100.00", f"the drawer opened at {start['expected_cash']}"

    # Two strips at 30.00 = 60.00 due, paid 25.00 cash and 35.00 card, 50.00 tendered in
    # the customer's hand so 25.00 comes back. The two tenders add up to the total.
    body: dict[str, object] = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["strip_id"], "quantity": "2"}
        ],
        "payments": [
            {"method": "cash", "amount": "25.00"},
            {"method": "card", "amount": "35.00"},
        ],
        "tendered": "50.00",
    }
    key = f"ops02-{uuid.uuid4().hex}"
    sold = await _post(client, csrf, body, key)
    assert sold.status_code == 200, sold.text
    data = sold.json()["data"]
    invoice_id = data["invoice_id"]
    assert Decimal(data["total"]) == Decimal("60.00"), f"the sale totalled {data['total']}"
    assert (
        data["payment_method"] == "mixed"
    ), f"a two-tender sale stored its method as {data['payment_method']}"
    assert data["change_amount"] == "25.00", f"change came to {data['change_amount']}"

    ledger = await _ledger(db_session, invoice_id)
    assert ledger == {"cash": Decimal("25.00"), "card": Decimal("35.00")}, f"ledger: {ledger}"
    assert sum(ledger.values()) == Decimal(
        data["total"]
    ), f"the tenders sum to {sum(ledger.values())} against a total of {data['total']}"

    # THE DRAWER RISES BY NET CASH ONLY: the float plus the 25.00 cash line. Not the
    # 60.00 total, and not the 50.00 that was tendered.
    after = await cashier_service.session_summary(db_session, drawer)
    assert after["cash_total"] == "25.00", f"cash booked {after['cash_total']}"
    assert after["card_total"] == "35.00", f"card booked {after['card_total']}"
    assert after["expected_cash"] == "125.00", f"expected cash {after['expected_cash']}"
    assert after["tendered_total"] == "50.00"
    assert after["change_total"] == "25.00"

    # A RETRY OF THE SAME REQUEST: same invoice, same drawer. The till's figure is the
    # assertion that matters - an invoice-count assertion would pass a double-post that
    # never created a second invoice row but did book a second payment.
    retried = await _post(client, csrf, body, key)
    assert retried.status_code == 200, retried.text
    assert retried.json()["data"]["invoice_id"] == invoice_id, "the retry created a new invoice"
    again = await cashier_service.session_summary(db_session, drawer)
    assert (
        again["expected_cash"] == "125.00"
    ), f"the retry moved the drawer to {again['expected_cash']}"
    assert (
        again["cash_total"] == "25.00" and again["card_total"] == "35.00"
    ), f"the retry rebooked tenders: cash {again['cash_total']}, card {again['card_total']}"

    # A SPLIT THAT DOES NOT ADD UP IS REFUSED, and the drawer does not move for it.
    short = dict(body)
    short["payments"] = [
        {"method": "cash", "amount": "25.00"},
        {"method": "card", "amount": "30.00"},
    ]
    refused = await _post(client, csrf, short, f"ops02-short-{uuid.uuid4().hex}")
    assert (
        refused.status_code >= 400
    ), f"a split 5.00 short of the total was accepted: {refused.text}"
    unchanged = await cashier_service.session_summary(db_session, drawer)
    assert (
        unchanged["expected_cash"] == "125.00"
    ), f"the refused split moved the drawer to {unchanged['expected_cash']}"

    report = await cashier_service.day_report(db_session, branch_id=branch.id, day=pharmacy_today())
    assert report["total_sales"] == "60.00", f"the day reports {report['total_sales']} of sales"
