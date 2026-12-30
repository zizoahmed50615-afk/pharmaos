"""RC-A permission audit: every /api/v1 route must be permission-guarded or
explicitly allowlisted here — with a justification, so an unguarded endpoint
can never slip in silently again.

Walks the DEPENDENCY TREE (route.dependant), not the decorator text: a guard
applied via Depends() anywhere in the chain counts, while a permission check
written inline inside the handler body does NOT — such a route fails this
audit until it gets a real guard dependency or a justified allowlist entry.

FastAPI 0.139 note: include_router wraps each router in _IncludedRouter, so
the walk recurses through .original_router.routes instead of app.routes.
"""

from fastapi.routing import APIRoute

from pharmaos_api.main import create_app

# Pre-session endpoints — reachable before any login BY DESIGN.
PUBLIC_ALLOWLIST = {
    ("POST", "/api/v1/auth/mobile/login"),
    ("POST", "/api/v1/auth/mobile/refresh"),
    ("POST", "/api/v1/auth/mobile/logout"),
    ("GET", "/api/v1/health"),  # device liveness probe (installer / watchdog)
    ("POST", "/api/v1/auth/login"),  # session bootstrap
    ("POST", "/api/v1/auth/refresh"),  # silent session renewal
    ("GET", "/api/v1/license/status"),  # activation screen HWID, pre-session
    # The device code alone, for the states in which the status read above is the thing that
    # failed: a support call opens with "open about and read me the code", and the status route is
    # the one whose failure blanks that screen. It sends the hwid and nothing else - no state, no
    # dates, no payload - to the same pre-session caller the status route already sends it to.
    ("GET", "/api/v1/license/device"),
    ("POST", "/api/v1/license/activate"),  # fresh device activates before login
    # Applying a revocation notice is the offline answer to a refund: the same
    # pre-session shape as activation. The proof is the vendor's Ed25519
    # signature, which the device owner cannot produce, and the middleware
    # rate-limits the path; there is no session to check and nothing a caller
    # can gain by calling it (it only removes capability).
    ("POST", "/api/v1/license/revocation"),
    ("GET", "/api/v1/health/ready"),  # readiness probe, pre-session by design
    ("GET", "/api/v1/system/setup-status"),  # first-run bootstrap (owner creation)
    # Mobile pre-authentication (plan §5.2/§5.3): no session exists yet. The
    # proof is the device key + the desktop approval, not a permission.
    ("POST", "/api/v1/mobile/pair/complete"),  # registers a device as pending
    ("GET", "/api/v1/mobile/pair/status"),  # signed status poll
    ("POST", "/api/v1/auth/mobile/nonce"),  # challenge issuance
    # Restore re-approval (plan §5.4): the parked device proves itself with its
    # own key plus the six digits the desktop showed. No session exists to check.
    ("POST", "/api/v1/mobile/device/reapprove"),
    # F-08c: the second step of an enrolled account's login. Pre-session by
    # design, exactly like login — the first step returned a challenge instead of
    # a session, and this call is what turns a verified code into one. The
    # challenge travels in the BODY (not a cookie), so there is no ambient
    # credential here for a permission check to protect; the proof is the code.
    # It sets no cookie until the code verifies.
    ("POST", "/api/v1/auth/totp/verify"),
}

