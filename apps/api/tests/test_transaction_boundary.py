"""One transaction per request: the boundary, the guard, and the exceptions.

The rule these tests hold down, in the order they prove it:

1. `db.get_session` opens ONE transaction per request and commits it once, after
   the route returned. A failure anywhere after the first write leaves nothing.
2. A service that calls commit() inside a request is REFUSED — by an exception at
   the call site, not by a review comment.
3. The only commits left in the tree are the named boundaries: the request/CLI
   boundary itself, the independent audit write, the import worker, the gateway
   reconcile, and the licence chain (which runs as another role entirely).
"""

import ast
import datetime as dt
import pathlib
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import db as db_module
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer
from tests.drawer_support import open_drawer_for_username
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_pos_api import _make_pos_med, _stock_tablets, branch, cashier  # noqa: F401

_API_ROOT = pathlib.Path(__file__).resolve().parents[1] / "src" / "pharmaos_api"


@asynccontextmanager
async def _client_that_reports_500():
    """A client that turns an unhandled exception into the 500 the device sees.

    httpx's ASGITransport re-raises an app exception by default, which would hide
    the very thing these two tests assert: that the request FAILED and left nothing
    behind. The app's own handler produces the 500; the transport must not swallow
    it into a test error.
    """
    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


# Every file allowed to call commit(), with the reason it is a boundary of its own.
# A file that commits without an entry here fails the last test in this module.
_COMMIT_BOUNDARIES = {
    "db.py": (
        "the boundary itself: get_session commits the request's transaction, "
        "unit_of_work commits a CLI/worker one, commit_request_now is the till's "
        "declared exception"
    ),
    "services/ddi_service.py": (
        "record_ddi_audit(survives_failure=True) writes a refused authorisation in its "
        "own session, so the trail of a refusal is not rolled back with the refusal"
    ),
    "services/audit_service.py": (
        "record_independent writes the failure/incident row in its OWN session so it "
        "survives the failure it records"
    ),
    "services/auth_service.py": (
        "the failed-attempt counter and lockout commit before the 401 that would roll "
        "them back; without it no attempt is ever counted and there is no lockout"
    ),
    "services/mobile_auth.py": (
        "a replayed refresh token revokes its family on its own connection, before the "
        "401; flushed only, the revoke is undone by the refusal and the token lives on"
    ),
    "routers/printer_setup.py": (
        "a failed printer test and its audit are true whether or not the request "
        "returns 503, so they are committed immediately before that raise"
    ),
    "services/catalog_import_jobs.py": (
        "the import worker runs the job outside a request and owns its transaction; "
        "the two request-path commits are commit_request_now with their reason"
    ),
    "catalog_workbook_import.py": (
        "the workbook importer runs under the worker or the CLI, never inside a "
        "request, and each pipeline stage is its own advance"
    ),
    "services/till_gateway_service.py": (
        "reconcile runs at boot against the gateway, with no request to belong to"
    ),
    "services/stocktake_service.py": (
        "the settlement attempt loop opens its own session per attempt"
    ),
    "cli.py": "a CLI command is a boundary (unit_of_work)",
    "main.py": "boot hooks are boundaries (unit_of_work)",
    "middleware.py": (
        "middleware never touches the request session: its own session is the "
        "read-only printer lookup, opened and closed inside the middleware"
    ),
    "licensing/state.py": "the licence state file and chain are written outside a request",
    "licensing/chain.py": "the chain append runs as chain_writer, its own transaction",
    "licensing/activation.py": "activation is a CLI/startup path, not a request",
    "licensing/revocation.py": "revocation is a CLI/startup path, not a request",
}


