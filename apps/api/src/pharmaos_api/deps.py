"""FastAPI dependencies: current user + permission enforcement.

CLAUDE.md mandates a permission check on EVERY endpoint:
    _: None = Depends(require_permission("inventory.view"))
Backend checks are authoritative — frontend guards are UX only.
"""

import uuid
from collections.abc import Awaitable, Callable

from fastapi import Depends, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import get_settings
from pharmaos_api.db import get_session
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Permission, RolePermission, User, UserPermissionGrant
from pharmaos_api.security.jwt import decode_token
from pharmaos_api.services.auth_service import get_active_user_by_id

# Auth modes that must NOT accept the browser cookie (plan §5.1): a mobile
# request is authenticated by its Bearer token alone, so a stale web cookie in
# the same client can never decide who the mobile caller is.
MOBILE_AUTH_MODES = frozenset({"mobile_access"})

#: Modes that run before any session exists (plan §5.1). They declare
#: `preauth_scope`: no get_current_user, no branch scope.
PREAUTH_MODES = frozenset(
    {
        "mobile_login",
        "mobile_refresh",
        "mobile_logout",
        "mobile_nonce",
        "mobile_pair_complete",
        "mobile_pair_status",
        "mobile_device_proof",
    }
)
MOBILE_AUDIENCE = "pharmaos-mobile"


def declare_auth_mode(mode: str) -> Callable[..., Awaitable[None]]:
    """Route-level declaration of how the route authenticates (plan §5.1).

    Kept for routes whose mode is set at request time. Routes registered on a
    mode-declaring router (see `routers.mobile.MobileRouter`) carry the mode on
    the route object instead — that is what the shared parser reads, because the
    app-level branch guard runs BEFORE any route dependency.
    """

    async def _declare(request: Request) -> None:
        request.state.auth_mode = mode

    return _declare


def route_auth_mode(request: Request) -> str | None:
    """The auth mode declared on the matched route (None = the web default)."""
    route = request.scope.get("route")
    return getattr(route, "auth_mode", None)


def _extract_access_token(request: Request) -> str:
    """Access token from the httpOnly cookie (browser/Electron) or Bearer header (services).

    Mobile modes are Bearer-only: the cookie is ignored, not merely outranked.
    """
    bearer = request.headers.get("Authorization", "")
    mode = route_auth_mode(request) or getattr(request.state, "auth_mode", None)
    if mode in MOBILE_AUTH_MODES:
        if bearer.startswith("Bearer "):
            return bearer.removeprefix("Bearer ")
        raise ApiError(ErrorCode.UNAUTHORIZED, 401)
    token = request.cookies.get(get_settings().access_cookie_name)
    if token:
        return token
    if bearer.startswith("Bearer "):
        return bearer.removeprefix("Bearer ")
    raise ApiError(ErrorCode.UNAUTHORIZED, 401)


async def get_current_user(
    request: Request, session: AsyncSession = Depends(get_session, scope="function")
) -> User:
    """The one parser (plan §5.1): mode-aware, cached per mode only.

    For a `mobile_access` route the order is Bearer -> audience -> dsid (session
    exists, active, unexpired) -> device approved with its thumbprint -> mtv ->
    active user. `mobile.access` itself is enforced by require_mobile_access on
    the route, so a role without it gets E-MOB-005 rather than a generic denial.
    """
    from pharmaos_api.services import mobile_auth  # local: mobile_auth imports deps

    mode = route_auth_mode(request) or getattr(request.state, "auth_mode", None)
    cached = getattr(request.state, "current_user", None)
    if cached is not None and getattr(request.state, "current_user_mode", mode) == mode:
        return cached  # type: ignore[no-any-return]
    if mode in MOBILE_AUTH_MODES:
        payload = decode_token(
            _extract_access_token(request),
            expected_type="access",
            expected_audience=MOBILE_AUDIENCE,
        )
        mobile_user = await mobile_auth.resolve_mobile_session(session, payload)
    else:
        payload = decode_token(_extract_access_token(request), expected_type="access")
        if payload.get("purpose") is not None:
            # F-08c: a purpose-scoped token (the TOTP challenge) is minted with
            # type=access so it can be carried, but it is NOT a session — it only
            # opens /auth/totp/verify. Refusing it here is what keeps the second
            # factor from being optional: without this guard the challenge a
            # password step returns would itself authorize every route.
            raise ApiError(ErrorCode.UNAUTHORIZED, 401)
        if payload.get("aud") is not None:
            # A mobile token must never authorize a web route (plan §5.1, G5).
            # ANY audience is refused, not just an exact "pharmaos-mobile": an
            # equality check let "pharmaos-mobile ", "PHARMAOS-MOBILE",
            # "pharmaos-mobile-x" and a list-valued aud through as web bearers.
            # The web pair carries no aud claim at all, so a token that has one
            # was minted for another surface.
            raise ApiError(ErrorCode.UNAUTHORIZED, 401)
        web_user = await get_active_user_by_id(session, uuid.UUID(payload["sub"]))
        if web_user is None or payload.get("token_version") != web_user.token_version:
            raise ApiError(ErrorCode.UNAUTHORIZED, 401)
        mobile_user = web_user
    request.state.current_user = mobile_user
    request.state.current_user_mode = mode
    return mobile_user


