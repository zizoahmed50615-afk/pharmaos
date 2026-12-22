"""Central authorization decisions for RBAC plus per-user grants and denies.

ONE DEFINITION. `deps.effective_permission_codes` asks this module, and every guard path asks
`deps`, so a permission cannot have two answers in one request.

    granted = (role permissions ∪ active ALLOW grants) − active DENY grants

A grant stops counting when it is revoked, soft-deleted or past its expiry; NULL expiry is no
expiry, which is a different fact from expired. A DENY wins over the role, because a deny that a
role can outvote is not a deny.

Adapted from the closed repository's `services/authorization_service.py`: the override table here
is `user_permission_grants` (reason, expiry and revocation already existed) with an `effect`
column added by 20261222100000, and `account_status` replaces the old is_active-only test.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Permission, RolePermission, User, UserPermissionGrant


@dataclass(frozen=True)
class PermissionAccess:
    code: str
    granted: bool
    source: str
    role_granted: bool = False
    effect: str | None = None
    expires_at: datetime | None = None
    risk_level: str = "low"
    requires_step_up: bool = False
    scope: str = "branch"


class AuthorizationService:
    """Session-bound facade used by application code for authorization."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def has_permission(self, user: User, permission_code: str) -> bool:
        return await has_permission(self.session, user, permission_code)

    async def has_any_permission(self, user: User, permission_codes: tuple[str, ...]) -> bool:
        return await has_any_permission(self.session, user, permission_codes)

    async def has_all_permissions(self, user: User, permission_codes: tuple[str, ...]) -> bool:
        return await has_all_permissions(self.session, user, permission_codes)

    async def get_effective_permissions(self, user: User) -> list[PermissionAccess]:
        return await get_effective_permissions(self.session, user)

    async def explain(self, user: User, permission_code: str) -> PermissionAccess:
        return await explain_authorization(self.session, user, permission_code)


def _now() -> datetime:
    return datetime.now(UTC)


def account_active(user: User) -> bool:
    """An account is usable only while it is not deleted, not deactivated and not suspended."""
    status = getattr(user, "account_status", "active")
    return bool(user.is_active) and not user.is_deleted and status == "active"


async def _catalog(session: AsyncSession) -> dict[str, Permission]:
    rows = await session.execute(
        select(Permission).where(Permission.is_deleted.is_(False)).order_by(Permission.code)
    )
    return {permission.code: permission for permission in rows.scalars()}


async def role_codes(session: AsyncSession, user: User) -> set[str]:
    """The codes the user's role confers, whether or not the account can use them."""
    if user.role_id is None:
        return set()
    rows = await session.execute(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(
            RolePermission.role_id == user.role_id,
            RolePermission.is_deleted.is_(False),
            Permission.is_deleted.is_(False),
        )
    )
    return set(rows.scalars())


async def active_grants(
    session: AsyncSession, user_id: uuid.UUID
) -> dict[str, UserPermissionGrant]:
    """Live grants by code: neither revoked, nor deleted, nor expired."""
    rows = await session.execute(
        select(UserPermissionGrant, Permission.code)
        .join(Permission, Permission.id == UserPermissionGrant.permission_id)
        .where(
            UserPermissionGrant.user_id == user_id,
            UserPermissionGrant.is_deleted.is_(False),
            UserPermissionGrant.revoked_at.is_(None),
            Permission.is_deleted.is_(False),
            or_(
                UserPermissionGrant.expires_at.is_(None),
                UserPermissionGrant.expires_at > func.now(),
            ),
        )
    )
    return {code: grant for grant, code in rows}


async def get_effective_permissions(session: AsyncSession, user: User) -> list[PermissionAccess]:
    """The complete catalog with the effective source for each code."""
    catalog = await _catalog(session)
    from_role = await role_codes(session, user)
    grants = await active_grants(session, user.id)
    usable = account_active(user)
    result: list[PermissionAccess] = []
    for code, permission in catalog.items():
        grant = grants.get(code)
        role_granted = code in from_role
        if grant is not None:
            effect = getattr(grant, "effect", "allow")
            granted = usable and effect == "allow"
            source = "user_allow" if effect == "allow" else "user_deny"
            expires_at = grant.expires_at
        else:
            granted = usable and role_granted
            source = "role" if granted else "none"
            effect = None
            expires_at = None
        result.append(
            PermissionAccess(
                code=code,
                granted=granted,
                source=source,
                role_granted=role_granted,
                effect=effect,
                expires_at=expires_at,
                risk_level=getattr(permission, "risk_level", "low"),
                requires_step_up=bool(getattr(permission, "requires_step_up", False)),
                scope=getattr(permission, "scope", "branch"),
            )
        )
    return result


async def effective_permission_codes(session: AsyncSession, user: User) -> list[str]:
    """The codes this user can exercise, sorted - the shape `deps` already returns."""
    return sorted(item.code for item in await get_effective_permissions(session, user) if item.granted)


async def has_permission(session: AsyncSession, user: User, permission_code: str) -> bool:
    if not account_active(user):
        return False
    catalog = await _catalog(session)
    if permission_code not in catalog:
        return False
    grant = (await active_grants(session, user.id)).get(permission_code)
    if grant is not None:
        return getattr(grant, "effect", "allow") == "allow"
    return permission_code in await role_codes(session, user)


async def has_any_permission(
    session: AsyncSession, user: User, permission_codes: tuple[str, ...]
) -> bool:
    effective = set(await effective_permission_codes(session, user))
    return bool(effective.intersection(permission_codes))


async def has_all_permissions(
    session: AsyncSession, user: User, permission_codes: tuple[str, ...]
) -> bool:
    effective = set(await effective_permission_codes(session, user))
    return set(permission_codes).issubset(effective)


async def explain_authorization(
    session: AsyncSession, user: User, permission_code: str
) -> PermissionAccess:
    """WHY a code is granted or not: the role, an allow, a deny, or nothing at all."""
    for item in await get_effective_permissions(session, user):
        if item.code == permission_code:
            return item
    return PermissionAccess(code=permission_code, granted=False, source="unknown")
