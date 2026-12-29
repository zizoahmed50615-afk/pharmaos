"""Authentication service: login (with lockout), token refresh, session invalidation.

Lockout policy (CLAUDE.md): MAX_LOGIN_ATTEMPTS=5, then the account is locked
for 15 minutes. Counters reset on successful login.
"""

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.config import Settings, get_settings
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import User
from pharmaos_api.security.jwt import create_token, decode_token
from pharmaos_api.security.passwords import hash_password, validate_password_policy, verify_password
from pharmaos_api.services import audit_service


async def _get_active_user_by_username(session: AsyncSession, username: str) -> User | None:
    stmt = select(User).where(
        User.username == username,
        User.is_deleted.is_(False),
        User.is_active.is_(True),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_active_user_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    stmt = select(User).where(
        User.id == user_id,
        User.is_deleted.is_(False),
        User.is_active.is_(True),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def _audit_login_failure(
    user: User | None,
    attempted_username: str,
    *,
    result: str,
    metadata: dict[str, object] | None = None,
) -> None:
    """Record a refused login in its own transaction.

    The request that failed is about to roll back, so this cannot ride in its
    transaction: a failed login is exactly the event that must survive the
    request that produced it. The row names the username that was tried (never
    the password) and the client address, and carries no session because there
    is none yet.
    """
    await audit_service.record_independent(
        AuditAction.AUTH_LOGIN_FAILED,
        actor=user,
        actor_username=attempted_username[:50],
        metadata={"result": result, **(metadata or {})},
    )


async def authenticate(session: AsyncSession, username: str, password: str) -> User:
    """Verify credentials, enforcing the lockout policy. Raises ApiError on failure.

    Every refusal is written to the audit trail before it is raised (ASVS 7.1.3 /
    7.2.1): who was tried, from where, and whether it was a bad password, an
    unknown account or a locked one.
    """
    s = get_settings()
    now = datetime.now(UTC)
    attempted = (username or "")[:50]
    user = await _get_active_user_by_username(session, username)

    if user is None:
        # Same error as a wrong password — never reveal whether the account exists.
        # The audit row records the difference, which is the point of an audit
        # trail: the caller learns nothing, the owner can see the enumeration.
        await _audit_login_failure(None, attempted, result="unknown_user")
        raise ApiError(ErrorCode.UNAUTHORIZED, 401)

    if user.locked_until is not None and user.locked_until > now:
        await _audit_login_failure(
            user,
            attempted,
            result="account_locked",
            metadata={"locked_until": user.locked_until.isoformat()},
        )
        raise ApiError(ErrorCode.ACCOUNT_LOCKED, 423)

    if not verify_password(user.password_hash, password):
        # THE COUNTER IS NOT WRITTEN IN THIS TRANSACTION. Every path below raises,
        # and a raise rolls this request's transaction back - so a counter set here
        # would be discarded with the refusal it was counting. That is not a missing
        # test: it is no lockout at all, and unlimited password attempts against any
        # account. The counter is committed on its own connection first, the same
        # shape as record_independent and the DDI refusal audit. See db.py,
        # "WRITES THAT MUST SURVIVE A FAILURE".
        # THE COUNT IS THE DATABASE'S, NOT THIS REQUEST'S. Reading the counter here and
        # writing value+1 back lost every concurrent update: twenty wrong passwords fired
        # together each read 0 and wrote 1, the account never reached MAX_LOGIN_ATTEMPTS,
        # and the password kept working. The increment and the lock decision are one
        # statement now (see _persist_login_failure), so the row itself arbitrates.
        # The refusal is decided. Release the request's connection BEFORE the
        # independent write: the raise that follows ends the request, so nothing
        # else is staged on this session and the rollback discards nothing - it
        # only hands the connection back to the pool while the refusal is recorded.
        # Without it a refusal holds two connections (its own plus the write), and
        # twenty simultaneous wrong passwords exhausted a pool of fifteen.
        user_id = user.id  # read BEFORE the rollback: afterwards the object is expired
        await session.rollback()
        left, locked = await _record_refusal(
            user_id=user_id, attempted=attempted, now=now, settings=s
        )
        raise ApiError(
            ErrorCode.ACCOUNT_LOCKED if locked else ErrorCode.UNAUTHORIZED,
            423 if locked else 401,
        )

    # Success — reset counters.
    #
    # NOT LAST LOGIN, DELIBERATELY. This function ends the PASSWORD step, and on an account with a
    # second factor a correct password only mints a five-minute challenge: writing the time here
    # would record an abandoned challenge as a successful sign-in, and tell a manager that a
    # stolen password which never passed the second factor was a login. The time is recorded by
    # record_login(), called where a token pair is actually issued.
    user.failed_login_attempts = 0
    user.locked_until = None
    await session.flush()
    return user


async def record_login(session: AsyncSession, user: User) -> None:
    """Record a COMPLETED sign-in: the moment a token pair is issued, never before.

    Two callers, both in routers/auth.py: the password-only login and the completed second
    factor. The column was absent from this schema entirely (20261222100000 adds it), so an
    administrator asking "has this account ever been used" had no answer that was not a scan of
    every login row in the audit trail.
    """
    user.last_login_at = datetime.now(UTC)
    await session.flush()


async def _record_refusal(
    *, user_id: uuid.UUID, attempted: str, now: datetime, settings: Settings
) -> tuple[int | None, bool]:
    """Count the attempt AND write the refusal rows in ONE independent transaction.

    A refusal used to cost three connections - the request's session, the counter
    and the audit row, the last two each opening their own because the request
    rolls back on the raise. One transaction carries both rows now, so a refusal
    costs one connection, and both land or neither does.

    Why it cannot ride the request's transaction: db.RequestSession.commit()
    refuses a service-level commit on purpose ("the request owns the transaction
    and commits it once when the route returns"), and the route is about to raise,
    so anything staged there is rolled back. That is why this is independent, and
    why the caller rolls the request back first.

    The counter is the DATABASE's: read-modify-write on the ORM row lost every
    concurrent update, so twenty simultaneous wrong passwords each read 0 and
    wrote 1 and the lockout never fired. One UPDATE ... RETURNING makes the
    increment and the lock decision a single statement.

    Returns (attempts_left, locked). attempts_left == 0 means this attempt locked
    the account: 0 is only ever written by the statement that also sets
    locked_until.
    """
    from pharmaos_api.db import get_session_factory

    next_attempts = func.coalesce(User.failed_login_attempts, 0) + 1
    threshold = next_attempts >= settings.max_login_attempts
    async with get_session_factory()() as own:
        await own.execute(text("SET LOCAL lock_timeout = '3s'"))
        left = (
            await own.execute(
                update(User)
                .where(User.id == user_id)
                .values(
                    failed_login_attempts=case((threshold, 0), else_=next_attempts),
                    locked_until=case(
                        (threshold, now + timedelta(minutes=settings.lockout_minutes)),
                        else_=User.locked_until,
                    ),
                )
                .returning(User.failed_login_attempts)
                .execution_options(synchronize_session=False)
            )
        ).scalar_one_or_none()
        locked = left == 0
        # THE ROW NAMES WHO WAS REFUSED, not only what was typed. `actor_username`
        # carries the string the caller sent; the id is what an investigation joins on,
        # and a refusal row with a NULL actor is unattributable. The attempt reached
        # here because the account exists (a bad password or a lock), so the row is
        # loaded in this same transaction and passed as the actor.
        refused_actor = await own.get(User, user_id)
        await audit_service.record(
            own,
            AuditAction.AUTH_LOGIN_FAILED,
            actor=refused_actor,
            actor_username=attempted[:50],
            metadata={
                # THE FAILED ROW SAYS WHAT THE ATTEMPT WAS, not what it caused. The
                # attempt that trips the lock is still a bad password, and the lock is
                # recorded on its own row below - a reader asking how many refusals were
                # bad passwords must not lose the last one to a relabel.
                "result": "bad_password",
                "failed_attempts": settings.max_login_attempts if locked else (left or 0),
            },
        )
        if locked:
            await audit_service.record(
                own,
                AuditAction.AUTH_LOGIN_LOCKED,
                actor_username=attempted[:50],
                metadata={
                    "failed_attempts": settings.max_login_attempts,
                    "lockout_minutes": settings.lockout_minutes,
                    "locked_until": (now + timedelta(minutes=settings.lockout_minutes)).isoformat(),
                },
            )
        await own.commit()
    return left, locked


async def remember_refresh_jti(session: AsyncSession, refresh_token: str, user: User) -> None:
    """Record the jti of a refresh token we just issued, so it can be spent once.

    Without this the refresh token is a bearer credential valid for its whole
    lifetime: rotation issues a new pair and leaves the old one working, so a
    stolen copy is indistinguishable from the owner's. With it, the second use is
    a refusal (see refresh_tokens).
    """
    payload = decode_token(refresh_token, expected_type="refresh")
    await session.execute(
        text(
            "INSERT INTO refresh_token_jtis (jti, user_id, expires_at) "
            "VALUES (CAST(:j AS uuid), :u, to_timestamp(:e)) "
            "ON CONFLICT (jti) DO NOTHING"
        ).bindparams(j=payload["jti"], u=user.id, e=int(payload["exp"]))
    )


def issue_token_pair(user: User) -> tuple[str, str]:
    role_code = user.role.code if user.role is not None else None
    access = create_token(
        user_id=user.id,
        token_version=user.token_version,
        token_type="access",  # noqa: S106 — token TYPE discriminator, not a credential
        role_code=role_code,
    )
    refresh = create_token(
        user_id=user.id,
        token_version=user.token_version,
        token_type="refresh",  # noqa: S106 — token TYPE discriminator, not a credential
        role_code=role_code,
    )
    return access, refresh


async def refresh_tokens(session: AsyncSession, refresh_token: str) -> tuple[User, str, str]:
    """Validate a refresh token (incl. token_version) and rotate the pair.

    A refresh token minted for another audience — the mobile app's, which is
    bound to a device session and to the mobile surface's field rules — must
    never mint a web session here. The web pair carries no `aud` claim, so any
    audience at all is a token that does not belong to this endpoint.
    """
    payload = decode_token(refresh_token, expected_type="refresh")
    if payload.get("aud") is not None:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401)
    user = await get_active_user_by_id(session, uuid.UUID(payload["sub"]))
    if user is None or payload.get("token_version") != user.token_version:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401)
    # Spend the jti. Zero rows means the token is unknown (issued before the jti
    # table existed) or already used; either way it is refused, and a second use
    # also revokes the family so a stolen copy cannot outlive its detection.
    spent = (
        await session.execute(
            text(
                "UPDATE refresh_token_jtis SET used_at = now() "
                "WHERE jti = CAST(:j AS uuid) AND used_at IS NULL "
                "RETURNING jti"
            ).bindparams(j=payload["jti"])
        )
    ).first()
    if spent is None:
        await invalidate_sessions(session, user)
        raise ApiError(ErrorCode.UNAUTHORIZED, 401)
    access, refresh = issue_token_pair(user)
    await remember_refresh_jti(session, refresh, user)
    await session.flush()
    return user, access, refresh


