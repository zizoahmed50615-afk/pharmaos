"""Permissions granted to ONE PERSON on top of their role.

The roles screen is person-first: pick a person, read what they can actually do, then add what
they need. The first half is `deps.effective_permission_codes` - the same query the API
authorises on, so the screen cannot promise something the API will refuse. The second half is
this module: the grants that are not the role's.

WHY THE SET CARRIES ITS SOURCE RATHER THAN BEING A FLAT LIST. The screen has to mark a
permission the role already gives, because an extra that duplicates a role grant does nothing
and would read as an addition. A flat set can say what a person can do and not where it came
from, so the screen would have to guess - and the guess is wrong exactly when the role changes.
Each entry is `{code, source}` with source `role` or `grant`, and a code the role grants AND an
extra grants appears ONCE, as `role`: the role is the reason they would still have it if the
grant were revoked, and marking it as a grant would tell a manager that taking the grant away
would remove something it would not.

Two rules the table enforces and this module repeats, because a database constraint a caller
never sees produces a 500 instead of a sentence:

* a reason is required - a widening of authority that cannot say why it exists is a widening
  nobody can defend in an audit;
* one live grant per (user, permission) - revoking and re-granting is two rows, both kept.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.deps import effective_permission_codes
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Permission, RolePermission, User, UserPermissionGrant
from pharmaos_api.services import audit_service


def _live() -> Any:
    """The predicate that makes a grant count: not revoked, not deleted, not expired."""
    return (
        UserPermissionGrant.revoked_at.is_(None),
        UserPermissionGrant.is_deleted.is_(False),
        or_(
            UserPermissionGrant.expires_at.is_(None),
            UserPermissionGrant.expires_at > func.now(),
        ),
    )


async def _role_codes(session: AsyncSession, user: User) -> set[str]:
    if user.role_id is None:
        return set()
    rows = (
        (
            await session.execute(
                select(Permission.code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    RolePermission.role_id == user.role_id,
                    RolePermission.is_deleted.is_(False),
                    Permission.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    return set(rows)


async def extra_grants(session: AsyncSession, user: User) -> list[dict[str, object]]:
    """This person's live grants, with the reason and the expiry a screen has to show."""
    stmt = (
        select(
            Permission.code,
            UserPermissionGrant.reason,
            UserPermissionGrant.expires_at,
            UserPermissionGrant.created_at,
            UserPermissionGrant.created_by,
        )
        .join(UserPermissionGrant, UserPermissionGrant.permission_id == Permission.id)
        .where(UserPermissionGrant.user_id == user.id, *_live(), Permission.is_deleted.is_(False))
        .order_by(Permission.code)
    )
    rows = (await session.execute(stmt)).all()
    return [
        {
            "code": row.code,
            "reason": row.reason,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "granted_at": row.created_at.isoformat(),
            "granted_by": str(row.created_by) if row.created_by else None,
        }
        for row in rows
    ]


def _with_source(role_codes: set[str], extra_codes: set[str]) -> list[dict[str, str]]:
    """The union, once per code, with the role winning a code both halves grant."""
    return [
        {"code": code, "source": "role" if code in role_codes else "grant"}
        for code in sorted(role_codes | extra_codes)
    ]


async def effective_for_user(session: AsyncSession, user: User) -> dict[str, object]:
    """What this person can do, where each permission came from, and which ones are extras."""
    extras = await extra_grants(session, user)
    role_codes = await _role_codes(session, user)
    # The authorisation path is still the single definition of "can do"; this reads it rather
    # than re-deriving the union, so the screen and the guard cannot disagree.
    codes = set(await effective_permission_codes(session, user))
    return {
        "user_id": str(user.id),
        "permissions": _with_source(role_codes, codes - role_codes),
        "extras": extras,
    }


async def effective_for_users(
    session: AsyncSession, users: list[User]
) -> dict[uuid.UUID, list[dict[str, str]]]:
    """The same answer for a page of people, in two queries rather than two per row.

    A list that resolves once per row gets slower with every account, and the users screen is a
    page of accounts.
    """
    if not users:
        return {}
    ids = [user.id for user in users]
    role_codes: dict[uuid.UUID, set[str]] = {uid: set() for uid in ids}
    extra_codes: dict[uuid.UUID, set[str]] = {uid: set() for uid in ids}

    role_rows = (
        await session.execute(
            select(User.id, Permission.code)
            .join(RolePermission, RolePermission.role_id == User.role_id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                User.id.in_(ids),
                RolePermission.is_deleted.is_(False),
                Permission.is_deleted.is_(False),
            )
        )
    ).all()
    for user_id, code in role_rows:
        role_codes[user_id].add(code)

    extra_rows = (
        await session.execute(
            select(UserPermissionGrant.user_id, Permission.code)
            .join(Permission, Permission.id == UserPermissionGrant.permission_id)
            .where(UserPermissionGrant.user_id.in_(ids), *_live(), Permission.is_deleted.is_(False))
        )
    ).all()
    for user_id, code in extra_rows:
        extra_codes[user_id].add(code)

    return {uid: _with_source(role_codes[uid], extra_codes[uid] - role_codes[uid]) for uid in ids}


async def grant_extra(
    session: AsyncSession,
    *,
    actor: User,
    user: User,
    code: str,
    reason: str,
    expires_at: datetime | None = None,
) -> dict[str, object]:
    """Grant one permission to one person, with the reason that makes it answerable."""
    if not reason.strip():
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A permission granted to one person needs a reason.",
        )
    permission = (
        await session.execute(
            select(Permission).where(Permission.code == code, Permission.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if permission is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message=f"Unknown permission code: {code}")
    already = (
        await session.execute(
            select(UserPermissionGrant.id).where(
                UserPermissionGrant.user_id == user.id,
                UserPermissionGrant.permission_id == permission.id,
                *_live(),
            )
        )
    ).scalar_one_or_none()
    if already is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="This person already holds that permission as an extra.",
        )
    row = UserPermissionGrant(
        user_id=user.id,
        permission_id=permission.id,
        reason=reason.strip(),
        expires_at=expires_at,
        created_by=actor.id,
        updated_by=actor.id,
    )
    session.add(row)
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.USER_PERMISSION_GRANTED,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        metadata={"code": code, "reason": reason.strip(), "expires_at": row.expires_at},
    )
    await session.flush()
    return await effective_for_user(session, user)


async def revoke_extra(
    session: AsyncSession, *, actor: User, user: User, code: str
) -> dict[str, object]:
    """Take one permission away. The row stays: a permission that was removed is history."""
    row = (
        (
            await session.execute(
                select(UserPermissionGrant)
                .join(Permission, Permission.id == UserPermissionGrant.permission_id)
                .where(
                    UserPermissionGrant.user_id == user.id,
                    Permission.code == code,
                    *_live(),
                )
            )
        )
        .scalars()
        .first()
    )
    if row is None:
        raise ApiError(
            ErrorCode.NOT_FOUND,
            404,
            message="This person does not hold that permission as an extra.",
        )
    row.revoked_at = func.now()
    row.revoked_by = actor.id
    row.updated_by = actor.id
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.USER_PERMISSION_REVOKED,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        metadata={"code": code, "reason": row.reason},
    )
    await session.flush()
    return await effective_for_user(session, user)
