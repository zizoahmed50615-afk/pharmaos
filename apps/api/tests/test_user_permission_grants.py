"""Per-person permission grants: the effective set is the role PLUS what was granted.

The owner's model for the roles screen is person-first - pick a person, read what they can
actually do, then add what they need - and this is the half that is not the role.

Three properties are worth pinning, and they are the three a reader would want to know:

1. THE UNION WIDENS AUTHORISATION, end to end: a person whose role cannot read the roles list
   is refused, and the same person is allowed after a grant, on the NEXT request, with no
   re-login - because permissions are read from the database on every guarded request.
2. ONE DEFINITION: `user_has_permission` asks `effective_permission_codes`, so the two can
   only agree. The test asserts both anyway, because the property is about the union rather
   than about the absence of a second query.
3. A GRANT THAT ENDED STOPS COUNTING WITHOUT DISAPPEARING: revoked and expired both stop
   authorising, and both leave their row. An absence cannot be listed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.deps import effective_permission_codes, user_has_permission
from pharmaos_api.models import Permission, Role, User, UserPermissionGrant
from pharmaos_api.security.passwords import hash_password


async def _login(client: httpx.AsyncClient, username: str, password: str) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["csrf_token"])


async def _viewer(db_session: AsyncSession, password: str = "viewer-pass-123456") -> User:
    """A person whose role cannot read the roles list: the viewer, with one grant of its own."""
    role = (
        await db_session.execute(select(Role).where(Role.code == "viewer"))
    ).scalar_one_or_none()
    if role is None:
        role = Role(code="viewer", name_ar="مشاهدة فقط", is_system=True)
        db_session.add(role)
        await db_session.flush()
    user = User(
        username=f"viewer_{uuid.uuid4().hex[:8]}",
        full_name="سارة",
        password_hash=hash_password(password),
        role_id=role.id,
        is_active=True,
    )
    db_session.add(user)
    # COMMITTED, not flushed: the API client runs on its own session, and a user this test can
    # see but the server cannot is a test that proves nothing about a request.
    await db_session.commit()
    return user


async def _audit_row(session: AsyncSession, action: str) -> dict[str, object] | None:
    row = (
        await session.execute(
            text(
                "SELECT actor_username, metadata FROM audit_logs "
                "WHERE action = :a ORDER BY created_at DESC, id DESC LIMIT 1"
            ),
            {"a": action},
        )
    ).first()
    return None if row is None else {"actor_username": row[0], "metadata": row[1]}


def _codes(payload: dict[str, object]) -> dict[str, str]:
    """`{code: source}` from the API's `{code, source}` list - the shape the screen reads."""
    return {entry["code"]: entry["source"] for entry in payload["permissions"]}  # type: ignore[index]


