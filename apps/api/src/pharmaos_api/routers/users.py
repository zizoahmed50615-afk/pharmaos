"""User & role management endpoints (P1-M3).

Every endpoint requires the `settings.users` permission (super_admin per the
CLAUDE.md matrix). Mutations enforce CSRF. Responses use the unified envelope
and never leak the password hash or the raw encrypted phone.
"""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import user_permissions_service as ups
from pharmaos_api.services import users_admin_service as svc
from pharmaos_api.services.user_service import safe_get_user_phone

router = APIRouter(prefix="/api/v1/users", tags=["users"])

# Every route in this router is super_admin-only (settings.users).
_guard = Depends(require_permission("settings.users"))

_USERNAME = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")
_PASSWORD = Field(min_length=12, max_length=128)
_FULL_NAME = Field(min_length=1, max_length=255)


class CreateUserIn(BaseModel):
    username: str = _USERNAME
    full_name: str = _FULL_NAME
    password: str = _PASSWORD
    role_code: str = Field(min_length=1, max_length=50)
    phone: str | None = Field(default=None, max_length=32)
    # F-001: branches the user may work in (omitted = the single branch on a
    # one-branch install, otherwise none until assigned; super_admin is global).
    branch_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)


class SetBranchesIn(BaseModel):
    branch_ids: list[uuid.UUID] = Field(max_length=100)


class UpdateProfileIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    set_phone: bool = False


class ChangeRoleIn(BaseModel):
    role_code: str = Field(min_length=1, max_length=50)


class SetActiveIn(BaseModel):
    active: bool


class ResetPasswordIn(BaseModel):
    new_password: str = _PASSWORD


def _serialize(user: User, permissions: list[dict[str, str]] | None = None) -> dict[str, object]:
    """Safe public representation — decrypted phone for an authorized (super_admin) read.

    `permissions` is the EFFECTIVE set, computed by the same query the API authorises on
    (deps.effective_permission_codes): the role's grants plus anything granted to this person
    on top. The screen must never re-derive it from the role, because a set derived twice is a
    set that can disagree with itself.
    """
    return {
        "id": str(user.id),
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role.code if user.role is not None else None,
        "phone": safe_get_user_phone(user),
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat(),
        # NULL MEANS NEVER, and it is rendered as words by the screen rather than as an empty cell.
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "permissions": list(permissions or []),
    }


class UserData(BaseModel):
    """A user account as the admin screens read it.

    `phone` is the decrypted number for an authorized (super_admin) read and null otherwise,
    which is the one field on this surface whose VALUE depends on the caller. `role` is the
    role code, nullable because an account can exist with no role attached.
    """

    id: str
    username: str
    full_name: str
    role: str | None
    phone: str | None
    is_active: bool
    created_at: str
    #: When this person last started a session; null = never signed in (not "unknown").
    last_login_at: str | None = None
    #: The effective permission codes WITH their source: `{code, source}` where source is
    #: `role` or `grant`. A flat set can say what a person can do and not where it came from, and
    #: the screen has to mark an extra that duplicates a role grant - otherwise an extra that does
    #: nothing reads as an addition.
    permissions: list[dict[str, str]] = []


class UserPageMetaData(BaseModel):
    page: int
    total: int
    per_page: int


class UserBranchesData(BaseModel):
    """`branch_ids` is the member's branches; an empty list means none, not every one."""

    branch_ids: list[str]


class UserResetData(BaseModel):
    reset: bool


class UserDeletedData(BaseModel):
    deleted: bool


class UserOut(BaseModel):
    success: Literal[True]
    data: UserData


class UserListOut(BaseModel):
    """The page's meta is part of the answer, not decoration: a client that paginates needs
    `total`, and a response model without it would drop the key silently."""

    success: Literal[True]
    data: list[UserData]
    meta: UserPageMetaData


class UserBranchesOut(BaseModel):
    success: Literal[True]
    data: UserBranchesData


class UserResetOut(BaseModel):
    success: Literal[True]
    data: UserResetData


class UserDeletedOut(BaseModel):
    success: Literal[True]
    data: UserDeletedData


