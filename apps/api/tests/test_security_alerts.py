"""F-12 — the security events become alerts, once per condition.

F-11 records every refusal in the ledger. A ledger nobody opens is not a control,
so these rules turn the refusals into alerts on the screen that already exists,
and the acceptance is as much about NOT alerting as about alerting: twenty failed
logins on one account are ONE alert that refreshes, not twenty rows.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Role, User
from pharmaos_api.security import totp
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import alerts_service, totp_service, users_admin_service


@pytest.fixture
async def branch_id(db_session: AsyncSession) -> str:
    branch = Branch(
        name=f"فرع التنبيهات {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
    )
    db_session.add(branch)
    await db_session.commit()
    return str(branch.id)


async def _alerts(session: AsyncSession, rule_key: str) -> list[dict[str, object]]:
    rows = (
        await session.execute(
            text(
                "SELECT dedup_key, params, status, first_seen, last_seen, branch_id FROM alerts "
                "WHERE rule_key = :rule AND NOT is_deleted ORDER BY first_seen"
            ),
            {"rule": rule_key},
        )
    ).all()
    return [
        {
            "dedup_key": row[0],
            "params": row[1],
            "status": row[2],
            "first_seen": row[3],
            "last_seen": row[4],
            "branch_id": row[5],
        }
        for row in rows
    ]


async def _fail_login(client: httpx.AsyncClient, username: str, times: int) -> None:
    for _ in range(times):
        response = await client.post(
            "/api/v1/auth/login", json={"username": username, "password": "wrong-password"}
        )
        assert response.status_code in (401, 423)


async def test_five_failed_logins_open_one_alert_that_refreshes(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    await _fail_login(client, seeded_user["username"], 5)

    first = await alerts_service.evaluate_security(db_session)
    assert first["errors"] == []
    rows = await _alerts(db_session, "auth_login_failed_account")
    mine = [row for row in rows if row["dedup_key"] == f"login_failed:{seeded_user['username']}"]
    assert len(mine) == 1, "one alert per account, not one per attempt"
    assert mine[0]["params"]["attempts"] == 5
    assert mine[0]["params"]["window_minutes"] == 10
    assert mine[0]["status"] == "active"
    # Device-wide, not filed against a guessed branch (F-12b).
    assert mine[0]["branch_id"] is None
    first_seen = mine[0]["first_seen"]

    # Three more failures inside the window: the alert refreshes, it does not
    # multiply, and it does not notify again.
    await _fail_login(client, seeded_user["username"], 3)
    second = await alerts_service.evaluate_security(db_session)
    rows = await _alerts(db_session, "auth_login_failed_account")
    mine = [row for row in rows if row["dedup_key"] == f"login_failed:{seeded_user['username']}"]
    assert len(mine) == 1
    assert mine[0]["params"]["attempts"] == 8
    assert mine[0]["first_seen"] == first_seen
    assert mine[0]["last_seen"] >= first_seen
    assert second["created"] == 0


async def test_four_failed_logins_are_not_an_alert(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    await _fail_login(client, seeded_user["username"], 4)
    await alerts_service.evaluate_security(db_session)
    rows = await _alerts(db_session, "auth_login_failed_account")
    assert not [
        row for row in rows if row["dedup_key"] == f"login_failed:{seeded_user['username']}"
    ]


@pytest.fixture
async def limited_user(db_session: AsyncSession) -> dict[str, str]:
    role = Role(code=f"limited_{uuid.uuid4().hex[:8]}", name_ar="محدود", is_system=False)
    db_session.add(role)
    await db_session.flush()
    user = User(
        username=f"limited_{uuid.uuid4().hex[:8]}",
        full_name="مستخدم محدود",
        password_hash=hash_password("Limit3d@pass"),
        role_id=role.id,
    )
    db_session.add(user)
    # The QA branch-membership trigger (conftest shim) gives every new user its
    # branch; inserting one by hand would collide with it.
    await db_session.commit()
    return {
        "username": user.username,
        "password": "Limit3d@pass",
        "id": str(user.id),
        "role_code": role.code,
    }


async def test_repeated_permission_refusals_open_one_alert(
    client: httpx.AsyncClient, limited_user: dict, db_session: AsyncSession
) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": limited_user["username"], "password": limited_user["password"]},
    )
    assert login.status_code == 200
    for _ in range(10):
        denied = await client.get("/api/v1/users")
        assert denied.status_code == 403

    await alerts_service.evaluate_security(db_session)
    rows = await _alerts(db_session, "authz_denied_burst")
    mine = [row for row in rows if row["dedup_key"] == f"authz_denied:{limited_user['id']}"]
    assert len(mine) == 1
    assert mine[0]["branch_id"] is None
    assert mine[0]["params"]["denials"] == 10
    assert mine[0]["params"]["window_minutes"] == 60


async def test_a_used_recovery_code_opens_an_alert(
    db_session: AsyncSession, seeded_user: dict
) -> None:
    user = (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()
    started = await totp_service.start_enrolment(db_session, user)
    issued = await totp_service.confirm_enrolment(
        db_session, user, code=totp.code_at(str(started["secret"]))
    )
    codes = list(issued["recovery_codes"])
    assert await totp_service.verify(db_session, user, code=codes[0]) == "recovery"

    await alerts_service.evaluate_security(db_session)
    rows = await _alerts(db_session, "auth_recovery_code_used")
    mine = [row for row in rows if row["dedup_key"] == f"recovery_code:{user.id}"]
    assert len(mine) == 1
    assert mine[0]["branch_id"] is None
    assert mine[0]["params"]["remaining_codes"] == len(codes) - 1


async def test_a_role_change_opens_an_alert(
    db_session: AsyncSession, seeded_user: dict, limited_user: dict
) -> None:
    actor = (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()
    target = (
        await db_session.execute(select(User).where(User.username == limited_user["username"]))
    ).scalar_one()
    new_role = Role(code=f"promoted_{uuid.uuid4().hex[:8]}", name_ar="مرقّى", is_system=False)
    db_session.add(new_role)
    await db_session.commit()

    await users_admin_service.change_user_role(
        db_session, actor=actor, user=target, role_code=new_role.code
    )

    await alerts_service.evaluate_security(db_session)
    rows = await _alerts(db_session, "auth_role_changed")
    mine = [row for row in rows if row["dedup_key"] == f"role_changed:{target.id}"]
    assert len(mine) == 1
    assert mine[0]["branch_id"] is None
    assert mine[0]["params"]["to_role"] == new_role.code
    assert mine[0]["params"]["from_role"] == limited_user["role_code"]


async def test_evaluate_all_runs_the_security_rules_once(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """The cron entry point covers them, so nobody has to remember a second call."""
    await _fail_login(client, seeded_user["username"], 5)
    out = await alerts_service.evaluate_all(db_session)
    assert "security" in out
    assert out["security"]["errors"] == []
    rows = await _alerts(db_session, "auth_login_failed_account")
    assert [row for row in rows if row["dedup_key"] == f"login_failed:{seeded_user['username']}"]


async def test_a_burst_from_one_address_opens_one_alert(
    client: httpx.AsyncClient,
    seeded_user: dict,
    limited_user: dict,
    db_session: AsyncSession,
) -> None:
    """Guessing across several account names is one address, one alert."""
    await _fail_login(client, seeded_user["username"], 3)
    await _fail_login(client, limited_user["username"], 3)

    await alerts_service.evaluate_security(db_session)
    rows = await _alerts(db_session, "auth_login_failed_ip")
    # One condition, one dedup key: the address is the subject, not the account.
    assert {row["dedup_key"] for row in rows} == {"login_failed_ip:127.0.0.1"}
    latest = max(rows, key=lambda row: row["last_seen"])
    assert latest["params"]["ip"] == "127.0.0.1"
    assert latest["params"]["attempts"] >= 6
    assert latest["params"]["window_minutes"] == 10
    assert latest["branch_id"] is None


async def test_a_branch_alert_list_includes_the_device_wide_alerts(
    client: httpx.AsyncClient,
    seeded_user: dict,
    db_session: AsyncSession,
    branch_id: str,
) -> None:
    """Whoever watches a branch's screen is who has to see someone guessing passwords."""
    await _fail_login(client, seeded_user["username"], 5)
    await alerts_service.evaluate_security(db_session)

    listed = await alerts_service.list_alerts(db_session, branch_id=uuid.UUID(branch_id))
    rules = {item["rule_key"] for item in listed["alerts"]}
    assert "auth_login_failed_account" in rules
    # A page is a page. This used to assert total == len(alerts), which held only
    # while the branch had fewer alerts than the page limit and would fail on a
    # customer database with correct pagination - a test that only passes on small
    # data is a test that fails in front of a pharmacy. Assert what pagination means:
    # the page holds no more than the limit, and the total counts everything that
    # matches the same filter.
    page = listed["alerts"]
    assert 0 < len(page) <= 50
    assert listed["pagination"]["total"] >= len(page)