@pytest.mark.asyncio
async def test_a_grant_widens_what_the_api_allows_on_the_next_request(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """The end-to-end property: refused, granted, allowed - and the client is told too."""
    viewer = await _viewer(db_session)
    viewer_csrf = await _login(client, viewer.username, "viewer-pass-123456")
    # THE VIEWER'S SESSION, KEPT. The client is one cookie jar and the admin logs in below to grant
    # the
    # permission, so without this the two assertions at the end - the ones this test exists for -
    # were
    # answered by the ADMIN, who holds settings.roles anyway. The test proved a grant widened what
    # an
    # admin could do, which nobody doubted.
    viewer_cookies = dict(client.cookies)

    refused = await client.get("/api/v1/roles", headers={"X-CSRF-Token": viewer_csrf})
    assert refused.status_code == 403, refused.text

    admin_csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    granted = await client.post(
        f"/api/v1/users/{viewer.id}/permissions",
        headers={"X-CSRF-Token": admin_csrf},
        json={"code": "settings.roles", "reason": "بتغطي ورديات المدير في الغياب"},
    )
    assert granted.status_code == 200, granted.text
    payload = granted.json()["data"]
    assert _codes(payload).get("settings.roles") == "grant"
    assert [g["code"] for g in payload["extras"]] == ["settings.roles"]
    assert payload["extras"][0]["reason"] == "بتغطي ورديات المدير في الغياب"

    # The same session, the next request: no re-login, because permissions are read per request. The
    # session is put back rather than re-established - the claim is that the EXISTING session sees
    # the
    # new permission, and a fresh login would not test that.
    client.cookies.clear()
    client.cookies.update(viewer_cookies)
    allowed = await client.get("/api/v1/roles", headers={"X-CSRF-Token": viewer_csrf})
    assert allowed.status_code == 200, allowed.text

    # And the person's own token now carries the wider set, which is what the screen gates on.
    me = await client.get("/api/v1/auth/me", headers={"X-CSRF-Token": viewer_csrf})
    assert me.status_code == 200
    assert "settings.roles" in me.json()["data"]["user"]["permissions"]


@pytest.mark.asyncio
async def test_the_two_authorisation_paths_answer_the_same_for_the_same_person(
    db_session: AsyncSession,
) -> None:
    """One definition, two call sites - asserted rather than assumed."""
    viewer = await _viewer(db_session)
    permission = (
        await db_session.execute(select(Permission).where(Permission.code == "settings.roles"))
    ).scalar_one()
    db_session.add(
        UserPermissionGrant(
            user_id=viewer.id,
            permission_id=permission.id,
            reason="تغطية مؤقتة",
            created_by=viewer.id,
        )
    )
    await db_session.flush()

    codes = await effective_permission_codes(db_session, viewer)
    assert "settings.roles" in codes
    assert await user_has_permission(db_session, viewer, "settings.roles") is True
    # A permission nobody granted stays false in both, or the union is a wildcard.
    assert await user_has_permission(db_session, viewer, "settings.backup") is False


@pytest.mark.asyncio
async def test_a_grant_that_ended_stops_authorising_and_keeps_its_row(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """Revoked and expired both stop counting; both leave the record behind."""
    viewer = await _viewer(db_session)
    admin_csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    await client.post(
        f"/api/v1/users/{viewer.id}/permissions",
        headers={"X-CSRF-Token": admin_csrf},
        json={"code": "settings.roles", "reason": "تغطية مؤقتة"},
    )
    await db_session.refresh(viewer)
    assert "settings.roles" in await effective_permission_codes(db_session, viewer)

    revoked = await client.delete(
        f"/api/v1/users/{viewer.id}/permissions/settings.roles",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert revoked.status_code == 200, revoked.text
    assert "settings.roles" not in _codes(revoked.json()["data"])

    # The row survives: a permission that was taken away is history, not an absence.
    rows = (
        (
            await db_session.execute(
                select(UserPermissionGrant).where(UserPermissionGrant.user_id == viewer.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].revoked_at is not None
    assert rows[0].revoked_by is not None


@pytest.mark.asyncio
async def test_an_expired_grant_stops_authorising_without_being_revoked(
    db_session: AsyncSession,
) -> None:
    viewer = await _viewer(db_session)
    permission = (
        await db_session.execute(select(Permission).where(Permission.code == "settings.roles"))
    ).scalar_one()
    db_session.add(
        UserPermissionGrant(
            user_id=viewer.id,
            permission_id=permission.id,
            reason="تغطية انتهت",
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
            created_by=viewer.id,
        )
    )
    await db_session.flush()
    assert "settings.roles" not in await effective_permission_codes(db_session, viewer)
    assert await user_has_permission(db_session, viewer, "settings.roles") is False


@pytest.mark.asyncio
async def test_a_grant_needs_a_reason_and_is_not_duplicated(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """A widening of authority that cannot say why it exists is refused, and so is a second one."""
    viewer = await _viewer(db_session)
    admin_csrf = await _login(client, seeded_user["username"], seeded_user["password"])

    blank = await client.post(
        f"/api/v1/users/{viewer.id}/permissions",
        headers={"X-CSRF-Token": admin_csrf},
        json={"code": "settings.roles", "reason": "   "},
    )
    assert blank.status_code == 422, blank.text

    first = await client.post(
        f"/api/v1/users/{viewer.id}/permissions",
        headers={"X-CSRF-Token": admin_csrf},
        json={"code": "settings.roles", "reason": "تغطية مؤقتة"},
    )
    assert first.status_code == 200, first.text

    second = await client.post(
        f"/api/v1/users/{viewer.id}/permissions",
        headers={"X-CSRF-Token": admin_csrf},
        json={"code": "settings.roles", "reason": "تغطية مؤقتة"},
    )
    assert second.status_code == 422, second.text

    unknown = await client.post(
        f"/api/v1/users/{viewer.id}/permissions",
        headers={"X-CSRF-Token": admin_csrf},
        json={"code": "sales.teleport", "reason": "رمز مش موجود"},
    )
    assert unknown.status_code == 404, unknown.text


@pytest.mark.asyncio
async def test_grant_and_revoke_are_recorded_with_their_reason(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """The answer to "why can this person do this" is a row with a name and a sentence on it."""
    viewer = await _viewer(db_session)
    admin_csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    await client.post(
        f"/api/v1/users/{viewer.id}/permissions",
        headers={"X-CSRF-Token": admin_csrf},
        json={"code": "settings.roles", "reason": "بتغطي ورديات المدير في الغياب"},
    )
    granted = await _audit_row(db_session, AuditAction.USER_PERMISSION_GRANTED)
    assert granted is not None
    assert granted["actor_username"] == seeded_user["username"]
    assert "بتغطي ورديات المدير" in str(granted["metadata"])

    await client.delete(
        f"/api/v1/users/{viewer.id}/permissions/settings.roles",
        headers={"X-CSRF-Token": admin_csrf},
    )
    revoked = await _audit_row(db_session, AuditAction.USER_PERMISSION_REVOKED)
    assert revoked is not None
    assert "settings.roles" in str(revoked["metadata"])


@pytest.mark.asyncio
async def test_the_users_list_carries_the_effective_set(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """The picker's payload: every person, with what they can do, in one read."""
    viewer = await _viewer(db_session)
    admin_csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    await client.post(
        f"/api/v1/users/{viewer.id}/permissions",
        headers={"X-CSRF-Token": admin_csrf},
        json={"code": "settings.roles", "reason": "تغطية مؤقتة"},
    )
    # THE LIST IS PAGINATED (limit 50, skip 0) AND THE GATE RUNS EVERY CHUNK AGAINST ONE
    # DATABASE, so users accumulate and page one stops containing this test's own user. Paging
    # here is the test asking the API for its own row - not a workaround - and the assertion
    # stays for the case where every page has been read and the row genuinely is not there,
    # because then something else is wrong and the numbers are the only thing that says what.
    row = None
    seen = 0
    skip = 0
    total: object = "?"
    while True:
        page = await client.get(
            "/api/v1/users",
            params={"skip": skip, "limit": 50},
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert page.status_code == 200, page.text
        body = page.json()
        rows = body["data"]
        total = body.get("meta", {}).get("total", total)
        seen += len(rows)
        row = next((u for u in rows if u["id"] == str(viewer.id)), None)
        if row is not None:
            break
        if not rows or (isinstance(total, int) and seen >= total):
            break
        skip += len(rows)
    assert row is not None, (
        f"the users list returned {seen} row(s) of {total} across every page and this test's "
        "user is not among them: the viewer should be on one of the pages, so either the page "
        "walk is wrong or this caller cannot see the user it just created."
    )
    assert _codes(row).get("settings.roles") == "grant"
    # An account with no role is a real answer, not a missing field.
    assert isinstance(row["permissions"], list)


@pytest.mark.asyncio
async def test_a_code_the_role_and_an_extra_both_grant_appears_once_as_the_role(
    db_session: AsyncSession,
) -> None:
    """The case that reads as a bug if the screen renders it as an addition.

    A role already grants `inventory.view`; granting it again as an extra must not produce two
    entries and must not claim the person would lose it if the grant were revoked - the role is the
    reason they keep it. The extra still exists as a row and is still listed in `extras`, because it
    was asked for and it is part of the record; what changes is the source the screen reads.
    """
    from pharmaos_api.models import Role as _Role
    from pharmaos_api.models import RolePermission as _RolePermission
    from pharmaos_api.services import user_permissions_service as ups

    viewer = await _viewer(db_session)
    role = _Role(code=f"collide_{uuid.uuid4().hex[:6]}", name_ar="دور اختبار", is_system=False)
    db_session.add(role)
    await db_session.flush()
    viewer.role_id = role.id
    permission = (
        await db_session.execute(select(Permission).where(Permission.code == "inventory.view"))
    ).scalar_one()
    db_session.add(
        _RolePermission(role_id=role.id, permission_id=permission.id, created_by=viewer.id)
    )
    db_session.add(
        UserPermissionGrant(
            user_id=viewer.id,
            permission_id=permission.id,
            reason="من الدور أصلاً",
            created_by=viewer.id,
        )
    )
    await db_session.commit()

    payload = await ups.effective_for_user(db_session, viewer)
    codes = [entry["code"] for entry in payload["permissions"]]  # type: ignore[index]
    assert codes.count("inventory.view") == 1
    assert _codes(payload).get("inventory.view") == "role"
    # The grant is still a row and still listed: it was asked for, and it is part of the record.
    assert [g["code"] for g in payload["extras"]] == ["inventory.view"]  # type: ignore[index]
