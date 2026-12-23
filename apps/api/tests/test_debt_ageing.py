"""Who owes what, since when, and who sold it to them - and it adds up.

A customer's balance is one number. The questions a pharmacy actually asks are
per document: which sale is this money still owed on, when did it start, and who
sold it. The ledger records the documents (a credit sale names its invoice) and
the money that came in (a collection names the customer, not the invoice), so the
per-document answer needs one stated rule to put the two together.

These tests hold that rule and the invariant that makes it checkable:
  outstanding_total - unapplied_credit == balance, to the piastre,
for every shape a ledger can take - credit sales, a collection, a credit note
that cancels debt on one invoice, an opening balance carried over from a
converted system, and a customer who is in credit before they buy anything.

The days are set with a travelled clock rather than by writing business_day
directly: a document's day is recorded at issue and the append-only guard refuses
to move it afterwards, so a test that edited it would be testing a state the
product cannot reach.
"""

import datetime as dt
import uuid
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest
import time_machine
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Customer, User
from pharmaos_api.services import receivables_service, return_service, sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer
from tests.drawer_support import open_drawer_for_username
from tests.test_pos_api import _login, _seed_role_user
from tests.test_reports_m1 import _make_med

TZ = "Africa/Cairo"


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _seller(db_session: AsyncSession, branch: Branch) -> tuple[str, User]:
    username = await _seed_role_user(db_session, "super_admin", branch.id)
    await open_drawer_for_username(db_session, username, branch.id)
    user = (await db_session.execute(select(User).where(User.username == username))).scalar_one()
    return username, user


def _at(day: dt.date, hour: int = 10) -> time_machine.travel:
    return time_machine.travel(
        dt.datetime.combine(day, dt.time(hour, 0), tzinfo=ZoneInfo(TZ)), tick=False
    )


async def _credit_sale(
    db_session: AsyncSession,
    branch: Branch,
    seller: User,
    barcode: str,
    customer: Customer,
    day: dt.date,
    strips: int = 2,
) -> uuid.UUID:
    with _at(day):
        invoice = await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(quantity=Decimal(strips), barcode=barcode)],
            cashier=seller,
            customer_id=customer.id,
            payments=[PaymentLine(method="credit")],
        )
    await db_session.commit()
    return invoice.id


def _invariant(payload: dict) -> None:
    outstanding = Decimal(str(payload["outstanding_total"]))
    unapplied = Decimal(str(payload["unapplied_credit"]))
    balance = Decimal(str(payload["balance"]))
    assert outstanding - unapplied == balance, (
        "the documents do not add up to the balance the same report prints: "
        f"{outstanding} - {unapplied} != {balance}"
    )


async def test_the_oldest_invoice_is_settled_first_and_the_seller_is_named(
    db_session: AsyncSession, branch: Branch
) -> None:
    _, seller = await _seller(db_session, branch)
    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(db_session, name="سيد الدين", credit_limit=Decimal("500.00"))
    await db_session.commit()

    today = pharmacy_today()
    older = await _credit_sale(
        db_session, branch, seller, barcode, customer, today - dt.timedelta(days=10)
    )
    newer = await _credit_sale(
        db_session, branch, seller, barcode, customer, today - dt.timedelta(days=2)
    )

    # 60.00 comes in with no invoice named: the older sale is what it settles.
    await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("60.00"),
        method="cash",
    )
    await db_session.commit()

    payload = await receivables_service.ageing(db_session, customer_id=customer.id)
    # The collection recorded what it settled, so the answer is a fact rather than a
    # rule; the rule still applies to collections written before the table existed.
    assert payload["allocation"] == "recorded"
    _invariant(payload)

    documents = payload["documents"]
    assert [d["invoice_id"] for d in documents] == [
        str(older),
        str(newer),
    ], "documents are not oldest-first, so 'since when' reads backwards"
    first, second = documents
    assert first["charged"] == "60.00" and first["collected"] == "60.00"
    assert first["outstanding"] == "0.00", "the collection did not settle the older sale"
    assert (
        second["outstanding"] == "60.00"
    ), "the newer sale was paid with money that was not its own"
    assert first["age_days"] == 10 and second["age_days"] == 2
    assert first["seller_id"] == str(seller.id)
    assert first["seller_name"] == seller.full_name
    assert payload["outstanding_total"] == "60.00"
    assert payload["unapplied_credit"] == "0.00"


