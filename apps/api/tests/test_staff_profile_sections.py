"""The six sections of the employee page, read from the columns that record them.

WHAT THESE PROVE, and why each one exists:

* sales history carries what a manager checks a sale for — the customer's name, the discount, what
  was paid and what is still owed, and whether the document was cancelled or partly returned —
  and it does not confuse those four numbers with the invoice total;
* financial activity keeps the four roles apart: the seller created the sale, somebody else may
  have taken the money, and a third person may have approved the cancellation. Collapsing them
  into "the employee's activity" is the defect §4.3 names;
* returns and cancellations show the reason and the approver, and say which of the two roles the
  person had on each row;
* analytics returns the comparison sentence WITH the figures, because a screen that has drawn the
  ranking will not add the caveat underneath it;
* active sessions show the open drawer the person holds — the thing a manager needs before
  switching an account off;
* the timeline is the ledger, paged and ordered by sequence, with `role` on every entry.

Every test runs against the real PostgreSQL the suite is pointed at.
"""

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import (
    cancellation_service,
    sales_service,
    staff_profile_service,
)
from tests.drawer_support import open_drawer
from tests.test_pos_api import _make_pos_med, _stock_tablets

STAFF = "/api/v1/staff"


async def _role_id(session: AsyncSession, code: str) -> uuid.UUID:
    return (await session.execute(select(Role.id).where(Role.code == code))).scalar_one()


async def _person(session: AsyncSession, *, role_code: str) -> User:
    user = User(
        username=f"prof_{uuid.uuid4().hex[:8]}",
        full_name="موظف الملف",
        password_hash=hash_password("T3st!passw0rd"),
        role_id=await _role_id(session, role_code),
    )
    session.add(user)
    await session.commit()
    return (await session.execute(select(User).where(User.id == user.id))).scalar_one()


async def _join(session: AsyncSession, user: User, branch: Branch) -> None:
    await session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
            "ON CONFLICT (user_id, branch_id) DO NOTHING"
        ),
        {"u": user.id, "b": branch.id},
    )
    await session.commit()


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


async def _customer(session: AsyncSession, name: str) -> uuid.UUID:
    subject = (
        await session.execute(
            text("INSERT INTO data_subjects (full_name) VALUES (:n) RETURNING id"), {"n": name}
        )
    ).scalar_one()
    customer_id = (
        await session.execute(
            text("INSERT INTO customers (subject_id) VALUES (:s) RETURNING id"), {"s": subject}
        )
    ).scalar_one()
    # A customer is scoped to branches (F-001): a sale that names one the branch cannot serve is
    # refused, so the fixture grants the branch rather than the test working around the rule.
    branch = (
        (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))))
        .scalars()
        .first()
    )
    await session.execute(
        text(
            "INSERT INTO customer_branches (customer_id, branch_id) VALUES (:c, :b) "
            "ON CONFLICT (customer_id, branch_id) DO NOTHING"
        ),
        {"c": customer_id, "b": branch.id},
    )
    await session.commit()
    return customer_id


@pytest.fixture
async def shop(db_session: AsyncSession) -> dict:
    branch = await _branch(db_session)
    seller = await _person(db_session, role_code="branch_manager")
    approver = await _person(db_session, role_code="branch_manager")
    taker = await _person(db_session, role_code="cashier")
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 200)
    await db_session.commit()
    for person in (seller, approver, taker):
        await _join(db_session, person, branch)
    await open_drawer(db_session, seller, branch.id)
    return {
        "branch": branch,
        "seller": seller,
        "approver": approver,
        "taker": taker,
        "ids": ids,
        "customer_id": await _customer(db_session, "منى عبد الله"),
    }


async def _sale(session: AsyncSession, shop: dict, *, quantity: str = "2") -> object:
    invoice = await sales_service.create_sale(
        session,
        branch_id=shop["branch"].id,
        lines=[sales_service.SaleLine(barcode=shop["ids"]["barcode"], quantity=Decimal(quantity))],
        cashier=shop["seller"],
        customer_id=shop["customer_id"],
    )
    await session.commit()
    return invoice


async def test_sales_history_carries_the_customer_the_discount_and_what_is_owed(
    db_session: AsyncSession, shop: dict
) -> None:
    invoice = await _sale(db_session, shop, quantity="2")
    history = await staff_profile_service.sales_history(
        db_session,
        user_id=shop["seller"].id,
        start=dt.date(2000, 1, 1),
        end=dt.date(2100, 1, 1),
    )
    assert history["count"] == 1
    row = history["rows"][0]
    assert row["id"] == str(invoice.id)
    assert row["customer"]["name"] == "منى عبد الله"
    assert Decimal(row["paid"]) == Decimal(row["total"])
    assert Decimal(row["due"]) == Decimal("0.00")
    assert row["state"] == "completed"
    assert Decimal(row["net_of_discount"]) == Decimal(row["subtotal"]) - Decimal(
        row["discount_amount"]
    )
    assert row["currency_code"] == "EGP"


async def test_the_four_roles_are_kept_apart(db_session: AsyncSession, shop: dict) -> None:
    """The seller made the sale; a cancellation they performed needed the other manager's
    approval — so the seller appears under `created`, the approver under `approved`, and neither
    under the other."""
    invoice = await _sale(db_session, shop)
    await cancellation_service.cancel_invoice(
        db_session,
        actor=shop["seller"],
        invoice_id=invoice.id,
        reason="فاتورة بالغلط",
        approved_by_username=shop["approver"].username,
    )

    seller_activity = await staff_profile_service.financial_activity(
        db_session,
        user_id=shop["seller"].id,
        start=dt.date(2000, 1, 1),
        end=dt.date(2100, 1, 1),
    )
    assert seller_activity["created"]["by_method"], "the seller's own tenders"
    assert seller_activity["approved"]["cancellations"]["count"] == 0

    approver_activity = await staff_profile_service.financial_activity(
        db_session,
        user_id=shop["approver"].id,
        start=dt.date(2000, 1, 1),
        end=dt.date(2100, 1, 1),
    )
    assert approver_activity["approved"]["cancellations"]["count"] == 1
    assert approver_activity["created"]["by_method"] == []


