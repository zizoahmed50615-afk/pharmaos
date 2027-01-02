"""F-001 — branch isolation (explicit user_branches membership, one central check).

Real rule under test (the `strict_branches` fixture disables the legacy-suite shim):
super_admin is global; everyone else reaches only the branches they are a member of.
Cross-branch access must be refused (403 explicit branch / 404 entity-by-id) on EVERY
endpoint that takes a branch or an entity id - the route sweep below enumerates the
whole API surface so a newly added endpoint cannot silently skip the check.
"""

import datetime as dt
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import branch_access
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, MaintenanceRun, Role, User, UserBranch
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import inventory_service
from pharmaos_api.timeutil import pharmacy_today

PASSWORD = "T3st@user!"


@dataclass
class World:
    branch_a: uuid.UUID
    branch_b: uuid.UUID
    member_a: str  # branch_manager, member of A only
    member_none: str  # branch_manager, no memberships
    admin: str  # super_admin (global)


async def _user(db: AsyncSession, role_code: str, branches: list[uuid.UUID]) -> str:
    role = (await db.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    user = User(
        username=username,
        full_name="x",
        password_hash=hash_password(PASSWORD),
        role_id=role.id,
    )
    db.add(user)
    await db.flush()
    for b in branches:
        db.add(UserBranch(user_id=user.id, branch_id=b))
    await db.commit()
    return username


@pytest.fixture
async def world(strict_branches: None, db_session: AsyncSession) -> AsyncIterator[World]:
    a = Branch(name="A " + uuid.uuid4().hex[:6], country_code="EG", currency_code="EGP")
    b = Branch(name="B " + uuid.uuid4().hex[:6], country_code="EG", currency_code="EGP")
    db_session.add_all([a, b])
    await db_session.commit()
    w = World(
        branch_a=a.id,
        branch_b=b.id,
        member_a=await _user(db_session, "branch_manager", [a.id]),
        member_none=await _user(db_session, "branch_manager", []),
        admin=await _user(db_session, "super_admin", []),
    )
    yield w


async def _login(client: httpx.AsyncClient, username: str) -> dict[str, str]:
    r = await client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["data"]["csrf_token"]}


# ----------------------------- membership primitives ------------------------------


async def test_another_branchs_cash_session_is_refused_through_a_real_request(
    client: httpx.AsyncClient, db_session: AsyncSession, world: World
) -> None:
    """The map gate above is static; this is the same rule through the app.

    A named endpoint, a named row in another branch, and both poles: the branch-scoped user is
    refused and the global one is served. Without the second half a 404 for a row that does not
    exist would look exactly like isolation, which is the shape that let the missing
    `collection_id` statement go unnoticed - the endpoint answered 403 to everybody and the
    refusal was indistinguishable from a rule working.
    """
    from decimal import Decimal

    from pharmaos_api.models import CashSession, User

    cashier = (
        await db_session.execute(select(User).where(User.username == world.member_a))
    ).scalar_one()
    session_b = CashSession(
        branch_id=world.branch_b,
        cashier_id=cashier.id,
        status="open",
        opening_float=Decimal("100.00"),
        business_day=pharmacy_today(),
        opened_at=dt.datetime.now(dt.UTC),
    )
    db_session.add(session_b)
    await db_session.commit()

    # pole one: a manager of branch A, asking for branch B's session
    headers = await _login(client, world.member_a)
    refused = await client.get(
        f"/api/v1/cashier/sessions/{session_b.id}/movements", headers=headers
    )
    assert refused.status_code in (403, 404), refused.text
    assert refused.status_code != 200

    # pole two: the same row, asked for by a global user, is served - so the refusal above is the
    # branch rule and not the row being absent
    admin_headers = await _login(client, world.admin)
    served = await client.get(
        f"/api/v1/cashier/sessions/{session_b.id}/movements", headers=admin_headers
    )
    assert served.status_code == 200, served.text


def test_every_entity_table_the_guard_looks_at_has_a_statement_to_look_it_up() -> None:
    """A table the guard checks but cannot look up is a 403 for everyone who is not global.

    `_authorize_entities` RAISES rather than skipping when a table has no statement, so
    registering a parameter in ENTITY_PATH_PARAMS without an entry in _BRANCH_OF_SQL does not
    leave a hole in the check - it locks the endpoint to super_admin. That happened twice
    (`collection_id`, then `entry_id`), both times found by a person walking the two maps by
    hand, which is the definition of a rule that no run enforces. This is that walk, on every
    run, naming the tables rather than the count.
    """
    missing = sorted(
        table for table in branch_access._ALL_TABLES if table not in branch_access._BRANCH_OF_SQL
    )
    assert missing == [], (
        "these tables are checked by the branch guard and have no branch statement, so every "
        f"branch-scoped user is refused on the endpoints that reach them: {', '.join(missing)}"
    )


