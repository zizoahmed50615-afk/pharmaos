"""One employee's whole page, read from documents the product already records.

WHAT THESE PROVE, and why each one exists rather than a single happy-path call:

* the read is SCOPED - a page about one person must never show another person's sale, which is both
  wrong and a privacy breach inside the pharmacy;
* an empty person is an answer, not an error: a new cashier's page shows zeros and a null average
  instead of a 500 on the first day a manager opens it;
* the average is value over count, and a zero count does not divide;
* the window is honoured and is inclusive at both ends, because "today" means the day still running;
* the drawer section reports the difference as it was frozen at close, not recomputed;
* a soft-deleted person is not readable at all;
* the route is gated, and the refusal names the permission rather than a bare 403.

THE IAM-DEPENDENT SECTIONS (permissions, can_manage) are asserted as "absent and declared absent"
in this tree, which is the honest answer here: they come from the IAM patch, and a test that stubbed
them would prove only that the stub works.
"""

import datetime as dt
import uuid
from decimal import Decimal
from decimal import Decimal as _Decimal  # noqa: F401  (kept for readers of the assertions below)

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, CashSession, Invoice, InvoiceItem, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import return_service, sales_service
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.test_pos_api import _make_pos_med, _stock_tablets

STAFF_URL = "/api/v1/staff"


async def _login(client: httpx.AsyncClient, user: dict) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": user["username"], "password": user["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


async def _role(session: AsyncSession, code: str) -> Role:
    return (await session.execute(select(Role).where(Role.code == code))).scalar_one()


async def _person(session: AsyncSession, role_code: str = "cashier") -> User:
    user = User(
        username=f"staff_{uuid.uuid4().hex[:8]}",
        full_name="موظف الاختبار",
        password_hash=hash_password("T3st!passw0rd"),
        role_id=(await _role(session, role_code)).id,
    )
    session.add(user)
    await session.commit()
    return user


async def _branch(session: AsyncSession) -> Branch:
    found = (
        (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))))
        .scalars()
        .first()
    )
    if found is not None:
        return found
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:4]}", country_code="EG", currency_code="EGP")
    session.add(branch)
    await session.commit()
    return branch


async def _sale(
    session: AsyncSession, *, branch: Branch, seller: User, barcode: str, quantity: str
) -> Invoice:
    """A REAL sale through the sales service, not a hand-built invoice.

    An invoice row on its own is refused by the database (`subtotal must equal the net of its
    lines`), and that check is right: a document with a total and no lines is not a sale. Going
    through the service is also what makes `created_by` the seller, which is the fact this whole
    page reads.
    """
    invoice = await sales_service.create_sale(
        session,
        branch_id=branch.id,
        lines=[sales_service.SaleLine(barcode=barcode, quantity=Decimal(quantity))],
        cashier=seller,
    )
    await session.commit()
    return invoice


@pytest.fixture
async def shop(db_session: AsyncSession) -> dict:
    """A branch with stock, two sellers each with an open drawer, and three real sales."""
    branch = await _branch(db_session)
    seller = await _person(db_session)
    other = await _person(db_session)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 500)
    await open_drawer(db_session, seller, branch.id)
    await open_drawer(db_session, other, branch.id)

    today = pharmacy_today()
    await _sale(db_session, branch=branch, seller=seller, barcode=ids["barcode"], quantity="1")
    await _sale(db_session, branch=branch, seller=seller, barcode=ids["barcode"], quantity="2")
    await _sale(db_session, branch=branch, seller=other, barcode=ids["barcode"], quantity="9")
    return {"branch": branch, "seller": seller, "other": other, "today": today, "ids": ids}


async def test_the_page_shows_only_that_persons_sales(
    client: httpx.AsyncClient, seeded_user: dict, shop: dict, db_session: AsyncSession
) -> None:
    await _login(client, seeded_user)
    response = await client.get(f"{STAFF_URL}/{shop['seller'].id}")
    assert response.status_code == 200, response.text
    sales = response.json()["data"]["sales"]

    assert sales["count"] == 2, sales
    # Both of this person's invoices are there, and the other seller's is not.
    other = (
        (await db_session.execute(select(Invoice).where(Invoice.created_by == shop["other"].id)))
        .scalars()
        .all()
    )
    assert len(other) == 1
    assert str(other[0].id) not in {row["id"] for row in sales["recent"]}, sales["recent"]
    own_total = (
        await db_session.execute(
            select(func.sum(Invoice.total)).where(Invoice.created_by == shop["seller"].id)
        )
    ).scalar_one()
    assert Decimal(sales["total"]) == Decimal(own_total), sales


async def test_the_average_is_value_over_count(
    client: httpx.AsyncClient, seeded_user: dict, shop: dict
) -> None:
    """150.00 over two invoices is 75.00 - average invoice value, not a basket."""
    await _login(client, seeded_user)
    sales = (await client.get(f"{STAFF_URL}/{shop['seller'].id}")).json()["data"]["sales"]
    expected = Decimal(sales["total"]) / Decimal(sales["count"])
    assert Decimal(sales["average_invoice"]) == round(expected, 2), sales