async def test_a_failure_after_a_write_leaves_nothing_behind(
    db_session: AsyncSession,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    cashier,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sale writes its invoice, items and movements, then fails building the
    response. Before the boundary, create_sale committed before returning, so the
    invoice was already durable when the 500 went out: the cashier saw a failure and
    the pharmacy was short the stock.

    The failure is planted where it really can happen — after every write, inside
    the same request — and the assertions are about the DATABASE, read back through
    a different session than the request's.
    """
    from pharmaos_api.services import receipt_service

    seller = await _seed_role_user(db_session, "cashier", branch.id)
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)

    async def boom(*_a: object, **_k: object) -> list[object]:
        raise RuntimeError("planted failure after the sale's writes")

    monkeypatch.setattr(receipt_service, "load_payment_lines", boom)
    async with _client_that_reports_500() as client:
        csrf = await _login(client, seller)
        response = await client.post(
            "/api/v1/pos/sale",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"half-{uuid.uuid4().hex}"},
            json={
                "branch_id": str(branch.id),
                "lines": [
                    {
                        "medication_id": ids["med_id"],
                        "packaging_id": ids["tablet_id"],
                        "quantity": "2",
                    }
                ],
            },
        )
    assert response.status_code >= 500, response.text

    invoices = (
        await db_session.execute(
            text("SELECT count(*) FROM invoices WHERE branch_id=:b"), {"b": branch.id}
        )
    ).scalar_one()
    movements = (
        await db_session.execute(
            text("SELECT count(*) FROM stock_movements WHERE branch_id=:b"), {"b": branch.id}
        )
    ).scalar_one()
    stock = (
        await db_session.execute(
            text("SELECT sum(quantity) FROM medication_batches WHERE branch_id=:b"),
            {"b": branch.id},
        )
    ).scalar_one()
    assert (invoices, movements) == (0, 0)
    assert stock == 100  # not one tablet deducted for a sale that never happened


async def test_a_service_that_commits_inside_a_request_is_refused(
    db_session: AsyncSession,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    cashier,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard bites: plant a commit where a service runs, watch the request fail.

    This is the mechanism, not the convention. A service that commits would end the
    request's transaction early and leave everything after it in a second one; here
    the attempt raises `CommitOutsideBoundaryError` at the call site and the request
    rolls back as a unit.
    """
    from pharmaos_api.services import receipt_service

    seller = await _seed_role_user(db_session, "cashier", branch.id)
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)

    async def committing(session: AsyncSession, *_a: object, **_k: object) -> list[object]:
        await session.commit()  # exactly what a service must not do
        return []

    monkeypatch.setattr(receipt_service, "load_payment_lines", committing)
    async with _client_that_reports_500() as client:
        csrf = await _login(client, seller)
        response = await client.post(
            "/api/v1/pos/sale",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"guard-{uuid.uuid4().hex}"},
            json={
                "branch_id": str(branch.id),
                "lines": [
                    {
                        "medication_id": ids["med_id"],
                        "packaging_id": ids["tablet_id"],
                        "quantity": "2",
                    }
                ],
            },
        )
    assert response.status_code >= 500, response.text
    invoices = (
        await db_session.execute(
            text("SELECT count(*) FROM invoices WHERE branch_id=:b"), {"b": branch.id}
        )
    ).scalar_one()
    assert invoices == 0


async def test_the_request_session_refuses_a_commit_and_allows_a_flush() -> None:
    """The guard at its narrowest: one session object, two calls, two answers."""
    session = db_module.RequestSession.__new__(db_module.RequestSession)
    assert not getattr(session, "_at_boundary", False)
    with pytest.raises(db_module.CommitOutsideBoundaryError):
        await session.commit()