# no-branch seed: every alert this file asserts on is DEVICE-WIDE (branch_id IS NULL) - a failed
# login, a permission refusal - so the users here are about the account, and the assertions check
# that the rows have no branch. Granting one would change the rows the tests are about.
async def _seed_role_user(session: AsyncSession, role_code: str) -> str:
    """A fresh active user holding one of the built-in roles."""
    role = (await session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password("T3st@user!"),
            role_id=role.id,
        )
    )
    await session.commit()
    return username


async def _login_user(client: httpx.AsyncClient, username: str) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["csrf_token"])


async def _pharmacist_login(client: httpx.AsyncClient, session: AsyncSession) -> str:
    return await _login_user(client, await _seed_role_user(session, "pharmacist"))


async def _alert_id(session: AsyncSession, rule_key: str) -> str:
    row = (
        await session.execute(
            text(
                "SELECT id FROM alerts WHERE rule_key = :r AND branch_id IS NULL "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"r": rule_key},
        )
    ).first()
    assert row is not None, f"no global alert for {rule_key}"
    return str(row[0])


async def test_a_device_wide_alert_can_be_acknowledged_and_resolved(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """F-12b vs F-001: a global alert is reachable by id.

    The branch guard used to read `branch_id IS NULL` as "a branch you may not
    see" and answered 404 to everyone but super_admin, so a security alert could
    be listed but never acted on.
    """
    await _fail_login(client, seeded_user["username"], 5)
    await alerts_service.evaluate_security(db_session)
    alert_id = await _alert_id(db_session, "auth_login_failed_account")

    csrf = await _pharmacist_login(client, db_session)
    ack = await client.post(
        f"/api/v1/alerts/{alert_id}/acknowledge", headers={"X-CSRF-Token": csrf}
    )
    assert ack.status_code == 200, ack.text
    assert ack.json()["data"]["status"] == "acknowledged"

    resolved = await client.post(
        f"/api/v1/alerts/{alert_id}/resolve", headers={"X-CSRF-Token": csrf}
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["data"]["status"] == "resolved"


async def test_a_cashier_is_refused_by_the_permission_layer_not_the_branch_guard(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """Two different answers, and they must not be confused.

    The branch guard answers "is this row on your device" (404 when it is another
    branch's); the permission layer answers "who are you" (403). A cashier acting
    on a device-wide alert has the row, and lacks the permission: 403.
    """
    await _fail_login(client, seeded_user["username"], 5)
    await alerts_service.evaluate_security(db_session)
    alert_id = await _alert_id(db_session, "auth_login_failed_account")

    cashier = await _seed_role_user(db_session, "cashier")
    csrf = await _login_user(client, cashier)
    refused = await client.post(
        f"/api/v1/alerts/{alert_id}/acknowledge", headers={"X-CSRF-Token": csrf}
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "E-AUTH-002"