async def test_a_credit_note_cancels_debt_on_its_own_invoice_not_the_oldest(
    db_session: AsyncSession, branch: Branch
) -> None:
    _, seller = await _seller(db_session, branch)
    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(db_session, name="هدى", credit_limit=Decimal("500.00"))
    await db_session.commit()

    today = pharmacy_today()
    older = await _credit_sale(
        db_session, branch, seller, barcode, customer, today - dt.timedelta(days=5)
    )
    newer = await _credit_sale(
        db_session, branch, seller, barcode, customer, today - dt.timedelta(days=1)
    )
    item_id = (
        (
            await db_session.execute(
                text("SELECT id FROM invoice_items WHERE invoice_id = :i AND NOT is_deleted"),
                {"i": newer},
            )
        )
        .scalars()
        .first()
    )
    await return_service.create_return(
        db_session,
        actor=seller,
        original_invoice_id=newer,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal(1), condition="sound"
            )
        ],
        # The sale was paid on credit, so a cash refund needs the manager's override -
        # the same rule the counter follows (a refund leaves the way the money came in).
        refund_method="cash",
        tender_override_reason="customer asked for cash; terminal refund not possible",
    )
    await db_session.commit()

    payload = await receivables_service.ageing(db_session, customer_id=customer.id)
    _invariant(payload)
    by_invoice = {d["invoice_id"]: d for d in payload["documents"]}
    assert (
        by_invoice[str(older)]["outstanding"] == "60.00"
    ), "the credit note was applied to the oldest sale instead of the one it was issued against"
    assert by_invoice[str(newer)]["relief"] == "30.00"
    assert by_invoice[str(newer)]["outstanding"] == "30.00"


async def test_a_converted_opening_balance_is_its_own_document_with_no_seller(
    db_session: AsyncSession, branch: Branch
) -> None:
    _, seller = await _seller(db_session, branch)
    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(db_session, name="عميل قديم", credit_limit=Decimal("500.00"))
    await db_session.commit()

    today = pharmacy_today()
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries (branch_id, customer_id, entry_type, amount, "
            "business_day, note) VALUES (:b, :c, 'opening_balance', 250.00, CAST(:d AS date), "
            "'رصيد مرحّل')"
        ).bindparams(b=branch.id, c=customer.id, d=today - dt.timedelta(days=30))
    )
    await db_session.commit()
    await _credit_sale(db_session, branch, seller, barcode, customer, today - dt.timedelta(days=1))

    payload = await receivables_service.ageing(db_session, customer_id=customer.id)
    _invariant(payload)
    documents = payload["documents"]
    assert documents[0]["kind"] == "opening_balance"
    assert documents[0]["invoice_id"] is None and documents[0]["seller_id"] is None
    assert documents[0]["age_days"] == 30
    assert documents[0]["outstanding"] == "250.00"
    assert documents[1]["kind"] == "invoice"

    # And it is what a collection settles first, because it is the oldest debt.
    await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("250.00"),
        method="cash",
    )
    await db_session.commit()
    after = await receivables_service.ageing(db_session, customer_id=customer.id)
    _invariant(after)
    assert after["documents"][0]["outstanding"] == "0.00"
    assert after["documents"][1]["outstanding"] == "60.00"


async def test_a_customer_in_credit_shows_the_credit_rather_than_a_negative_document(
    db_session: AsyncSession, branch: Branch
) -> None:
    customer = await new_customer(db_session, name="رصيد دائن", credit_limit=Decimal("500.00"))
    await db_session.commit()
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries (branch_id, customer_id, entry_type, amount, "
            "business_day, note) VALUES (:b, :c, 'opening_balance', -75.00, CAST(:d AS date), "
            "'دفعة مقدمة')"
        ).bindparams(b=branch.id, c=customer.id, d=pharmacy_today() - dt.timedelta(days=3))
    )
    await db_session.commit()

    payload = await receivables_service.ageing(db_session, customer_id=customer.id)
    _invariant(payload)
    assert payload["documents"] == []
    assert payload["balance"] == "-75.00"
    assert payload["unapplied_credit"] == "75.00"


async def test_the_debt_endpoint_returns_the_same_figures(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(db_session, name="عميل الواجهة", credit_limit=Decimal("500.00"))
    await db_session.commit()
    await _credit_sale(db_session, branch, seller, barcode, customer, pharmacy_today())

    r = await client.get(f"/api/v1/customers/{customer.id}/debt", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["customer_id"] == str(customer.id)
    assert data["balance"] == "60.00"
    assert data["outstanding_total"] == "60.00"
    assert data["documents"][0]["seller_name"] == seller.full_name
    assert data["documents"][0]["invoice_number"].startswith("INV-")