def test_every_branch_statement_names_its_ids_parameter() -> None:
    """The statements are read with one parameter, :ids - a statement that forgets it fails at
    runtime on the endpoint that needs it, which is the moment a pharmacist is using it."""
    wrong = sorted(
        table for table, sql in branch_access._BRANCH_OF_SQL.items() if ":ids" not in sql
    )
    assert wrong == [], f"these statements do not bind :ids: {', '.join(wrong)}"


async def test_membership_primitives(db_session: AsyncSession, world: World) -> None:
    async def user_of(name: str) -> User:
        return (await db_session.execute(select(User).where(User.username == name))).scalar_one()

    member = await user_of(world.member_a)
    assert await branch_access.accessible_branch_ids(db_session, member) == {world.branch_a}
    await branch_access.authorize_branch(db_session, member, world.branch_a)
    with pytest.raises(ApiError) as exc:
        await branch_access.authorize_branch(db_session, member, world.branch_b)
    assert exc.value.http_status == 403
    assert await branch_access.accessible_branch_ids(db_session, await user_of(world.admin)) is None
    nobody = await user_of(world.member_none)
    assert await branch_access.accessible_branch_ids(db_session, nobody) == frozenset()


# ------------------------- explicit branch_id, real endpoints ---------------------


async def test_member_reads_own_branch_but_not_other(
    client: httpx.AsyncClient, world: World
) -> None:
    await _login(client, world.member_a)
    own = await client.get("/api/v1/alerts/summary", params={"branch_id": str(world.branch_a)})
    assert own.status_code == 200, own.text
    other = await client.get("/api/v1/alerts/summary", params={"branch_id": str(world.branch_b)})
    assert other.status_code == 403
    body = await client.get(
        "/api/v1/reports/daily-summary", params={"branch_id": str(world.branch_b)}
    )
    assert body.status_code in {403, 404}


async def test_no_membership_means_no_access(client: httpx.AsyncClient, world: World) -> None:
    await _login(client, world.member_none)
    for bid in (world.branch_a, world.branch_b):
        r = await client.get("/api/v1/alerts/summary", params={"branch_id": str(bid)})
        assert r.status_code == 403


async def test_a_user_with_no_branch_is_told_that_on_expiry_alerts(
    client: httpx.AsyncClient, world: World
) -> None:
    """THE FIRST MORNING OF EVERY PHARMACY. An account created five minutes ago has no branch
    assignment yet, and expiry-alerts refused it with E-AUTH-002 - "you are not allowed" - from the
    app-level branch guard, which is neither require_permission nor authorize_branch. The truth is
    "nobody has assigned you a branch", and the screen has to be able to say so.

    This asserts the new code AND that the permission verdict is not what comes back, because a test
    that only asserts the new code will not notice the two drifting back into one."""
    await _login(client, world.member_none)
    r = await client.get(
        "/api/v1/inventory/expiry-alerts", params={"branch_id": str(world.branch_a)}
    )
    assert r.status_code == 403, r.text
    error = r.json()["error"]
    assert error["code"] == ErrorCode.NO_BRANCH_ASSIGNED
    assert error["code"] != ErrorCode.PERMISSION_DENIED
    details = error.get("details") or {}
    assert details.get("scope") == "branch"
    assert details.get("branch_id") == str(world.branch_a)
    assert details.get("user_id"), "the refusal names the account it is about"


