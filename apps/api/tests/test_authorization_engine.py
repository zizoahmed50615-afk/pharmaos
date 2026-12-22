"""Acceptance tests for the central authorization decision.

The rule under test, in the product's words: a person can do what their role grants, plus
what was granted to them personally, minus what was denied to them personally. A grant that
is expired, revoked or soft-deleted counts for nothing, and an account that is not active
counts for nothing at all.

Every row here is written directly into user_permission_grants. The old tree exercised the
same rule through an `update_overrides` service; this tree has no such service - the grant
rows are written by the IAM screens and read by the authorization service - so the test
writes the rows the database actually holds and asks the reader for its answer.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.deps import effective_permission_codes
from pharmaos_api.models import Permission, Role, User, UserPermissionGrant
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services.iam import authorization_service as authz


async def _role(db: AsyncSession, code: str) -> Role:
    return (await db.execute(select(Role).where(Role.code == code))).scalar_one()


async def _permission(db: AsyncSession, code: str) -> Permission:
    return (await db.execute(select(Permission).where(Permission.code == code))).scalar_one()


async def _user(db: AsyncSession, name: str, role_code: str, **extra: object) -> User:
    role = await _role(db, role_code)
    user = User(
        username=f"{name}_{uuid.uuid4().hex[:8]}",
        full_name=name,
        password_hash=hash_password("T3st@user!pass"),
        role_id=role.id,
        **extra,
    )
    db.add(user)
    await db.flush()
    return user


async def _grant(
    db: AsyncSession,
    user: User,
    code: str,
    effect: str,
    *,
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
    revoked_by: uuid.UUID | None = None,
    is_deleted: bool = False,
    reason: str = "IAM acceptance test",
) -> UserPermissionGrant:
    permission = await _permission(db, code)
    row = UserPermissionGrant(
        user_id=user.id,
        permission_id=permission.id,
        reason=reason,
        effect=effect,
        expires_at=expires_at,
        revoked_at=revoked_at,
        revoked_by=revoked_by,
        is_deleted=is_deleted,
    )
    db.add(row)
    await db.flush()
    return row


async def test_role_grant_is_the_baseline(db_session: AsyncSession) -> None:
    cashier = await _user(db_session, "cashier", "cashier")
    await db_session.commit()

    assert await authz.has_permission(db_session, cashier, "sales.create")
    assert not await authz.has_permission(db_session, cashier, "settings.users")
    # An unknown code is refused rather than treated as harmless or as granted.
    assert not await authz.has_permission(db_session, cashier, "no.such.permission")


async def test_allow_adds_and_deny_subtracts(db_session: AsyncSession) -> None:
    cashier = await _user(db_session, "cashier2", "cashier")
    await db_session.commit()

    await _grant(db_session, cashier, "settings.edit", "allow")
    await _grant(db_session, cashier, "sales.create", "deny")
    await db_session.commit()

    assert await authz.has_permission(db_session, cashier, "settings.edit")
    # The DENY is the whole point: the role grants sales.create, and one person loses it.
    assert not await authz.has_permission(db_session, cashier, "sales.create")

    added = await authz.explain_authorization(db_session, cashier, "settings.edit")
    assert added.granted and added.source == "user_allow" and added.effect == "allow"
    assert added.role_granted is False

    removed = await authz.explain_authorization(db_session, cashier, "sales.create")
    assert not removed.granted and removed.source == "user_deny" and removed.effect == "deny"
    # It is still a role grant: the screen has to be able to say "your role gives this, a
    # decision took it away" rather than claiming the role never had it.
    assert removed.role_granted is True

    inherited = await authz.explain_authorization(db_session, cashier, "inventory.count")
    assert inherited.granted and inherited.source == "role" and inherited.effect is None


async def test_expired_revoked_and_deleted_grants_count_for_nothing(
    db_session: AsyncSession,
) -> None:
    cashier = await _user(db_session, "cashier3", "cashier")
    await db_session.commit()
    now = datetime.now(UTC)

    await _grant(
        db_session, cashier, "settings.edit", "allow", expires_at=now - timedelta(minutes=1)
    )
    await _grant(
        db_session,
        cashier,
        "settings.backup",
        "allow",
        revoked_at=now,
        revoked_by=cashier.id,
    )
    await _grant(db_session, cashier, "catalog.import", "allow", is_deleted=True)
    # A live one with no expiry, to prove the filter is not simply refusing everything.
    await _grant(db_session, cashier, "inventory.adjust", "allow")
    await db_session.commit()

    assert not await authz.has_permission(db_session, cashier, "settings.edit")
    assert not await authz.has_permission(db_session, cashier, "settings.backup")
    assert not await authz.has_permission(db_session, cashier, "catalog.import")
    assert await authz.has_permission(db_session, cashier, "inventory.adjust")


async def test_a_deny_that_expired_stops_subtracting(db_session: AsyncSession) -> None:
    cashier = await _user(db_session, "cashier4", "cashier")
    await db_session.commit()
    await _grant(
        db_session,
        cashier,
        "sales.create",
        "deny",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    await db_session.commit()

    assert await authz.has_permission(db_session, cashier, "sales.create")


async def test_an_account_that_is_not_active_holds_nothing(db_session: AsyncSession) -> None:
    suspended = await _user(db_session, "suspended", "cashier", account_status="suspended")
    await db_session.commit()
    await _grant(db_session, suspended, "settings.edit", "allow")
    await db_session.commit()

    assert not await authz.has_permission(db_session, suspended, "sales.create")
    assert not await authz.has_permission(db_session, suspended, "settings.edit")
    assert await authz.has_any_permission(db_session, suspended, ("sales.create",)) is False
    assert await effective_permission_codes(db_session, suspended) == []


async def test_the_guard_and_the_service_answer_the_same_thing(db_session: AsyncSession) -> None:
    """deps.effective_permission_codes is the API-facing name for this decision.

    Two definitions is how a grant widens one path and not the other; this asserts there is
    one, and that the DENY reaches the API's own answer rather than only the service's.
    """
    cashier = await _user(db_session, "cashier5", "cashier")
    await db_session.commit()
    await _grant(db_session, cashier, "settings.edit", "allow")
    await _grant(db_session, cashier, "sales.create", "deny")
    await db_session.commit()

    from_guard = set(await effective_permission_codes(db_session, cashier))
    from_service = {
        item.code
        for item in await authz.get_effective_permissions(db_session, cashier)
        if item.granted
    }
    assert from_guard == from_service
    assert "settings.edit" in from_guard
    assert "sales.create" not in from_guard

    assert await authz.has_all_permissions(
        db_session, cashier, ("inventory.count", "settings.edit")
    )
    assert not await authz.has_all_permissions(
        db_session, cashier, ("inventory.count", "sales.create")
    )