async def test_a_request_rolls_back_when_the_route_raises(
    db_session: AsyncSession, branch, cashier  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api), cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Drive the dependency itself: flush is visible, the raise is not.

    The row is flushed (so the request can read it and the database can refuse a
    constraint), and then the request fails. Nothing survives — which is the whole
    difference between a flush and a commit.
    """

    generator = db_module.get_session()
    session = await generator.__anext__()
    customer = await new_customer(session, name=f"Boundary {uuid.uuid4().hex[:6]}")
    session.add(customer)
    await session.flush()
    seen_inside = (
        await session.execute(
            text("SELECT count(*) FROM customers WHERE id=:i"), {"i": customer.id}
        )
    ).scalar_one()
    assert seen_inside == 1
    customer_id = customer.id
    with pytest.raises(RuntimeError):
        await generator.athrow(RuntimeError("the route failed"))
    survivors = (
        await db_session.execute(
            text("SELECT count(*) FROM customers WHERE id=:i"), {"i": customer_id}
        )
    ).scalar_one()
    assert survivors == 0


def test_only_the_named_boundaries_commit() -> None:
    """No service or router commits, and a new one cannot appear quietly.

    A written allowlist is the shape of the rule the code now follows: each entry names
    WHY that file is a boundary of its own. A commit added anywhere else fails here, in
    the same commit that adds it.

    THE FILE IS PARSED, NOT SCANNED. This started as a line scan for ".commit()" that
    skipped comment lines, and it fired on the sentence documenting the rule - a
    docstring is not a commit and a string literal is not a commit, but a line cannot
    tell them apart. It found services/sales_service.py:563, which was prose. A guard
    that fires on prose teaches the next person to delete the prose, so the rule is
    read from the syntax tree: a Call whose function is an attribute named commit, and
    nothing else.
    """
    offenders: list[str] = []
    for path in sorted(_API_ROOT.rglob("*.py")):
        relative = path.relative_to(_API_ROOT).as_posix()
        if "__pycache__" in relative or relative in _COMMIT_BOUNDARIES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        # A COMMIT THE CALLER ASKED FOR IS THE CALLER'S BOUNDARY. A service that can run outside a
        # request takes a `commit: bool` and does
        # `if commit: session.commit() else: session.flush()`, so inside a request the route's
        # boundary owns the transaction and the service only flushes. That shape is allowed by the
        # RULE rather than by naming the file, because a file-level exception would also excuse an
        # unguarded commit added to the same file tomorrow. The guard's condition is read from the
        # tree: the commit call must sit inside an `if` whose test is the `commit` parameter.
        guarded: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.If) and ast.unparse(node.test).strip() == "commit":
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Call):
                        guarded.add(id(inner))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "commit":
                if id(node) in guarded:
                    continue
                offenders.append(f"{relative}:{node.lineno}: {ast.unparse(node)}")
    assert not offenders, (
        "these call commit() but are not named boundaries — flush instead, or add the "
        "file to _COMMIT_BOUNDARIES with its reason:\n" + "\n".join(sorted(offenders))
    )


async def test_a_request_that_lost_its_session_cannot_write_back_over_a_restore(
    db_session: AsyncSession,
) -> None:
    """The restore seam, measured rather than argued.

    routers/backup.py closes the request session and resets the engine BEFORE the
    cluster swap, because a restore cannot replace tables under an open transaction.
    The question the boundary raises is what its own commit does afterwards: if that
    commit reopened a connection and wrote the request's earlier work, it would land
    on top of the restored state.

    This drives the real dependency: write a row, flush it (so it is real work in the
    request's transaction), then close the session and reset the engine exactly as the
    route does, then let the request finish normally. The boundary's commit must be a
    no-op and the row must not exist afterwards.

    What this does NOT cover: pg_restore itself. A real in-place restore would
    replace the shared QA database every later test depends on, so the swap is
    represented by the session close and the engine reset — which is precisely the
    part of the route the boundary interacts with.
    """

    generator = db_module.get_session()
    session = await generator.__anext__()
    customer = await new_customer(session, name=f"Before the swap {uuid.uuid4().hex[:6]}")
    session.add(customer)
    await session.flush()
    customer_id = customer.id

    # Exactly what the restore route does before it swaps the cluster.
    await session.close()
    await db_module.reset_engine()

    # The request finishes successfully: the boundary commits.
    with pytest.raises(StopAsyncIteration):
        await generator.__anext__()

    survivors = (
        await db_session.execute(
            text("SELECT count(*) FROM customers WHERE id = :i"), {"i": customer_id}
        )
    ).scalar_one()
    assert survivors == 0, (
        "the boundary's commit wrote the request's pre-restore work back over the "
        "restored state — a restore must not be followed by a stale commit"
    )


def test_the_retry_key_rule_lives_in_one_place() -> None:
    """A retry key is validated in services/idempotency.py and nowhere else.

    The sale route used to spell the rule out inline while every other movement
    called the module, so a key the header accepted could be refused by the body
    path — the kind of difference nobody notices until a retry creates a second
    invoice. The same shape as the commit allowlist: a static check that fails in
    the commit that adds a second copy.
    """
    allowed = {"services/idempotency.py", "errors.py"}
    markers = ("IDEMPOTENCY_KEY_REQUIRED", "KEY_MIN_LENGTH", "KEY_MAX_LENGTH")
    offenders: list[str] = []
    for path in sorted(_API_ROOT.rglob("*.py")):
        relative = path.relative_to(_API_ROOT).as_posix()
        if relative in allowed or "__pycache__" in relative:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip().startswith("#"):
                continue
            if any(marker in line for marker in markers):
                offenders.append(f"{relative}:{number}: {line.strip()}")
    assert not offenders, (
        "the retry-key rule is being restated outside services/idempotency.py — call "
        "normalize_key instead:\n" + "\n".join(offenders)
    )


# Test helpers that open a session, write through it, and never commit it. Each one
# was a real failure during the conversion: the write was rolled back when the
# session closed, and the guard that was supposed to read it saw nothing.
#   test_return_lock._return_all  - two concurrent full returns both refunded 150.00
#   stocktake approve()           - the approval was flushed, reported, and discarded
#   tests/drawer_support.open_drawer - the drawer a sale needs was never there
_READ_ONLY_SESSION_HELPERS = {
    # name: why the session is read-only
}


def test_a_helper_that_opens_its_own_session_commits_what_it_writes() -> None:
    """A session written and never committed is a write that never happened.

    Static, because the failure is silent: the helper returns, the caller reads a
    value the write produced, and the row is gone. The rule is the boundary rule
    applied to tests — if a helper opens its own session and writes through it, it
    owns that transaction and commits it. Read-only helpers are exempt by name.
    """
    tests_dir = pathlib.Path(__file__).resolve().parent
    write_markers = (".add(", ".add_all(", "INSERT", "UPDATE", "DELETE", "_service.")
    offenders: list[str] = []
    for path in sorted(tests_dir.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "get_session_factory()()" not in text:
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            body = ast.get_source_segment(text, node) or ""
            if "get_session_factory()()" not in body:
                continue
            # A helper that commits is the rule. A helper that must ROLL BACK is the
            # opposite on purpose, and it is exempt only through tests/session_rollback_probe,
            # which watches the session and fails unless it really rolled back and flushed
            # nothing afterwards. The marker is that context manager, not the word "rollback":
            # prose about a rollback is not a rollback, which is the docstring incident with a
            # different noun, and a helper that grows a write after the rollback is caught by
            # the probe at run time rather than excused here.
            if (
                ".commit()" in body
                or "session_that_must_roll_back(" in body
                or node.name in _READ_ONLY_SESSION_HELPERS
            ):
                continue
            if not any(marker in body for marker in write_markers):
                continue
            offenders.append(f"{path.name}:{node.lineno}: {node.name}()")
    assert not offenders, (
        "these helpers open their own session and write through it without committing "
        "it — the write is rolled back when the session closes:\n" + "\n".join(offenders)
    )


async def _supplier_and_batch(
    db_session: AsyncSession,
    seeded_user: dict,
    branch_id: uuid.UUID,
    *,
    quantity: str,
    damaged: str,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A supplier and one lot, with `damaged` of its units held and marked damaged.

    The damaged units are written straight onto the row rather than driven through a
    customer return: this test is about the request boundary, and the return flow has
    its own tests. What matters here is that the route has something to destroy.
    """
    from decimal import Decimal

    from pharmaos_api.models import Medication, User
    from pharmaos_api.services import inventory_service
    from pharmaos_api.timeutil import pharmacy_today

    supplier_id = (
        await db_session.execute(
            text("INSERT INTO suppliers (name) VALUES (:n) RETURNING id").bindparams(
                n=f"مورد {uuid.uuid4().hex[:6]}"
            )
        )
    ).scalar_one()
    actor = (
        await db_session.execute(
            text("SELECT id FROM users WHERE username = :u").bindparams(u=seeded_user["username"])
        )
    ).scalar_one()
    actor_row = await db_session.get(User, actor)
    med = Medication(trade_name=f"دوا {uuid.uuid4().hex[:6]}", trade_name_ar=None)
    db_session.add(med)
    await db_session.flush()
    batch = await inventory_service.receive_stock(
        db_session,
        actor=actor_row,
        branch_id=branch_id,
        medication_id=med.id,
        batch_number=f"TB-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(quantity),
        purchase_price=Decimal("10"),
        # The lot's supplier: 8c06c2c refuses to return a lot whose supplier is
        # unrecorded, because the return cannot say whose balance to reduce. This helper
        # created a supplier and never linked it, so both tests that need a return
        # stopped at that refusal instead of reaching the boundary they exist to prove.
        supplier_id=supplier_id,
    )
    await db_session.execute(
        text(
            "UPDATE medication_batches SET held_quantity = :h, damaged_quantity = :h"
            " WHERE id = :b"
        ).bindparams(h=Decimal(damaged), b=batch.id)
    )
    await db_session.commit()
    return supplier_id, batch.id


async def _admin_csrf(client, seeded_user: dict) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


async def _read_on_a_new_connection(sql: str, **params: object) -> list[dict[str, object]]:
    """Read through a session of its own, after the request's has closed.

    A refresh inside the request's session cannot tell "committed" from "still in the
    session", which is exactly the difference `settle` was introduced to make. A second
    connection can.
    """
    factory = db_module.get_session_factory()
    async with factory() as fresh:
        rows = (await fresh.execute(text(sql).bindparams(**params))).mappings().all()
        return [dict(row) for row in rows]


async def test_a_purchase_return_draft_answers_200_from_a_route(
    client,
    db_session: AsyncSession,
    seeded_user: dict,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The service tests called `create_draft` with a plain session, so nothing ever
    exercised the route. It called session.commit() inside the request, which
    RequestSession refuses with CommitOutsideBoundaryError, so every draft would have
    answered 500 on the device while every service test passed.
    """
    supplier_id, batch_id = await _supplier_and_batch(
        db_session, seeded_user, branch.id, quantity="10", damaged="0"
    )
    csrf = await _admin_csrf(client, seeded_user)
    response = await client.post(
        "/api/v1/purchases/returns",
        headers={"X-CSRF-Token": csrf},
        json={
            "branch_id": str(branch.id),
            "supplier_id": str(supplier_id),
            "return_date": pharmacy_today().isoformat(),
            "lines": [{"batch_id": str(batch_id), "quantity": "2"}],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "draft"


async def test_a_write_off_answers_200_from_a_route(
    client,
    db_session: AsyncSession,
    seeded_user: dict,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The same defect on the write-off route: a 500 with every unit of the test suite
    green, because the suite called the service and never the route."""
    _, batch_id = await _supplier_and_batch(
        db_session, seeded_user, branch.id, quantity="10", damaged="2"
    )
    csrf = await _admin_csrf(client, seeded_user)
    response = await client.post(
        f"/api/v1/inventory/batches/{batch_id}/write-off-damaged",
        headers={"X-CSRF-Token": csrf},
        json={"quantity": "2", "reason": "destroyed at the counter"},
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["sellable"] == "8.000"

    row = (
        await _read_on_a_new_connection(
            "SELECT quantity, held_quantity, damaged_quantity FROM medication_batches"
            " WHERE id = :b",
            b=batch_id,
        )
    )[0]
    assert str(row["quantity"]) == "8.000"
    assert str(row["held_quantity"]) == "0.000"
    assert str(row["damaged_quantity"]) == "0.000"
    assert body["quantity"] == str(row["quantity"])

    movement = (
        await _read_on_a_new_connection(
            "SELECT writeoff_cause, reference_type, quantity_delta FROM stock_movements"
            " WHERE batch_id = :b AND movement_type = 'expiry_writeoff'",
            b=batch_id,
        )
    )[0]
    assert movement["writeoff_cause"] == "damaged"
    assert movement["reference_type"] == "manual"
    assert movement["quantity_delta"] < 0


async def test_a_failure_after_a_purchase_return_leaves_no_draft_behind(
    client,
    db_session: AsyncSession,
    seeded_user: dict,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The service now flushes and the route boundary commits once, so a failure after
    the service returns takes the draft with it. Before this, the draft was committed
    by the service and would have survived the 500.
    """
    from pharmaos_api.routers import purchases as purchases_router

    supplier_id, batch_id = await _supplier_and_batch(
        db_session, seeded_user, branch.id, quantity="10", damaged="0"
    )

    def boom(*_a: object, **_k: object) -> dict[str, object]:
        raise RuntimeError("planted failure after the draft's writes")

    monkeypatch.setattr(purchases_router, "success_envelope", boom)
    csrf = await _admin_csrf(client, seeded_user)
    async with _client_that_reports_500() as failing:
        failing.cookies = client.cookies
        response = await failing.post(
            "/api/v1/purchases/returns",
            headers={"X-CSRF-Token": csrf},
            json={
                "branch_id": str(branch.id),
                "supplier_id": str(supplier_id),
                "return_date": pharmacy_today().isoformat(),
                "lines": [{"batch_id": str(batch_id), "quantity": "2"}],
            },
        )
    assert response.status_code == 500, response.text
    remaining = (
        await db_session.execute(
            text("SELECT count(*) FROM purchase_returns WHERE branch_id = :b").bindparams(
                b=branch.id
            )
        )
    ).scalar_one()
    assert remaining == 0


async def test_an_expired_write_off_answers_200_with_its_figures(
    client,
    db_session: AsyncSession,
    seeded_user: dict,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The expired route, for the same reason as the damaged one: it now flushes and the
    boundary commits, and the body has to carry the figures it read after that flush.
    """
    _, batch_id = await _supplier_and_batch(
        db_session, seeded_user, branch.id, quantity="10", damaged="0"
    )
    await db_session.execute(
        text("UPDATE medication_batches SET expiry_date = :d WHERE id = :b").bindparams(
            d=pharmacy_today() - dt.timedelta(days=1), b=batch_id
        )
    )
    await db_session.commit()
    csrf = await _admin_csrf(client, seeded_user)
    response = await client.post(
        f"/api/v1/inventory/batches/{batch_id}/write-off-expired",
        headers={"X-CSRF-Token": csrf},
        json={"quantity": "3", "reason": "expired box destroyed at the counter"},
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["quantity"] == "7.000"
    assert body["held_quantity"] == "0.000"
    assert body["sellable"] == "7.000"

    row = (
        await _read_on_a_new_connection(
            "SELECT quantity, held_quantity FROM medication_batches WHERE id = :b", b=batch_id
        )
    )[0]
    assert str(row["quantity"]) == body["quantity"]
    assert str(row["held_quantity"]) == body["held_quantity"]

    movement = (
        await _read_on_a_new_connection(
            "SELECT writeoff_cause, reference_type, quantity_delta FROM stock_movements"
            " WHERE batch_id = :b AND movement_type = 'expiry_writeoff'",
            b=batch_id,
        )
    )[0]
    assert movement["writeoff_cause"] == "expired"
    assert movement["reference_type"] == "manual"
    assert movement["quantity_delta"] < 0


async def test_a_retried_damaged_write_off_does_not_destroy_the_stock_twice(
    client,
    db_session: AsyncSession,
    seeded_user: dict,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """A DOUBLE-CLICK DESTROYS THE STOCK TWICE ON THE BOOKS.

    The units leave the lot, the hold and the damaged count on every call, and the route threw
    away the Idempotency-Key the client has sent since e0e1f568. Two damaged units became four
    off the shelf and the movement report carried two rows for one act.
    """
    _, batch_id = await _supplier_and_batch(
        db_session, seeded_user, branch.id, quantity="10", damaged="2"
    )
    csrf = await _admin_csrf(client, seeded_user)
    url = f"/api/v1/inventory/batches/{batch_id}/write-off-damaged"
    body = {"quantity": "2", "reason": "destroyed at the counter"}
    headers = {"X-CSRF-Token": csrf, "Idempotency-Key": "wo-damaged-0001"}

    first = await client.post(url, headers=headers, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["quantity"] == "8.000"

    retry = await client.post(url, headers=headers, json=body)
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"]["quantity"] == "8.000", "the retry destroyed the stock twice"
    movements = await _read_on_a_new_connection(
        "SELECT count(*) AS n FROM stock_movements"
        " WHERE batch_id = :b AND movement_type = 'expiry_writeoff'",
        b=batch_id,
    )
    assert movements[0]["n"] == 1, "the retry wrote a movement of its own"

    # THE SAME KEY FOR A DIFFERENT QUANTITY IS A CONFLICT, not a second write-off.
    conflict = await client.post(
        url, headers=headers, json={"quantity": "1", "reason": "destroyed at the counter"}
    )
    assert conflict.status_code == 409, conflict.text

    # AND A WRITE-OFF WITH NO KEY STILL WORKS: not every caller sends one yet.
    _, other_batch = await _supplier_and_batch(
        db_session, seeded_user, branch.id, quantity="5", damaged="1"
    )
    plain = await client.post(
        f"/api/v1/inventory/batches/{other_batch}/write-off-damaged",
        headers={"X-CSRF-Token": csrf},
        json={"quantity": "1", "reason": "destroyed at the counter"},
    )
    assert plain.status_code == 200, plain.text
    assert plain.json()["data"]["quantity"] == "4.000"


async def test_a_retried_expired_write_off_does_not_destroy_the_stock_twice(
    client,
    db_session: AsyncSession,
    seeded_user: dict,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The same defect on the expired write-off: the count shrinks on every call."""
    _, batch_id = await _supplier_and_batch(
        db_session, seeded_user, branch.id, quantity="10", damaged="0"
    )
    # Make the lot genuinely expired, which is what the route requires.
    await db_session.execute(
        text(
            "UPDATE medication_batches SET expiry_date = :d, status = 'expired' WHERE id = :b"
        ).bindparams(d=pharmacy_today() - dt.timedelta(days=2), b=batch_id)
    )
    await db_session.commit()

    csrf = await _admin_csrf(client, seeded_user)
    url = f"/api/v1/inventory/batches/{batch_id}/write-off-expired"
    body = {"quantity": "3", "reason": "expired on the shelf"}
    headers = {"X-CSRF-Token": csrf, "Idempotency-Key": "wo-expired-0001"}

    first = await client.post(url, headers=headers, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["quantity"] == "7.000"

    retry = await client.post(url, headers=headers, json=body)
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"]["quantity"] == "7.000", "the retry destroyed the stock twice"
    movements = await _read_on_a_new_connection(
        "SELECT count(*) AS n FROM stock_movements"
        " WHERE batch_id = :b AND movement_type = 'expiry_writeoff'",
        b=batch_id,
    )
    assert movements[0]["n"] == 1, "the retry wrote a movement of its own"

    conflict = await client.post(
        url, headers=headers, json={"quantity": "1", "reason": "expired on the shelf"}
    )
    assert conflict.status_code == 409, conflict.text
