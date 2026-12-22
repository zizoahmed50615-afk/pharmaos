"""User & role management (P1-M3).

Guarded by the `settings.users` permission (super_admin per CLAUDE.md). All
mutations audit where the AUDITED_OPERATIONS registry defines an event
(user.created / user.role_changed / user.deactivated) and invalidate the
target's sessions where security requires it:

- password reset  -> token_version bump (CLAUDE.md: session invalidation on
  password change)
- deactivation    -> token_version bump (log the user out; get_current_user
  also rejects inactive users immediately)
- role change     -> token_version bump so the JWT role claim is re-issued
  (backend authorization already reads the live DB role, but this keeps the
  session consistent and forces a clean re-auth on privilege change)

Self-lockout guards: an actor cannot deactivate or change the role of their own
account (prevents the last super_admin from locking themselves out). This is
defensive correctness, not a product feature.
"""

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Role, User, UserBranch
from pharmaos_api.security.passwords import hash_password, validate_password_policy
from pharmaos_api.services import audit_service
from pharmaos_api.services.iam import iam_guard
from pharmaos_api.services.mobile_pairing import audit as mobile_audit
from pharmaos_api.services.user_service import encrypt_phone

MAX_PAGE_SIZE = 100
SUPER_ADMIN_ROLE = "super_admin"


async def _assert_super_admin_survives(
    session: AsyncSession, *, user: User, removes_super_admin: bool
) -> None:
    """Refuse a change that would leave the install with no active super_admin.

    Every active super_admin row is locked FOR UPDATE, so two administrators
    demoting each other at the same instant serialize: the second transaction
    re-reads after the first commits, sees the set would become empty, and is
    refused. Without the lock both read the pre-change set, both succeed, and
    the install is left with no administrator.
    """
    if not removes_super_admin:
        return
    active_super_admins = (
        (
            await session.execute(
                select(User.id)
                .join(Role, Role.id == User.role_id)
                .where(
                    Role.code == SUPER_ADMIN_ROLE,
                    User.is_active.is_(True),
                    User.is_deleted.is_(False),
                )
                .with_for_update(of=User)
            )
        )
        .scalars()
        .all()
    )
    if len(active_super_admins) <= 1 and user.id in active_super_admins:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="This change would leave the pharmacy with no active administrator.",
        )


def _is_super_admin(user: User) -> bool:
    return user.role is not None and user.role.code == SUPER_ADMIN_ROLE