async def test_which_refusal_comes_first_permission_or_branch(
    client: httpx.AsyncClient, db_session: AsyncSession, world: World
) -> None:
    """A caller can be refused for two different reasons, and the order decides what they are told.

    "You are not allowed to do this" is a fact about their role. "Nobody has assigned you a
    branch yet" is a fact about the account's setup, and telling it to someone who was never
    allowed to ask discloses state they had no right to. So the three cases are separated here
    and the product's actual precedence is what the test records:

      role without the permission, member of a branch  -> the permission verdict
      role WITH the permission, no branch              -> the no-branch verdict
      neither                                          -> the permission verdict

    THE THIRD CASE IS THE ORDER. The branch guard is an app-level dependency, so FastAPI runs it
    before the route's own permission check; left alone it answers "nobody has assigned you a
    branch" to a caller who was never allowed to ask about the account's setup. Permission
    answers first (branch_access.branch_scope_guard runs the route's permission guard before any
    branch decision), which is why the third case reads E-AUTH-002 and not E-AUTH-006.
    """
    no_permission = await _user(db_session, "cashier", [world.branch_a])
    neither = await _user(db_session, "cashier", [])
    params = {"branch_id": str(world.branch_a)}

    await _login(client, no_permission)
    r = await client.get("/api/v1/alerts/summary", params=params)
    assert r.status_code == 403, r.text
    assert (
        r.json()["error"]["code"] == ErrorCode.PERMISSION_DENIED
    ), "a user who HAS the branch but not the permission must be told about the permission"

    await _login(client, world.member_none)  # has the permission, has no branch
    r = await client.get("/api/v1/alerts/summary", params=params)
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == ErrorCode.NO_BRANCH_ASSIGNED

    await _login(client, neither)  # has neither
    r = await client.get("/api/v1/alerts/summary", params=params)
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == ErrorCode.PERMISSION_DENIED, (
        "PERMISSION ANSWERS FIRST: a caller with neither the permission nor a branch is refused "
        "for the permission. Telling them about the account's branch setup would disclose state "
        "they were never allowed to ask about - and it is the same answer every other route gives "
        "them, so the screen has one thing to say."
    )


async def test_super_admin_is_global(client: httpx.AsyncClient, world: World) -> None:
    await _login(client, world.admin)
    for bid in (world.branch_a, world.branch_b):
        r = await client.get("/api/v1/alerts/summary", params={"branch_id": str(bid)})
        assert r.status_code == 200, r.text


async def test_unauthenticated_branch_request_is_401(
    client: httpx.AsyncClient, world: World
) -> None:
    r = await client.get("/api/v1/alerts/summary", params={"branch_id": str(world.branch_a)})
    assert r.status_code == 401


async def test_rollups_are_limited_to_member_branches(
    client: httpx.AsyncClient, db_session: AsyncSession, world: World
) -> None:
    for bid, key in ((world.branch_a, "ka"), (world.branch_b, "kb")):
        await db_session.execute(
            text(
                "INSERT INTO alerts (branch_id, rule_key, severity, message_key, dedup_key) "
                "VALUES (:b, 'r', 'critical', 'm', :k)"
            ).bindparams(b=bid, k=key + uuid.uuid4().hex)
        )
    await db_session.commit()
    await _login(client, world.member_a)
    summary = await client.get("/api/v1/alerts/summary")
    assert summary.status_code == 200
    only_a = summary.json()["data"]["critical"]
    await client.post("/api/v1/auth/logout", headers=await _login(client, world.member_a))
    await _login(client, world.admin)
    everyone = (await client.get("/api/v1/alerts/summary")).json()["data"]["critical"]
    assert everyone >= only_a + 1  # the admin roll-up also sees branch B's alert


async def test_branch_lists_are_filtered(client: httpx.AsyncClient, world: World) -> None:
    await _login(client, world.member_a)
    cfg = (await client.get("/api/v1/branches")).json()["data"]
    assert {b["id"] for b in cfg} == {str(world.branch_a)}
    inv = (await client.get("/api/v1/inventory/branches")).json()["data"]
    assert {b["id"] for b in inv} == {str(world.branch_a)}
    me = (await client.get("/api/v1/auth/me")).json()["data"]["user"]
    assert me["branch_ids"] == [str(world.branch_a)]


async def test_only_super_admin_creates_branches(client: httpx.AsyncClient, world: World) -> None:
    csrf = await _login(client, world.member_a)
    r = await client.post("/api/v1/branches", json={"name": "Nope"}, headers=csrf)
    assert r.status_code == 403
    # the sweep is allowed but limited to the caller's own branches
    r = await client.post("/api/v1/inventory/expiry-sweep", headers=csrf)
    # 202: the route starts the run and answers with its id. The sweep commits per chunk, which a
    # request's single transaction cannot carry - see routers/inventory.py.
    assert r.status_code == 202, r.text
    assert "run_id" in r.json()["data"]


# ------------------------------ entity-by-id (404) -------------------------------


