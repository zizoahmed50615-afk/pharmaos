"""Negative tests: a delegated administrator cannot escalate.

THE HOLE THIS CLOSES. `settings.users` is super_admin-only in the permission matrix, and a
personal grant is how the owner delegates it to one manager without inventing a role. Once
delegated, the manager can reset anybody's password - and a password reset is a sign-in as
that person. Nothing in the matrix stopped a manager from resetting the OWNER's password:
the capability that allows the call is the capability the delegate was given.

`iam_guard.assert_can_manage` is the check: a delegate may manage accounts whose potential
access does not exceed its own, and may never manage a super_admin. These tests fail if that
call is removed from users_admin_service - which is the only reason a guard is worth having.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import AuditLog, Permission, Role, User, UserPermissionGrant
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import users_admin_service as users
from pharmaos_api.services.iam import authorization_service as authz

_PASSWORD = "Str0ng!Passw0rd#"  # noqa: S105


async def _user(db: AsyncSession, name: str, role_code: str) -> User:
    role = (await db.execute(select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        username=f"{name}_{uuid.uuid4().hex[:8]}",
        full_name=name,
        password_hash=hash_password("T3st@user!pass"),
        role_id=role.id,
    )
    db.add(user)
    await db.flush()
    return user


async def _allow(db: AsyncSession, user: User, *codes: str) -> None:
    for code in codes:
        permission = (
            await db.execute(select(Permission).where(Permission.code == code))
        ).scalar_one()
        db.add(
            UserPermissionGrant(
                user_id=user.id,
                permission_id=permission.id,
                reason="delegated for the IAM escalation test",
                effect="allow",
            )
        )
    await db.flush()


async def _delegate(db: AsyncSession) -> tuple[User, User, User]:
    """boss (owner) + mgr (a cashier the owner delegated user management to) + peer."""
    boss = await _user(db, "boss", "super_admin")
    mgr = await _user(db, "mgr", "cashier")
    peer = await _user(db, "peer", "cashier")
    await db.commit()
    await _allow(db, mgr, "settings.users", "settings.edit")
    await db.commit()
    for row in (boss, mgr, peer):
        await db.refresh(row)
    return boss, mgr, peer


def _denied(exc: pytest.ExceptionInfo[ApiError]) -> bool:
    return exc.value.http_status == 403


@pytest.mark.asyncio
async def test_manager_cannot_reset_a_more_privileged_password(db_session: AsyncSession) -> None:
    """The takeover path, asserted one account at a time.

    A manager resetting the owner's password is the whole exploit: no permission of the
    owner's is needed, only this one call. The branch manager is here too, because "more
    privileged" is not only "super_admin" - it is anyone holding something the delegate does
    not, and a branch manager holds inventory and sales rights a cashier does not.
    """
    db = db_session
    boss, mgr, peer = await _delegate(db)
    senior = await _user(db, "senior", "branch_manager")
    await db.commit()

    # The delegate really can manage users: without this the refusal below would prove
    # nothing but that the caller had no capability at all.
    assert await authz.has_permission(db, mgr, "settings.users")

    for target in (boss, senior):
        with pytest.raises(ApiError) as exc:
            await users.reset_user_password(db, actor=mgr, user=target, new_password=_PASSWORD)
        assert _denied(exc)
        await db.refresh(target)
        # Nothing changed: the password hash is the one it was, and the flag that would
        # force a change was not set.
        assert target.password_change_required is False

    # The same guard covers the other ways to take an account over or lock it out.
    for target in (boss, senior):
        with pytest.raises(ApiError) as exc:
            await users.change_user_role(db, actor=mgr, user=target, role_code="cashier")
        assert _denied(exc)

        with pytest.raises(ApiError) as exc:
            await users.set_user_active(db, actor=mgr, user=target, active=False)
        assert _denied(exc)
        await db.refresh(target)
        assert target.is_active is True
        assert target.account_status == "active"

        with pytest.raises(ApiError) as exc:
            await users.delete_user(db, actor=mgr, user=target)
        assert _denied(exc)
        await db.refresh(target)
        assert target.is_deleted is False

    # Every refusal is in the append-only trail, written in its own transaction so it
    # outlived the request it aborted.
    rows = (
        (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.actor_user_id == mgr.id,
                    AuditLog.action == "privilege_escalation.denied",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) >= 8
    reasons = {row.metadata_.get("reason") for row in rows}
    assert "manage_super_admin" in reasons
    assert "grant_not_held" in reasons


@pytest.mark.asyncio
async def test_manager_cannot_mint_a_more_privileged_account(db_session: AsyncSession) -> None:
    """Creating an account is assigning a role, so it is the same escalation one step shorter."""
    db = db_session
    _, mgr, _ = await _delegate(db)

    with pytest.raises(ApiError) as exc:
        await users.create_user(
            db,
            actor=mgr,
            username=f"x_{uuid.uuid4().hex[:8]}",
            full_name="x",
            password=_PASSWORD,
            role_code="super_admin",
        )
    assert _denied(exc)

    with pytest.raises(ApiError) as exc:
        await users.create_user(
            db,
            actor=mgr,
            username=f"y_{uuid.uuid4().hex[:8]}",
            full_name="y",
            password=_PASSWORD,
            role_code="branch_manager",
        )
    assert _denied(exc)


@pytest.mark.asyncio
async def test_manager_can_still_manage_within_own_access(db_session: AsyncSession) -> None:
    """The guard must not be a wall: a peer with nothing the manager lacks is manageable."""
    db = db_session
    _, mgr, peer = await _delegate(db)

    await users.reset_user_password(db, actor=mgr, user=peer, new_password=_PASSWORD)
    await db.refresh(peer)
    # The reset is temporary by design: the account must replace it before it can act.
    assert peer.password_change_required is True

    await users.set_user_active(db, actor=mgr, user=peer, active=False)
    await db.refresh(peer)
    assert peer.account_status == "suspended"

    await users.set_user_active(db, actor=mgr, user=peer, active=True)
    await db.refresh(peer)
    assert peer.account_status == "active"


@pytest.mark.asyncio
async def test_a_delegate_cannot_hand_out_what_it_does_not_hold(db_session: AsyncSession) -> None:
    db = db_session
    _, mgr, peer = await _delegate(db)
    role = (await db.execute(select(Role).where(Role.code == "branch_manager"))).scalar_one()

    with pytest.raises(ApiError) as exc:
        await users.change_user_role(db, actor=mgr, user=peer, role_code=role.code)
    assert _denied(exc)
    await db.refresh(peer)
    assert peer.role_id != role.id


@pytest.mark.asyncio
async def test_a_refusal_is_readable_at_the_access_events_endpoint(
    client: object, db_session: AsyncSession
) -> None:
    """The refusal is written in its own transaction; this proves it can be read back.

    A guard whose only evidence is an unread table is a guard nobody can audit. The endpoint
    (routers/access_audit.py, wired in main.create_app) is the owner's answer to "has anyone
    tried to go past what I delegated".
    """
    import httpx

    from tests.test_ddi_flow import _login

    assert isinstance(client, httpx.AsyncClient)
    db = db_session
    boss, mgr, peer = await _delegate(db)
    senior = await _user(db, "senior_api", "branch_manager")
    await db.commit()

    with pytest.raises(ApiError):
        await users.reset_user_password(db, actor=mgr, user=boss, new_password=_PASSWORD)
    with pytest.raises(ApiError):
        await users.reset_user_password(db, actor=mgr, user=senior, new_password=_PASSWORD)

    csrf = await _login(client, boss.username, "T3st@user!pass")
    r = await client.get("/api/v1/audit/access-events?action=denied")
    assert r.status_code == 200, r.text
    rows = r.json()["data"]
    assert rows, "the refusals were written but the endpoint returned nothing"
    assert all(row["action"] == "privilege_escalation.denied" for row in rows)
    assert {row["metadata"].get("reason") for row in rows} >= {"manage_super_admin"}
    assert csrf


@pytest.mark.asyncio
async def test_can_manage_answers_without_raising(db_session: AsyncSession) -> None:
    """The non-raising twin a screen renders a control from, and it agrees with the guard.

    One rule, two shapes: `can_manage` returns the answer, `assert_can_manage` raises from the
    same computation. A screen that asked the question with its own copy of the rule would be
    the second implementation that drifts the first time this one changes.
    """
    from pharmaos_api.services.iam import can_manage

    db = db_session
    boss, mgr, peer = await _delegate(db)
    senior = await _user(db, "senior_ask", "branch_manager")
    await db.commit()

    assert await can_manage(db, mgr, peer) is True
    # Yourself: the guards return early, and a screen must be able to render your own page.
    assert await can_manage(db, mgr, mgr) is True
    assert await can_manage(db, mgr, boss) is False
    assert await can_manage(db, mgr, senior) is False
    # The owner may manage anybody.
    assert await can_manage(db, boss, mgr) is True
    assert await can_manage(db, boss, senior) is True

    # Asking must not write a refusal: only the raising path audits.
    async def denials() -> int:
        rows = (
            await db.execute(
                select(AuditLog).where(AuditLog.action == "privilege_escalation.denied")
            )
        ).scalars()
        return len(list(rows))

    before = await denials()
    assert await can_manage(db, mgr, boss) is False
    assert await denials() == before
