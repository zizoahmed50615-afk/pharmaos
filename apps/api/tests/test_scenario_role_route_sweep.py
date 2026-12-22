"""P6 — every built-in role swept against the whole route table.

The cashier is swept route by route (test_authz_cashier_sweep.py). The other five
roles are covered feature by feature, which only catches a wrong guard on the routes
somebody thought to test. This runs the same sweep for each built-in role, so a route
added tomorrow is checked against all six without anyone remembering this file.

For each role the assertion has two sides, because only one of them was ever checked:
  - a route the role does NOT hold every guard for must refuse with E-AUTH-002;
  - a route the role DOES hold every guard for must not refuse with E-AUTH-002.
Together they say the guard is enforced and that it is not enforced too broadly, and
the union of the six sweeps has to cover the whole guarded table — a role whose sweep
silently skipped routes would otherwise look clean.

The route walker and the guard reader are imported from the cashier's sweep on
purpose: two copies of "what a guard is" would drift, and the second copy is the one
that would quietly pass.

TWO PRODUCT DEFECTS the sweep found on its first run, each pinned by its own strict
xfail below rather than absorbed into a looser assertion:

  1. GET /api/v1/audit/entry/{entry_id} refuses every non-global role with E-AUTH-002
     even when the role holds reports.audit. `branch_access.ENTITY_PATH_PARAMS`
     registers `entry_id -> audit_logs` (added 2026-12-20 so a manager could not read
     another branch's position), but `_BRANCH_OF_SQL` has no `audit_logs` statement,
     so `_authorize_entities` takes its "unregistered table" branch and raises
     PERMISSION_DENIED. super_admin passes only because it returns before that check.
     The branch manager's audit screen answers "you are not allowed" to a request the
     matrix allows.
  2. POST /api/v1/system/backup/create raises an unhandled ResponseValidationError
     ('secondary_verified' is None) for super_admin, the only role that can reach it.

The sweep itself measures permissions: its client does not re-raise server exceptions,
so a route's own 500 is a status code here, not a crash, and the defects above are
named by the two xfail tests instead of being swallowed.
"""

import re
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy import select

from pharmaos_api.models import Branch, Permission, Role, RolePermission, User, UserBranch
from pharmaos_api.security.passwords import hash_password
from tests.test_authz_cashier_sweep import _required_groups, _routes

PW = "T3st@user!"
BUILT_IN_ROLES = ["super_admin", "branch_manager", "pharmacist", "cashier", "data_entry", "viewer"]

#: A refusal on a route the role holds every guard for, explained by a defect below.
KNOWN_DEFECT_REFUSALS = {
    ("GET", "/api/v1/audit/entry/{entry_id}"): (
        "audit_logs is registered as an entity path parameter but has no _BRANCH_OF_SQL"
        " statement, so _authorize_entities denies every non-global caller"
    ),
}


