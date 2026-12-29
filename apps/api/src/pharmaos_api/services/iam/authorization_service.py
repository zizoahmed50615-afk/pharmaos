"""Central authorization decisions: role grants plus per-person ALLOW/DENY grants.

Every path that asks "may this person do X" answers here, so one permission cannot have
two answers in two places. The rule is the one the pre-rewrite tree wrote down and this
one now implements:

    (role permissions  ∪  live ALLOW grants)  −  live DENY grants

A live grant is not revoked, not soft-deleted, and not past its expiry. NULL expiry is no
expiry - a different fact from expired - and both stay in the table as history.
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
    """One permission, and where the answer came from."""

    code: str
    granted: bool
    #: role | user_allow | user_deny | none | unknown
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


def account_is_active(user: User) -> bool:
    """The account may act at all: not deleted, switched on, and in the 'active' state.

    `account_status` is read through a fallback because a User just added to a session has
    not been refreshed and its server default has not been read back yet; treating that
    moment as 'active' matches what the database will store, and refusing there would make
    a brand-new account unable to do anything until it was re-read.
    """
    status = user.account_status or "active"
    return bool(user.is_active) and status == "active" and not user.is_deleted


async def _catalog(session: AsyncSession) -> dict[str, Permission]:
    rows = await session.execute(
        select(Permission).where(Permission.is_deleted.is_(False)).order_by(Permission.code)
    )
    return {permission.code: permission for permission in rows.scalars()}


async def _role_codes(session: AsyncSession, user: User) -> set[str]:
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


async def _live_grants(session: AsyncSession, user_id: uuid.UUID) -> dict[str, UserPermissionGrant]:
    """This person's live grants, keyed by permission code. Expiry is decided by the clock."""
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
    """The complete catalog with the effective answer and its source for each code."""
    catalog = await _catalog(session)
    role_codes = await _role_codes(session, user)
    grants = await _live_grants(session, user.id)
    active = account_is_active(user)
    result: list[PermissionAccess] = []
    for code, permission in catalog.items():
        grant = grants.get(code)
        in_role = code in role_codes
        if grant is not None:
            granted = active and grant.effect == "allow"
            source = "user_allow" if grant.effect == "allow" else "user_deny"
            effect: str | None = grant.effect
            expires_at = grant.expires_at
        else:
            granted = active and in_role
            source = "role" if granted else "none"
            effect = None
            expires_at = None
        result.append(
            PermissionAccess(
                code=code,
                granted=granted,
                source=source,
                role_granted=in_role,
                effect=effect,
                expires_at=expires_at,
                risk_level=permission.risk_level,
                requires_step_up=permission.requires_step_up,
                scope=permission.scope,
            )
        )
    return result


async def has_permission(session: AsyncSession, user: User, permission_code: str) -> bool:
    if not account_is_active(user):
        return False
    catalog = await _catalog(session)
    if permission_code not in catalog:
        return False
    grant = (await _live_grants(session, user.id)).get(permission_code)
    if grant is not None:
        return grant.effect == "allow"
    return permission_code in await _role_codes(session, user)


async def has_any_permission(
    session: AsyncSession, user: User, permission_codes: tuple[str, ...]
) -> bool:
    effective = {
        item.code for item in await get_effective_permissions(session, user) if item.granted
    }
    return bool(effective.intersection(permission_codes))


async def has_all_permissions(
    session: AsyncSession, user: User, permission_codes: tuple[str, ...]
) -> bool:
    effective = {
        item.code for item in await get_effective_permissions(session, user) if item.granted
    }
    return set(permission_codes).issubset(effective)


async def explain_authorization(
    session: AsyncSession, user: User, permission_code: str
) -> PermissionAccess:
    for item in await get_effective_permissions(session, user):
        if item.code == permission_code:
            return item
    return PermissionAccess(code=permission_code, granted=False, source="unknown")