async def invalidate_sessions(session: AsyncSession, user: User) -> None:
    """Bump token_version — all outstanding tokens become invalid.

    Used on password change (CLAUDE.md: session invalidation) and explicit
    'log out everywhere'.
    """
    user.token_version = user.token_version + 1
    await session.flush()


# --- self-service password change -------------------------------------------
#
# Per-user throttle, not per-IP: a pharmacy shares one till, so an IP limit is
# the same limit for every cashier and cannot tell them apart. The counter is
# process-local (it resets on restart) and only guards the current-password
# guess; the durable record of a change is the audit row.
_PASSWORD_CHANGE_MAX = 5
_PASSWORD_CHANGE_WINDOW_SECONDS = 900
_password_change_attempts: dict[str, list[float]] = {}
_password_change_lock = threading.Lock()


def _password_change_guard(user_id: str) -> None:
    now = time.monotonic()
    with _password_change_lock:
        hits = [
            t
            for t in _password_change_attempts.get(user_id, [])
            if now - t < _PASSWORD_CHANGE_WINDOW_SECONDS
        ]
        if len(hits) >= _PASSWORD_CHANGE_MAX:
            _password_change_attempts[user_id] = hits
            raise ApiError(ErrorCode.RATE_LIMITED, 429)
        hits.append(now)
        _password_change_attempts[user_id] = hits


