"""F-13a — a pharmacy can shape its own permission matrix, and the API honours it at once.

`packages/shared/src/permissions.ts` owns the permission CODES and the six built-in
roles; the seeder rewrites those on every migration. What this covers is the half
that file already allows: custom roles on top of the catalogue.

The test that matters most is the last one in the enforcement section — a grant
change is felt on the caller's NEXT request, with no re-login and no restart,
because permissions are read from the database on every guarded request rather
than carried in the token.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password


async def _login(client: httpx.AsyncClient, username: str, password: str) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["csrf_token"])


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


async def test_a_custom_role_is_created_with_its_grants(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    code = f"stock_clerk_{uuid.uuid4().hex[:6]}"

    created = await client.post(
        "/api/v1/roles",
        headers={"X-CSRF-Token": csrf},
        json={
            "code": code,
            "name_ar": "كاتب مخزن",
            "permissions": ["inventory.view", "sales.create"]
        },
    )
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert data["code"] == code
    assert data["is_system"] is False
    assert data["permissions"] == ["inventory.view", "sales.create"]

    listed = await client.get("/api/v1/roles")
    assert listed.status_code == 200
    mine = [role for role in listed.json()["data"] if role["code"] == code]
    assert len(mine) == 1
    assert mine[0]["user_count"] == 0

    # The catalogue is readable, and it is the seeded one (no invented codes).
    catalogue = await client.get("/api/v1/permissions")
    codes = {row["code"] for row in catalogue.json()["data"]}
    assert {"settings.users", "inventory.view"} <= codes

    row = await _audit_row(db_session, AuditAction.ROLE_CREATED)
    assert row is not None and row["metadata"]["code"] == code


async def test_a_built_in_role_cannot_be_edited(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """The seeder rewrites system roles on every migration: accepting the edit
    would mean promising a change that silently disappears later."""
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    system_role = (
        await db_session.execute(select(Role).where(Role.code == "cashier"))
    ).scalar_one_or_none()
    assert system_role is not None

    refused = await client.put(
        f"/api/v1/roles/{system_role.id}/permissions",
        headers={"X-CSRF-Token": csrf},
        json={"permissions": ["settings.users"]},
    )
    assert refused.status_code == 422
    assert "built in" in refused.json()["error"]["message"]


async def test_an_unknown_permission_code_is_refused(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    refused = await client.post(
        "/api/v1/roles",
        headers={"X-CSRF-Token": csrf},
        json={
            "code": f"ghost_{uuid.uuid4().hex[:6]}",
            "name_ar": "دور وهمي",
            "permissions": ["inventory.view", "settings.everything"]
        },
    )
    assert refused.status_code == 422
    assert "settings.everything" in refused.json()["error"]["message"]


async def test_a_duplicate_role_code_is_refused(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    body = {
        "code": f"twice_{uuid.uuid4().hex[:6]}",
        "name_ar": "مكرر",
        "permissions": ["inventory.view"]
    }
    first = await client.post("/api/v1/roles", headers={"X-CSRF-Token": csrf}, json=body)
    assert first.status_code == 200, first.text
    second = await client.post("/api/v1/roles", headers={"X-CSRF-Token": csrf}, json=body)
    assert second.status_code == 422
    assert "already exists" in second.json()["error"]["message"]


@pytest.fixture
async def custom_role_user(db_session: AsyncSession) -> dict[str, str]:
    """A user whose role starts with one permission and nothing else."""
    role = Role(code=f"clerk_{uuid.uuid4().hex[:8]}", name_ar="كاتب", is_system=False)
    db_session.add(role)
    await db_session.flush()
    permission_id = (
        await db_session.execute(text("SELECT id FROM permissions WHERE code = 'inventory.view'"))
    ).scalar_one()
    await db_session.execute(
        text("INSERT INTO role_permissions (role_id, permission_id) VALUES (:r, :p)"),
        {"r": role.id, "p": permission_id},
    )
    user = User(
        username=f"clerk_{uuid.uuid4().hex[:8]}",
        full_name="كاتب مخزن",
        password_hash=hash_password("Clerk@pass123"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.commit()
    return {
        "username": user.username,
        "password": "Clerk@pass123",
        "role_id": str(role.id),
        "role_code": role.code,
        "user_id": str(user.id),
    }


async def test_a_grant_change_is_felt_on_the_next_request(
    seeded_user: dict,
    custom_role_user: dict,
    db_session: AsyncSession,
) -> None:
    """No re-login, no restart: the next request is answered by the new matrix.

    Two separate clients on purpose — one per person. Sharing one would have the
    admin's cookies answering the clerk's request, which is exactly the mistake
    that makes such a test pass for the wrong reason.
    """
    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    clerk = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
    admin = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
    async with clerk, admin:
        await _login(clerk, custom_role_user["username"], custom_role_user["password"])
        # The clerk cannot administer users yet.
        assert (await clerk.get("/api/v1/users")).status_code == 403

        admin_csrf = await _login(admin, seeded_user["username"], seeded_user["password"])
        granted = await admin.put(
            f"/api/v1/roles/{custom_role_user['role_id']}/permissions",
            headers={"X-CSRF-Token": admin_csrf},
            json={"permissions": ["inventory.view", "settings.users"]},
        )
        assert granted.status_code == 200, granted.text
        assert granted.json()["data"]["added"] == ["settings.users"]

        # Same session, same token — the clerk now passes the same guard.
        assert (await clerk.get("/api/v1/users")).status_code == 200

        revoked = await admin.put(
            f"/api/v1/roles/{custom_role_user['role_id']}/permissions",
            headers={"X-CSRF-Token": admin_csrf},
            json={"permissions": ["inventory.view"]},
        )
        assert revoked.status_code == 200
        assert revoked.json()["data"]["removed"] == ["settings.users"]
        assert (await clerk.get("/api/v1/users")).status_code == 403

    row = await _audit_row(db_session, AuditAction.ROLE_PERMISSIONS_CHANGED)
    assert row is not None
    assert row["metadata"]["code"] == custom_role_user["role_code"]
    assert row["metadata"]["removed"] == ["settings.users"]


async def test_a_role_without_the_permission_cannot_shape_the_matrix(
    client: httpx.AsyncClient, custom_role_user: dict, db_session: AsyncSession
) -> None:
    await _login(client, custom_role_user["username"], custom_role_user["password"])
    refused = await client.post(
        "/api/v1/roles",
        json={
                "code": f"sneaky_{uuid.uuid4().hex[:6]}",
                "name_ar": "تسلل",
                "permissions": []
            },
    )
    # CSRF fires first on a mutation without the header; with it, the guard answers.
    assert refused.status_code in (403, 422)
    refused_with_csrf = await client.post(
        "/api/v1/roles",
        headers={"X-CSRF-Token": "irrelevant-because-permission-fails-first"},
        json={
                "code": f"sneaky_{uuid.uuid4().hex[:6]}",
                "name_ar": "تسلل",
                "permissions": []
            },
    )
    assert refused_with_csrf.status_code == 403
    assert refused_with_csrf.json()["error"]["code"] == "E-AUTH-002"

    # F-11: the refusal is in the ledger, with the route it was asked for.
    denied = await _audit_row(db_session, AuditAction.AUTHZ_DENIED)
    assert denied is not None
    assert denied["metadata"]["route"] == "/api/v1/roles"


async def test_renaming_keeps_the_code(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    code = f"named_{uuid.uuid4().hex[:6]}"
    created = await client.post(
        "/api/v1/roles",
        headers={"X-CSRF-Token": csrf},
        json={"code": code, "name_ar": "اسم قديم", "permissions": []},
    )
    role_id = created.json()["data"]["id"]
    renamed = await client.patch(
        f"/api/v1/roles/{role_id}",
        headers={"X-CSRF-Token": csrf},
        json={"name_ar": "اسم جديد"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["data"]["name_ar"] == "اسم جديد"
    assert renamed.json()["data"]["code"] == code


# --- F-05: the two rules that stop this screen from being an escalation path ---


async def test_a_role_cannot_edit_its_own_grants(
    seeded_user: dict, custom_role_user: dict, db_session: AsyncSession
) -> None:
    """Whatever a role holds, it cannot widen the role it is logged in with."""
    from pharmaos_api.services import roles_admin_service

    actor = (
        await db_session.execute(select(User).where(User.username == custom_role_user["username"]))
    ).scalar_one()
    own_role = (
        await db_session.execute(
            select(Role).where(Role.id == uuid.UUID(custom_role_user["role_id"]))
        )
    ).scalar_one()

    with pytest.raises(ApiError) as refused:
        await roles_admin_service.set_role_permissions(
            db_session,
            actor=actor,
            role_id=own_role.id,
            permission_codes=["inventory.view", "settings.roles"],
        )
    assert refused.value.code == ErrorCode.PERMISSION_DENIED
    assert "own role" in str(refused.value)


async def test_a_granter_cannot_grant_what_they_do_not_hold(
    seeded_user: dict, db_session: AsyncSession
) -> None:
    """A role that manages roles but does not hold the code cannot hand it out."""
    from pharmaos_api.services import roles_admin_service

    # The granter: settings.roles + settings.users, nothing else.
    granter_role = Role(
        code=f"rolemgr_{uuid.uuid4().hex[:8]}", name_ar="مدير أدوار", is_system=False
    )
    db_session.add(granter_role)
    await db_session.flush()
    for code in ("settings.roles", "settings.users"):
        await db_session.execute(
            text(
                "INSERT INTO role_permissions (role_id, permission_id) "
                "SELECT :r, id FROM permissions WHERE code = :c"
            ),
            {"r": granter_role.id, "c": code},
        )
    granter = User(
        username=f"rolemgr_{uuid.uuid4().hex[:8]}",
        full_name="مدير أدوار",
        password_hash=hash_password("Rolemgr@pass1"),
        role_id=granter_role.id,
    )
    db_session.add(granter)
    await db_session.commit()

    target = Role(code=f"target_{uuid.uuid4().hex[:8]}", name_ar="هدف", is_system=False)
    db_session.add(target)
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await roles_admin_service.set_role_permissions(
            db_session,
            actor=granter,
            role_id=target.id,
            permission_codes=["inventory.edit"],
        )
    assert refused.value.code == ErrorCode.PERMISSION_DENIED
    assert "inventory.edit" in str(refused.value)

    # What the granter does hold, it may grant.
    allowed = await roles_admin_service.set_role_permissions(
        db_session, actor=granter, role_id=target.id, permission_codes=["settings.users"]
    )
    assert allowed["added"] == ["settings.users"]


async def test_a_custom_role_nobody_holds_is_removed(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    code = f"temp_clerk_{uuid.uuid4().hex[:6]}"
    created = await client.post(
        "/api/v1/roles",
        headers={"X-CSRF-Token": csrf},
        json={"code": code, "name_ar": "مؤقت", "permissions": ["inventory.view"]},
    )
    assert created.status_code == 200, created.text
    role_id = created.json()["data"]["id"]

    removed = await client.delete(f"/api/v1/roles/{role_id}", headers={"X-CSRF-Token": csrf})
    assert removed.status_code == 200, removed.text
    assert removed.json()["data"]["deleted"] is True

    listed = await client.get("/api/v1/roles")
    assert all(role["code"] != code for role in listed.json()["data"])

    # Flagged, not erased: the audit trail and old tokens name this code.
    row = await db_session.get(Role, uuid.UUID(role_id))
    assert row is not None and row.is_deleted is True
    audit = await _audit_row(db_session, AuditAction.ROLE_DELETED)
    assert audit is not None and audit["metadata"]["code"] == code


async def test_a_role_that_people_hold_is_not_removed(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    """Deleting it would leave accounts pointing at a role that is not there, which
    only shows up when somebody cannot sign in."""
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    code = f"held_role_{uuid.uuid4().hex[:6]}"
    created = await client.post(
        "/api/v1/roles",
        headers={"X-CSRF-Token": csrf},
        json={"code": code, "name_ar": "مشغول", "permissions": ["inventory.view"]},
    )
    assert created.status_code == 200, created.text
    role_id = created.json()["data"]["id"]

    holder = User(
        username=f"holder_{uuid.uuid4().hex[:6]}",
        password_hash=hash_password("Holder-Pass-1"),
        full_name="Holder",
        role_id=uuid.UUID(role_id),
    )
    db_session.add(holder)
    await db_session.commit()

    refused = await client.delete(f"/api/v1/roles/{role_id}", headers={"X-CSRF-Token": csrf})
    assert refused.status_code == 422
    assert "still hold this role" in refused.json()["error"]["message"]
    assert refused.json()["error"]["details"]["user_count"] == 1

    # The list names the holder, so the screen can point at somebody instead of only
    # counting: "still in use" is not actionable on its own.
    listed = await client.get("/api/v1/roles")
    mine = [role for role in listed.json()["data"] if role["code"] == code][0]
    assert mine["holders"] == ["Holder"]


async def test_a_built_in_role_cannot_be_removed(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    system_role = (
        await db_session.execute(select(Role).where(Role.code == "cashier"))
    ).scalar_one()

    refused = await client.delete(f"/api/v1/roles/{system_role.id}", headers={"X-CSRF-Token": csrf})
    assert refused.status_code == 422
    assert "built in" in refused.json()["error"]["message"]


async def test_a_role_holding_settings_users_cannot_reach_the_roles_api(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The escalation the review found: settings.users used to be enough to grant
    yourself every permission. It is not any more — the screen needs settings.roles."""
    from pharmaos_api.services import roles_admin_service

    role = Role(code=f"useradmin_{uuid.uuid4().hex[:8]}", name_ar="مدير مستخدمين", is_system=False)
    db_session.add(role)
    await db_session.flush()
    await db_session.execute(
        text(
            "INSERT INTO role_permissions (role_id, permission_id) "
            "SELECT :r, id FROM permissions WHERE code = 'settings.users'"
        ),
        {"r": role.id},
    )
    user = User(
        username=f"useradmin_{uuid.uuid4().hex[:8]}",
        full_name="مدير مستخدمين",
        password_hash=hash_password("Useradmin@pass1"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.commit()

    await _login(client, user.username, "Useradmin@pass1")
    refused = await client.get("/api/v1/roles")
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "E-AUTH-002"

    # And the service refuses the same thing directly, whatever the route guard says.
    with pytest.raises(ApiError):
        await roles_admin_service.set_role_permissions(
            db_session,
            actor=user,
            role_id=role.id,
            permission_codes=["settings.roles"],
        )


async def test_a_role_code_outside_the_six_is_created_and_works(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    """A custom code is a role like any other, and this is the test that says so.

    It used to be refused by name: the client gated on a static table keyed by the role code, so a code
    outside the six answered "no" to every check while the API allowed the calls. The client now gates on
    the effective permission set the server returns (/auth/login and /auth/me carry it,
    setEffectivePermissions installs it, hasPermission reads it), so a custom code works. The refusal and
    its acknowledgement went in the commit that expired their premise; the format check stays, because a
    code is an identifier.
    """
    csrf = await _login(client, seeded_user["username"], seeded_user["password"])
    code = f"stock_clerk_{uuid.uuid4().hex[:6]}"

    created = await client.post(
        "/api/v1/roles",
        headers={"X-CSRF-Token": csrf},
        json={"code": code, "name_ar": "كاتب مخزن", "permissions": ["inventory.view"]},
    )
    assert created.status_code in {200, 201}, created.text
    assert created.json()["data"]["code"] == code

    bad = await client.post(
        "/api/v1/roles",
        headers={"X-CSRF-Token": csrf},
        json={"code": "Not A Code", "name_ar": "سيئ", "permissions": []},
    )
    assert bad.status_code == 422, bad.text
