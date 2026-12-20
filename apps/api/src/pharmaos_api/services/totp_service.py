"""Enrolment and verification of the owner account's second factor (F-08c).

Rules this file holds:

- The secret is written ENCRYPTED (security/crypto, key in the OS keystore). A
  copy of the database is not enough to mint codes.
- Enrolment is two-step: a pending secret is written, and nothing counts as
  enrolled until a code from that secret is confirmed. A half-finished enrolment
  must never lock the owner out of their own pharmacy.
- A code is single-use: the step it matched is stored, and a code from a step at
  or below it is refused. Without this a code seen over the shoulder works again
  for the rest of its 30 seconds.
- Recovery codes are argon2id hashes, single use, ten per enrolment. One of them
  signs in once and is spent; the rest stay valid so a lost phone does not mean
  disabling the factor.
"""

from __future__ import annotations

import datetime as dt
import secrets
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import User, UserRecoveryCode, UserTotp
from pharmaos_api.security import totp
from pharmaos_api.security.crypto import DecryptionError, decrypt_field, encrypt_field
from pharmaos_api.security.passwords import hash_password, verify_password
from pharmaos_api.services import audit_service

RECOVERY_CODE_COUNT = 10
_SECRET_CONTEXT = "user.totp.secret"  # noqa: S105 — an encryption context label


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


async def _row(session: AsyncSession, user: User) -> UserTotp | None:
    return (
        await session.execute(select(UserTotp).where(UserTotp.user_id == user.id))
    ).scalar_one_or_none()


async def is_enrolled(session: AsyncSession, user: User) -> bool:
    """True only when a code has been confirmed — a pending secret does not count."""
    row = await _row(session, user)
    return row is not None and row.confirmed_at is not None


async def unused_recovery_codes(session: AsyncSession, user: User) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(UserRecoveryCode)
                .where(UserRecoveryCode.user_id == user.id, UserRecoveryCode.used_at.is_(None))
            )
        ).scalar_one()
    )


async def status(session: AsyncSession, user: User) -> dict[str, object]:
    row = await _row(session, user)
    confirmed_at = row.confirmed_at if row is not None else None
    return {
        "enrolled": confirmed_at is not None,
        "pending": row is not None and confirmed_at is None,
        "confirmed_at": confirmed_at.isoformat() if confirmed_at is not None else None,
        "recovery_codes_remaining": (
            await unused_recovery_codes(session, user) if confirmed_at is not None else 0
        ),
    }


async def start_enrolment(session: AsyncSession, user: User) -> dict[str, object]:
    """Issue (or re-issue) a pending secret for this account.

    Re-running this rotates the secret: an enrolment that was started and never
    confirmed must not leave the first secret usable forever.
    """
    if await is_enrolled(session, user):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="This account already has a second factor; disable it first.",
        )
    secret = totp.generate_secret()
    encrypted = encrypt_field(secret, context=_SECRET_CONTEXT)
    row = await _row(session, user)
    if row is None:
        session.add(UserTotp(user_id=user.id, secret_encrypted=encrypted))
    else:
        row.secret_encrypted = encrypted
        row.confirmed_at = None
        row.last_used_step = None
        row.updated_at = _now()
    await session.flush()
    return {
        "secret": secret,
        "otpauth_uri": totp.provisioning_uri(secret, account=user.username),
    }


async def confirm_enrolment(session: AsyncSession, user: User, *, code: str) -> dict[str, object]:
    """Confirm the pending secret with a code, and issue the recovery codes."""
    row = await _row(session, user)
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="No enrolment in progress.")
    if row.confirmed_at is not None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Already enrolled.")
    secret = _decrypt(row)
    step = totp.matching_step(secret, code)
    if step is None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="That code is not valid right now."
        )
    row.confirmed_at = _now()
    row.last_used_step = step
    row.updated_at = _now()
    await session.execute(delete(UserRecoveryCode).where(UserRecoveryCode.user_id == user.id))
    codes = [f"{secrets.token_hex(4)}-{secrets.token_hex(4)}" for _ in range(RECOVERY_CODE_COUNT)]
    for plain in codes:
        session.add(UserRecoveryCode(user_id=user.id, code_hash=hash_password(plain)))
    await audit_service.record(
        session,
        AuditAction.USER_PROFILE_CHANGED,
        actor=user,
        entity_type="user",
        entity_id=user.id,
        metadata={"totp": "enrolled"},
    )
    await session.flush()
    # Shown once. The stored hashes cannot be turned back into codes later.
    return {"recovery_codes": codes}