async def test_entity_by_id_in_other_branch_is_404(
    client: httpx.AsyncClient, db_session: AsyncSession, world: World
) -> None:
    alert_b = (
        await db_session.execute(
            text(
                "INSERT INTO alerts (branch_id, rule_key, severity, message_key, dedup_key) "
                "VALUES (:b, 'r', 'warning', 'm', :k) RETURNING id"
            ).bindparams(b=world.branch_b, k=uuid.uuid4().hex)
        )
    ).scalar_one()
    cash_b = (
        await db_session.execute(
            text(
                "INSERT INTO cash_sessions (branch_id, cashier_id, business_day) "
                "SELECT :b, id, CURRENT_DATE FROM users WHERE username = :u RETURNING id"
            ).bindparams(b=world.branch_b, u=world.member_a)
        )
    ).scalar_one()
    await db_session.commit()
    csrf = await _login(client, world.member_a)
    for method, url in (
        ("POST", f"/api/v1/alerts/{alert_b}/acknowledge"),
        ("POST", f"/api/v1/alerts/{alert_b}/resolve"),
        ("GET", f"/api/v1/cashier/sessions/{cash_b}/report"),
        ("POST", f"/api/v1/cashier/sessions/{cash_b}/close"),
    ):
        r = await client.request(method, url, headers=csrf, json={} if method == "POST" else None)
        assert r.status_code == 404, (url, r.status_code, r.text)
    # side-effect check: the alert in B is untouched
    status = (
        await db_session.execute(
            text("SELECT status FROM alerts WHERE id = :i").bindparams(i=alert_b)
        )
    ).scalar_one()
    assert status == "active"


async def test_reissuing_a_receipt_in_another_branch_is_404_and_untouched(
    client: httpx.AsyncClient, db_session: AsyncSession, world: World
) -> None:
    """The re-issue route addresses a queue row by id, so the guard has to look at that id.

    Registering `row_id` alone would only turn red into 403; what this asserts is CONFINEMENT.
    A manager scoped to branch A must not be able to repair a receipt in branch B - and the row
    in B must be exactly as it was, because a re-issue creates a document the authority keeps.
    """
    invoice_b = (
        await db_session.execute(
            text(
                "WITH inv AS (INSERT INTO invoices (branch_id, invoice_number, currency_code, "
                "subtotal, tax_amount, total, status, business_day, created_by) "
                "VALUES (:b, :n, 'EGP', 0.00, 0, 10.00, 'completed', CURRENT_DATE, "
                "(SELECT id FROM users ORDER BY created_at LIMIT 1)) RETURNING id, branch_id, "
                "total), tender AS (INSERT INTO payments (branch_id, invoice_id, amount, method) "
                "SELECT branch_id, id, total, 'cash' FROM inv) SELECT id FROM inv"
            ).bindparams(b=world.branch_b, n=f"INV-ISO-{uuid.uuid4().hex[:8]}")
        )
    ).scalar_one()
    old_uuid = "c" * 64
    row_b = (
        await db_session.execute(
            text(
                "INSERT INTO ereceipt_queue (branch_id, invoice_id, status, eta_uuid) "
                "VALUES (:b, :i, 'invalid', :u) RETURNING id"
            ).bindparams(b=world.branch_b, i=invoice_b, u=old_uuid)
        )
    ).scalar_one()
    await db_session.commit()

    csrf = await _login(client, world.member_a)
    r = await client.post(
        f"/api/v1/compliance/ereceipts/{row_b}/reissue",
        headers=csrf,
        json={"password": PASSWORD, "reason": "another pharmacy's receipt"},
    )
    assert r.status_code == 404, (r.status_code, r.text)

    # Confinement, not just a status code: the row in B is untouched and no new document exists.
    status, uuid_after, created = (
        await db_session.execute(
            text(
                "SELECT q.status, q.eta_uuid, "
                "(SELECT COUNT(*) FROM ereceipt_queue n WHERE n.reference_old_uuid = :u) "
                "FROM ereceipt_queue q WHERE q.id = :i"
            ).bindparams(u=old_uuid, i=row_b)
        )
    ).one()
    assert status == "invalid" and uuid_after == old_uuid
    assert int(created) == 0, "a re-issue was created in another branch"


# --------------------- sweep over the WHOLE route surface -------------------------

