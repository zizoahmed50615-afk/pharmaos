"""A cashier's own token must not open a manager's route.

The guard inventory says every route declares the permission it needs; this test
proves the declaration is ENFORCED on the server for the role that must never
reach it. It walks the whole route surface with a cashier session and requires a
refusal everywhere the cashier's role does not hold the route's permission.

It is deliberately a sweep, not a list: a route added tomorrow is covered without
anyone remembering this file. The cashier's grants are read from the database
(seeded from packages/shared/permissions.ts), so the population is the product's
own matrix rather than a copy of it.
"""

import re
import uuid

import pytest
from sqlalchemy import select

from pharmaos_api.models import Branch, Role, User, UserBranch
from pharmaos_api.security.passwords import hash_password

PW = "T3st@user!"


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


def _required_groups(route) -> list[set[str]]:  # type: ignore[no-untyped-def]
    """The route's permission guards, one set per guard.

    Each guard is an AND: two `require_permission` dependencies on one route both
    have to hold (POST /exchanges needs sales.create AND sales.return). A
    `require_any_permission(a, b)` guard is a single set, satisfied by either.
    Collapsing these into one flat set would have counted /exchanges as reachable
    for a cashier, who holds sales.create but not sales.return.
    """
    groups: list[set[str]] = []

    def walk(dep):  # type: ignore[no-untyped-def]
        call = getattr(dep, "call", None)
        qn = getattr(call, "__qualname__", "") or ""
        if "require_permission" in qn or "require_any_permission" in qn:
            try:
                cells = [c.cell_contents for c in (call.__closure__ or [])]
            except ValueError:
                cells = []
            codes: set[str] = set()
            for cell in cells:
                if isinstance(cell, str):
                    codes.add(cell)
                elif isinstance(cell, (list, tuple, set)):
                    codes.update(c for c in cell if isinstance(c, str))
            if codes:
                groups.append(codes)
        for sub in getattr(dep, "dependencies", []) or []:
            walk(sub)

    dep = getattr(route, "dependant", None)
    if dep is not None:
        walk(dep)
    return groups


async def _cashier(db_session) -> tuple[str, uuid.UUID, set[str]]:  # type: ignore[no-untyped-def]
    role = (await db_session.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    branch = Branch(name="C" + uuid.uuid4().hex[:6], country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.flush()
    username = f"cash_{uuid.uuid4().hex[:8]}"
    user = User(username=username, full_name="x", password_hash=hash_password(PW), role_id=role.id)
    db_session.add(user)
    await db_session.flush()
    db_session.add(UserBranch(user_id=user.id, branch_id=branch.id))
    await db_session.commit()
    from pharmaos_api.deps import user_has_permission

    grants: set[str] = set()
    from pharmaos_api.models import Permission, RolePermission

    rows = (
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
    grants = set(rows)
    assert grants, "the cashier role holds no permissions - the seed did not run"
    return username, branch.id, grants


async def test_a_cashier_cannot_reach_a_route_their_role_lacks(
    client, db_session, strict_branches
) -> None:
    username, branch_id, grants = await _cashier(db_session)
    login = await client.post("/api/v1/auth/login", json={"username": username, "password": PW})
    assert login.status_code == 200, login.text
    csrf = {"X-CSRF-Token": login.json()["data"]["csrf_token"]}

    checked = 0
    allowed_hits: list[tuple[str, str, int, str]] = []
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
        if all(group & grants for group in groups):
            continue  # every guard on this route is one the cashier legitimately holds
        method = "POST" if "POST" in methods else methods[0]
        url = re.sub(r"{\w+}", str(uuid.uuid4()), path)
        params = {"branch_id": str(branch_id)} if "branch_id" in path else None
        resp = await client.request(
            method,
            url,
            headers=csrf,
            params=params,
            json={} if method in ("POST", "PUT", "PATCH") else None,
        )
        checked += 1
        if resp.status_code < 400:
            allowed_hits.append((method, path, resp.status_code, resp.text[:160]))
    assert (
        not allowed_hits
    ), f"a cashier reached {len(allowed_hits)} manager route(s): {allowed_hits}"
    assert checked >= 90, f"the sweep only covered {checked} routes"
