"""FastAPI dependencies: current user + permission enforcement.

CLAUDE.md mandates a permission check on EVERY endpoint:
    _: None = Depends(require_permission("inventory.view"))
Backend checks are authoritative — frontend guards are UX only.
"""

import uuid
from collections.abc import Awaitable, Callable

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import get_settings
from pharmaos_api.db import get_session
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import User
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

#: The only routes an account holding a temporary password may call.
#:
#: A password somebody else chose is a credential somebody else has seen. Until it is replaced
#: the account may read who it is, replace the password, and sign out - nothing else. The list
#: is paths, not prefixes: a prefix match would let /api/v1/auth/me-anything through.
_PASSWORD_CHANGE_ALLOWED = frozenset(
    {
        "/api/v1/auth/me",
        "/api/v1/auth/logout",
        "/api/v1/auth/password/change",
    }
)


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
        # A temporary password cannot stay the owner's indefinitely: until it is replaced the
        # account can only replace it (plus read who it is and sign out). Enforced here rather
        # than per route, so a route added tomorrow is covered without remembering to guard it.
        if web_user.password_change_required and request.url.path not in _PASSWORD_CHANGE_ALLOWED:
            raise ApiError(ErrorCode.PASSWORD_CHANGE_REQUIRED, 403)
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
    personally, minus any denied to them personally.

    ONE DEFINITION, MANY CALL SITES. This used to be its own query - role_permissions joined to
    permissions, plus the live rows in user_permission_grants - and a second copy of the same
    idea lived in user_has_permission. Two copies is how a personal grant came to widen one path
    and not the other, so the query now lives in the IAM authorization service and this function
    is the API-facing name for it. The service is also where a DENY row subtracts: grants alone
    could only add, so a permission a role gave could not be taken from one person without
    editing the role every other holder depends on.

    A personal grant stops counting when it is revoked, soft-deleted, or past its expiry, and a
    DENY stops subtracting the same way. NULL expiry is no expiry, which is a different fact
    from expired. An account that is not active answers with nothing at all.
    """
    from pharmaos_api.services.iam.authorization_service import get_effective_permissions

    return sorted(p.code for p in await get_effective_permissions(session, user) if p.granted)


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


_PERMISSION_CACHE_ATTR = "pharmaos_permission_codes"


def _permission_cache_key(user: User) -> tuple[object, ...]:
    """THE INPUTS THE RESOLUTION ACTUALLY READS, listed explicitly.

    `get_effective_permissions` asks three questions: the permission catalog (not per user), this
    user's role grants (`role_id`), and this user's live grants (`id`, plus the account flags that
    decide whether anything counts at all). It does not filter by branch, warehouse or any other
    scope - so a request cannot get two different answers for one user, and caching per user is
    correct today.

    IF A SCOPE IS EVER ADDED TO THAT QUERY, IT BELONGS IN THIS KEY. The key is written out rather
    than derived so that the change is a visible edit here instead of a silent staleness, and the
    test that would catch getting it wrong is
    tests/test_permission_resolution_is_cached.py::test_two_users_in_one_request_get_their_own_answers.
    """
    return (
        user.id,
        user.role_id,
        bool(user.is_active),
        user.account_status,
        bool(user.is_deleted),
    )


async def request_permission_codes(
    request: Request, session: AsyncSession, user: User
) -> frozenset[str]:
    """This user's effective permission codes, resolved ONCE per request.

    WHY. Every guarded route resolved them again, and one resolution is three statements (the
    catalog, the role's codes, the live grants). A traced request to a counters route that checks
    one permission ran the bundle twice - six statements before the route's own query - and every
    guarded route in the product paid it.

    WHY NOT IN get_current_user. Identity is who you are; authorization is what you may do, and this
    tree keeps them apart. Folding the permission read into the identity dependency would put the
    cost on every route, including the ones that never check a permission.

    WHY THE CACHE IS SAFE HERE. The resolution reads this user's row and the catalog, nothing else,
    and `get_session` is one session per request - so a code granted or revoked inside the same
    request is the one case that could read stale, and a route that grants a permission and then
    checks it in the same request does not exist in this tree.
    """
    cache: dict[tuple[object, ...], frozenset[str]] = (
        getattr(request.state, _PERMISSION_CACHE_ATTR, None) or {}
    )
    if not cache:
        setattr(request.state, _PERMISSION_CACHE_ATTR, cache)
    key = _permission_cache_key(user)
    codes = cache.get(key)
    if codes is None:
        codes = frozenset(await effective_permission_codes(session, user))
        cache[key] = codes
    return codes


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
        held = await request_permission_codes(request, session, current_user)
        if permission_code not in held:
            await _audit_permission_denied(request, current_user, (permission_code,))
            # THE REFUSAL NAMES WHAT WAS MISSING. "Permission denied." is the same sentence for a
            # wrong screen, a wrong user and a missing grant, so the person at the counter cannot
            # ask for the right thing and the manager reading it cannot grant it. The code goes in
            # the message AND in details, so a support call can be answered from either.
            raise ApiError(
                code or ErrorCode.PERMISSION_DENIED,
                403,
                message=message or f"Permission denied: {permission_code}.",
                details={"required_permissions": [permission_code]},
            )

    # THE MARK THE BRANCH GUARD READS. The app-level branch guard runs before any route
    # dependency, so without a way to find the route's permission guard it answers first - and a
    # caller who was never allowed to ask is told about the account's branch setup (E-AUTH-006)
    # instead of being refused for the permission (E-AUTH-002). branch_access walks the route's
    # dependency tree for this attribute and runs the permission check first.
    _check.__pharmaos_permission_guard__ = True  # type: ignore[attr-defined]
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

    _check.__pharmaos_permission_guard__ = True  # type: ignore[attr-defined]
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
        # THE SAME ANSWER AS require_permission, one code at a time. This used to query
        # role_permissions directly, which meant a DENY row subtracted on every route except the
        # ones that accept alternatives - so a permission taken from a person still worked wherever
        # the route offered a choice. Asking the one definition is what makes the two agree.
        held = await request_permission_codes(request, session, current_user)
        if not held.intersection(permission_codes):
            await _audit_permission_denied(request, current_user, permission_codes)
            raise ApiError(
                ErrorCode.PERMISSION_DENIED,
                403,
                message="Permission denied: one of " + ", ".join(permission_codes) + ".",
                details={"required_permissions": list(permission_codes)},
            )

    _check.__pharmaos_permission_guard__ = True  # type: ignore[attr-defined]
    return _check
