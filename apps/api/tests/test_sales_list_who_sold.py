"""The sales list answers who sold what, to whom, and how it was paid.

The rows were always in the database - invoices.created_by names the seller,
invoices.customer_id names the customer, the payments ledger names the tenders -
and the list endpoint returned none of it: an invoice number, a total and a
customer name. A sales page built on that could not say who sold a sale, could
not say how it was paid, and could not narrow a day.

These tests hold the fields, the filters and the count. They are written against
the HTTP route because that is the read a page consumes, and they assert on the
money the ledger actually holds rather than on the invoice's summary word.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import sales_service
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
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
    """A super_admin with a membership of the branch and an open drawer."""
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


async def test_a_sale_row_names_the_seller_the_customer_and_the_tender(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    from tests.customer_support import new_customer

    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)
    customer = await new_customer(db_session, name="منى عبد الله")

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=barcode)],
        cashier=seller,
        customer_id=customer.id,
        payment_method="cash",
    )
    await db_session.commit()

    body = await _list(client, csrf, branch)
    assert body["meta"]["total"] == 1
    row = body["data"][0]
    assert row["id"] == str(invoice.id)
    assert row["seller_id"] == str(seller.id)
    assert row["seller_name"] == seller.full_name
    assert row["customer_id"] == str(customer.id)
    assert row["customer_name"] == "منى عبد الله"
    assert row["payment_method"] == "cash"
    assert row["payments"] == [{"method": "cash", "amount": "60.00"}]
    assert row["business_day"] == pharmacy_today().isoformat()
    assert row["total"] == "60.00"


async def test_a_split_sale_shows_both_tenders_not_the_word_mixed(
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
        payments=[
            PaymentLine(method="cash", amount=Decimal("25.00")),
            PaymentLine(method="card", amount=Decimal("35.00")),
        ],
    )
    await db_session.commit()

    row = (await _list(client, csrf, branch))["data"][0]
    assert row["payment_method"] == "mixed"
    assert {(p["method"], p["amount"]) for p in row["payments"]} == {
        ("cash", "25.00"),
        ("card", "35.00"),
    }, "a split sale must show what each tender was, not only that it was split"


async def test_a_walk_in_sale_says_so_by_leaving_the_customer_empty(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=seller,
    )
    await db_session.commit()

    row = (await _list(client, csrf, branch))["data"][0]
    assert row["customer_id"] is None and row["customer_name"] is None
    assert row["seller_id"] == str(seller.id)


async def test_the_list_narrows_by_seller_customer_day_and_method(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    from tests.customer_support import new_customer

    username, first = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)
    # A second seller who holds no drawer of their own: the branch has exactly one open
    # session, so the sale lands in it (the till-handover rule) while the row still
    # records WHO sold it.
    other_username = await _seed_role_user(db_session, "super_admin", branch.id)
    second = await _user(db_session, other_username)
    customer = await new_customer(db_session, name="عميل الفلترة")

    first_sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=first,
        payment_method="cash",
    )
    second_sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
        cashier=second,
        payment_method="card",
        customer_id=customer.id,
    )
    await db_session.commit()

    everything = await _list(client, csrf, branch)
    assert everything["meta"]["total"] == 2, "both sales are in the branch before any filter"

    by_seller = await _list(client, csrf, branch, seller_id=first.id)
    assert [r["id"] for r in by_seller["data"]] == [str(first_sale.id)]

    by_customer = await _list(client, csrf, branch, customer_id=customer.id)
    assert [r["id"] for r in by_customer["data"]] == [str(second_sale.id)]

    by_method = await _list(client, csrf, branch, payment_method="card")
    assert [r["id"] for r in by_method["data"]] == [str(second_sale.id)]

    # The day range is on the document's own day (business_day), which the append-only
    # guard does not let a test move afterwards - so the range is proved by excluding:
    # a window that ends before today holds nothing, and today's window holds both.
    today = pharmacy_today()
    before_today = await _list(client, csrf, branch, date_to=today - dt.timedelta(days=1))
    assert before_today["data"] == [] and before_today["meta"]["total"] == 0
    after_today = await _list(client, csrf, branch, date_from=today + dt.timedelta(days=1))
    assert after_today["data"] == [] and after_today["meta"]["total"] == 0
    today_window = await _list(client, csrf, branch, date_from=today, date_to=today)
    assert today_window["meta"]["total"] == 2


async def test_the_list_pages_and_says_how_many_rows_exist(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, seller = await _seller(db_session, branch)
    csrf = await _login(client, username)
    barcode = await _make_med(db_session, branch.id)
    made = []
    for _ in range(3):
        made.append(
            await sales_service.create_sale(
                db_session,
                branch_id=branch.id,
                lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
                cashier=seller,
            )
        )
    await db_session.commit()

    page1 = await _list(client, csrf, branch, limit=2)
    page2 = await _list(client, csrf, branch, limit=2, offset=2)
    assert page1["meta"] == {"page": 1, "total": 3, "per_page": 2}
    assert page2["meta"] == {"page": 2, "total": 3, "per_page": 2}
    assert len(page1["data"]) == 2 and len(page2["data"]) == 1
    seen = {r["id"] for r in page1["data"]} | {r["id"] for r in page2["data"]}
    assert seen == {str(i.id) for i in made}, "paging must not repeat or drop a sale"


async def test_a_backwards_range_is_refused(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    username, _ = await _seller(db_session, branch)
    csrf = await _login(client, username)
    r = await client.get(
        "/api/v1/pos/invoices",
        headers={"X-CSRF-Token": csrf},
        params={
            "branch_id": str(branch.id),
            "date_from": "2026-03-02",
            "date_to": "2026-03-01",
        },
    )
    assert r.status_code == 422, r.text
