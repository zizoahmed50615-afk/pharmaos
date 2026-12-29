"""last_login_at records a COMPLETED sign-in, never the password step.

The column was absent from this schema (20261222100000 adds it) and two lanes want it. Where
it is written matters: on an account with a second factor, a correct password only mints a
five-minute challenge. Recording the time at that step would tell a manager that a stolen
password which never passed the second factor was a login, and would date the account's last
use to an abandoned challenge.
"""

import time

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import User
from pharmaos_api.security import totp
from tests.test_admin_totp import _OWNER_PASSWORD, _seed_owner


async def _last_login(db: AsyncSession, username: str):  # type: ignore[no-untyped-def]
    row = (await db.execute(select(User).where(User.username == username))).scalar_one()
    await db.refresh(row)
    return row.last_login_at


async def test_a_password_only_login_is_recorded(client, db_session: AsyncSession) -> None:
    username = await _seed_owner(db_session)
    assert await _last_login(db_session, username) is None

    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["user"]["username"] == username
    assert await _last_login(db_session, username) is not None


async def test_an_abandoned_second_factor_records_nothing(client, db_session: AsyncSession) -> None:
    username = await _seed_owner(db_session)
    first = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
    )
    csrf = first.json()["data"]["csrf_token"]
    started = await client.post("/api/v1/auth/totp/enrol", headers={"X-CSRF-Token": csrf})
    secret = started.json()["data"]["secret"]
    await client.post(
        "/api/v1/auth/totp/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"code": totp.code_at(secret)},
    )

    # From here the account's last sign-in is the one above; the challenge must not move it.
    before = await _last_login(db_session, username)

    async with httpx.AsyncClient(
        transport=client._transport, base_url="http://testserver"
    ) as second:  # type: ignore[attr-defined]
        stopped = await second.post(
            "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
        )
        assert stopped.json()["data"]["totp_required"] is True
        # The password was correct and no session was issued: still not a login.
        assert await _last_login(db_session, username) == before

        wrong = await second.post(
            "/api/v1/auth/totp/verify",
            json={"challenge": stopped.json()["data"]["challenge"], "code": "000000"},
        )
        assert wrong.status_code == 401
        assert await _last_login(db_session, username) == before

        later = totp.code_at(secret, at=time.time() + totp.STEP_SECONDS)
        done = await second.post(
            "/api/v1/auth/totp/verify",
            json={"challenge": stopped.json()["data"]["challenge"], "code": later},
        )
        assert done.status_code == 200, done.text
        completed = await _last_login(db_session, username)
        assert completed is not None
        assert completed > before