# Authenticated operations on the CALLER'S OWN session — no object permission.
AUTH_ONLY_ALLOWLIST = {
    # Closing a drawer freezes the day's cash figure and it is guarded, but not by a permission:
    # the rule is ownership-or-manager - a cashier may close their own drawer because a night shift
    # has nobody else to count it, a manager may close any drawer in their branch - and it is
    # enforced in the handler against the ROW being closed (cashier.py close_session: row.cashier_id
    # != actor.id then user_has_permission(...)). A require_permission dependency cannot express it:
    # it would either lock a cashier out of their own drawer or let every cashier close everyone's.
    ("POST", "/api/v1/cashier/sessions/{session_id}/close"),
    ("GET", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/logout"),
    # Self-service password change. The authority here is identity plus
    # re-authentication plus CSRF, not a role permission: the caller must present
    # the CURRENT password in the body (an access token left on an unlocked till
    # is not enough), the CSRF token must match the double-submit cookie, and the
    # handler only ever acts on the session's own user — it takes no user id from
    # the request. A permission guard would be wrong in both directions: every
    # role must be able to rotate its own password, and no role should be able to
    # rotate someone else's through this route.
    ("POST", "/api/v1/auth/password/change"),
    # F-08c: the second factor, managed on the CALLER'S OWN account. None of
    # these take a user id — the service only ever acts on current_user — so
    # there is no object for a permission to guard. Enrolling needs a live
    # session (get_current_user) plus the CSRF token, and disabling additionally
    # needs the password re-typed.
    ("GET", "/api/v1/auth/totp/status"),
    ("POST", "/api/v1/auth/totp/enrol"),
    ("POST", "/api/v1/auth/totp/confirm"),
    ("POST", "/api/v1/auth/totp/disable"),
    # THE CALLER'S OWN PREFERENCES, and the reason matters more than the entry. The resource
    # is the session's own user: `preferences.py:58-85` reads and writes
    # `UserPreferences.user_id == current_user.id` and takes no user id from the request, so
    # there is no object for a permission to guard. A permission would be wrong in both
    # directions - every role must be able to choose its own language and density, and no role
    # should be able to set someone else's through this route - and adding one to turn this red
    # green would stop a cashier changing their own language. These two were red on the tip
    # before 19 Dec's merges; they are classified here, not silenced.
    ("GET", "/api/v1/me/preferences"),
    ("PUT", "/api/v1/me/preferences"),
}


def _api_routes(routes):  # type: ignore[no-untyped-def]
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        elif hasattr(r, "original_router"):  # FastAPI 0.139 _IncludedRouter
            yield from _api_routes(r.original_router.routes)


def _dep_qualnames(route: APIRoute) -> set[str]:
    names: set[str] = set()

    def walk(dependant):  # type: ignore[no-untyped-def]
        names.add(dependant.call.__qualname__)
        for sub in dependant.dependencies:
            walk(sub)

    walk(route.dependant)
    return names


# A GUARD THAT IS NOT CALLED require_* IS STILL A GUARD, AND THIS AUDIT HAS TO SEE IT. The cashier
# report route enforces its rule as a route dependency (`_require_session_reader`, cashier.py):
# the drawer's own cashier, or a viewer of that branch. It ran before the handler, and this audit's
# name prefix could not see it, so GET /api/v1/cashier/sessions/{session_id}/report was reported
# unguarded on 30 Dec 2026 on a tree where the guard was already in place. Named by EXACT qualname
# rather than by a substring: a dependency whose name merely mentions a guard is not a check.
NAMED_GUARD_DEPENDENCIES = frozenset({"_require_session_reader"})


def _is_permission_guard(qualname: str) -> bool:
    """Whether one dependency name is a permission check this audit can count."""
    if qualname.startswith(
        ("require_permission", "require_any_permission", "require_mobile_access")
    ):
        return True
    return qualname.split(".")[-1] in NAMED_GUARD_DEPENDENCIES


def test_the_audit_counts_a_named_guard_and_nothing_looser() -> None:
    """The recogniser, on the four names that decide the question.

    `_own_or_viewer` is the rule itself and it is called from inside the handler, not applied as a
    dependency: counting it would let every route whose guard is buried in the handler body pass an
    audit that exists to catch exactly that.
    """
    assert _is_permission_guard("require_permission")
    assert _is_permission_guard("_require_session_reader")
    assert not _is_permission_guard("_own_or_viewer")
    assert not _is_permission_guard("get_current_user")


def _classified() -> list[tuple[str, str, bool, bool]]:
    app = create_app(license_scheduler=False)
    rows: list[tuple[str, str, bool, bool]] = []
    for r in _api_routes(app.routes):
        if not r.path.startswith("/api/v1"):
            continue
        q = _dep_qualnames(r)
        has_perm = any(_is_permission_guard(n) for n in q)
        has_auth = any(n.endswith("get_current_user") for n in q)
        for method in sorted(m for m in r.methods if m != "HEAD"):
            rows.append((method, r.path, has_perm, has_auth))
    return rows


def test_every_route_is_guarded_or_allowlisted() -> None:
    unguarded: list[str] = []
    for method, path, has_perm, has_auth in _classified():
        if has_perm:
            continue
        key = (method, path)
        if key in PUBLIC_ALLOWLIST:
            assert not has_auth, f"{method} {path}: allowlisted public but requires auth"
            continue
        if key in AUTH_ONLY_ALLOWLIST:
            assert has_auth, f"{method} {path}: allowlisted auth-only but has no auth dep"
            continue
        unguarded.append(f"{method} {path}")
    assert not unguarded, (
        "routes without require_permission and not allowlisted "
        "(add a real guard dependency, or justify an allowlist entry here):\n"
        + "\n".join(unguarded)
    )


def test_allowlists_stay_exact() -> None:
    """A stale allowlist entry (route renamed/removed) must be pruned —
    orphaned exceptions are how guards quietly rot."""
    seen = {(m, p) for m, p, _, _ in _classified()}
    stale = [k for k in PUBLIC_ALLOWLIST | AUTH_ONLY_ALLOWLIST if k not in seen]
    assert not stale, f"allowlist entries no longer matching any route: {stale}"