async def user_has_permission(session: AsyncSession, user: User, permission_code: str) -> bool:
    """Programmatic twin of require_permission — for CONDITIONAL behavior the
    guard pattern can't express (e.g. the shortage list redacts customer PII
    for roles below inventory.edit).

    ONE DEFINITION, TWO CALL SITES. This asks effective_permission_codes rather than repeating
    its query, so a personal grant cannot widen one path and not the other - the drift that would
    let the API allow a call the screen refuses to draw."""
    return permission_code in await effective_permission_codes(session, user)


async def effective_permission_codes(session: AsyncSession, user: User) -> list[str]:
    """Every permission code this user can exercise: their role's grants plus any granted to them
    personally, resolved once.

    THE SAME QUERY user_has_permission makes, asked for the whole set instead of one code - and
    since user_permission_grants existed it is the ONLY definition: that function now asks this one
    rather than repeating the query, because a grant the API allows and the client refuses is the
    silent failure this product has already been burned by once (the static role table that answered
    false for a custom role with every permission).

    A personal grant stops counting when it is revoked, soft-deleted, or past its expiry. NULL expiry
    is no expiry, which is a different fact from expired.
    """
    codes: set[str] = set()
    if user.role_id is not None:
        stmt = (
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(
                RolePermission.role_id == user.role_id,
                RolePermission.is_deleted.is_(False),
                Permission.is_deleted.is_(False),
            )
        )
        codes.update((await session.execute(stmt)).scalars().all())
    extra = (
        select(Permission.code)
        .join(UserPermissionGrant, UserPermissionGrant.permission_id == Permission.id)
        .where(
            UserPermissionGrant.user_id == user.id,
            UserPermissionGrant.revoked_at.is_(None),
            UserPermissionGrant.is_deleted.is_(False),
            or_(
                UserPermissionGrant.expires_at.is_(None),
                UserPermissionGrant.expires_at > func.now(),
            ),
            Permission.is_deleted.is_(False),
        )
    )
    codes.update((await session.execute(extra)).scalars().all())
    return sorted(codes)


async def _audit_permission_denied(
    request: Request, user: User, permissions: tuple[str, ...]
) -> None:
    """Record a refused request (ASVS 7.2.1 / 7.2.2).

    Written in its own transaction: the refusal raises, the request's transaction
    rolls back, and the record has to outlive it. The row says who, which route,
    which permission was required and that the answer was no.
    """
    from pharmaos_api.audit import AuditAction
    from pharmaos_api.services import audit_service

    await audit_service.record_independent(
        AuditAction.AUTHZ_DENIED,
        actor=user,
        metadata={
            "route": request.url.path,
            "method": request.method,
            "required_permissions": list(permissions),
            "result": "denied",
        },
    )


def require_permission(
    permission_code: str,
    *,
    code: str | None = None,
    message: str | None = None,
) -> Callable[..., Awaitable[None]]:
    """Endpoint guard: the current user's role must hold the permission (from the DB,
    which is seeded from packages/shared/permissions.ts — code is the source).

    `code` and `message` let a route refuse in its own words. The generic refusal is
    "Permission denied.", which tells the person at the counter nothing they can act on: a
    pharmacist reading it cannot tell whether they are in the wrong screen, signed in as the
    wrong user, or missing one permission a manager could grant in a minute. A route whose
    action is a named piece of work passes the permission by name and who can give it, the same
    way `require_mobile_access` keeps its own code for the same reason. The guard is unchanged:
    it is still one `require_permission` in the dependency tree, so the permission audit still
    sees it.
    """

    async def _check(
        request: Request,
        current_user: User = Depends(get_current_user),
        session: AsyncSession = Depends(get_session, scope="function"),
    ) -> None:
        if not await user_has_permission(session, current_user, permission_code):
            await _audit_permission_denied(request, current_user, (permission_code,))
            raise ApiError(code or ErrorCode.PERMISSION_DENIED, 403, message=message)

    return _check


def require_mobile_access() -> Callable[..., Awaitable[None]]:
    """Mobile gate (plan §5.6): the role must hold `mobile.access`.

    Its own code (E-MOB-005) because the app shows a different screen for "this
    account may not use the mobile app" than for "this screen is not yours".
    """

    async def _check(
        request: Request,
        current_user: User = Depends(get_current_user),
        session: AsyncSession = Depends(get_session, scope="function"),
    ) -> None:
        if not await user_has_permission(session, current_user, "mobile.access"):
            await _audit_permission_denied(request, current_user, ("mobile.access",))
            raise ApiError(ErrorCode.MOB_NO_ACCESS, 403)

    return _check


def require_any_permission(*permission_codes: str) -> Callable[..., Awaitable[None]]:
    """Endpoint guard for ALTERNATIVE permissions (any one suffices) — e.g. the
    shortage create accepts inventory.edit (staff) OR sales.create (a cashier
    recording a customer request from the POS)."""

    async def _check(
        request: Request,
        current_user: User = Depends(get_current_user),
        session: AsyncSession = Depends(get_session, scope="function"),
    ) -> None:
        if current_user.role_id is None:
            await _audit_permission_denied(request, current_user, permission_codes)
            raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
        stmt = (
            select(RolePermission.id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                RolePermission.role_id == current_user.role_id,
                RolePermission.is_deleted.is_(False),
                Permission.code.in_(permission_codes),
                Permission.is_deleted.is_(False),
            )
            .limit(1)
        )
        if (await session.execute(stmt)).scalar_one_or_none() is None:
            await _audit_permission_denied(request, current_user, permission_codes)
            raise ApiError(ErrorCode.PERMISSION_DENIED, 403)

    return _check