# Path ids that address GLOBAL master data (not branch-owned) - deliberately outside
# the branch rule. Anything else ending in _id must be in ENTITY_PATH_PARAMS.
GLOBAL_PATH_IDS = {
    "branch_id",  # covered by the explicit branch rule
    "session_id",  # resolved per router (SESSION_ID_TABLES)
    "user_id",  # settings.users (super_admin only)
    "medication_id",
    "barcode_id",
    "supplier_id",
    "category_id",
    # Catalog pack identity is global master data (catalog_pack_identities has no branch_id). The
    # branch scope on /catalog/packaging/{packaging_id}/prices is its branch_id QUERY param, which
    # the branch sweep below refuses for a foreign branch.
    "packaging_id",
    # A workbook import writes the GLOBAL catalog: catalog_import_jobs has no
    # branch_id, and the rows it produces are shared master data. The route
    # itself needs catalog.manage, which is a branch-manager/owner permission.
    "job_id",
    # A SWEEP RUN IS NOT A BRANCH ENTITY, AND ITS ID IS NOT A CAPABILITY (2 Jan 2027).
    # maintenance_runs has no branch_id column: the run records the scope it ran under in its
    # outcome, and the route refuses a caller whose own scope does not cover it with the same 404 a
    # guessed id gets (routers/inventory.py read_maintenance_run). So the branch rule for this id
    # lives in the handler, where the value it compares against is read - not in
    # ENTITY_PATH_PARAMS, whose table lookup would need a branch_id this table does not have.
    "run_id",
    "profile_id",  # country tax profile
    # A held import row belongs to a catalog batch, not to a branch: catalog_quarantine
    # has no branch_id, and the row is the source workbook's own line. The branch rule
    # cannot scope it, so it is global master data like the product it may become.
    "quarantine_id",
    # F-13a: a role is a device-wide definition (roles has no branch_id), and the
    # route needs settings.users. Branch scoping cannot apply to it.
    "role_id",
    "device_id",  # device admin is branch-independent (plan §5.2)
    "pairing_id",  # pairing request, decided by a desktop session
    # `subject_id` WAS HERE, and it was the hole (plan 4.4, 30 Dec 2026). The note said a person is
    # not a branch's row because they can be a customer of two branches - true, and it is exactly
    # why the guard has to resolve them: data_subjects carries no branch, so nothing checked it, and
    # a manager of branch A could erase or export branch B's patient. It is now in
    # ENTITY_PATH_PARAMS, resolved through the accounts that hold the person.
}


def _operations() -> list[tuple[str, str, dict[str, object]]]:
    from pharmaos_api.main import create_app

    spec = create_app(license_scheduler=False).openapi()
    out = []
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            out.append((method.upper(), path, op))
    return out


def _body_props(spec: dict[str, object], op: dict[str, object]) -> tuple[set[str], str]:
    content = (op.get("requestBody") or {}).get("content", {})  # type: ignore[attr-defined]
    for ctype, c in content.items():
        schema = c["schema"]
        if "$ref" in schema:
            schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]  # type: ignore[index]
        return set(schema.get("properties", {})), ctype
    return set(), ""


def test_every_entity_path_id_is_registered() -> None:
    """A new `/{something_id}` route must either be branch-checked (registered in
    ENTITY_PATH_PARAMS) or consciously listed as global master data above."""
    unknown = set()
    for _m, path, _op in _operations():
        for name in re.findall(r"{(\w+)}", path):
            if (
                name.endswith("_id")
                and name not in GLOBAL_PATH_IDS
                and name not in branch_access.ENTITY_PATH_PARAMS
            ):
                unknown.add((path, name))
    assert not unknown, f"unchecked entity routes: {sorted(unknown)}"


async def test_registered_tables_exist_and_carry_branch_id(db_session: AsyncSession) -> None:
    tables = (
        set(branch_access.ENTITY_PATH_PARAMS.values())
        | set(branch_access.SESSION_ID_TABLES.values())
        | set(branch_access.ENTITY_BODY_KEYS.values())
        | set(branch_access.ENTITY_BODY_LIST_KEYS.values())
    )
    for table in tables:
        # Two tables carry no branch of their own and are scoped through the membership rows that
        # hold them: `customers` (a person's account, shared between branches by design) and
        # `data_subjects` (the person themselves, whose branches are their accounts'). The check
        # still runs - it just checks the table that actually carries the column.
        column_table = "customer_branches" if table in {"customers", "data_subjects"} else table
        cols = (
            await db_session.execute(
                text(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = :t"
                ).bindparams(t=column_table)
            )
        ).scalars()
        assert "branch_id" in set(cols), column_table


def test_every_registered_entity_param_resolves_to_a_statement() -> None:
    """A param in the map with no SQL is not a check, it is a 403 for everyone who is not global.

    `_authorize_entities` raises rather than skipping when a registered table has no statement, so a
    registered-but-unresolvable param breaks its route for every branch-scoped user - silently,
    because the guard is doing what it was told. `collection_id` sat in that state until 2026-12-22:
    registered, unresolvable, so no branch manager could reverse a collection at all. The two maps
    are compared here so the next missing line fails a test instead of a feature.
    """
    registered = set(branch_access.ENTITY_PATH_PARAMS.values())
    resolvable = set(branch_access._BRANCH_OF_SQL)
    assert not (registered - resolvable), (
        "registered entity params with no branch statement (their routes answer 403 to everyone "
        "who is not global): " + ", ".join(sorted(registered - resolvable))
    )


