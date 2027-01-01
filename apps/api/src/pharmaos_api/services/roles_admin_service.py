"""Custom roles and their grants (F-13a).

`packages/shared/src/permissions.ts` stays the source of truth for the permission
CODES and for what the six built-in roles may do — the seeder rewrites those rows
on every migration, so an edit to a system role would silently disappear. What
this service adds is the other half that file already allows: custom roles, on
top of the catalogue, owned by the pharmacy (`is_system = FALSE`, which the seeder never touches).
 Two rules shape the API:

* a system role's grants are refused, not accepted-and-overwritten later;
* a grant change takes effect on the caller's NEXT request. Permissions are read
  from the database on every guarded request (deps.require_permission), never
  carried in the token, so there is nothing to invalidate and nothing to wait
  for — the test for that is the point of the feature, not a detail.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Permission, Role, RolePermission, User
from pharmaos_api.services import audit_service

# A custom role code is typed once and then lives in audit rows and tokens, so it
# is held to the same shape as the built-in codes: lowercase, underscored.
_CODE = re.compile(r"^[a-z][a-z0-9_]{2,49}$")

#: The role codes the WEB CLIENT can resolve. `packages/shared/src/permissions.ts` is the source of
#: truth (`ALL_ROLES`); this is the same six, repeated here because the API cannot import a
#: THE RESOLVED-CODE GUARD IS GONE, AND IT WENT IN THE COMMIT THAT EXPIRED IT.
#:
#: It existed because the client gated on a static table keyed by the role's code, so a custom code
#: answered "no" to every check while the API, which gates on role_permissions rows, allowed the
#: calls:
#: a silent divergence, and the API refused the code unless the caller acknowledged it. The client
#: now
#: gates on the EFFECTIVE PERMISSION SET the server returns (deps.effective_permission_codes,
#: carried on
#: login and /auth/me, installed by setEffectivePermissions), so a custom code works and the warning
#: became a false statement. A guard whose premise expires must be removed in the commit that
#: expires it,
#: or it becomes a lie the next person trusts.
#:
#: The format check stays: a code is still lowercase letters, digits and underscores, because it is
#: an
#: identifier and not prose.

#: How many names a role card shows before it just says "and N more".
_HOLDERS_SHOWN = 5
SYSTEM_ROLE_ERROR = "This role is built in: its permissions come from the code base."

# F-05 — the two rules that keep this screen from being a one-step path to
# everything. Neither is expressible as a route guard: they depend on WHO is
# asking and WHICH role they are touching.
SELF_EDIT_ERROR = "You cannot change the permissions of your own role."
CANNOT_GRANT_ERROR = "You cannot grant a permission you do not hold yourself."


async def list_permissions(session: AsyncSession) -> list[dict[str, str]]:
    """The permission catalogue, straight from the seeded table."""
    rows = (
        await session.execute(
            select(Permission.code)
            .where(Permission.is_deleted.is_(False))
            .order_by(Permission.code)
        )
    ).scalars()
    return [{"code": code} for code in rows]


async def list_roles(session: AsyncSession) -> list[dict[str, Any]]:
    """Every role with its grants and how many active users hold it."""
    roles = list(
        (
            await session.execute(
                select(Role)
                .where(Role.is_deleted.is_(False))
                .order_by(Role.is_system.desc(), Role.code)
            )
        )
        .scalars()
        .all()
    )
    grants: dict[uuid.UUID, list[str]] = {role.id: [] for role in roles}
    if roles:
        rows = (
            await session.execute(
                select(RolePermission.role_id, Permission.code)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .where(
                    RolePermission.role_id.in_(list(grants)),
                    RolePermission.is_deleted.is_(False),
                    Permission.is_deleted.is_(False),
                )
            )
        ).all()
        for role_id, code in rows:
            grants[role_id].append(code)
    counts: dict[uuid.UUID, int] = {
        row[0]: int(row[1])
        for row in (
            await session.execute(
                text(
                    "SELECT role_id, COUNT(*) FROM users "
                    "WHERE NOT is_deleted AND role_id IS NOT NULL GROUP BY role_id"
                )
            )
        ).all()
    }
    # Who holds each role, so "still in use" can name somebody instead of counting.
    # Capped per role: this rides on a screen, not a report.
    holders: dict[uuid.UUID, list[str]] = {}
    for role_id, username, full_name in (
        await session.execute(
            text(
                "SELECT role_id, username, full_name FROM users "
                "WHERE NOT is_deleted AND role_id IS NOT NULL "
                "ORDER BY full_name NULLS LAST, username"
            )
        )
    ).all():
        names = holders.setdefault(role_id, [])
        if len(names) < _HOLDERS_SHOWN:
            names.append(str(full_name or username))
    return [
        {
            "id": str(role.id),
            "code": role.code,
            "name_ar": role.name_ar,
            "is_system": role.is_system,
            "permissions": sorted(grants[role.id]),
            "user_count": int(counts.get(role.id, 0)),
            "holders": holders.get(role.id, []),
        }
        for role in roles
    ]


async def _role_document(session: AsyncSession, role: Role) -> dict[str, Any]:
    """One role in the shape every role endpoint answers.

    The full document everywhere, including on create. A role nobody holds is held by
    nobody, so `holders: []` and `user_count: 0` on a fresh role are facts about it, not
    invented defaults - and that is the rule this helper exists to hold: a field is null
    when the answer is UNKNOWN and empty when the answer is known to be empty, and a service
    never uses one to stand in for the other. Three endpoints returning three different role
    documents is how a client ends up reading a key that is missing on the one path it was
    not built against.
    """
    grants = [
        row[0]
        for row in (
            await session.execute(
                select(Permission.code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    RolePermission.role_id == role.id,
                    RolePermission.is_deleted.is_(False),
                    Permission.is_deleted.is_(False),
                )
            )
        ).all()
    ]
    user_count = int(
        (
            await session.execute(
                text("SELECT COUNT(*) FROM users WHERE NOT is_deleted AND role_id = :r"),
                {"r": role.id},
            )
        ).scalar_one()
    )
    holders = [
        str(full_name or username)
        for username, full_name in (
            await session.execute(
                text(
                    "SELECT username, full_name FROM users "
                    "WHERE NOT is_deleted AND role_id = :r "
                    "ORDER BY full_name NULLS LAST, username LIMIT :n"
                ),
                {"r": role.id, "n": _HOLDERS_SHOWN},
            )
        ).all()
    ]
    return {
        "id": str(role.id),
        "code": role.code,
        "name_ar": role.name_ar,
        "is_system": role.is_system,
        "permissions": sorted(grants),
        "user_count": user_count,
        "holders": holders,
    }


async def _actor_permission_codes(session: AsyncSession, actor: User) -> set[str]:
    if actor.role_id is None:
        return set()
    rows = (
        await session.execute(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(
                RolePermission.role_id == actor.role_id,
                RolePermission.is_deleted.is_(False),
                Permission.is_deleted.is_(False),
            )
        )
    ).scalars()
    return set(rows)


async def _assert_may_grant(session: AsyncSession, actor: User, codes: Iterable[str]) -> None:
    """Nobody hands out a permission they do not hold.

    Without this, a role that can manage roles can mint a role with every
    permission and assign it to itself: a one-step escalation. Super_admin holds
    everything, so it is unaffected — the rule binds everyone else.
    """
    wanted = set(codes)
    if not wanted:
        return
    held = await _actor_permission_codes(session, actor)
    missing = sorted(wanted - held)
    if missing:
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message=f"{CANNOT_GRANT_ERROR} Missing: {', '.join(missing)}",
        )


def _assert_not_own_role(actor: User, role: Role) -> None:
    """A role cannot rewrite its own grants, whoever is logged in with it."""
    if role.id == actor.role_id:
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403, message=SELF_EDIT_ERROR)


async def _role(session: AsyncSession, role_id: uuid.UUID) -> Role:
    role = (
        await session.execute(select(Role).where(Role.id == role_id, Role.is_deleted.is_(False)))
    ).scalar_one_or_none()
    if role is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="Role not found.")
    return role


async def _permission_ids(session: AsyncSession, codes: list[str]) -> dict[str, uuid.UUID]:
    """Resolve the requested codes, refusing the whole call if one is unknown."""
    wanted = sorted({code.strip() for code in codes if code.strip()})
    if not wanted:
        return {}
    rows = (
        await session.execute(
            select(Permission.code, Permission.id).where(
                Permission.code.in_(wanted), Permission.is_deleted.is_(False)
            )
        )
    ).all()
    found: dict[str, uuid.UUID] = {str(row[0]): row[1] for row in rows}  # noqa: C416
    unknown = [code for code in wanted if code not in found]
    if unknown:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Unknown permission code(s): {', '.join(unknown)}",
        )
    return found


async def _grant(
    session: AsyncSession, *, role_id: uuid.UUID, permission_id: uuid.UUID, actor: User
) -> None:
    session.add(
        RolePermission(
            role_id=role_id,
            permission_id=permission_id,
            created_by=actor.id,
            updated_by=actor.id,
        )
    )


async def create_role(
    session: AsyncSession,
    *,
    actor: User,
    code: str,
    name_ar: str,
    permission_codes: list[str],
) -> dict[str, Any]:
    """Create a custom role with its initial grants."""
    if not _CODE.match(code):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Role code must be lowercase letters, digits or underscores (3-50).",
        )
    if not name_ar.strip():
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="The role needs a name.")
    exists = (await session.execute(select(Role.id).where(Role.code == code))).scalar_one_or_none()
    if exists is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message=f"Role code '{code}' already exists."
        )

    permissions = await _permission_ids(session, permission_codes)
    await _assert_may_grant(session, actor, permissions)
    role = Role(
        code=code,
        name_ar=name_ar.strip(),
        is_system=False,
        created_by=actor.id,
        updated_by=actor.id,
    )
    session.add(role)
    await session.flush()
    for permission_id in permissions.values():
        await _grant(session, role_id=role.id, permission_id=permission_id, actor=actor)
    await audit_service.record(
        session,
        AuditAction.ROLE_CREATED,
        actor=actor,
        entity_type="role",
        entity_id=role.id,
        metadata={"code": code, "permissions": sorted(permissions)},
    )
    # The boundary commits, the service flushes: services never commit, and the
    # full role document is the release side's decision about the shape.
    await session.flush()
    # The full role document, not a trimmed one: a role nobody holds is held by nobody, and
    # the caller reads the same keys here as on the list.
    return await _role_document(session, role)


async def set_role_permissions(
    session: AsyncSession,
    *,
    actor: User,
    role_id: uuid.UUID,
    permission_codes: list[str],
) -> dict[str, Any]:
    """Replace a custom role's grants with exactly this set."""
    role = await _role(session, role_id)
    if role.is_system:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=SYSTEM_ROLE_ERROR)
    _assert_not_own_role(actor, role)

    permissions = await _permission_ids(session, permission_codes)
    await _assert_may_grant(session, actor, permissions)
    current = {
        row[0]
        for row in (
            await session.execute(
                select(Permission.code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    RolePermission.role_id == role.id,
                    RolePermission.is_deleted.is_(False),
                    Permission.is_deleted.is_(False),
                )
            )
        ).all()
    }
    wanted = set(permissions)
    added = sorted(wanted - current)
    removed = sorted(current - wanted)
    if not added and not removed:
        return {
            **await _role_document(session, role),
            "added": [],
            "removed": [],
        }

    for code in removed:
        await session.execute(
            text(
                "UPDATE role_permissions SET is_deleted = TRUE, updated_by = :actor "
                "WHERE role_id = :role AND permission_id = "
                "(SELECT id FROM permissions WHERE code = :code)"
            ),
            {"actor": actor.id, "role": role.id, "code": code},
        )
    for code in added:
        await _grant(session, role_id=role.id, permission_id=permissions[code], actor=actor)

    await audit_service.record(
        session,
        AuditAction.ROLE_PERMISSIONS_CHANGED,
        actor=actor,
        entity_type="role",
        entity_id=role.id,
        metadata={"code": role.code, "added": added, "removed": removed},
    )
    await session.flush()
    # The full role document plus the diff this call produced. `added` and `removed` stay
    # because they are what the operation answers, not a different shape of the role.
    return {
        **await _role_document(session, role),
        "added": added,
        "removed": removed,
    }


