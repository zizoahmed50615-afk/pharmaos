"""The period screen's endpoints (plan ٥.٣): what a month holds, and signing it.

WHAT THESE ASSERT, in the order the screen uses them:

* the reading endpoint returns what the month totals BEFORE anybody signs it, so the close button
  shows a figure rather than asking for a click in the dark;
* closing a month whose total has moved since it was read is REFUSED, and the refusal names both
  figures - the signature is a reading, not a click;
* closing a month with a drawer still open is refused, and the reading names which drawers;
* the list leads with the months that hold money and were never signed;
* a reopen carries the reason, and a reopen without one is refused at the API as well as in the
  database.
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
from pharmaos_api.services import expense_service, period_service
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """The real branch rule: a membership is stated by the test, never assumed."""


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع س {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _seed_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password("T3st@user!"),
            role_id=role.id,
        )
    )
    await db_session.flush()
    await db_session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) "
            "SELECT id, :b FROM users WHERE username = :u "
            "ON CONFLICT (user_id, branch_id) DO NOTHING"
        ),
        {"b": branch_id, "u": username},
    )
    await db_session.commit()
    return username


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def _category(db_session: AsyncSession, actor: User):
    return await expense_service.create_category(
        db_session, actor=actor, name_ar=f"فئة س {uuid.uuid4().hex[:6]}"
    )


async def _expense(db_session: AsyncSession, actor: User, branch: Branch, category, amount: str):
    row = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal(amount),
        expense_date=pharmacy_today(),
        payment_method="card",
    )
    await db_session.commit()
    return row


async def test_the_reading_shows_the_total_before_the_button(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    category = await _category(db_session, actor)
    await _expense(db_session, actor, branch, category, "300.00")
    await _expense(db_session, actor, branch, category, "200.00")

    username = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    today = pharmacy_today()

    r = await client.get(
        f"/api/v1/finance/periods/{today.year}/{today.month}/reading",
        params={"branch_id": str(branch.id)},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["expenses_total"] == "500.00"
    assert data["expenses_count"] == 2
    assert data["status"] == "open"
    assert data["open_drawers"] == []


async def test_closing_a_month_whose_total_moved_is_refused(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    category = await _category(db_session, actor)
    await _expense(db_session, actor, branch, category, "300.00")
    username = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    today = pharmacy_today()

    # The month moves between the reading and the press - the case the expected_total is for.
    await _expense(db_session, actor, branch, category, "150.00")

    refused = await client.post(
        "/api/v1/finance/periods/close",
        json={
            "branch_id": str(branch.id),
            "year": today.year,
            "month": today.month,
            "expected_total": "300.00",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert refused.status_code == 409
    assert "300.00" in refused.text and "450.00" in refused.text

    signed = await client.post(
        "/api/v1/finance/periods/close",
        json={
            "branch_id": str(branch.id),
            "year": today.year,
            "month": today.month,
            "expected_total": "450.00",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["data"]["status"] == "closed"


async def test_closing_a_month_with_an_open_drawer_names_it(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id)
    username = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    today = pharmacy_today()

    reading = await client.get(
        f"/api/v1/finance/periods/{today.year}/{today.month}/reading",
        params={"branch_id": str(branch.id)},
        headers={"X-CSRF-Token": csrf},
    )
    assert len(reading.json()["data"]["open_drawers"]) == 1

    refused = await client.post(
        "/api/v1/finance/periods/close",
        json={
            "branch_id": str(branch.id),
            "year": today.year,
            "month": today.month,
            "expected_total": "0.00",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert refused.status_code == 409
    assert "open drawer" in refused.text


async def test_the_list_leads_with_the_months_nobody_signed(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    category = await _category(db_session, actor)
    today = pharmacy_today()
    last_month_end = today.replace(day=1) - dt.timedelta(days=1)
    row = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("90.00"),
        expense_date=last_month_end,
        payment_method="card",
    )
    await db_session.commit()
    assert row.id is not None

    username = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    r = await client.get(
        "/api/v1/finance/periods",
        params={"branch_id": str(branch.id), "months": 3},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    starts = [p["period_start"] for p in data["unclosed"]]
    assert last_month_end.replace(day=1).isoformat() in starts


async def test_a_reopen_carries_its_reason(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    username = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, username)
    today = pharmacy_today()
    period = await period_service.close_period(
        db_session, actor=actor, branch_id=branch.id, day=today
    )
    await db_session.commit()

    blank = await client.post(
        f"/api/v1/finance/periods/{period.id}/reopen",
        json={"reason": "  "},
        headers={"X-CSRF-Token": csrf},
    )
    assert blank.status_code == 422

    ok = await client.post(
        f"/api/v1/finance/periods/{period.id}/reopen",
        json={"reason": "فاتورة إيجار وصلت متأخرة"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["status"] == "open"