async def test_a_person_with_no_sales_is_an_answer_not_an_error(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """A cashier who has not sold anything yet must get zeros and a null average, not a 500."""
    newcomer = await _person(db_session)
    await _login(client, seeded_user)
    response = await client.get(f"{STAFF_URL}/{newcomer.id}")
    assert response.status_code == 200, response.text
    sales = response.json()["data"]["sales"]
    assert sales["count"] == 0
    assert Decimal(sales["total"]) == Decimal("0")
    # NULL, not "0.00": no average exists, and printing zero would look like a measured figure.
    assert sales["average_invoice"] is None, sales


async def test_the_window_is_inclusive_at_both_ends(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession, shop: dict
) -> None:
    """An invoice on the first day of the window counts, and one the day before does not."""
    await _login(client, seeded_user)
    url = f"{STAFF_URL}/{shop['seller'].id}"

    # Today is inside a window that starts today - inclusive at the start.
    inside = (
        await client.get(
            url,
            params={
                "date_from": shop["today"].isoformat(),
                "date_to": shop["today"].isoformat(),
            },
        )
    ).json()["data"]["sales"]
    assert inside["count"] == 2, inside

    # A window that ends yesterday excludes today's sales - inclusive at the end means a day
    # that has happened, and the day before is not the day.
    yesterday = shop["today"] - dt.timedelta(days=1)
    before = (
        await client.get(
            url,
            params={
                "date_from": (yesterday - dt.timedelta(days=30)).isoformat(),
                "date_to": yesterday.isoformat(),
            },
        )
    ).json()["data"]["sales"]
    assert before["count"] == 0, before


async def test_the_drawer_difference_is_the_frozen_figure(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession, shop: dict
) -> None:
    session_row = CashSession(
        branch_id=shop["branch"].id,
        cashier_id=shop["seller"].id,
        business_day=shop["today"],
        opening_float=Decimal("200.00"),
        expected_cash=Decimal("350.00"),
        counted_cash=Decimal("345.00"),
        discrepancy=Decimal("-5.00"),
        status="closed",
        # The check constraint is explicit: a closed session carries when and by whom, or it is
        # not closed. A row that says 'closed' with no closed_at is the state the constraint
        # exists to refuse.
        closed_at=dt.datetime.now(dt.UTC),
        closed_by=shop["seller"].id,
    )
    db_session.add(session_row)
    await db_session.commit()

    await _login(client, seeded_user)
    drawers = (await client.get(f"{STAFF_URL}/{shop['seller'].id}")).json()["data"]["drawers"]
    assert drawers["count"] >= 1
    assert Decimal(drawers["total_difference"]) == Decimal("-5.00"), drawers
    row = drawers["sessions"][0]
    assert Decimal(row["opening_float"]) == Decimal("200.00")
    assert Decimal(row["difference"]) == Decimal("-5.00")


async def test_returns_are_the_ones_they_processed(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession, shop: dict
) -> None:
    original = (
        await db_session.execute(
            select(Invoice).where(Invoice.created_by == shop["seller"].id).limit(1)
        )
    ).scalar_one()
    item = (
        await db_session.execute(
            select(InvoiceItem).where(InvoiceItem.invoice_id == original.id).limit(1)
        )
    ).scalar_one()
    # A credit note through the service, for the same reason a sale goes through its own: the
    # document's own checks refuse a total that does not match its lines, and that is correct.
    credit = await return_service.create_return(
        db_session,
        actor=shop["seller"],
        original_invoice_id=original.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
            )
        ],
        reason="customer changed their mind",
    )
    await db_session.commit()

    await _login(client, seeded_user)
    returns = (await client.get(f"{STAFF_URL}/{shop['seller'].id}")).json()["data"]["returns"]
    assert returns["count"] == 1, returns
    assert Decimal(returns["total"]) == Decimal(credit.total), returns


async def test_a_soft_deleted_person_is_not_readable(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession, shop: dict
) -> None:
    """Their documents stay; the page about who they are does not."""
    gone = await _person(db_session)
    gone.is_deleted = True
    await db_session.commit()

    await _login(client, seeded_user)
    response = await client.get(f"{STAFF_URL}/{gone.id}")
    assert response.status_code == 404, response.text


async def test_the_route_is_gated_and_the_refusal_names_the_permission(
    client: httpx.AsyncClient, db_session: AsyncSession, shop: dict
) -> None:
    cashier = await _person(db_session)
    await _login(client, {"username": cashier.username, "password": "T3st!passw0rd"})
    response = await client.get(f"{STAFF_URL}/{shop['seller'].id}")
    assert response.status_code in (403, 401), response.text

    # THE REFUSAL NAMES THE PERMISSION. `deps.require_permission` answers E-AUTH-002 with the
    # code in its message AND in `details.required_permissions`; the field is asserted rather
    # than the words, because the words can be reworded and the field cannot. This test is RED on
    # a tree that predates the IAM lane's deps.py change (where the body was a bare
    # «Permission denied.»), and that red is a documented contract rather than a regression: the
    # screen has to be able to tell a manager which permission to ask for.
    body = response.json()
    assert body["error"]["code"] == "E-AUTH-002", response.text
    required = body["error"].get("details", {}).get("required_permissions", [])
    # The permission moved with the page: reports.sales governs reading a person's sales, and a
    # branch manager holds it. The assertion is about the refusal NAMING what it needs, which it
    # still does - the code is what changed, not the contract.
    assert "reports.sales" in required, body


async def test_the_iam_sections_are_declared_absent_rather_than_faked(
    client: httpx.AsyncClient, seeded_user: dict, shop: dict
) -> None:
    """Without the IAM backbone the page says so instead of claiming the person holds nothing."""
    await _login(client, seeded_user)
    data = (await client.get(f"{STAFF_URL}/{shop['seller'].id}")).json()["data"]
    if data["iam"]:
        pytest.skip("the IAM patch is in this tree; the absence case does not apply")
    assert data["permissions"] is None, data["permissions"]
    assert data["management"]["can_manage"] is None, data["management"]