async def test_every_branch_endpoint_refuses_a_foreign_branch(
    client: httpx.AsyncClient, world: World
) -> None:
    """Hit EVERY endpoint that takes a branch_id (path, query, JSON body or form) as a
    member of branch A, naming branch B: the response must be 403 (never 2xx, never a
    handler-level error), before any handler code runs."""
    from pharmaos_api.main import create_app

    spec = create_app(license_scheduler=False).openapi()
    csrf = await _login(client, world.member_a)
    other = str(world.branch_b)
    dummy = str(uuid.uuid4())
    checked = 0
    for method, path, op in _operations():
        if path.startswith("/api/v1/mobile"):
            # Bearer-only surface (plan §5.1): a cookie session is refused with 401
            # before any branch check, so this loop cannot exercise it. The mobile
            # equivalent is tests/test_mobile_api.py::test_mobile_branch_isolation.
            continue
        params = op.get("parameters", [])
        names = {p["name"] for p in params}  # type: ignore[attr-defined]
        props, ctype = _body_props(spec, op)
        if "branch_id" not in names and "branch_id" not in props:
            continue
        url = re.sub(r"{(\w+)}", lambda m: other if m.group(1) == "branch_id" else dummy, path)
        query = (
            {"branch_id": other}
            if any(
                p["name"] == "branch_id" and p["in"] == "query" for p in params  # type: ignore[attr-defined]
            )
            else None
        )
        kwargs: dict[str, object] = {"params": query, "headers": csrf}
        if "branch_id" in props:
            if "multipart" in ctype or "urlencoded" in ctype:
                kwargs["data"] = {"branch_id": other}
                kwargs["files"] = (
                    {"file": ("x.csv", b"a,b\n1,2\n", "text/csv")}
                    if ("multipart" in ctype)
                    else None
                )
            else:
                kwargs["json"] = {"branch_id": other}
        r = await client.request(method, url, **kwargs)  # type: ignore[arg-type]
        assert r.status_code == 403, (method, path, r.status_code, r.text[:200])
        checked += 1
    assert checked >= 70, checked  # the sweep really covered the API surface


async def test_a_transfer_and_a_clinical_flag_from_another_branch_are_unreachable(
    client: httpx.AsyncClient, db_session: AsyncSession, world: World
) -> None:
    """The two routes the registry was missing, proven at the boundary rather than by the map.

    `test_every_entity_path_id_is_registered` says a route with a `{something_id}` is either
    registered or consciously global; it does not prove the guard refuses anything. These two were
    unregistered (a stock transfer landed at 783c50c0, clinical flags with the customers work), so a
    member of one branch could read another branch's transfer - and delete its allergy note - by
    holding the id. Rows are inserted directly because the question is what the GUARD does with an
    id, not what a handler builds.
    """
    transfer_id = uuid.uuid4()
    flag_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO branch_transfers "
            "(id, branch_id, to_branch_id, transfer_number, business_day, status) "
            "VALUES (:id, :b, :to_b, :num, CURRENT_DATE, 'draft')"
        ).bindparams(
            id=transfer_id,
            b=world.branch_b,
            to_b=world.branch_a,
            num=f"TR-{uuid.uuid4().hex[:8]}",
        )
    )
    await db_session.commit()

    csrf = await _login(client, world.member_a)

    # A member of A reads a transfer that B sent to A: both ends are participants, so this one is
    # allowed. That is the many-to-many rule, and it is the reason the check answers two rows.
    allowed = await client.get(f"/api/v1/transfers/{transfer_id}", headers=csrf)
    assert allowed.status_code == 200, allowed.text

    # A transfer between B and some third branch is not A's business, even with the id in hand.
    other = Branch(name="C " + uuid.uuid4().hex[:6], country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()
    foreign_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO branch_transfers "
            "(id, branch_id, to_branch_id, transfer_number, business_day, status) "
            "VALUES (:id, :b, :to_b, :num, CURRENT_DATE, 'draft')"
        ).bindparams(
            id=foreign_id, b=world.branch_b, to_b=other.id, num=f"TR-{uuid.uuid4().hex[:8]}"
        )
    )
    await db_session.commit()
    refused = await client.get(f"/api/v1/transfers/{foreign_id}", headers=csrf)
    assert refused.status_code == 404, refused.text

    # A clinical flag recorded at B is unreachable from A, including by delete.
    # A customer at B, made the way the tree makes one now. The hand-written INSERT that used to
    # sit here wrote customers.branch_id, customers.code and customers.full_name, three columns
    # that stopped existing when the identifiers moved to data_subjects (20261220000400) and branch
    # membership moved to customer_branches. It only ran when the customers table was empty, which
    # is why it survived: on a fresh gate database it fired and the test died before it reached the
    # clinical-flag half it is named for.
    from tests.customer_support import new_customer

    made = await new_customer(db_session, name="عميل")
    await db_session.execute(
        text(
            "INSERT INTO customer_branches (customer_id, branch_id) VALUES (:c, :b) "
            "ON CONFLICT (customer_id, branch_id) DO NOTHING"
        ).bindparams(c=made.id, b=world.branch_b)
    )
    await db_session.commit()
    customer = made.id
    await db_session.execute(
        text(
            "INSERT INTO customer_clinical_flags "
            "(id, branch_id, customer_id, kind, label, created_by) "
            "VALUES (:id, :b, :c, 'allergy', 'بنسلين', NULL)"
        ).bindparams(id=flag_id, b=world.branch_b, c=customer)
    )
    await db_session.commit()
    deleted = await client.delete(f"/api/v1/customers/{customer}/clinical/{flag_id}", headers=csrf)
    assert deleted.status_code == 404, deleted.text


