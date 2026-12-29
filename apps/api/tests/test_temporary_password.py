"""A temporary password can do nothing except replace itself.

An administrator's reset sets `password_change_required`, and until the person replaces that
password the API refuses every route except reading who they are, changing it, and signing
out (E-AUTH-007). This is the server half of the gate; the shell renders the password form
instead of the app, and neither half is trusted alone.

The self-service change itself (wrong current password, policy, audit, session cut) is
covered by test_password_change.py; this file is about the gate a temporary password puts
around the rest of the API.
"""

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import User

_NEW = "N3w!Str0ng#Passw0rd"  # noqa: S105


async def test_temporary_password_is_enforced(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    await db_session.execute(
        update(User).where(User.id == seeded_user["id"]).values(password_change_required=True)
    )
    await db_session.commit()
    creds = {"username": seeded_user["username"], "password": seeded_user["password"]}

    r = await client.post("/api/v1/auth/login", json=creds)
    assert r.status_code == 200
    headers = {"X-CSRF-Token": r.json()["data"]["csrf_token"]}
    old_access = r.json()["data"]["access_token"]

    # The flag is on /auth/me, which is what the shell gates on, and login already says so.
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["data"]["user"]["password_change_required"] is True
    assert r.json()["data"]["user"]["password_change_required"] is True

    # Everything else is refused, with the code the client routes on - not a generic 403.
    blocked = await client.get("/api/v1/users")
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "E-AUTH-007"

    url = "/api/v1/auth/password/change"
    wrong = {"current_password": "Wrong1!aa", "new_password": _NEW}
    assert (await client.post(url, json=wrong, headers=headers)).status_code == 401
    same = {"current_password": creds["password"], "new_password": creds["password"]}
    assert (await client.post(url, json=same, headers=headers)).status_code == 422

    good = {"current_password": creds["password"], "new_password": _NEW}
    # CSRF is still enforced on the one route the gate leaves open.
    assert (await client.post(url, json=good)).status_code == 403
    assert (await client.post(url, json=good, headers=headers)).status_code == 200

    # The flag is spent: the account works again, and /me says so.
    assert (await client.get("/api/v1/users")).status_code == 200
    assert (await client.get("/api/v1/auth/me")).json()["data"]["user"][
        "password_change_required"
    ] is False

    # The token issued before the change is dead (token_version bump).
    client.cookies.clear()
    stale = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}"})
    assert stale.status_code == 401

    row = (await db_session.execute(select(User).where(User.id == seeded_user["id"]))).scalar_one()
    await db_session.refresh(row)
    assert row.password_change_required is False