def _decrypt(row: UserTotp) -> str:
    try:
        return decrypt_field(row.secret_encrypted, context=_SECRET_CONTEXT)
    except DecryptionError as exc:  # a rotated or lost keystore key
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="The stored second factor cannot be read; enrol again.",
        ) from exc


async def _audit_totp_failure(user: User, *, result: str) -> None:
    """A refused second factor, written where the rollback cannot take it.

    `result` separates a wrong code from a replayed one: the second means someone
    is holding a code they did not generate, which is a different thing to
    investigate than a mistyped digit.
    """
    await audit_service.record_independent(
        AuditAction.AUTH_TOTP_FAILED, actor=user, metadata={"result": result}
    )


async def verify(session: AsyncSession, user: User, *, code: str) -> str:
    """Verify a login code. Returns "totp" or "recovery"; raises 401 otherwise."""
    row = await _row(session, user)
    if row is None or row.confirmed_at is None:
        await _audit_totp_failure(user, result="not_enrolled")
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="No second factor is enrolled.")
    submitted = (code or "").strip()
    if "-" in submitted:
        return await _consume_recovery_code(session, user, submitted)

    secret = _decrypt(row)
    step = totp.matching_step(secret, submitted)
    if step is None:
        await _audit_totp_failure(user, result="invalid_code")
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="That code is not valid.")
    # Spending the step is a CONDITIONAL UPDATE, not a read-then-write: two logins
    # arriving together both read the same last_used_step, and a check followed by
    # a write lets both through. The WHERE clause is the check, and rowcount says
    # who won — a code seen over a shoulder cannot be used twice, not even by two
    # requests racing for the same window.
    spent = cast(
        CursorResult[Any],
        await session.execute(
            update(UserTotp)
            .where(
                UserTotp.user_id == user.id,
                or_(UserTotp.last_used_step.is_(None), UserTotp.last_used_step < step),
            )
            .values(last_used_step=step, updated_at=_now())
        ),
    )
    if spent.rowcount != 1:
        # Nothing was written (the WHERE matched no row), so there is nothing to
        # roll back: raising leaves the transaction for the request scope to end,
        # and rolling back here would expire the loaded rows for every caller that
        # keeps using this session.
        await _audit_totp_failure(user, result="replayed_step")
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="That code was already used.")
    await session.flush()
    return "totp"


async def _consume_recovery_code(session: AsyncSession, user: User, submitted: str) -> str:
    rows = list(
        (
            await session.execute(
                select(UserRecoveryCode).where(
                    UserRecoveryCode.user_id == user.id, UserRecoveryCode.used_at.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        if not verify_password(row.code_hash, submitted):
            continue
        # Same reasoning as the TOTP step: the claim is one conditional UPDATE, so
        # two logins holding the same recovery code cannot both win. rowcount 0
        # means someone else spent it between our read and our write.
        claimed = cast(
            CursorResult[Any],
            await session.execute(
                update(UserRecoveryCode)
                .where(UserRecoveryCode.id == row.id, UserRecoveryCode.used_at.is_(None))
                .values(used_at=_now())
            ),
        )
        if claimed.rowcount == 1:
            remaining = len(rows) - 1
            await audit_service.record(
                session,
                AuditAction.AUTH_RECOVERY_CODE_USED,
                actor=user,
                entity_type="user",
                entity_id=user.id,
                metadata={"remaining_codes": remaining},
            )
            await session.flush()
            return "recovery"
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="That recovery code is not valid.")
    raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="That recovery code is not valid.")


async def disable(session: AsyncSession, user: User, *, password: str) -> None:
    """Turn the second factor off. Requires the password: it is a downgrade."""
    if not verify_password(user.password_hash, password):
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="Password is incorrect.")
    await session.execute(delete(UserRecoveryCode).where(UserRecoveryCode.user_id == user.id))
    await session.execute(delete(UserTotp).where(UserTotp.user_id == user.id))
    await audit_service.record(
        session,
        AuditAction.USER_PROFILE_CHANGED,
        actor=user,
        entity_type="user",
        entity_id=user.id,
        metadata={"totp": "disabled"},
    )
    await session.flush()