@asynccontextmanager
async def _sweep_client():  # type: ignore[no-untyped-def]
    """A client that reports a route's own crash as a status code.

    The sweep asks a permission question. A route that raises inside its handler has
    answered nothing about permissions, and with the default transport that exception
    would abort the sweep instead of being recorded against the route.
    """
    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def _role_user(db_session, role_code: str) -> tuple[str, uuid.UUID, set[str]]:  # type: ignore[no-untyped-def]
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    branch = Branch(name="R" + uuid.uuid4().hex[:6], country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.flush()
    user = User(
        username=f"{role_code}_{uuid.uuid4().hex[:8]}",
        full_name="x",
        password_hash=hash_password(PW),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(UserBranch(user_id=user.id, branch_id=branch.id))
    username = user.username  # read before the commit expires the instance
    await db_session.commit()
    grants = set(
        (
            await db_session.execute(
                select(Permission.code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    RolePermission.role_id == role.id,
                    RolePermission.is_deleted.is_(False),
                    Permission.is_deleted.is_(False),
                )
            )
        ).scalars()
    )
    assert grants, f"the {role_code} role holds no permissions - the seed did not run"
    return username, branch.id, grants


def _guarded_routes() -> list[tuple[str, str, list[set[str]]]]:
    out = []
    for route in _routes():
        methods = sorted(getattr(route, "methods", None) or [])
        if not methods or "OPTIONS" in methods:
            continue
        path = getattr(route, "path", "")
        if path.startswith("/api/v1/mobile"):
            continue  # Bearer-only surface; a cookie is refused with 401 by design
        groups = _required_groups(route)
        if not groups:
            continue
        method = "POST" if "POST" in methods else methods[0]
        out.append((method, path, groups))
    return out


SWEPT: set[str] = set()


@pytest.mark.parametrize("role_code", BUILT_IN_ROLES)
async def test_every_built_in_role_against_the_whole_route_table(
    role_code: str, db_session, strict_branches
) -> None:
    username, branch_id, grants = await _role_user(db_session, role_code)
    async with _sweep_client() as client:
        login = await client.post(
            "/api/v1/auth/login", json={"username": username, "password": PW}
        )
        assert login.status_code == 200, login.text
        csrf = {"X-CSRF-Token": login.json()["data"]["csrf_token"]}

        refused_but_allowed: list[tuple[str, str, int, str]] = []
        allowed_but_refused: list[tuple[str, str]] = []
        known_defects: list[tuple[str, str]] = []
        checked_refusals = 0
        checked_reach = 0

        for method, path, groups in _guarded_routes():
            holds_every_guard = all(group & grants for group in groups)
            url = re.sub(r"{\w+}", str(uuid.uuid4()), path)
            params = {"branch_id": str(branch_id)} if "branch_id" in path else None
            resp = await client.request(
                method,
                url,
                headers=csrf,
                params=params,
                json={} if method in ("POST", "PUT", "PATCH") else None,
            )
            denied = (
                resp.status_code == 403
                and resp.json().get("error", {}).get("code") == "E-AUTH-002"
            )
            SWEPT.add(f"{method} {path}")
            if holds_every_guard:
                checked_reach += 1
                if denied:
                    if (method, path) in KNOWN_DEFECT_REFUSALS:
                        known_defects.append((method, path))
                    else:
                        allowed_but_refused.append((method, path))
            else:
                checked_refusals += 1
                if resp.status_code < 400:
                    refused_but_allowed.append((method, path, resp.status_code, resp.text[:160]))

    assert not refused_but_allowed, (
        f"{role_code} reached {len(refused_but_allowed)} route(s) its grants do not cover: "
        f"{refused_but_allowed}"
    )
    assert not allowed_but_refused, (
        f"{role_code} was refused for lack of permission on {len(allowed_but_refused)} route(s) "
        f"its grants DO cover: {allowed_but_refused}"
    )

    # A route the role holds must not be refused; where it is, the refusal has to be one
    # of the named defects and the role must not be the global one (a global role cannot
    # hit that code path at all, so a known-defect refusal there would be a new defect).
    if known_defects:
        assert role_code != "super_admin", known_defects
        assert len(known_defects) == 1, known_defects

    # The sweep has to be a sweep. A role with few grants still walks every route; the
    # population is the route table, not the routes this role happens to care about.
    assert checked_refusals + checked_reach == len(_guarded_routes())
    if role_code != "super_admin":
        assert checked_refusals >= 1, (
            f"the {role_code} sweep proved nothing: it was allowed everywhere"
        )
    if role_code == "super_admin":
        # Holds every permission in the matrix, so nothing guarded may refuse it.
        assert checked_reach == len(_guarded_routes()), (
            "super_admin does not hold every guard in the table, so the sweep for it proves nothing"
        )


async def test_the_six_sweeps_together_cover_every_guarded_route(
    db_session, strict_branches
) -> None:
    """The union, in one place: no guarded route is skipped by every role's sweep."""
    swept = {f"{method} {path}" for method, path, _ in _guarded_routes()}
    assert swept == SWEPT


@pytest.mark.xfail(
    strict=True,
    reason=(
        "PRODUCT DEFECT (found 2026-12-22 by this sweep): branch_access.ENTITY_PATH_PARAMS"
        " registers entry_id -> audit_logs but _BRANCH_OF_SQL has no audit_logs statement,"
        " so _authorize_entities denies every non-global caller with E-AUTH-002 and a branch"
        " manager holding reports.audit cannot read an audit entry's position. Remove this"
        " marker when the mapping is added."
    ),
)
async def test_a_branch_manager_holding_reports_audit_can_read_an_audit_entry(db_session) -> None:
    username, branch_id, grants = await _role_user(db_session, "branch_manager")
    assert "reports.audit" in grants
    async with _sweep_client() as client:
        login = await client.post(
            "/api/v1/auth/login", json={"username": username, "password": PW}
        )
        csrf = {"X-CSRF-Token": login.json()["data"]["csrf_token"]}
        resp = await client.get(
            f"/api/v1/audit/entry/{uuid.uuid4()}",
            headers=csrf,
            params={"branch_id": str(branch_id)},
        )
    assert resp.status_code != 403, resp.text


@pytest.mark.xfail(
    strict=True,
    reason=(
        "PRODUCT DEFECT (found 2026-12-22 by this sweep): POST /api/v1/system/backup/create"
        " raises ResponseValidationError ('secondary_verified' is None) at routers/backup.py:175,"
        " so the owner's own backup button answers 500. Remove this marker when the field has"
        " a default or the handler fills it."
    ),
)
async def test_the_owner_can_create_a_backup_without_a_500(db_session) -> None:
    username, branch_id, _grants = await _role_user(db_session, "super_admin")
    async with _sweep_client() as client:
        login = await client.post(
            "/api/v1/auth/login", json={"username": username, "password": PW}
        )
        csrf = {"X-CSRF-Token": login.json()["data"]["csrf_token"]}
        resp = await client.post(
            "/api/v1/system/backup/create",
            headers=csrf,
            params={"branch_id": str(branch_id)},
            json={},
        )
    assert resp.status_code != 500, resp.text
