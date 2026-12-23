"""The access trail: who was refused, and who changed authority.

GET /api/v1/audit/access-events — one page of access-management events.

WHY THIS EXISTS. services/iam/iam_guard refuses an escalation and writes the refusal to the
append-only trail in its own transaction, so the attempt survives the request that it
aborted. A record nobody can read is not a control: this is the read. The owner sees who
tried to widen authority, what they asked for, and which rule stopped it.

`reports.audit` is the permission the product already defines for the audit report. A branch
manager reads their own branches' events; a denial recorded with no branch (a device-level
account event) is visible to the owner only, because a branch cannot say which branch it
belongs to and guessing would leak another branch's usernames.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.branch_access import accessible_branch_ids
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import AuditLog, User

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])

#: Every action that answers "who changed authority, or tried to".
_ACCESS_ACTIONS = (
    AuditAction.PRIVILEGE_ESCALATION_DENIED,
    AuditAction.AUTHZ_DENIED,
    AuditAction.USER_CREATED,
    AuditAction.USER_ROLE_CHANGED,
    AuditAction.USER_DEACTIVATED,
    AuditAction.USER_PASSWORD_RESET,
    AuditAction.USER_BRANCHES_CHANGED,
    AuditAction.ROLE_CREATED,
    AuditAction.ROLE_PERMISSIONS_CHANGED,
    AuditAction.ROLE_RENAMED,
    AuditAction.ROLE_DELETED,
)

_guard = Depends(require_permission("reports.audit"))


class AccessEventOut(BaseModel):
    """One access-management event, as the trail reports it.

    Declared rather than left as dict[str, object]: a screen that needs a field nothing sends
    fails silently, and a route typed as a plain dict has no contract to check it against.
    """

    id: str
    action: str
    actor_user_id: str | None
    actor_username: str | None
    entity_type: str | None
    entity_id: str | None
    metadata: dict[str, object] | None
    created_at: str


class AccessEventsOut(BaseModel):
    """The ApiResponse envelope for /audit/access-events, typed so OpenAPI describes it."""

    success: Literal[True]
    data: list[AccessEventOut]


@router.get("/access-events", response_model=AccessEventsOut)
async def access_events(
    limit: int = Query(default=100, ge=1, le=500),
    action: Literal["all", "denied"] = Query(default="all"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    """One page of access events, newest first.

    `action=denied` narrows to the refusals, which is the question an owner asks after a
    delegated administrator has been given a capability: has anyone tried to go past it.
    """
    stmt = select(AuditLog).where(AuditLog.action.in_(_ACCESS_ACTIONS))
    if action == "denied":
        stmt = stmt.where(AuditLog.action == AuditAction.PRIVILEGE_ESCALATION_DENIED)
    allowed = await accessible_branch_ids(session, current_user)
    if allowed is not None:
        stmt = stmt.where(AuditLog.branch_id.in_(allowed))
    rows = (
        await session.execute(
            stmt.order_by(desc(AuditLog.created_at), desc(AuditLog.id)).limit(limit)
        )
    ).scalars()
    return success_envelope(
        [
            {
                "id": str(row.id),
                "action": row.action,
                "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
                "actor_username": row.actor_username,
                "entity_type": row.entity_type,
                "entity_id": str(row.entity_id) if row.entity_id else None,
                "metadata": row.metadata_,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    )
