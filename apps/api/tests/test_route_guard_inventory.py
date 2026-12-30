"""Every route declares the permission it needs, or is on a justified list.

The inventory this pins, measured on 4e560d00: 334 routes, 306 with an explicit
permission guard, 28 without. The 28 are not "the ones we forgot" - each is a
route that runs before a session exists, is self-service for the signed-in user,
or checks its own rule inside the handler. They are listed here by name so a NEW
unguarded route fails this test instead of shipping quietly, and so that removing
a guard from one of these is a deliberate edit to this file rather than a
one-line diff nobody reads.

This is the durable form of a number in a report: a report is read once, a gate
is run every time.
"""

#: (method, path) -> why it carries no permission dependency.
UNGATED_BY_DESIGN = {
    ("POST", "/api/v1/auth/login"): "no session exists yet",
    ("POST", "/api/v1/auth/refresh"): "no session exists yet; the refresh token is the credential",
    ("POST", "/api/v1/auth/logout"): "ends the caller's own session",
    ("GET", "/api/v1/auth/me"): "the caller's own identity",
    ("POST", "/api/v1/auth/password/change"): "self-service; needs the current password",
    ("POST", "/api/v1/auth/mobile/login"): "pre-session, device-bound",
    ("POST", "/api/v1/auth/mobile/refresh"): "pre-session, device-bound",
    ("POST", "/api/v1/auth/mobile/logout"): "ends the caller's own device session",
    ("POST", "/api/v1/auth/mobile/nonce"): "pre-session, rate limited per key",
    ("POST", "/api/v1/auth/totp/enrol"): "self-service second factor",
    ("POST", "/api/v1/auth/totp/confirm"): "self-service second factor",
    ("POST", "/api/v1/auth/totp/verify"): "self-service second factor",
    ("POST", "/api/v1/auth/totp/disable"): "self-service second factor, needs the password",
    ("GET", "/api/v1/auth/totp/status"): "self-service second factor",
    ("GET", "/api/v1/me/preferences"): "the caller's own preferences",
    ("PUT", "/api/v1/me/preferences"): "the caller's own preferences",
    ("POST", "/api/v1/cashier/sessions/{session_id}/close"): (
        "owner-of-the-drawer OR cashier.close_session, checked in the handler"
    ),
    ("GET", "/api/v1/health"): "liveness probe, unauthenticated by design",
    ("HEAD", "/api/v1/health"): "liveness probe, unauthenticated by design",
    ("GET", "/api/v1/health/ready"): "readiness probe, unauthenticated by design",
    ("GET", "/api/v1/system/setup-status"): "answers before first-run setup exists",
    ("GET", "/api/v1/license/status"): "licence recovery allowlist",
    ("GET", "/api/v1/license/device"): "licence recovery allowlist",
    ("POST", "/api/v1/license/activate"): "licence recovery allowlist",
    ("POST", "/api/v1/license/revocation"): "vendor-signed, removes capability only",
    ("POST", "/api/v1/mobile/pair/complete"): "pre-session pairing, device key",
    ("GET", "/api/v1/mobile/pair/status"): "pre-session pairing, device key",
    ("POST", "/api/v1/mobile/device/reapprove"): "pre-session, device key + desktop code",
}


def _routes():  # type: ignore[no-untyped-def]
    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    out: list[object] = []

    def flatten(routes):  # type: ignore[no-untyped-def]
        for r in routes:
            if type(r).__name__ == "_IncludedRouter":
                flatten(r.original_router.routes)
            else:
                out.append(r)

    flatten(app.routes)
    return out


#: GUARDS THAT LIVE IN A DEPENDENCY FUNCTION RATHER THAN A PERMISSION OBJECT, BY EXACT NAME.
#:
#: `_require_session_reader` (routers/cashier.py) is the drawer's own cashier OR `view_cash`,
#: which cannot be expressed as a permission dependency: `cashier.view_cash` alone locks the cashier
#: out of their own count. It runs as a route dependency so this inventory can see it. The name is
#: matched EXACTLY, not by a substring, because the point of this file is that a guard is a fact
#: the route rather than a word in a function's name - and a loose pattern would let any function
#: called `require_something_else` pass as a guard.
RECOGNISED_DEPENDENCY_GUARDS = frozenset({"_require_session_reader"})


def _has_guard(route) -> bool:  # type: ignore[no-untyped-def]
    found = False

    def walk(dep):  # type: ignore[no-untyped-def]
        nonlocal found
        qn = getattr(getattr(dep, "call", None), "__qualname__", "") or ""
        if qn in RECOGNISED_DEPENDENCY_GUARDS or any(
            key in qn
            for key in ("require_permission", "require_any_permission", "require_mobile_access")
        ):
            found = True
        for sub in getattr(dep, "dependencies", []) or []:
            walk(sub)

    dep = getattr(route, "dependant", None)
    if dep is not None:
        walk(dep)
    return found


def test_every_route_is_gated_or_declared() -> None:
    unguarded = []
    for route in _routes():
        methods = sorted(getattr(route, "methods", None) or [])
        if not methods or "OPTIONS" in methods:
            continue
        if _has_guard(route):
            continue
        for method in methods:
            if (method, route.path) not in UNGATED_BY_DESIGN:
                unguarded.append((method, route.path))
    assert not unguarded, (
        "routes with no permission guard and no entry in UNGATED_BY_DESIGN - either add the "
        f"guard or declare why it needs none: {sorted(unguarded)}"
    )


def test_the_declared_list_has_no_stale_entries() -> None:
    """A route that gained a guard, or was deleted, must leave this list."""
    live = set()
    for route in _routes():
        methods = sorted(getattr(route, "methods", None) or [])
        if not methods or "OPTIONS" in methods or _has_guard(route):
            continue
        for method in methods:
            live.add((method, route.path))
    stale = sorted(set(UNGATED_BY_DESIGN) - live)
    assert not stale, f"declared unguarded but not actually unguarded any more: {stale}"


def test_the_recogniser_does_not_call_an_unguarded_route_guarded() -> None:
    """THE CONTROL FOR THE INSTRUMENT ITSELF.

    Extending `_has_guard` to recognise a dependency by name makes the inventory able to see one
    guard - and a recogniser that says yes too easily turns this file into a test that passes every
    more route. So the recogniser is asked about a route known to carry no permission dependency
    all (`GET /api/v1/health`, a liveness probe) and must answer no.
    """
    health = [route for route in _routes() if getattr(route, "path", None) == "/api/v1/health"]
    assert health, "the health route is gone; pick another route known to carry no guard"
    for route in health:
        assert not _has_guard(
            route
        ), f"{route.path} reads as guarded, so this inventory would pass a route nobody guarded"
