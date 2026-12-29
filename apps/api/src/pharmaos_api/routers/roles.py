"""Custom role & permission administration (F-13a).

The permission CATALOGUE and the six built-in roles still come from
`packages/shared/src/permissions.ts` — this router never edits those. It manages
custom roles on top of the catalogue, which the shared matrix already allows
(`is_system = FALSE`; the seeder does not touch them).

Every route requires `settings.roles` (F-05), its own code rather than
`settings.users`: shaping the matrix and handing out accounts are two trusts, and
a pharmacy may want a role that can create users without being able to invent a
role that can do everything. The service layer adds the two rules the code alone
cannot express: nobody grants a permission they do not hold, and nobody edits
their own role's grants.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import roles_admin_service as svc

router = APIRouter(prefix="/api/v1", tags=["roles"])

_guard = Depends(require_permission("settings.roles"))


class CreateRoleIn(BaseModel):
    code: str = Field(min_length=3, max_length=50, pattern=r"^[a-z][a-z0-9_]{2,49}$")
    name_ar: str = Field(min_length=1, max_length=80)
    permissions: list[str] = Field(default_factory=list, max_length=200)


class SetPermissionsIn(BaseModel):
    # The full set, not a delta: "exactly these" is the only thing a person can
    # read back and confirm.
    permissions: list[str] = Field(default_factory=list, max_length=200)


class RenameRoleIn(BaseModel):
    name_ar: str = Field(min_length=1, max_length=80)


class PermissionCodeData(BaseModel):
    """One permission code from the seeded catalogue. The code IS the identifier - there is no
    label here because the screen translates it, which is the same bilingual-neutral rule the
    rest of the API follows."""

    code: str


class PermissionCodeListOut(BaseModel):
    success: Literal[True]
    data: list[PermissionCodeData]


@router.get("/permissions", response_model=PermissionCodeListOut)
async def list_permissions(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    return success_envelope(await svc.list_permissions(session))


class RoleData(BaseModel):
    """A role with its grants and how many active users hold it.

    `is_system` marks the roles the product ships: they can be renamed in display but not
    deleted, because audit rows and tokens already name their code.
    """

    id: str
    code: str
    name_ar: str | None
    is_system: bool
    permissions: list[str]
    user_count: int
    holders: list[str]


class RolePermissionsData(RoleData):
    """The full role document plus what this call changed.

    `added` and `removed` are the audit-worthy part: the full set is the state, the diff is
    the decision. They are additions to the same document, not a different shape of it.
    """

    added: list[str]
    removed: list[str]


class RoleRenamedData(BaseModel):
    id: str
    code: str
    name_ar: str | None


class RoleDeletedData(BaseModel):
    id: str
    code: str
    deleted: bool


class RoleListOut(BaseModel):
    success: Literal[True]
    data: list[RoleData]


class RoleCreatedOut(BaseModel):
    success: Literal[True]
    data: RoleData


class RolePermissionsOut(BaseModel):
    success: Literal[True]
    data: RolePermissionsData


class RoleRenamedOut(BaseModel):
    success: Literal[True]
    data: RoleRenamedData


class RoleDeletedOut(BaseModel):
    success: Literal[True]
    data: RoleDeletedData


@router.get("/roles", response_model=RoleListOut)
async def list_roles(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    return success_envelope(await svc.list_roles(session))


@router.post("/roles", response_model=RoleCreatedOut)
async def create_role(
    body: CreateRoleIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    created = await svc.create_role(
        session,
        actor=actor,
        code=body.code,
        name_ar=body.name_ar,
        permission_codes=body.permissions,
    )
    return success_envelope(created)


@router.put("/roles/{role_id}/permissions", response_model=RolePermissionsOut)
async def set_role_permissions(
    role_id: uuid.UUID,
    body: SetPermissionsIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    updated = await svc.set_role_permissions(
        session, actor=actor, role_id=role_id, permission_codes=body.permissions
    )
    return success_envelope(updated)


@router.delete("/roles/{role_id}", response_model=RoleDeletedOut)
async def delete_role(
    role_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(await svc.delete_role(session, actor=actor, role_id=role_id))


@router.patch("/roles/{role_id}", response_model=RoleRenamedOut)
async def rename_role(
    role_id: uuid.UUID,
    body: RenameRoleIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    enforce_csrf(request)
    renamed = await svc.rename_role(session, actor=actor, role_id=role_id, name_ar=body.name_ar)
    return success_envelope(renamed)