def reset_password_change_limits() -> None:
    """Clear the throttle (tests and process start)."""
    with _password_change_lock:
        _password_change_attempts.clear()


async def change_password(
    session: AsyncSession,
    user: User,
    *,
    current_password: str,
    new_password: str,
) -> tuple[str, str]:
    """Change the caller's own password and cut every other session loose.

    Order matters. The current password is verified first (a caller holding only
    a stolen access token cannot rotate the credential). The policy is checked
    before the hash is written, so a rejected password leaves the account
    untouched. Then token_version is bumped, which invalidates every access and
    refresh token already issued for this user, and every outstanding refresh jti
    is marked spent so a copy of one cannot be replayed. A fresh pair is issued
    for the caller so the person who just changed their password stays signed in
    on the device they are using; every other device must sign in again.
    """
    _password_change_guard(str(user.id))
    if not verify_password(user.password_hash, current_password):
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="Current password is incorrect.")
    if user.locked_until is not None:
        raise ApiError(ErrorCode.ACCOUNT_LOCKED, 423)
    violations = validate_password_policy(new_password)
    if violations:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Password does not meet the policy.",
            details={"violations": violations},
        )
    if verify_password(user.password_hash, new_password):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="The new password must be different from the current one.",
        )

    user.password_hash = hash_password(new_password)
    # The temporary password is spent: the account may use the app again.
    user.password_change_required = False
    user.token_version = user.token_version + 1
    user.failed_login_attempts = 0
    user.locked_until = None
    await session.execute(
        text(
            "UPDATE refresh_token_jtis SET used_at = now() "
            "WHERE user_id = :u AND used_at IS NULL"
        ).bindparams(u=user.id)
    )
    await audit_service.record(
        session,
        AuditAction.USER_PASSWORD_CHANGED,
        actor=user,
        entity_type="user",
        entity_id=user.id,
        metadata={"self_service": True},
    )
    access, refresh = issue_token_pair(user)
    await remember_refresh_jti(session, refresh, user)
    await session.flush()
    return access, refresh
