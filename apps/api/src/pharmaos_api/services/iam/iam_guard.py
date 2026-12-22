"""Anti-escalation rules for delegated IAM administration.

A super_admin is unrestricted. Anyone else may only hand out what they hold, may only manage
accounts whose access does not exceed their own, and may only add or remove branches they belong
to. Every check runs BEFORE the caller mutates anything: a refusal commits its audit row.

Adapted from the closed repository's `services/iam_guard.py`. Two changes: the effective set comes
from `authorization_service` (so a DENY counts as not holding), and the audit action is recorded
through this tree's `audit_service.record`, which writes inside the caller's transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.branch_access import SUPER_ADMIN_ROLE_CODE
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Role, User, UserBranch
from pharmaos_api.services import audit_service
from pharmaos_api.services.iam.authorization_service import (
    active_grants,
    effective_permission_codes,
    role_codes,
)


async def is_super_admin(session: AsyncSession, user: User) -> bool:
    """Query the role: `user.role` may be unloaded after a commit (async lazy load)."""
    if user.role_id is None:
        return False
    code = await session.scalar(select(Role.code).where(Role.id == user.role_id))
    return code == SUPER_ADMIN_ROLE_CODE


async def _deny(session: AsyncSession, actor: User, detail: dict[str, object]) -> None:
    await audit_service.record(
        session,
        AuditAction.PRIVILEGE_ESCALATION_DENIED,
        actor=actor,
        entity_type="user",
        entity_id=actor.id,
        metadata=detail,
    )
    await session.commit()
    raise ApiError(ErrorCode.PERMISSION_DENIED, 403)


async def assert_can_grant(session: AsyncSession, actor: User, codes: Iterable[str]) -> None:
    """Nobody hands out a permission they do not hold."""
    if await is_super_admin(session, actor):
        return
    held = set(await effective_permission_codes(session, actor))
    excess = sorted(set(codes) - held)
    if excess:
        await _deny(session, actor, {"reason": "grant_not_held", "codes": excess})


async def assert_can_assign_role(session: AsyncSession, actor: User, role: Role) -> None:
    """A role's whole grant set must be inside the actor's own."""
    if await is_super_admin(session, actor):
        return
    if role.code == SUPER_ADMIN_ROLE_CODE:
        await _deny(session, actor, {"reason": "assign_super_admin"})
    probe = User(role_id=role.id)
    await assert_can_grant(session, actor, await role_codes(session, probe))


async def assert_can_manage(session: AsyncSession, actor: User, target: User) -> None:
    """Refuse to touch a more privileged account (a password reset is a takeover).

    Target access is its POTENTIAL one - role plus ALLOW grants - so a suspended or partly denied
    account is not treated as powerless.
    """
    if actor.id == target.id or await is_super_admin(session, actor):
        return
    if await is_super_admin(session, target):
        await _deny(session, actor, {"reason": "manage_super_admin", "target": str(target.id)})
    grants = await active_grants(session, target.id)
    potential = await role_codes(session, target) | {
        code for code, row in grants.items() if getattr(row, "effect", "allow") == "allow"
    }
    await assert_can_grant(session, actor, potential)


async def assert_can_set_branches(
    session: AsyncSession,
    actor: User,
    current: Iterable[uuid.UUID],
    wanted: Iterable[uuid.UUID],
) -> None:
    """A delegate may only add or remove branches they belong to."""
    if await is_super_admin(session, actor):
        return
    rows = await session.execute(
        select(UserBranch.branch_id).where(
            UserBranch.user_id == actor.id, UserBranch.is_deleted.is_(False)
        )
    )
    allowed = set(rows.scalars())
    outside = (set(current) ^ set(wanted)) - allowed
    if outside:
        await _deny(
            session,
            actor,
            {"reason": "branch_not_held", "branches": sorted(str(b) for b in outside)},
        )