async def rename_role(
    session: AsyncSession, *, actor: User, role_id: uuid.UUID, name_ar: str
) -> dict[str, Any]:
    """Change a custom role's display name. The code is permanent: audit rows
    and tokens already reference it."""
    role = await _role(session, role_id)
    if role.is_system:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=SYSTEM_ROLE_ERROR)
    if not name_ar.strip():
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="The role needs a name.")
    previous = role.name_ar
    if previous == name_ar.strip():
        return {"id": str(role.id), "code": role.code, "name_ar": role.name_ar}
    role.name_ar = name_ar.strip()
    role.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.ROLE_RENAMED,
        actor=actor,
        entity_type="role",
        entity_id=role.id,
        metadata={"code": role.code, "from_name": previous, "to_name": role.name_ar},
    )
    await session.flush()
    return {"id": str(role.id), "code": role.code, "name_ar": role.name_ar}


async def delete_role(session: AsyncSession, *, actor: User, role_id: uuid.UUID) -> dict[str, Any]:
    """Remove a custom role nobody holds.

    A role that people hold is not deleted: their accounts would be left pointing at
    a role that no longer exists, which is the kind of hole that only shows up when
    somebody cannot sign in. Move the holders first, then delete.

    Deletion is a flag, not a DELETE: audit rows and tokens name the code, and a
    matrix that forgets what it used to say cannot explain yesterday's decisions.
    """
    role = await _role(session, role_id)
    if role.is_system:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=SYSTEM_ROLE_ERROR)
    _assert_not_own_role(actor, role)
    holders = (
        await session.execute(
            text("SELECT count(*) FROM users WHERE role_id = :r AND NOT is_deleted"),
            {"r": role.id},
        )
    ).scalar_one()
    if int(holders) > 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                f"{int(holders)} users still hold this role. " "Move them to another role first."
            ),
            details={"code": role.code, "user_count": int(holders)},
        )
    role.is_deleted = True
    role.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.ROLE_DELETED,
        actor=actor,
        entity_type="role",
        entity_id=role.id,
        metadata={"code": role.code, "name_ar": role.name_ar},
    )
    await session.flush()
    return {"id": str(role.id), "code": role.code, "deleted": True}