async def _role_by_code(session: AsyncSession, role_code: str) -> Role:
    role = (
        await session.execute(
            select(Role).where(Role.code == role_code, Role.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if role is None:
        # THE REFUSAL NAMES WHAT WOULD HAVE WORKED. It used to say "Unknown role." and stop, so a
        # manager who typed `manager` (the word the product uses in its own Arabic copy for
        # «مدير الفرع») learned nothing and tried another guess. The codes are a short, closed set
        # that the caller is already authorised to read on /roles, so naming them costs no secrecy
        # and saves a support call. Sorted, so two identical refusals read identically.
        available = (
            (
                await session.execute(
                    select(Role.code).where(Role.is_deleted.is_(False)).order_by(Role.code)
                )
            )
            .scalars()
            .all()
        )
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                f"Unknown role: {role_code!r}. "
                f"The roles on this device are: {', '.join(available)}."
            ),
        )
    return role


#: The columns a manager may sort by, by the name the screen sends. A closed map rather than a
#: string handed to `getattr`: an unknown key must be a refusal, not an attribute error at runtime
#: and certainly not a silent fall back to insertion order.
USER_SORTS = {
    "username": User.username,
    "full_name": User.full_name,
    "role": Role.code,
    "created_at": User.created_at,
    "last_login_at": User.last_login_at,
}


async def list_users(
    session: AsyncSession,
    *,
    skip: int = 0,
    limit: int = 50,
    q: str | None = None,
    role_code: str | None = None,
    active: bool | None = None,
    sort: str = "created_at",
    direction: str = "desc",
) -> tuple[list[User], int]:
    """One page of non-deleted accounts, narrowed and ordered the way the screen asks.

    THE PAGE IS THE ANSWER, NOT A SLICE OF ONE. `total` is the count of accounts matching the
    SAME filters as the rows, because a screen that says "3 of 47" while showing a filtered three
    is telling the manager there are 44 more like this when there are not. Filtering and counting
    therefore share one condition list.

    SEARCH IS A SUBSTRING ON BOTH FIELDS, and it is deliberately not case-sensitive: a manager
    types «سارة» or «sara» and expects the same person. Arabic has no case, so ILIKE costs nothing
    there and saves the Latin usernames.

    ORDERING IS STABLE. Every sort ends with `User.id`, so two accounts created in the same second
    cannot swap places between pages - the classic cause of a person appearing on page 1 and 2 and
    never on page 3.

    NULLS LAST on `last_login_at`: an account that has never been used belongs at the bottom of a
    "recently active" list, not at the top where a DESC sort would otherwise put it.
    """
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions = [User.is_deleted.is_(False)]
    needle = (q or "").strip()
    if needle:
        pattern = f"%{needle}%"
        conditions.append(or_(User.username.ilike(pattern), User.full_name.ilike(pattern)))
    if role_code:
        conditions.append(Role.code == role_code)
    if active is not None:
        conditions.append(User.is_active.is_(active))

    # The role join is outer: an account with no role at all must still be listed and searchable -
    # it is exactly the account somebody needs to find, because it can do nothing until fixed.
    scoped = select(User).outerjoin(Role, Role.id == User.role_id).where(*conditions)
    total = (
        await session.execute(
            select(func.count())
            .select_from(User)
            .outerjoin(Role, Role.id == User.role_id)
            .where(*conditions)
        )
    ).scalar_one()

    column = USER_SORTS.get(sort, User.created_at)
    order = column.desc().nulls_last() if direction == "desc" else column.asc().nulls_last()
    rows = (
        (
            await session.execute(
                scoped.order_by(order, User.id).offset(max(skip, 0)).limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return list(rows), total


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = (
        await session.execute(select(User).where(User.id == user_id, User.is_deleted.is_(False)))
    ).scalar_one_or_none()
    if user is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="User not found.")
    return user


async def _live_branch_ids(session: AsyncSession) -> list[uuid.UUID]:
    return list(
        (await session.execute(select(Branch.id).where(Branch.is_deleted.is_(False)))).scalars()
    )


async def _replace_memberships(
    session: AsyncSession, *, actor: User, user_id: uuid.UUID, branch_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    """Make the user's live memberships EXACTLY `branch_ids` (soft-delete the rest,
    revive or insert the wanted ones). Unknown/deleted branch ids -> 422."""
    wanted = set(branch_ids)
    live = set(await _live_branch_ids(session))
    if not wanted <= live:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")
    rows = (
        (await session.execute(select(UserBranch).where(UserBranch.user_id == user_id)))
        .scalars()
        .all()
    )
    seen: set[uuid.UUID] = set()
    for row in rows:
        seen.add(row.branch_id)
        should = row.branch_id in wanted
        if row.is_deleted == should:  # flip only when state differs
            row.is_deleted = not should
            row.updated_by = actor.id
    for bid in wanted - seen:
        session.add(UserBranch(user_id=user_id, branch_id=bid, created_by=actor.id))
    await session.flush()
    return sorted(wanted, key=str)


async def get_user_branch_ids(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    rows = (
        await session.execute(
            select(UserBranch.branch_id).where(
                UserBranch.user_id == user_id, UserBranch.is_deleted.is_(False)
            )
        )
    ).scalars()
    return sorted(rows, key=str)


async def set_user_branches(
    session: AsyncSession, *, actor: User, user: User, branch_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    """Replace a user's branch memberships (audited) and invalidate their sessions."""
    result = await _replace_memberships(
        session, actor=actor, user_id=user.id, branch_ids=branch_ids
    )
    user.token_version = user.token_version + 1
    user.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.USER_BRANCHES_CHANGED,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        metadata={"branches": [str(b) for b in result]},
    )
    await session.flush()
    return result


async def create_user(
    session: AsyncSession,
    *,
    actor: User,
    username: str,
    full_name: str,
    password: str,
    role_code: str,
    phone: str | None = None,
    branch_ids: list[uuid.UUID] | None = None,
) -> User:
    violations = validate_password_policy(password)
    if violations:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Password policy.", details=violations
        )

    role = await _role_by_code(session, role_code)

    existing = (
        await session.execute(select(User.id).where(User.username == username))
    ).scalar_one_or_none()
    if existing is not None:
        raise ApiError(ErrorCode.USERNAME_TAKEN, 409)

    # Creating an account IS assigning a role, and creating a super_admin as a delegate is the
    # same escalation as promoting somebody to one - the takeover only needs one step instead of
    # two. The guard asks whether the actor holds everything the role grants.
    await iam_guard.assert_can_assign_role(session, actor, role)

    user = User(
        username=username,
        full_name=full_name,
        password_hash=hash_password(password),
        role_id=role.id,
        phone_encrypted=encrypt_phone(phone),
        created_by=actor.id,
        updated_by=actor.id,
    )
    session.add(user)
    await session.flush()

    # F-001: branch membership. Omitted -> the single live branch when there is
    # exactly one (single-pharmacy install); otherwise NO branch until the owner
    # assigns one (fail closed). super_admin is global and needs no membership.
    if branch_ids is None:
        live = await _live_branch_ids(session)
        branch_ids = live if len(live) == 1 else []
    await _replace_memberships(session, actor=actor, user_id=user.id, branch_ids=branch_ids)

    await audit_service.record(
        session,
        AuditAction.USER_CREATED,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        metadata={"username": username, "role": role_code},
    )
    await session.flush()
    await session.refresh(user)
    return user


async def update_user_profile(
    session: AsyncSession,
    *,
    actor: User,
    user: User,
    full_name: str | None = None,
    phone: str | None = None,
    set_phone: bool = False,
) -> User:
    """Update non-sensitive profile fields. `set_phone=True` applies `phone`
    (including clearing to None); otherwise phone is left untouched."""
    changed: list[str] = []
    if full_name is not None and full_name != user.full_name:
        user.full_name = full_name
        changed.append("full_name")
    if set_phone:
        user.phone_encrypted = encrypt_phone(phone)
        # The number itself is personal data and never goes in the trail.
        changed.append("phone")
    user.updated_by = actor.id
    if changed:
        await audit_service.record(
            session,
            AuditAction.USER_PROFILE_CHANGED,
            actor=actor,
            entity_type="user",
            entity_id=user.id,
            metadata={"fields": changed, "target_username": user.username},
        )
    await session.flush()
    await session.refresh(user)
    return user


async def change_user_role(
    session: AsyncSession, *, actor: User, user: User, role_code: str
) -> User:
    if user.id == actor.id:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="You cannot change your own role.")
    role = await _role_by_code(session, role_code)
    if user.role_id == role.id:
        return user  # no-op, no audit churn

    # BEFORE the change, not after: a refusal must leave the account as it was. Managing a more
    # privileged account is refused outright, and a role is only assignable if the actor holds
    # everything it grants.
    await iam_guard.assert_can_manage(session, actor, user)
    await iam_guard.assert_can_assign_role(session, actor, role)

    await _assert_super_admin_survives(
        session,
        user=user,
        removes_super_admin=_is_super_admin(user) and role.code != SUPER_ADMIN_ROLE,
    )

    previous_role_code = user.role.code if user.role is not None else None
    user.role_id = role.id
    user.updated_by = actor.id
    user.token_version = user.token_version + 1  # re-issue JWT role claim
    await audit_service.record(
        session,
        AuditAction.USER_ROLE_CHANGED,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        metadata={"role": role_code, "from_role": previous_role_code, "to_role": role_code},
    )
    await session.flush()
    await session.refresh(user)
    return user


async def set_user_active(session: AsyncSession, *, actor: User, user: User, active: bool) -> User:
    if not active and user.id == actor.id:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="You cannot deactivate your own account."
        )
    # A suspend is a lockout somebody else performs; on a more privileged account it is a denial
    # of service the delegate could not otherwise cause.
    await iam_guard.assert_can_manage(session, actor, user)
    if user.is_active == active:
        return user  # no-op

    await _assert_super_admin_survives(
        session, user=user, removes_super_admin=not active and _is_super_admin(user)
    )

    user.is_active = active
    # The lifecycle column and the switch are two facts and must not disagree: authorization
    # reads account_status, and an account suspended here with 'active' left in that column would
    # keep every permission it had.
    user.account_status = "active" if active else "suspended"
    user.updated_by = actor.id
    if not active:
        # Log the user out everywhere; user.deactivated is an audited operation.
        user.token_version = user.token_version + 1
        await audit_service.record(
            session,
            AuditAction.USER_DEACTIVATED,
            actor=actor,
            entity_type="user",
            entity_id=user.id,
            metadata={"username": user.username},
        )
    await session.flush()
    await session.refresh(user)
    return user


async def reset_user_password(
    session: AsyncSession, *, actor: User, user: User, new_password: str
) -> None:
    # THE TAKEOVER PATH, AND THE ONE CHECK THAT CLOSES IT. Resetting a password is signing in as
    # that person: a delegate does not need any permission they hold, only this one call. A
    # delegate may reset a peer's password and may not reset one belonging to an account whose
    # access exceeds its own - and never a super_admin's.
    await iam_guard.assert_can_manage(session, actor, user)
    violations = validate_password_policy(new_password)
    if violations:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Password policy.", details=violations
        )
    user.password_hash = hash_password(new_password)
    # A password an administrator typed is a password an administrator has seen. The account must
    # replace it before it can do anything else (deps.get_current_user answers E-AUTH-007 until
    # then); otherwise the reset leaves a standing credential in somebody else's hands.
    user.password_change_required = True
    user.updated_by = actor.id
    # An admin reset is an account-takeover capability: it belongs in the
    # append-only trail, not only in the mobile device audit table.
    await audit_service.record(
        session,
        AuditAction.USER_PASSWORD_RESET,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        metadata={"target_username": user.username, "channel": "admin_reset"},
    )
    user.token_version = user.token_version + 1  # invalidate web sessions (CLAUDE.md)
    # G5: a password change cuts the phone too. `mobile_token_version` is the only
    # counter mobile tokens compare against, so leaving it alone would keep every
    # paired handset signed in with the old password's session.
    user.mobile_token_version = user.mobile_token_version + 1
    await mobile_audit(
        session,
        "token_version_bump",
        actor_user_id=user.id,
        detail={"reason": "password_reset", "channel": "mobile"},
    )
    await session.flush()


async def delete_user(session: AsyncSession, *, actor: User, user: User) -> None:
    if user.id == actor.id:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="You cannot delete your own account.",
        )
    await iam_guard.assert_can_manage(session, actor, user)
    await _assert_super_admin_survives(
        session, user=user, removes_super_admin=user.is_active and _is_super_admin(user)
    )
    user.is_deleted = True
    user.is_active = False
    user.updated_by = actor.id
    user.token_version = user.token_version + 1
    await audit_service.record(
        session,
        AuditAction.USER_DEACTIVATED,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        metadata={"username": user.username, "deleted": True},
    )
    await session.flush()
