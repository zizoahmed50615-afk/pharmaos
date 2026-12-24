"""The till's reconciliation: did that sale attempt post, and as which invoice?

WHY THIS ROUTE EXISTS. The client now keeps a sale's idempotency key on the device, so it outlives
the tab. That creates a state the till cannot answer on its own: the key is held, the response was
lost, and nobody knows whether the server committed. Without a read, the till's only options are to
send again (safe, because the server replays) or to let the cashier start a second sale (a second
invoice). `found: false` is an answer here, not a missing one: the invoice is written in the same
transaction as the stock and the money, so an invoice absent for this key is a sale that never
posted.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Role, User, UserBranch
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import inventory_service
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer
from tests.pos_catalog_support import make_pos_med

#: `seeded_user`'s password (tests/conftest.py), and the one the second seller is created with.
PASSWORD = "Sup3r@dmin!"


async def _login(client: httpx.AsyncClient, username: str) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


async def _seed_role_user(session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    """A second seller: their own account, their own membership, the same password."""
    role = (await session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        username=f"{role_code}_{uuid.uuid4().hex[:8]}",
        full_name="بائع ثانٍ",
        password_hash=hash_password(PASSWORD),
        role_id=role.id,
    )
    session.add(user)
    await session.flush()
    session.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await session.commit()
    return user.username


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture
async def cashier(db_session: AsyncSession, seeded_user: dict[str, Any]) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, cashier: User, branch: Branch) -> None:
    await open_drawer(db_session, cashier, branch.id)


async def _sell(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,
    cashier: User,
    key: str,
    csrf: str,
) -> httpx.Response:
    ids = await make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=cashier,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"RCV-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(10),
        purchase_price=Decimal("2.00"),
    )
    await db_session.commit()
    return await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": key},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {
                    "barcode": ids["barcode"],
                    "packaging_id": ids["tablet_id"],
                    "quantity": "1",
                }
            ],
            "payment_method": "cash",
        },
    )


async def test_an_attempt_that_posted_is_found_by_its_key(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    csrf = await _login(client, cashier.username)
    key = f"attempt-{uuid.uuid4().hex}"
    sold = await _sell(client, db_session, branch, cashier, key, csrf)
    assert sold.status_code == 200, sold.text
    invoice = sold.json()["data"]

    r = await client.get(
        "/api/v1/pos/sale/attempt",
        params={"branch_id": str(branch.id), "idempotency_key": key},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["found"] is True
    assert data["invoice_id"] == invoice["invoice_id"]
    assert data["invoice_number"] == invoice["invoice_number"]
    assert data["total"] == invoice["total"]


async def test_an_attempt_that_never_posted_is_answered_not_found(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The answer the till needs before it charges again: nothing posted under this key."""
    await _login(client, cashier.username)
    r = await client.get(
        "/api/v1/pos/sale/attempt",
        params={
            "branch_id": str(branch.id),
            "idempotency_key": f"attempt-{uuid.uuid4().hex}",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["found"] is False
    assert data["invoice_id"] is None


async def test_another_cashiers_attempt_is_not_found(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """A key is scoped as the unique index is: (branch, cashier, key).

    One cashier's attempt must never be readable as another's, or the reconciliation would report
    someone else's sale as this cashier's and close a cart that never sold.
    """
    csrf = await _login(client, cashier.username)
    key = f"attempt-{uuid.uuid4().hex}"
    sold = await _sell(client, db_session, branch, cashier, key, csrf)
    assert sold.status_code == 200, sold.text

    # A second seller with their own drawer and their own session.
    other_name = await _seed_role_user(db_session, "cashier", branch.id)
    other = (await db_session.execute(select(User).where(User.username == other_name))).scalar_one()
    await open_drawer(db_session, other, branch.id)
    await _login(client, other_name)

    r = await client.get(
        "/api/v1/pos/sale/attempt",
        params={"branch_id": str(branch.id), "idempotency_key": key},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["found"] is False