async def test_returns_and_cancellations_say_which_role_the_person_had(
    db_session: AsyncSession, shop: dict
) -> None:
    invoice = await _sale(db_session, shop, quantity="3")
    await cancellation_service.cancel_invoice(
        db_session,
        actor=shop["seller"],
        invoice_id=invoice.id,
        reason="العميل غيّر رأيه",
        approved_by_username=shop["approver"].username,
    )

    performed = await staff_profile_service.returns_and_cancellations(
        db_session,
        user_id=shop["seller"].id,
        start=dt.date(2000, 1, 1),
        end=dt.date(2100, 1, 1),
    )
    assert performed["cancellations"]["rows"][0]["their_role"] == "performed"
    assert performed["cancellations"]["rows"][0]["reason"] == "العميل غيّر رأيه"
    assert (
        performed["cancellations"]["rows"][0]["approved_by"]["username"]
        == shop["approver"].username
    )

    approving = await staff_profile_service.returns_and_cancellations(
        db_session,
        user_id=shop["approver"].id,
        start=dt.date(2000, 1, 1),
        end=dt.date(2100, 1, 1),
    )
    assert approving["cancellations"]["rows"][0]["their_role"] == "approved"


async def test_analytics_carries_the_comparison_sentence_with_the_numbers(
    db_session: AsyncSession, shop: dict
) -> None:
    await _sale(db_session, shop, quantity="2")
    result = await staff_profile_service.analytics(
        db_session,
        user_id=shop["seller"].id,
        start=dt.date(2000, 1, 1),
        end=dt.date(2100, 1, 1),
        period="week",
    )
    assert result["sales"]["count"] == 1
    assert result["sales"]["average_invoice"] == result["sales"]["total"]
    assert result["customers_served"] == 1
    assert result["top_products"], "the drug that was sold"
    assert result["trend"], "one bucket for the week"
    # The caveat is part of the answer, not a footnote a screen may forget - and it is a KEY, not
    # prose: the English sentence used to travel in this field and the Arabic screen rendered it
    # verbatim (measured in the 27 Dec frames). A key keeps the screen from softening a caveat it
    # does not own while letting the caveat be read in the reader's language.
    assert result["comparison_note_key"] == "staff.comparison_note"
    assert "comparison_note" not in result, (
        "the prose field is gone on purpose: two sources for one sentence is how the English one "
        "reached an Arabic page"
    )
    assert result["comparison"]["shifts"] >= 1
    assert result["comparison"]["branches"]


async def test_active_sessions_show_the_open_drawer(db_session: AsyncSession, shop: dict) -> None:
    sessions = await staff_profile_service.sessions(db_session, user_id=shop["seller"].id)
    assert sessions["open_drawers"], "the drawer this seller opened"
    assert sessions["open_drawers"][0]["branch_name"] == shop["branch"].name
    assert sessions["count"] >= 1


async def test_the_timeline_route_is_paged_and_ordered_by_sequence(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession, shop: dict
) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert login.status_code == 200, login.text
    token = login.json()["data"]["csrf_token"]

    await _sale(db_session, shop, quantity="1")
    await _sale(db_session, shop, quantity="1")

    response = await client.get(
        f"{STAFF}/{shop['seller'].id}/timeline",
        params={"limit": 2},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert len(data["entries"]) == 2
    assert data["total"] >= 2
    assert [e["action"] for e in data["entries"]] == ["invoice.created", "invoice.created"]
    sequences = [e["sequence"] for e in data["entries"]]
    assert sequences == sorted(sequences, reverse=True)
    assert all(e["role"] == "actor" for e in data["entries"])
    assert data["next_offset"] == 2

    # A cashier cannot read a colleague's page.
    cashier = await _person(db_session, role_code="cashier")
    await _join(db_session, cashier, shop["branch"])
    cashier_login = await client.post(
        "/api/v1/auth/login",
        json={"username": cashier.username, "password": "T3st!passw0rd"},
    )
    refused = await client.get(
        f"{STAFF}/{shop['seller'].id}/timeline",
        headers={"X-CSRF-Token": cashier_login.json()["data"]["csrf_token"]},
    )
    assert refused.status_code == 403
    assert "reports.sales" in refused.text  # the page's permission; see routers/staff.py


def test_the_caveat_key_the_api_sends_is_one_the_screen_can_render() -> None:
    """THE TWO COPIES HAVE TO AGREE, so one of them is read back.

    The API names the caveat and the screen owns its words. If the API ever sends a key the screen
    does not declare, the page renders the fallback - which happens to be the same sentence today,
    and would be a silent substitution the day a second caveat exists. This reads the screen's own
    map rather than trusting that the two were edited together.
    """
    from pathlib import Path as _Path

    screen = _Path(__file__).resolve().parents[2] / "web/src/app/(app)/staff/[id]/sections.tsx"
    source = screen.read_text(encoding="utf-8")
    marker = "COMPARISON_NOTE_KEYS"
    assert marker in source, f"the screen no longer declares {marker}: {screen}"
    block = source.split(marker, 1)[1].split("};", 1)[0]
    assert "'staff.comparison_note'" in block, (
        "the API sends staff.comparison_note and the screen's map does not name it, so the page "
        "would silently fall back to a different caveat"
    )
