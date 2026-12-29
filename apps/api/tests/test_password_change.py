"""Self-service password change: POST /api/v1/auth/password/change.

The endpoint has to do four things at once and each is tested here: refuse a
caller who does not know the current password, refuse a password that breaks the
policy (leaving the old one working), write an audit row with no password
material in it, and cut every other session loose while keeping the caller signed
in.
"""

import uuid

import pytest
from sqlalchemy import select, text

from pharmaos_api.services import auth_service
from tests.test_ddi_flow import _login


@pytest.fixture(autouse=True)
def _clear_throttle() -> None:
    auth_service.reset_password_change_limits()


async def _change(client, csrf, current: str, new: str):  # type: ignore[no-untyped-def]
    return await client.post(
        "/api/v1/auth/password/change",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": current, "new_password": new},
    )


async def test_password_change_succeeds_and_old_password_stops_working(
    client, db_session, seeded_user
) -> None:  # type: ignore[no-untyped-def]
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    new_password = "N3w@Passw0rd!"

    r = await _change(client, csrf, seeded_user["password"], new_password)
    assert r.status_code == 200, r.text
    body = r.json()["data"]
    assert body["changed"] is True
    assert body["sessions_revoked"] is True

    # The new credential works, the old one does not.
    assert (await _login(client, seeded_user["username"], new_password)) is not None
    stale = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert stale.status_code == 401


async def test_wrong_current_password_changes_nothing(client, db_session, seeded_user) -> None:  # type: ignore[no-untyped-def]
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    r = await _change(client, csrf, "not-the-password", "N3w@Passw0rd!")
    assert r.status_code == 401, r.text

    # The original password still works and no audit row was written.
    assert (await _login(client, seeded_user["username"], seeded_user["password"])) is not None
    rows = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM audit_logs WHERE action = 'user.password_changed' "
                "AND entity_id = CAST(:u AS uuid)"
            ).bindparams(u=seeded_user["id"])
        )
    ).scalar_one()
    assert rows == 0


async def test_policy_violation_is_refused_with_the_reasons(
    client, db_session, seeded_user
) -> None:  # type: ignore[no-untyped-def]
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    r = await _change(client, csrf, seeded_user["password"], "weak")
    assert r.status_code == 422, r.text
    assert "violations" in r.text
    # Old password untouched.
    assert (await _login(client, seeded_user["username"], seeded_user["password"])) is not None


async def test_reusing_the_same_password_is_refused(client, db_session, seeded_user) -> None:  # type: ignore[no-untyped-def]
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    r = await _change(client, csrf, seeded_user["password"], seeded_user["password"])
    assert r.status_code == 422, r.text


async def test_change_writes_an_audit_row_without_secrets(client, db_session, seeded_user) -> None:  # type: ignore[no-untyped-def]
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    new_password = "N3w@Passw0rd!"
    assert (await _change(client, csrf, seeded_user["password"], new_password)).status_code == 200

    row = (
        await db_session.execute(
            text(
                "SELECT action, actor_username, metadata FROM audit_logs "
                "WHERE action = 'user.password_changed' AND entity_id = CAST(:u AS uuid) "
                "ORDER BY created_at DESC LIMIT 1"
            ).bindparams(u=seeded_user["id"])
        )
    ).first()
    assert row is not None
    assert row[0] == "user.password_changed"
    assert row[1] == seeded_user["username"]
    assert new_password not in str(row[2])


async def test_other_sessions_are_revoked_and_the_caller_keeps_one(
    client, db_session, seeded_user
) -> None:  # type: ignore[no-untyped-def]
    """A second device's refresh token must stop working; the caller's must not."""
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])

    # A second device signs in and gets its own refresh jti.
    other = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert other.status_code == 200
    other_refresh = other.json()["data"]["refresh_token"]
    other_jti = auth_service.decode_token(other_refresh, expected_type="refresh")["jti"]
    # The second login re-issued the CSRF cookie, so the token that matches the
    # jar now is the one it returned (double-submit, as designed).
    csrf = other.json()["data"]["csrf_token"]

    r = await _change(client, csrf, seeded_user["password"], "N3w@Passw0rd!")
    assert r.status_code == 200, r.text

    used_at = (
        await db_session.execute(
            text("SELECT used_at FROM refresh_token_jtis WHERE jti = CAST(:j AS uuid)").bindparams(
                j=other_jti
            )
        )
    ).scalar_one_or_none()
    assert used_at is not None, "the other device's refresh token was not revoked"

    # The caller's fresh pair still refreshes.
    refreshed = await client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text


async def test_a_body_user_id_cannot_target_someone_else(
    client, db_session, seeded_user
) -> None:  # type: ignore[no-untyped-def]
    """The route acts on the session's own user only.

    An extra user_id (or username) in the body is ignored: a caller cannot rotate
    another account's password by naming it, and the account that was named keeps
    working with its own credentials.
    """
    from pharmaos_api.models import Branch, User
    from tests.test_pos_api import _seed_role_user

    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()
    victim_username = await _seed_role_user(db_session, "cashier", branch.id)
    victim = (
        await db_session.execute(select(User).where(User.username == victim_username))
    ).scalar_one()

    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    r = await client.post(
        "/api/v1/auth/password/change",
        headers={"X-CSRF-Token": csrf},
        json={
            "current_password": seeded_user["password"],
            "new_password": "N3w@Passw0rd!",
            "user_id": str(victim.id),
            "username": victim_username,
        },
    )
    assert r.status_code == 200, r.text

    # The named account still signs in with its own password.
    named = await client.post(
        "/api/v1/auth/login",
        json={"username": victim_username, "password": "T3st@user!"},
    )
    assert named.status_code == 200, named.text
    # The caller's own password is the one that changed.
    assert (await _login(client, seeded_user["username"], "N3w@Passw0rd!")) is not None


async def test_per_user_throttle_stops_a_guess_loop(client, db_session, seeded_user) -> None:  # type: ignore[no-untyped-def]
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    codes = []
    for _ in range(auth_service._PASSWORD_CHANGE_MAX + 1):
        r = await _change(client, csrf, f"wrong-{uuid.uuid4().hex[:6]}", "N3w@Passw0rd!")
        codes.append(r.status_code)
    assert codes[: auth_service._PASSWORD_CHANGE_MAX] == [401] * auth_service._PASSWORD_CHANGE_MAX
    assert codes[-1] == 429, codes