@router.get("", response_model=UserListOut)
async def list_users(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    q: str | None = Query(default=None, max_length=80, description="Substring of username or full name."),
    role: str | None = Query(default=None, max_length=50, description="Role code, exactly."),
    active: bool | None = Query(default=None, description="Account switch: on, off, or both."),
    sort: str = Query(default="created_at", max_length=30),
    direction: str = Query(default="desc", max_length=4),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    """One page of accounts, narrowed and ordered the way the screen asks.

    THE PARAMETERS ARE TYPED, so an unknown sort key or direction is refused by the framework with
    the list of what it accepts, rather than silently falling back to creation order - a list that
    ignores the order it was asked for looks like a broken sort, and nobody reports it because they
    assume they mis-clicked.

    `meta.total` counts the accounts matching the same filters, so "3 of 47" means 3 of the 47 that
    match, not 3 of every account on the device.
    """
    # NAMED, NOT JUST REFUSED. A `Literal` on the parameter makes the framework answer
    # E-VAL-001 "Validation failed." with only the field's location, so the person who asked for an
    # order they cannot have is told nothing about the orders that exist. The same rule as the role
    # refusal: a refusal names what would have worked.
    if sort not in svc.USER_SORTS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                f"Unknown sort: {sort!r}. Sort by one of: "
                f"{', '.join(sorted(svc.USER_SORTS))}."
            ),
        )
    if direction not in ("asc", "desc"):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Unknown direction: {direction!r}. Use 'asc' or 'desc'.",
        )
    users, total = await svc.list_users(
        session,
        skip=skip,
        limit=limit,
        q=q,
        role_code=role,
        active=active,
        sort=sort,
        direction=direction,
    )
    effective = await ups.effective_for_users(session, users)
    return success_envelope(
        [_serialize(u, effective.get(u.id, [])) for u in users],
        meta={"page": skip // limit + 1, "total": total, "per_page": limit},
    )


@router.post("", response_model=UserOut)
async def create_user(
    body: CreateUserIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await svc.create_user(
        session,
        actor=actor,
        username=body.username,
        full_name=body.full_name,
        password=body.password,
        role_code=body.role_code,
        phone=body.phone,
        branch_ids=body.branch_ids,
    )
    return success_envelope(_serialize(user))


@router.get("/{user_id}/branches", response_model=UserBranchesOut)
async def get_user_branches(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    user = await svc.get_user(session, user_id)
    ids = await svc.get_user_branch_ids(session, user.id)
    return success_envelope({"branch_ids": [str(b) for b in ids]})


@router.put("/{user_id}/branches", response_model=UserBranchesOut)
async def set_user_branches(
    user_id: uuid.UUID,
    body: SetBranchesIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await svc.get_user(session, user_id)
    ids = await svc.set_user_branches(session, actor=actor, user=user, branch_ids=body.branch_ids)
    return success_envelope({"branch_ids": [str(b) for b in ids]})


@router.get("/{user_id}", response_model=UserOut)
async def get_user(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    user = await svc.get_user(session, user_id)
    return success_envelope(_serialize(user))


@router.patch("/{user_id}", response_model=UserOut)
async def update_profile(
    user_id: uuid.UUID,
    body: UpdateProfileIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await svc.get_user(session, user_id)
    user = await svc.update_user_profile(
        session,
        actor=actor,
        user=user,
        full_name=body.full_name,
        phone=body.phone,
        set_phone=body.set_phone,
    )
    return success_envelope(_serialize(user))


@router.post("/{user_id}/role", response_model=UserOut)
async def change_role(
    user_id: uuid.UUID,
    body: ChangeRoleIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await svc.get_user(session, user_id)
    user = await svc.change_user_role(session, actor=actor, user=user, role_code=body.role_code)
    return success_envelope(_serialize(user))


@router.post("/{user_id}/active", response_model=UserOut)
async def set_active(
    user_id: uuid.UUID,
    body: SetActiveIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await svc.get_user(session, user_id)
    user = await svc.set_user_active(session, actor=actor, user=user, active=body.active)
    return success_envelope(_serialize(user))


@router.post("/{user_id}/reset-password", response_model=UserResetOut)
async def reset_password(
    user_id: uuid.UUID,
    body: ResetPasswordIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await svc.get_user(session, user_id)
    await svc.reset_user_password(session, actor=actor, user=user, new_password=body.new_password)
    return success_envelope({"reset": True})


@router.delete("/{user_id}", response_model=UserDeletedOut)
async def delete_user(
    user_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await svc.get_user(session, user_id)
    await svc.delete_user(session, actor=actor, user=user)
    return success_envelope({"deleted": True})


# ---------------------------------------------------------------- per-person permissions
# THE SECOND HALF OF THE PERSON-FIRST SCREEN. `GET` answers what this person can actually do and
# which of it is not their role; `POST` grants one more with a reason; `DELETE` takes one away and
# keeps the row. All three are gated on `settings.users`, the permission that already governs
# accounts, rather than a new code invented before anything needs it.


class UserPermissionsOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


class GrantPermissionIn(BaseModel):
    code: str = Field(min_length=3, max_length=100)
    reason: str = Field(min_length=1, max_length=500)
    expires_at: str | None = None


async def _target_user(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = (
        await session.execute(select(User).where(User.id == user_id, User.is_deleted.is_(False)))
    ).scalar_one_or_none()
    if user is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="User not found.")
    return user


@router.get("/{user_id}/permissions", response_model=UserPermissionsOut)
async def read_user_permissions(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    user = await _target_user(session, user_id)
    return success_envelope(await ups.effective_for_user(session, user))


@router.post("/{user_id}/permissions", response_model=UserPermissionsOut)
async def grant_user_permission(
    user_id: uuid.UUID,
    body: GrantPermissionIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await _target_user(session, user_id)
    expires = datetime.fromisoformat(body.expires_at) if body.expires_at else None
    return success_envelope(
        await ups.grant_extra(
            session, actor=actor, user=user, code=body.code, reason=body.reason, expires_at=expires
        )
    )


@router.delete("/{user_id}/permissions/{code}", response_model=UserPermissionsOut)
async def revoke_user_permission(
    user_id: uuid.UUID,
    code: str,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    user = await _target_user(session, user_id)
    return success_envelope(await ups.revoke_extra(session, actor=actor, user=user, code=code))