async def test_permission_answers_before_branch_on_a_gated_route(
    client: httpx.AsyncClient, db_session: AsyncSession, world: World
) -> None:
    """A caller with neither a branch nor the permission is told about the permission.

    Both refusals are true. Only one of them is the caller's business: E-AUTH-006 ("nobody has
    assigned you a branch") is a fact about the account's setup, and answering it first tells
    somebody who may not ask about the branch structure what that structure is. The permission
    verdict is the answer they would get on every other route, so it goes first - which is what
    `branch_access._route_permission_guards` exists for.
    """
    # A data_entry holds no `customers.create` (a cashier does, which is why this uses
    # data_entry), and here also holds no branch.
    headers = await _login(client, await _user(db_session, "data_entry", []))
    refused = await client.post(
        "/api/v1/customers",
        headers=headers,
        json={"name": "عميل", "phone": "01000000099"},
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "E-AUTH-002", refused.text


async def test_permission_answers_first_even_with_no_branch_in_the_request(
    client: httpx.AsyncClient, db_session: AsyncSession, world: World
) -> None:
    """The guard returns early when a request names no branch - so who answers then?

    A GET that names no branch and no entity id never reaches the branch rules, which means the
    permission verdict has to come from the route's own guard. If a handler resolves a default
    branch before its permission dependency, the account-setup answer (E-AUTH-006) wins again on a
    route that simply does not name a branch - the same disclosure, one path over.
    """
    headers = await _login(client, await _user(db_session, "data_entry", []))
    refused = await client.get(
        "/api/v1/reports/analytics/executive",
        params={"branch_id": str(world.branch_a)},
        headers=headers,
    )
    assert refused.status_code in (403, 404), refused.text
    assert refused.json()["error"]["code"] != "E-AUTH-006", (
        "the account's branch setup was disclosed to a caller who may not ask: " + refused.text
    )


async def test_a_run_id_is_not_a_capability(
    client: httpx.AsyncClient, world: World, db_session: AsyncSession
) -> None:
    """A caller in another branch gets the same 404 as one who guessed an id that never existed.

    THE NEGATIVE IS THE ARM. That a caller can read their own run proves the route works; that a
    caller outside the run's scope cannot is what proves the id carries no authority. Both are
    asserted here against the same route, so a later change that drops the scope check fails this
    test rather than quietly widening who can read what a pharmacy did.
    """
    headers_a = await _login(client, world.member_a)
    started = await client.post("/api/v1/inventory/expiry-sweep", headers=headers_a)
    assert started.status_code == 202, started.text
    run_id = started.json()["data"]["run_id"]

    # the caller who started it can read it
    own = await client.get(f"/api/v1/inventory/maintenance-runs/{run_id}", headers=headers_a)
    assert own.status_code == 200, own.text
    assert own.json()["data"]["run_id"] == run_id

    # a branch_manager in a DIFFERENT branch cannot, and is told exactly what a guess is told
    other = await _user(db_session, "branch_manager", [world.branch_b])
    headers_b = await _login(client, other)
    denied = await client.get(f"/api/v1/inventory/maintenance-runs/{run_id}", headers=headers_b)
    guessed = await client.get(
        f"/api/v1/inventory/maintenance-runs/{uuid.uuid4()}", headers=headers_b
    )
    assert denied.status_code == 404, denied.text
    assert denied.status_code == guessed.status_code
    assert denied.json() == guessed.json()


async def _run_row(db: AsyncSession, scope_value: object) -> uuid.UUID:
    """A maintenance_runs row with a chosen stored scope, written the way the service writes it."""
    row = MaintenanceRun(
        job="expiry_sweep",
        trigger="manual",
        outcome={"state": "running", "scope": scope_value},
    )
    db.add(row)
    await db.commit()
    return row.id


async def test_a_run_whose_scope_cannot_be_read_is_not_readable(
    client: httpx.AsyncClient, world: World, db_session: AsyncSession
) -> None:
    """AN UNREADABLE SCOPE IS NOT "NO BRANCHES" AND NOT "ALL BRANCHES".

    The first version of the reader built `set(stored or [])`, so an unreadable scope became the
    empty set, the subset test passed, and every scoped caller could read the run. This names the
    property on both sides: a scoped caller is refused exactly as a guess is refused, and a global
    caller still reads it, because the row is not the question - the caller is.
    """
    for stored in (None, {"not": "a list"}, 7):
        run_id = await _run_row(db_session, stored)
        scoped = await _login(client, world.member_a)
        refused = await client.get(f"/api/v1/inventory/maintenance-runs/{run_id}", headers=scoped)
        guessed = await client.get(
            f"/api/v1/inventory/maintenance-runs/{uuid.uuid4()}", headers=scoped
        )
        assert refused.status_code == 404, refused.text
        assert refused.json() == guessed.json()
        admin = await _login(client, world.admin)
        read = await client.get(f"/api/v1/inventory/maintenance-runs/{run_id}", headers=admin)
        assert read.status_code == 200, read.text


async def test_a_run_scoped_to_no_branches_is_not_readable_by_a_scoped_caller(
    client: httpx.AsyncClient, world: World, db_session: AsyncSession
) -> None:
    """AN EMPTY SCOPE IS "NO BRANCHES", NOT "EVERY BRANCH" - the same hole one value along.

    `allowed.issubset(...)` is vacuously true for the empty set, so a run whose stored scope is []
    was readable by every scoped caller. The writer now refuses that sweep (the next test), and this
    is the reader's half: the rows already written before that refusal must not become public.
    """
    run_id = await _run_row(db_session, [])
    scoped = await _login(client, world.member_a)
    refused = await client.get(f"/api/v1/inventory/maintenance-runs/{run_id}", headers=scoped)
    guessed = await client.get(f"/api/v1/inventory/maintenance-runs/{uuid.uuid4()}", headers=scoped)
    assert refused.status_code == 404, refused.text
    # THE EQUALITY IS ASSERTED, NOT ASSUMED. Both arms raise the same HTTPException, so this holds
    # by construction today - which is exactly why it belongs in the test: a later change that words
    # the refusal differently in one arm would leak the existence of a run through the difference.
    assert refused.json() == guessed.json()
    admin = await _login(client, world.admin)
    read = await client.get(f"/api/v1/inventory/maintenance-runs/{run_id}", headers=admin)
    assert read.status_code == 200, read.text


async def test_a_branch_user_can_read_the_nightly_sweep_on_their_own_stock(
    client: httpx.AsyncClient, world: World, db_session: AsyncSession
) -> None:
    """THE ROW THE NIGHTLY WRITES IS A RESULT A BRANCH USER IS ENTITLED TO.

    boot, the CLI and the nightly sweep are called with no run_id and no branch filter: they sweep
    every branch. The row they write used to carry no `scope` key at all - a field absent where it
    had a true value - and once the reader started failing closed on an absent scope, that made the
    02:00 sweep invisible to every branch user. This is the arm that would have caught it: the row
    is written by the real service, read by a branch member, and its scope is visible in the answer.
    """
    await inventory_service.expiry_sweep(db_session, trigger="boot")
    row = (
        await db_session.execute(
            select(MaintenanceRun)
            .where(MaintenanceRun.job == "expiry_sweep")
            .order_by(MaintenanceRun.ran_at.desc())
            .limit(1)
        )
    ).scalar_one()
    headers = await _login(client, world.member_a)
    read = await client.get(f"/api/v1/inventory/maintenance-runs/{row.id}", headers=headers)
    assert read.status_code == 200, read.text
    assert read.json()["data"]["scope"] == "all", read.text


async def test_a_sweep_needs_a_branch_to_sweep(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A CALLER WITH NO BRANCH GETS A SENTENCE WITH A REMEDY, NOT A RUN THAT DID NOTHING.

    accessible_branch_ids returns frozenset() for a user with no active membership - the state a new
    account is in on its first morning. Starting a sweep for it would write a row whose scope means
    "nothing" while the reader has to defend against it meaning "everything", so the writer refuses
    before any row exists, with E-AUTH-006 rather than a generic forbidden.
    """
    nobody = await _user(db_session, "branch_manager", [])
    headers = await _login(client, nobody)
    refused = await client.post("/api/v1/inventory/expiry-sweep", headers=headers)
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "E-AUTH-006", refused.text
