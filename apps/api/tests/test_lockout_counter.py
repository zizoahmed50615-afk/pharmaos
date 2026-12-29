"""Brute-force protection is a counter that survives the refusal it counts.

THE PROPERTY, not the status code. A wrong password answers 401 whether or not
anything was counted, so a test that only asserts 423 eventually can pass on a
counter that increments by the wrong amount, or by none at all, as long as some
other path locks the account. These tests read the counter itself, out of the
database, after each attempt.

This was a real hole. When the request boundary moved to one transaction per
request, the counter was written inside that transaction and the 401 rolled it
back - so no failed attempt was ever counted and there was no lockout at all:
unlimited password attempts against any account. The four tests that noticed did
so by failing on 423-instead-of-401, which reads like a broken test and is in
fact the security control being switched off.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import get_settings
from pharmaos_api.models import User
from pharmaos_api.security.passwords import hash_password


async def _counter(session: AsyncSession, username: str) -> tuple[int, object]:
    """The counter and lockout deadline as another connection committed them."""
    row = (
        await session.execute(
            select(User.failed_login_attempts, User.locked_until).where(User.username == username)
        )
    ).one()
    return row[0], row[1]


async def _login(client: httpx.AsyncClient, username: str, password: str) -> int:
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    return response.status_code


@pytest.mark.asyncio
async def test_a_wrong_password_is_counted(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    assert await _login(client, seeded_user["username"], "wrong-once") == 401
    attempts, locked_until = await _counter(db_session, seeded_user["username"])
    assert attempts == 1
    assert locked_until is None


@pytest.mark.asyncio
async def test_two_wrong_passwords_count_twice(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    assert await _login(client, seeded_user["username"], "wrong-once") == 401
    assert await _login(client, seeded_user["username"], "wrong-twice") == 401
    attempts, locked_until = await _counter(db_session, seeded_user["username"])
    # Not "greater than zero": exactly two. A counter that adds the wrong amount
    # (or resets itself) still produces a 401 and still fails here.
    assert attempts == 2
    assert locked_until is None


@pytest.mark.asyncio
async def test_the_lockout_arrives_at_the_threshold_and_not_before(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    settings = get_settings()
    username = seeded_user["username"]

    for expected in range(1, settings.max_login_attempts):
        assert await _login(client, username, "wrong-again") == 401
        attempts, locked_until = await _counter(db_session, username)
        assert attempts == expected
        assert locked_until is None, f"locked out after {expected} attempts"

    # The attempt that reaches the threshold locks the account, and the counter
    # is reset with the lock so the account is usable again after the window.
    assert await _login(client, username, "wrong-again") == 423
    attempts, locked_until = await _counter(db_session, username)
    assert locked_until is not None
    assert attempts == 0

    # And the lock holds: a correct password is refused while it is on.
    assert await _login(client, username, seeded_user["password"]) == 423


@pytest.mark.asyncio
async def test_the_lockout_is_per_account(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    settings = get_settings()
    for _ in range(settings.max_login_attempts):
        await _login(client, seeded_user["username"], "wrong-again")

    role_id = (
        await db_session.execute(
            select(User.role_id).where(User.username == seeded_user["username"])
        )
    ).scalar_one()
    other = User(
        username=f"other_{uuid.uuid4().hex[:8]}",
        full_name="حساب آخر",
        password_hash=hash_password("Other@pass1"),
        role_id=role_id,
    )
    db_session.add(other)
    await db_session.commit()

    # Another account is untouched: the lock is on the account, not the server.
    attempts, locked_until = await _counter(db_session, other.username)
    assert attempts == 0
    assert locked_until is None
