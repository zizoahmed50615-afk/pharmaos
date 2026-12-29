"""A refresh token is spent once.

Rotation used to leave the old token valid for its whole lifetime, so a stolen
copy kept working for up to seven days and nothing could tell the theft from a
legitimate retry. Each issued refresh token now has a jti row; the first use
marks it used, a second use is refused, and the refusal also revokes the family
(token_version bump) so the thief and the owner both have to sign in again.
"""

import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password

PASSWORD = "T3st@user!"


async def _user(db: AsyncSession) -> User:
    role = (await db.execute(select(Role).where(Role.code == "super_admin"))).scalar_one()
    user = User(
        username=f"refresh_{uuid.uuid4().hex[:8]}",
        full_name="x",
        password_hash=hash_password(PASSWORD),
        role_id=role.id,
    )
    db.add(user)
    await db.commit()
    return user


async def _login(client: httpx.AsyncClient, user: User) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": user.username, "password": PASSWORD}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["refresh_token"]


async def test_a_rotated_refresh_token_cannot_be_replayed(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    user = await _user(db_session)
    stolen = await _login(client, user)

    # The owner refreshes: a new pair, and the old token is spent.
    first = await client.post("/api/v1/auth/refresh")
    assert first.status_code == 200, first.text
    assert first.json()["data"]["refresh_token"] != stolen

    # The thief replays the copy.
    client.cookies.set("pharmaos_refresh", stolen)
    replay = await client.post("/api/v1/auth/refresh")
    assert replay.status_code == 401, replay.text

    # Detection revoked the family: the owner's fresh token is dead too.
    after = await client.post("/api/v1/auth/refresh")
    assert after.status_code == 401, after.text


async def test_a_password_change_still_kills_the_refresh_token(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The existing token_version behaviour is untouched."""
    from pharmaos_api.services import auth_service

    user = await _user(db_session)
    await _login(client, user)
    await auth_service.invalidate_sessions(db_session, user)
    # The invalidation is one request and the refresh below is the next: committed,
    # or the refresh reads the old token_version on its own connection and succeeds.
    await db_session.commit()

    r = await client.post("/api/v1/auth/refresh")
    assert r.status_code == 401, r.text


async def test_a_normal_rotation_keeps_working(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    user = await _user(db_session)
    await _login(client, user)
    for _ in range(3):
        r = await client.post("/api/v1/auth/refresh")
        assert r.status_code == 200, r.text
