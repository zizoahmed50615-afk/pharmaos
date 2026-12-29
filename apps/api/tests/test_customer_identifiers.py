"""The customer form refuses an identifier that cannot be one, at the boundary.

The two fields were `max_length=32` and nothing else, so a national ID typed a
digit short was encrypted and stored, and the customer found out at the insurance
desk. These tests are about the route, not the helper: the helper's own rules are
in test_egypt_ids.py, and what matters here is that the route actually applies
them and that a phone is stored the way it is dialled.
"""

import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password


@pytest.fixture
async def admin(client: httpx.AsyncClient, db_session: AsyncSession):
    role = (await db_session.execute(select(Role).where(Role.code == "super_admin"))).scalar_one()
    username = f"custid_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name="م",
            password_hash=hash_password("T3st@user!"),
            role_id=role.id,
        )
    )
    await db_session.commit()
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert response.status_code == 200, response.text
    return client, response.json()["data"]["csrf_token"]


def _headers(csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf}


async def test_a_national_id_of_the_wrong_length_never_reaches_the_database(admin) -> None:
    client, csrf = admin
    response = await client.post(
        "/api/v1/customers",
        json={"name": "عميل", "national_id": "2900101123456"},
        headers=_headers(csrf),
    )
    assert response.status_code == 422, response.text


async def test_an_impossible_birth_date_in_a_national_id_is_refused(admin) -> None:
    client, csrf = admin
    response = await client.post(
        "/api/v1/customers",
        json={"name": "عميل", "national_id": "29013011234567"},
        headers=_headers(csrf),
    )
    assert response.status_code == 422, response.text


async def test_letters_in_a_phone_are_refused(admin) -> None:
    client, csrf = admin
    response = await client.post(
        "/api/v1/customers",
        json={"name": "عميل", "phone": "اتصل بأخيه"},
        headers=_headers(csrf),
    )
    assert response.status_code == 422, response.text


async def test_a_usable_customer_is_created_and_the_phone_is_stored_clean(admin) -> None:
    client, csrf = admin
    response = await client.post(
        "/api/v1/customers",
        json={"name": "عميل", "phone": "0101 234 5678", "national_id": "29001011234567"},
        headers=_headers(csrf),
    )
    assert response.status_code in (200, 201), response.text
    data = response.json()["data"]
    assert data["phone"] == "01012345678"


async def test_a_customer_without_either_identifier_is_still_accepted(admin) -> None:
    client, csrf = admin
    response = await client.post("/api/v1/customers", json={"name": "طفل"}, headers=_headers(csrf))
    assert response.status_code in (200, 201), response.text
