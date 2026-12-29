"""Anti-escalation rules for delegated IAM administration.

A super_admin is unrestricted. Anyone else may only hand out what they hold, and may only
manage accounts whose access does not exceed their own. Every check runs BEFORE the caller
mutates anything, and a refusal writes its own audit row in its own transaction - the
refusal raises, the request's transaction rolls back, and the record has to outlive it.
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
    _live_grants,
    _role_codes,
    get_effective_permissions,
)


async def _is_super_admin(session: AsyncSession, user: User) -> bool:
    """Query the role: `user.role` may be unloaded after a commit (async lazy load)."""
    if user.role_id is None:
        return False
    code = await session.scalar(select(Role.code).where(Role.id == user.role_id))
    return code == SUPER_ADMIN_ROLE_CODE


async def _deny(session: AsyncSession, actor: User, detail: dict[str, object]) -> None:
    await audit_service.record_independent(
        AuditAction.PRIVILEGE_ESCALATION_DENIED,
        actor=actor,
        metadata=detail,
    )
    raise ApiError(ErrorCode.PERMISSION_DENIED, 403)


async def assert_can_grant(session: AsyncSession, actor: User, codes: Iterable[str]) -> None:
    """A delegate may only hand out permissions it holds itself."""
    if await _is_super_admin(session, actor):
        return
    held = {p.code for p in await get_effective_permissions(session, actor) if p.granted}
    excess = sorted(set(codes) - held)
    if excess:
        await _deny(session, actor, {"reason": "grant_not_held", "codes": excess})


async def assert_can_assign_role(session: AsyncSession, actor: User, role: Role) -> None:
    if await _is_super_admin(session, actor):
        return
    if role.code == SUPER_ADMIN_ROLE_CODE:
        await _deny(session, actor, {"reason": "assign_super_admin", "role": role.code})
    probe = User(role_id=role.id)
    await assert_can_grant(session, actor, await _role_codes(session, probe))


async def _manage_refusal(
    session: AsyncSession, actor: User, target: User
) -> dict[str, object] | None:
    """Why this actor may not manage this target, or None. THE rule; both names below call it.

    THIS IS THE TAKEOVER PATH. Resetting somebody's password is signing in as them: a
    manager who may reset a super_admin's password does not need any permission the
    super_admin holds, it only needs that one call. The same is true of changing their
    role, suspending them or deleting them.

    Target access is its POTENTIAL one - role plus live ALLOW grants - so an account that is
    suspended, or whose DENY rows currently hold it back, is not treated as powerless: the
    next thing an attacker does is re-enable it.
    """
    if actor.id == target.id or await _is_super_admin(session, actor):
        return None
    if await _is_super_admin(session, target):
        return {"reason": "manage_super_admin", "target": str(target.id)}
    grants = await _live_grants(session, target.id)
    potential = await _role_codes(session, target) | {
        code for code, grant in grants.items() if grant.effect == "allow"
    }
    held = {p.code for p in await get_effective_permissions(session, actor) if p.granted}
    excess = sorted(potential - held)
    if excess:
        return {"reason": "grant_not_held", "codes": excess}
    return None


async def can_manage(session: AsyncSession, actor: User, target: User) -> bool:
    """The same rule, as a question instead of a refusal.

    A SCREEN THAT RENDERS A CONTROL NEEDS THE ANSWER WITHOUT AN EXCEPTION, and a screen that
    answers it with its own copy of the rule is a second implementation that drifts the first
    time this one changes. This is the definition; assert_can_manage raises from it.
    """
    return await _manage_refusal(session, actor, target) is None


async def assert_can_manage(session: AsyncSession, actor: User, target: User) -> None:
    """Refuse to touch a more privileged account, and record the refusal.

    The check runs BEFORE the caller mutates anything; a refusal is audited in its own
    transaction so it outlives the request it aborted.
    """
    detail = await _manage_refusal(session, actor, target)
    if detail is not None:
        await _deny(session, actor, detail)


async def assert_can_set_branches(
    session: AsyncSession,
    actor: User,
    current: Iterable[uuid.UUID],
    wanted: Iterable[uuid.UUID],
) -> None:
    """A delegate may only add or remove branches it belongs to."""
    if await _is_super_admin(session, actor):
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
