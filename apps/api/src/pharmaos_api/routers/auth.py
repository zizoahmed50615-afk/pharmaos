"""Auth endpoints: login / refresh / logout / me.

Session model (CLAUDE.md): httpOnly cookies + CSRF token. Tokens are also
returned in the body for the Electron main process (localhost HTTP).
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import middleware
from pharmaos_api.config import Settings, get_settings
from pharmaos_api.db import get_session
from pharmaos_api.deps import effective_permission_codes, get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.licensing import runtime as license_runtime
from pharmaos_api.models import User
from pharmaos_api.security import jwt
from pharmaos_api.security.csrf import enforce_csrf, generate_csrf_token
from pharmaos_api.services import auth_service, ddi_service, totp_service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=128)


class PasswordChangeRequest(BaseModel):
    """Self-service password change.

    `current_password` is required even though the caller is already
    authenticated: an access token left on an unlocked till must not be enough to
    take the account over.
    """

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


def _set_session_cookies(response: Response, s: Settings, access: str, refresh: str) -> str:
    csrf = generate_csrf_token()
    response.set_cookie(
        s.access_cookie_name,
        access,
        max_age=s.access_token_expire_minutes * 60,
        httponly=True,
        samesite="strict",
        secure=s.cookie_secure,
        path="/",
    )
    response.set_cookie(
        s.refresh_cookie_name,
        refresh,
        max_age=s.refresh_token_expire_hours * 3600,
        httponly=True,
        samesite="strict",
        secure=s.cookie_secure,
        path="/",
    )
    # CSRF cookie is intentionally NOT httpOnly (double-submit pattern).
    response.set_cookie(
        s.csrf_cookie_name,
        csrf,
        max_age=s.refresh_token_expire_hours * 3600,
        httponly=False,
        samesite="strict",
        secure=s.cookie_secure,
        path="/",
    )
    return csrf


def _clear_session_cookies(response: Response, s: Settings) -> None:
    for name in (s.access_cookie_name, s.refresh_cookie_name, s.csrf_cookie_name):
        response.delete_cookie(name, path="/")


def _user_payload(user: User, permissions: list[str] | None = None) -> dict[str, object]:
    """The signed-in account, with the permission set the client gates on.

    `permissions` is the server's resolution, never a client-side guess: the client's old static
    table keyed
    on the role CODE answered correctly for the six seeded roles and answered "no" for a custom role
    with
    every permission, so a pharmacy's own role saw screens with everything gated while its API calls
    succeeded.
    """
    return {
        "id": str(user.id),
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role.code if user.role is not None else None,
        "permissions": list(permissions or []),
        # THE CLIENT'S GATE, and the server's too: while this is true the account may only read
        # this answer, change the password, or sign out. The shell renders the password form
        # instead of the app rather than letting every screen fail with E-AUTH-007 one at a time.
        "password_change_required": bool(user.password_change_required),
    }


class AuthUserData(BaseModel):
    """The signed-in account, as every auth answer carries it.

    `role` is the role CODE, not a display name: the API is bilingual-neutral and the screen
    translates. It is nullable because a user row can exist with no role attached, and a
    client that assumed a string would crash on exactly that account.
    """

    id: str
    username: str
    full_name: str
    role: str | None
    # THE EFFECTIVE PERMISSION CODES. Always present, possibly empty; an empty list means this
    # account's role
    # grants nothing, which is a real answer and not the same as a failed load.
    permissions: list[str] = []
    #: True while the account still holds a password an administrator set. The shell shows the
    #: password form and nothing else; the API refuses every other route with E-AUTH-007.
    password_change_required: bool = False


class MeUserData(AuthUserData):
    """`branch_ids` is null for a super_admin, which means every branch rather than none.

    That is the one place in this surface where null is not "unknown" but "all", and it is
    documented here because a client that reads null as an empty list hides every branch
    from the one account that can see them all.
    """

    branch_ids: list[str] | None


class MeData(BaseModel):
    user: MeUserData


class SessionData(BaseModel):
    """A finished sign-in: the account and the token pair.

    The tokens are in the body as well as in httpOnly cookies because the Electron main
    process talks to localhost over HTTP and cannot read a cookie the renderer set. The CSRF
    token is here because the double-submit pattern needs the client to echo it.
    """

    user: AuthUserData
    access_token: str
    refresh_token: str
    csrf_token: str
    #: Present only when the device's licence is flagged: the session exists, and it
    #: reaches the recovery surface and nothing else. A silent confinement would read
    #: as a broken product on every other click, so the reason travels with the login.
    license_confinement: dict[str, object] | None = None


class LoginChallengeData(BaseModel):
    """A sign-in that is not finished: the owner is enrolled in TOTP, so the password alone
    buys a five-minute challenge and no session.

    This is a different document from `SessionData` on purpose, not a session with fields
    left empty - a client that treated it as one would hold a session that does not exist.
    `totp_required` is the discriminator and is always true here.
    """

    totp_required: Literal[True]
    challenge: str


class TotpVerifiedData(SessionData):
    """`second_factor` says which kind of code finished the login: "totp" or "recovery"."""

    second_factor: str


class PasswordChangedData(BaseModel):
    """Every other session for the account is signed out; the caller keeps working on the
    freshly issued pair, which is why the tokens are in the answer."""

    changed: bool
    sessions_revoked: bool
    access_token: str
    refresh_token: str
    csrf_token: str


class LoggedOutData(BaseModel):
    logged_out: bool


class TotpStatusData(BaseModel):
    """`enrolled` and `pending` are different states: a secret was issued and never
    confirmed is pending, and `is_enrolled` deliberately does not count it."""

    enrolled: bool
    pending: bool
    confirmed_at: str | None
    recovery_codes_remaining: int


class TotpEnrolmentData(BaseModel):
    """The pending secret and the otpauth:// URI to scan. Re-running enrolment rotates the
    secret, so an abandoned enrolment does not leave the first secret usable."""

    secret: str
    otpauth_uri: str


class TotpRecoveryCodesData(BaseModel):
    """The recovery codes, shown once at confirmation and never returned again."""

    recovery_codes: list[str]


class TotpDisabledData(BaseModel):
    disabled: bool


class DdiAckData(BaseModel):
    """A re-verification that succeeded, and the token a sale then carries.

    `token` is the raw acknowledgement token: it is returned once, stored hashed, and
    consumed atomically when the sale is created.
    """

    token: str
    expires_at: str
    review_id: str


class MeOut(BaseModel):
    success: Literal[True]
    data: MeData


class LoginOut(BaseModel):
    """Either a finished session or a second-factor challenge, never a half-session."""

    success: Literal[True]
    data: SessionData | LoginChallengeData


class SessionOut(BaseModel):
    success: Literal[True]
    data: SessionData


class TotpVerifiedOut(BaseModel):
    success: Literal[True]
    data: TotpVerifiedData


class PasswordChangedOut(BaseModel):
    success: Literal[True]
    data: PasswordChangedData


class LoggedOutOut(BaseModel):
    success: Literal[True]
    data: LoggedOutData


class TotpStatusOut(BaseModel):
    success: Literal[True]
    data: TotpStatusData


class TotpEnrolmentOut(BaseModel):
    success: Literal[True]
    data: TotpEnrolmentData


class TotpRecoveryCodesOut(BaseModel):
    success: Literal[True]
    data: TotpRecoveryCodesData


class TotpDisabledOut(BaseModel):
    success: Literal[True]
    data: TotpDisabledData


class DdiAckOut(BaseModel):
    success: Literal[True]
    data: DdiAckData


def _license_confinement() -> dict[str, object] | None:
    """Why this session is confined, when the device's licence is flagged.

    The gate refuses every route outside TAMPER_RECOVERY_PATHS while the flag is up,
    so the session this login just issued can only reach the recovery surface. That
    is deliberate, and it is invisible to the person signing in unless the response
    says it - a refusal on every click reads as a broken product, not a locked one.
    """
    state = license_runtime.get_state()
    if state is None or state.status != license_runtime.STATUS_TAMPER:
        return None
    return {
        "confined": True,
        "status": state.status,
        # ErrorCode is a plain class of string constants (errors.py:14, :114), not an
        # enum: `.value` does not exist and raised AttributeError, so the one request the
        # confinement exists to let through answered 500. A locked product reads as a
        # locked product; a broken one reads as a broken one, and this is the moment the
        # person needs to be told what is still reachable.
        "error_code": ErrorCode.LICENSE_TAMPER_DETECTED,
        # The licence screen's own words, not a second vocabulary for one state.
        "message_ar": (
            "تم الدخول، لكن هذا الجهاز موقوف لأن فحص الترخيص لم ينجح. "
            "المتاح الآن هو شاشة الترخيص ومسح العلامة فقط."
        ),
        "reachable": sorted(
            f"{method} {path}" for method, path in middleware.TAMPER_RECOVERY_PATHS
        ),
    }


@router.post("/login", response_model=LoginOut)
async def login(
    body: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    user = await auth_service.authenticate(session, body.username, body.password)
    # F-08c: the owner's password alone is no longer a session. The response says
    # a second factor is required and carries a short-lived challenge; no cookie is
    # set until /totp/verify accepts a code, so a half-finished login has no session.
    if await totp_service.is_enrolled(session, user):
        challenge = jwt.create_token(
            user_id=user.id,
            token_version=user.token_version,
            token_type="access",  # noqa: S106 — a token TYPE, not a credential
            role_code=user.role.code if user.role else None,
            extra_claims={"purpose": "totp"},
            expires_seconds=300,
        )
        return success_envelope({"totp_required": True, "challenge": challenge})
    access, refresh = auth_service.issue_token_pair(user)
    await auth_service.remember_refresh_jti(session, refresh, user)
    # A session is being issued, so this IS a login - recorded here and not at the password step.
    await auth_service.record_login(session, user)
    await session.flush()
    csrf = _set_session_cookies(response, get_settings(), access, refresh)
    return success_envelope(
        {
            "user": _user_payload(user, await effective_permission_codes(session, user)),
            "access_token": access,
            "refresh_token": refresh,
            "csrf_token": csrf,
            "license_confinement": _license_confinement(),
        }
    )


@router.post("/refresh", response_model=SessionOut)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    s = get_settings()
    token = request.cookies.get(s.refresh_cookie_name)
    if not token:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401)
    user, access, new_refresh = await auth_service.refresh_tokens(session, token)
    csrf = _set_session_cookies(response, s, access, new_refresh)
    return success_envelope(
        {
            "user": _user_payload(user, await effective_permission_codes(session, user)),
            "access_token": access,
            "refresh_token": new_refresh,
            "csrf_token": csrf,
        }
    )


@router.post("/logout", response_model=LoggedOutOut)
async def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    enforce_csrf(request)
    # Bump token_version: every outstanding token for this user becomes invalid.
    await auth_service.invalidate_sessions(session, current_user)
    _clear_session_cookies(response, get_settings())
    return success_envelope({"logged_out": True})


@router.post("/password/change", response_model=PasswordChangedOut)
async def change_password(
    body: PasswordChangeRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    """Change the caller's own password.

    Every other session for this user is signed out (token_version bump plus the
    refresh jti rows marked spent); the caller keeps working on a freshly issued
    pair. The audit row records the change with no password material in it.
    """
    enforce_csrf(request)
    s = get_settings()
    access, refresh = await auth_service.change_password(
        session,
        current_user,
        current_password=body.current_password,
        new_password=body.new_password,
    )
    csrf = _set_session_cookies(response, s, access, refresh)
    return success_envelope(
        {
            "changed": True,
            "sessions_revoked": True,
            "access_token": access,
            "refresh_token": refresh,
            "csrf_token": csrf,
        }
    )


@router.get("/me", response_model=MeOut)
async def me(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    from pharmaos_api.branch_access import accessible_branch_ids

    allowed = await accessible_branch_ids(session, current_user)
    payload = _user_payload(current_user, await effective_permission_codes(session, current_user))
    # F-001: null = every branch (super_admin); otherwise the member branch ids.
    payload["branch_ids"] = None if allowed is None else sorted(str(b) for b in allowed)
    return success_envelope({"user": payload})


class ReVerifyRequest(BaseModel):
    branch_id: uuid.UUID
    target_username: str | None = Field(default=None, max_length=50)
    password: str = Field(min_length=1, max_length=128)
    fingerprint_kind: str = Field(pattern="^(full_check|basket_only)$")
    fingerprint: str = Field(min_length=64, max_length=64)
    kind: str = Field(default="alerts_ack", pattern="^(alerts_ack|check_skipped)$")
    decisions: list[dict[str, object]] = Field(default_factory=list, max_length=200)
    dataset_version: str | None = None


@router.post("/re-verify", response_model=DdiAckOut)
async def re_verify(
    body: ReVerifyRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """Pharmacist password re-verification for major/contraindicated DDI acks (§ 4.5)."""
    enforce_csrf(request)
    ack = await ddi_service.reverify_and_issue_ack(
        session,
        branch_id=body.branch_id,
        requester=current_user,
        target_username=body.target_username,
        password=body.password,
        fingerprint_kind=body.fingerprint_kind,
        fingerprint=body.fingerprint,
        kind=body.kind,
        decisions=body.decisions,
        dataset_version=body.dataset_version,
    )
    await session.flush()
    return success_envelope(ack)


class TotpVerifyRequest(BaseModel):
    challenge: str = Field(min_length=1, max_length=4096)
    code: str = Field(min_length=1, max_length=64)


class TotpConfirmRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class TotpDisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


@router.post("/totp/verify", response_model=TotpVerifiedOut)
async def totp_verify(
    body: TotpVerifyRequest,
    response: Response,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    """Second step of the owner's login: a TOTP or recovery code finishes it."""
    payload = jwt.decode_token(body.challenge, expected_type="access")
    if payload.get("purpose") != "totp":
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="Not a second-factor challenge.")
    user = await auth_service.get_active_user_by_id(session, uuid.UUID(str(payload["sub"])))
    if user is None or int(payload.get("token_version", -1)) != user.token_version:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, message="This challenge is no longer valid.")
    method = await totp_service.verify(session, user, code=body.code)
    access, refresh = auth_service.issue_token_pair(user)
    await auth_service.remember_refresh_jti(session, refresh, user)
    # The login completes HERE for an enrolled account: the password step only opened a challenge.
    await auth_service.record_login(session, user)
    await session.flush()
    csrf = _set_session_cookies(response, get_settings(), access, refresh)
    return success_envelope(
        {
            "user": _user_payload(user, await effective_permission_codes(session, user)),
            "access_token": access,
            "refresh_token": refresh,
            "csrf_token": csrf,
            "second_factor": method,
        }
    )


@router.get("/totp/status", response_model=TotpStatusOut)
async def totp_status(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    return success_envelope(await totp_service.status(session, current_user))


@router.post("/totp/enrol", response_model=TotpEnrolmentOut)
async def totp_enrol(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    """Start enrolment: returns the secret and the otpauth:// URI to scan."""
    enforce_csrf(request)
    return success_envelope(await totp_service.start_enrolment(session, current_user))


@router.post("/totp/confirm", response_model=TotpRecoveryCodesOut)
async def totp_confirm(
    body: TotpConfirmRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    """Confirm with a code from the authenticator; returns the recovery codes once."""
    enforce_csrf(request)
    return success_envelope(
        await totp_service.confirm_enrolment(session, current_user, code=body.code)
    )


@router.post("/totp/disable", response_model=TotpDisabledOut)
async def totp_disable(
    body: TotpDisableRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    """Turn the second factor off. The password is required: this is a downgrade."""
    enforce_csrf(request)
    await totp_service.disable(session, current_user, password=body.password)
    return success_envelope({"disabled": True})
