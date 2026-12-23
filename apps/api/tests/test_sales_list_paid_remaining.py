"""A sale row says what is settled and what is still owed on it.

The list could say the total and how it was paid, and nothing about whether the money
arrived. A credit sale and a cash sale looked identical apart from the word "credit", and
a customer who had paid half of a credit sale looked exactly like one who had paid none.

Three facts per row, and the tests hold each one against the ledger rather than against the
invoice's own summary word:

  paid           what the sale is settled for (money taken, plus debt a return cancelled)
  remaining      the debt still attributable to THIS invoice
  payment_status paid | partial | unpaid

`remaining` is computed by the receivables walk (receivables_service.outstanding_by_invoice)
so the sales list and the receivables page cannot disagree about one invoice.
"""

import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import receivables_service, sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from tests.customer_support import new_customer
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


async def _list(
    client: httpx.AsyncClient, csrf: str, branch: Branch, **params: Any
) -> dict[str, Any]:
    query = {"branch_id": str(branch.id), **{k: str(v) for k, v in params.items()}}
    r = await client.get("/api/v1/pos/invoices", headers={"X-CSRF-Token": csrf}, params=query)
    assert r.status_code == 200, r.text
    return r.json()


async def _customer(db_session: AsyncSession, actor: User, limit: str = "5000") -> Any:
    customer = await new_customer(db_session, name=f"عميل {uuid.uuid4().hex[:6]}")
    await receivables_service.set_credit_limit(
        db_session, actor=actor, customer_id=customer.id, limit=Decimal(limit)
    )
    return customer


async def test_a_cash_sale_is_paid_in_full_with_nothing_remaining(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)

    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=seller,
        payment_method="cash",
    )
    await db_session.commit()

    row = (await _list(client, csrf, branch))["data"][0]
    assert row["total"] == "60.00"
    assert row["paid"] == "60.00"
    assert row["remaining"] == "0.00"
    assert row["payment_status"] == "paid"


async def test_a_sale_on_credit_is_unpaid_until_the_money_arrives(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)
    customer = await _customer(db_session, seller)

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=seller,
        customer_id=customer.id,
        # A credit sale is tendered as a credit LINE, not as the legacy single-method
        # argument: `payment_method` accepts only the methods that are money at the
        # counter (cash/card/store_credit and their friends), and credit is the part
        # left on the customer's account. Sending it the other way is refused 422.
        payments=[PaymentLine(method="credit", amount=Decimal("60.00"))],
    )
    await db_session.commit()

    row = (await _list(client, csrf, branch))["data"][0]
    assert row["paid"] == "0.00"
    assert row["remaining"] == "60.00"
    assert row["payment_status"] == "unpaid"

    # Half of the debt arrives. The sale is now partial, and the amount that is left is
    # the ledger's figure, not the list's own arithmetic.
    await receivables_service.collect(
        db_session,
        actor=seller,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("25.00"),
        method="cash",
        invoice_ids=[invoice.id],
    )
    await db_session.commit()

    row = (await _list(client, csrf, branch))["data"][0]
    # 60.00 owed, 25.00 collected: what is settled is the money that came in, and what is
    # left is the debt. The two figures are not interchangeable and the test says which is which.
    assert row["paid"] == "25.00"
    assert row["remaining"] == "35.00"
    assert row["payment_status"] == "partial"

    # ... and the receivables page agrees about the same invoice, to the piastre.
    ageing = await receivables_service.ageing(db_session, customer_id=customer.id)
    assert ageing["documents"][0]["outstanding"] == row["remaining"]


async def test_a_split_sale_shows_the_cash_it_took_and_the_credit_it_left(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)
    customer = await _customer(db_session, seller)

    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=seller,
        customer_id=customer.id,
        payments=[
            PaymentLine(method="cash", amount=Decimal("25.00")),
            PaymentLine(method="credit", amount=Decimal("35.00")),
        ],
    )
    await db_session.commit()

    row = (await _list(client, csrf, branch))["data"][0]
    assert row["payment_method"] == "mixed"
    assert row["paid"] == "25.00", "a credit tender is a promise, not money taken"
    assert row["remaining"] == "35.00"
    assert row["payment_status"] == "partial"


async def test_a_voided_sale_is_filterable_by_its_status(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)

    live = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
        payment_method="cash",
    )
    voided = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
        payment_method="cash",
    )
    await db_session.commit()
    voided.status = "cancelled"
    await db_session.commit()

    completed = await _list(client, csrf, branch, status="completed")
    assert [r["id"] for r in completed["data"]] == [str(live.id)]

    cancelled = await _list(client, csrf, branch, status="cancelled")
    assert [r["id"] for r in cancelled["data"]] == [str(voided.id)]

    both = await _list(client, csrf, branch)
    assert {r["id"] for r in both["data"]} == {str(live.id), str(voided.id)}


async def test_the_list_filters_by_the_product_a_sale_carried(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    sold = await _make_med(db_session, branch.id)
    other = await _make_med(db_session, branch.id)

    wanted = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=sold)],
        cashier=seller,
        payment_method="cash",
    )
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=other)],
        cashier=seller,
        payment_method="cash",
    )
    await db_session.commit()

    from pharmaos_api.models import InvoiceItem, Medication

    medication_id = (
        (
            await db_session.execute(
                select(InvoiceItem.medication_id).where(InvoiceItem.invoice_id == wanted.id)
            )
        )
        .scalars()
        .first()
    )
    assert medication_id is not None
    # The barcode is unique per product; the id is what the filter takes.
    assert (
        await db_session.execute(select(Medication.id).where(Medication.id == medication_id))
    ).scalar_one()

    body = await _list(client, csrf, branch, medication_id=medication_id)
    assert [r["id"] for r in body["data"]] == [str(wanted.id)]
    assert body["meta"]["total"] == 1
