"""WAVE 2 (B18): park / hold a sale (تعليق البيع).

Pinned here: parking books nothing at all (no invoice, no money, no stock), the
cart comes back exactly as it was parked, the lifecycle only moves forward
(parked -> resumed / cancelled, never twice), a cart without lines or without
quantities is refused, a resumed cart can be linked to the invoice it became, and
the permission tier keeps viewers out of the mutations.

The tail of the file is the CLAIM: resuming takes the cart for one till (an
atomic UPDATE ... WHERE status='parked'), the same till may take it back again
while it has not become an invoice, another till is refused with E-PRK-001, and
a claim nobody finished goes back to the queue through /requeue so it is never
stranded. Cancelling is the same conditional UPDATE.
"""

import asyncio
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    AuditLog,
    Branch,
    DataSubject,
    Invoice,
    MedicationPackaging,
    ParkedSale,
    Payment,
)
from pharmaos_api.services import inventory_service
from tests.test_pos_api import _login, _seed_role_user
from tests.test_receivables_w2 import (  # noqa: F401  (fixtures + helpers)
    Env,
    _customer,
    _env,
    _post,
    _sale,
    actor,
    branch,
)


def _cart(env: Env, quantity: str = "2") -> dict[str, object]:
    return {
        "lines": [
            {
                "medication_id": env.ids["med_id"],
                "packaging_id": env.ids["strip_id"],
                "quantity": quantity,
            }
        ],
        "customer_id": None,
        "redeem_points": 0,
    }


async def _park(
    client: httpx.AsyncClient,
    env: Env,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    cart: dict,
    **extra: object,  # noqa: F811 - parameter shadows the pytest fixture Env (from tests.test_receivables_w2), branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> httpx.Response:
    body: dict[str, object] = {
        "branch_id": str(branch.id),
        "cart": cart,
        "label": "انتظار العميل",
        "expected_total": "60.00",
    }
    body.update(extra)
    # F-05: holding a cart now needs a retry key; every call here is a new hold.
    body.setdefault("idempotency_key", f"prk-{uuid.uuid4().hex[:12]}")
    return await client.post("/api/v1/pos/parked", headers={"X-CSRF-Token": env.csrf}, json=body)


async def test_parking_books_nothing_and_lists_the_cart(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    stock_before = (
        await inventory_service.get_sellable_stock_map(
            db_session, branch_id=branch_id, medication_ids=[uuid.UUID(env.ids["med_id"])]
        )
    )[env.ids["med_id"]]

    r = await _park(client, env, branch, _cart(env))
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["status"] == "parked"
    assert data["line_count"] == 1
    assert data["expected_total"] == "60.00"
    assert data["label"] == "انتظار العميل"
    assert data["cart"]["lines"][0]["quantity"] == "2"

    # Nothing was sold: no invoice, no payment, no stock movement.
    assert (
        await db_session.execute(select(Invoice.id).where(Invoice.branch_id == branch_id))
    ).first() is None
    assert (
        await db_session.execute(select(Payment.id).where(Payment.branch_id == branch_id))
    ).first() is None
    stock_after = (
        await inventory_service.get_sellable_stock_map(
            db_session, branch_id=branch_id, medication_ids=[uuid.UUID(env.ids["med_id"])]
        )
    )[env.ids["med_id"]]
    assert stock_after == stock_before

    listed = await client.get("/api/v1/pos/parked", params={"branch_id": str(branch_id)})
    assert listed.status_code == 200, listed.text
    rows = listed.json()["data"]
    assert [row["id"] for row in rows] == [data["id"]]
    assert rows[0]["cart"] == data["cart"]

    single = await client.get(
        f"/api/v1/pos/parked/{data['id']}", params={"branch_id": str(branch_id)}
    )
    assert single.status_code == 200
    assert single.json()["data"]["id"] == data["id"]

    actions = (
        (await db_session.execute(select(AuditLog.action).where(AuditLog.branch_id == branch_id)))
        .scalars()
        .all()
    )
    assert "parked_sale.parked" in actions


async def test_resume_returns_the_cart_once(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]

    resumed = await client.post(
        f"/api/v1/pos/parked/{parked['id']}/resume",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": env.csrf},
        json={},
    )
    assert resumed.status_code == 200, resumed.text
    data = resumed.json()["data"]
    assert data["status"] == "resumed"
    assert data["resumed_at"] is not None
    assert data["cart"] == parked["cart"]

    # The claim is idempotent for the SAME till while the cart has not become an
    # invoice: a reloaded tab or a lost response must hand the cart back, not
    # strand it. The row is untouched (same resumed_at, same claimant).
    again = await client.post(
        f"/api/v1/pos/parked/{parked['id']}/resume",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": env.csrf},
        json={},
    )
    assert again.status_code == 200, again.text
    assert again.json()["data"]["resumed_at"] == data["resumed_at"]
    assert again.json()["data"]["resumed_by"] == data["resumed_by"]

    cancelled = await client.post(
        f"/api/v1/pos/parked/{parked['id']}/cancel",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": env.csrf},
        json={"reason": "لا يهم"},
    )
    assert cancelled.status_code == 409
    assert cancelled.json()["error"]["code"] == "E-PRK-001"


async def test_resume_can_link_the_invoice_the_cart_became(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]

    # The POS re-submits the SAME cart through the ordinary sale endpoint.
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    resumed = await client.post(
        f"/api/v1/pos/parked/{parked['id']}/resume",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": env.csrf},
        json={"invoice_id": sale["invoice_id"]},
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["data"]["resumed_invoice_id"] == sale["invoice_id"]

    unknown = await client.post(
        f"/api/v1/pos/parked/{parked['id']}/resume",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": env.csrf},
        json={"invoice_id": str(uuid.uuid4())},
    )
    assert unknown.status_code == 409  # already resumed: the lifecycle is closed


async def test_cancel_abandons_the_cart(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]

    cancelled = await client.post(
        f"/api/v1/pos/parked/{parked['id']}/cancel",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": env.csrf},
        json={"reason": "العميل غادر"},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["status"] == "cancelled"
    assert cancelled.json()["data"]["cancelled_at"] is not None

    open_rows = (
        await client.get("/api/v1/pos/parked", params={"branch_id": str(branch_id)})
    ).json()["data"]
    assert open_rows == []  # the default list is the OPEN carts
    all_rows = (
        await client.get(
            "/api/v1/pos/parked", params={"branch_id": str(branch_id), "status": "all"}
        )
    ).json()["data"]
    assert [row["status"] for row in all_rows] == ["cancelled"]

    actions = (
        (await db_session.execute(select(AuditLog.action).where(AuditLog.branch_id == branch_id)))
        .scalars()
        .all()
    )
    assert "parked_sale.cancelled" in actions


@pytest.mark.parametrize(
    "cart",
    [
        {},
        {"lines": []},
        {"lines": [{"medication_id": "x", "quantity": "0"}]},
        {"lines": [{"medication_id": "x"}]},
        {"lines": [{"medication_id": "x", "quantity": "كثير"}]},
    ],
)
async def test_a_cart_without_usable_lines_is_refused(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    cart: dict,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    r = await _park(client, env, branch, cart)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "E-PRK-002"
    assert (
        await db_session.execute(select(ParkedSale.id).where(ParkedSale.branch_id == branch.id))
    ).first() is None


async def test_park_permission_tier(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """sales.create parks; sales.view lists. A viewer can look but not hold a cart."""
    viewer = await _seed_role_user(db_session, "viewer", branch.id)
    csrf = await _login(client, viewer)
    denied = await client.post(
        "/api/v1/pos/parked",
        headers={"X-CSRF-Token": csrf},
        json={"branch_id": str(branch.id), "cart": {"lines": [{"quantity": "1"}]}},
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "E-AUTH-002"

    listed = await client.get("/api/v1/pos/parked", params={"branch_id": str(branch.id)})
    assert listed.status_code == 200

    # A cashier holds sales.create: parking is part of running the counter.
    cashier = await _seed_role_user(db_session, "cashier", branch.id)
    cashier_csrf = await _login(client, cashier)
    allowed = await client.post(
        "/api/v1/pos/parked",
        headers={"X-CSRF-Token": cashier_csrf},
        json={
            "branch_id": str(branch.id),
            "cart": {"lines": [{"medication_id": str(uuid.uuid4()), "quantity": "1"}]},
            "idempotency_key": f"prk-{uuid.uuid4().hex[:12]}",
        },
    )
    assert allowed.status_code == 200, allowed.text


def _second_client() -> httpx.AsyncClient:
    """A second terminal: its own cookie jar, so two actors can act at once."""
    from pharmaos_api.main import create_app

    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(license_scheduler=False)),
        base_url="http://testserver",
    )


def _resume_body(invoice_id: str | None = None) -> dict[str, object]:
    return {"invoice_id": invoice_id} if invoice_id else {}


async def _resume(
    client: httpx.AsyncClient,
    csrf: str,
    branch_id: uuid.UUID,
    parked_id: str,
    invoice_id: str | None = None,
) -> httpx.Response:
    return await client.post(
        f"/api/v1/pos/parked/{parked_id}/resume",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": csrf},
        json=_resume_body(invoice_id),
    )


async def _requeue(
    client: httpx.AsyncClient,
    csrf: str,
    branch_id: uuid.UUID,
    parked_id: str,
    reason: str | None = "لم يكمل العميل",
) -> httpx.Response:
    return await client.post(
        f"/api/v1/pos/parked/{parked_id}/requeue",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": csrf},
        json={"reason": reason},
    )


async def test_two_tills_resuming_at_once_claim_the_cart_once(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Two tills pulling the same cart: one claims it, the other gets 409.

    Regression (adversarial pass on c36c71e9): both requests read status
    "parked" before either wrote, so both answered 200 with the same resumed_at
    and both tills rang the same held cart. The claim is now an atomic
    UPDATE ... WHERE status='parked' and the loser sees rowcount 0.
    """
    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]
    other_username = await _seed_role_user(db_session, "cashier", branch.id)

    async with _second_client() as other:
        other_csrf = await _login(other, other_username)
        mine, theirs = await asyncio.gather(
            _resume(client, env.csrf, branch.id, parked["id"]),
            _resume(other, other_csrf, branch.id, parked["id"]),
        )
    assert sorted([mine.status_code, theirs.status_code]) == [200, 409], (
        mine.text,
        theirs.text,
    )
    loser = mine if mine.status_code == 409 else theirs
    assert loser.json()["error"]["code"] == "E-PRK-001"
    claimant = (
        await db_session.execute(
            text("SELECT resumed_by FROM parked_sales WHERE id = :p"),
            {"p": uuid.UUID(parked["id"])},
        )
    ).scalar_one()
    assert claimant is not None, "the claim recorded no claimant"


async def test_the_same_cashier_re_resuming_their_own_cart_gets_it_back(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Same actor, unfinished cart, no invoice: 200 and the row is left alone."""
    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]

    first = await _resume(client, env.csrf, branch.id, parked["id"])
    assert first.status_code == 200, first.text
    claimed = first.json()["data"]
    assert claimed["resumed_by"] == str(env.seller.id)

    again = await _resume(client, env.csrf, branch.id, parked["id"])
    assert again.status_code == 200, again.text
    assert again.json()["data"]["resumed_at"] == claimed["resumed_at"]
    assert again.json()["data"]["resumed_by"] == claimed["resumed_by"]
    assert again.json()["data"]["cart"] == parked["cart"]

    resumes = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM audit_logs WHERE action = 'parked_sale.resumed' "
                "AND entity_id = :p"
            ),
            {"p": uuid.UUID(parked["id"])},
        )
    ).scalar_one()
    assert resumes == 1, "the idempotent re-resume must not audit a second claim"


async def test_another_till_cannot_take_a_cart_someone_else_claimed(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A cart claimed by one till is not available to another: 409 E-PRK-001."""
    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]
    assert (await _resume(client, env.csrf, branch.id, parked["id"])).status_code == 200

    async with _second_client() as other:
        other_csrf = await _login(other, await _seed_role_user(db_session, "cashier", branch.id))
        stolen = await _resume(other, other_csrf, branch.id, parked["id"])
    assert stolen.status_code == 409, stolen.text
    assert stolen.json()["error"]["code"] == "E-PRK-001"


async def test_a_requeued_cart_can_be_resumed_by_another_till(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The till that claimed it releases it; another till can then take it."""
    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]
    assert (await _resume(client, env.csrf, branch.id, parked["id"])).status_code == 200

    released = await _requeue(client, env.csrf, branch.id, parked["id"])
    assert released.status_code == 200, released.text
    data = released.json()["data"]
    assert data["status"] == "parked"
    assert data["resumed_at"] is None and data["resumed_by"] is None

    async with _second_client() as other:
        other_csrf = await _login(other, await _seed_role_user(db_session, "cashier", branch.id))
        taken = await _resume(other, other_csrf, branch.id, parked["id"])
    assert taken.status_code == 200, taken.text
    assert taken.json()["data"]["status"] == "resumed"
    assert taken.json()["data"]["resumed_by"] != str(env.seller.id)

    actions = (
        (
            await db_session.execute(
                select(AuditLog.action).where(AuditLog.entity_id == uuid.UUID(parked["id"]))
            )
        )
        .scalars()
        .all()
    )
    assert "parked_sale.requeued" in actions


async def test_a_manager_can_requeue_a_cart_another_till_claimed(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The manager tier may release someone else's claim; a plain cashier may not."""
    env = await _env(client, db_session, branch)  # env.seller is super_admin
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]

    async with _second_client() as till:
        till_csrf = await _login(till, await _seed_role_user(db_session, "cashier", branch.id))
        assert (await _resume(till, till_csrf, branch.id, parked["id"])).status_code == 200
        # A different plain cashier is neither the claimant nor a manager.
        async with _second_client() as stranger:
            stranger_csrf = await _login(
                stranger, await _seed_role_user(db_session, "cashier", branch.id)
            )
            denied = await _requeue(stranger, stranger_csrf, branch.id, parked["id"])
        assert denied.status_code == 403, denied.text
        assert denied.json()["error"]["code"] == "E-AUTH-002"

    by_manager = await _requeue(client, env.csrf, branch.id, parked["id"])
    assert by_manager.status_code == 200, by_manager.text
    assert by_manager.json()["data"]["status"] == "parked"


async def test_requeue_refuses_a_cart_that_became_an_invoice(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A cart that was rung up is history: it cannot go back to the queue."""
    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    linked = await _resume(client, env.csrf, branch.id, parked["id"], sale["invoice_id"])
    assert linked.status_code == 200, linked.text

    refused = await _requeue(client, env.csrf, branch.id, parked["id"])
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "E-PRK-001"

    # A cart that is still parked has nothing to release either.
    other = (await _park(client, env, branch, _cart(env))).json()["data"]
    assert (await _requeue(client, env.csrf, branch.id, other["id"])).status_code == 409


async def test_sale_completion_links_the_invoice_on_the_claimed_row(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Resume claims; the POS then re-sends resume with the invoice to link it."""
    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]
    assert (await _resume(client, env.csrf, branch.id, parked["id"])).status_code == 200

    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    done = await _resume(client, env.csrf, branch.id, parked["id"], sale["invoice_id"])
    assert done.status_code == 200, done.text
    assert done.json()["data"]["resumed_invoice_id"] == sale["invoice_id"]
    assert done.json()["data"]["resumed_by"] == str(env.seller.id)

    # Once linked, the cart is closed to everyone, including the claimant.
    assert (await _resume(client, env.csrf, branch.id, parked["id"])).status_code == 409


async def test_a_parked_cart_cancels_exactly_once_under_a_double_tap(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Cancel is the same conditional UPDATE: one cancellation, one refusal."""
    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]

    async def cancel() -> httpx.Response:
        return await client.post(
            f"/api/v1/pos/parked/{parked['id']}/cancel",
            params={"branch_id": str(branch.id)},
            headers={"X-CSRF-Token": env.csrf},
            json={"reason": "double tap"},
        )

    first, second = await asyncio.gather(cancel(), cancel())
    assert sorted([first.status_code, second.status_code]) == [200, 409], (
        first.text,
        second.text,
    )
    loser = first if first.status_code == 409 else second
    assert loser.json()["error"]["code"] == "E-PRK-001"
    cancelled = (
        await db_session.execute(
            text("SELECT count(*) FROM parked_sales WHERE id = :p AND status = 'cancelled'"),
            {"p": uuid.UUID(parked["id"])},
        )
    ).scalar_one()
    assert cancelled == 1


async def test_a_parked_cart_carries_its_customer_back(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The customer link survives parking, and it comes back on resume.

    The POS keeps the picked customer in component state and rebuilds it on resume by
    reading `row.customer_id` and fetching the customer (pos/page.tsx). That is only
    correct if the server stored the link in the first place and returns it on every
    read, which is what this pins: the parked row, the list the resume dialog shows,
    the single row it opens, and the row handed back by resume all carry the customer.
    The cart also carries a display snapshot, which is not the link and is not what the
    resume path uses.
    """
    env = await _env(client, db_session, branch)
    branch_id = branch.id
    cust = await _customer(db_session, branch, limit="500.00")

    r = await _park(client, env, branch, _cart(env), customer_id=str(cust.id))
    assert r.status_code == 200, r.text
    parked = r.json()["data"]
    assert parked["customer_id"] == str(cust.id)

    listed = await client.get("/api/v1/pos/parked", params={"branch_id": str(branch_id)})
    assert listed.status_code == 200, listed.text
    rows = listed.json()["data"]
    assert [row["id"] for row in rows] == [parked["id"]]
    assert rows[0]["customer_id"] == str(cust.id), "the resume list must show whose cart it is"

    single = await client.get(
        f"/api/v1/pos/parked/{parked['id']}", params={"branch_id": str(branch_id)}
    )
    assert single.status_code == 200, single.text
    assert single.json()["data"]["customer_id"] == str(cust.id)

    resumed = await client.post(
        f"/api/v1/pos/parked/{parked['id']}/resume",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": env.csrf},
        json={},
    )
    assert resumed.status_code == 200, resumed.text
    data = resumed.json()["data"]
    assert data["customer_id"] == str(cust.id), "resume must hand the customer back with the cart"

    # The link is the column, not the snapshot: a cart whose snapshot names one customer
    # and whose customer_id is empty must come back with no customer at all, which is
    # what the POS does when customer_id is null.
    snapshot_only = await _park(
        client,
        env,
        branch,
        {
            **_cart(env),
            "customer": {
                "id": str(cust.id),
                # the name is on the person, not the account (PDPL 20261220000400)
                "name": (
                    await db_session.execute(
                        select(DataSubject.full_name).where(DataSubject.id == cust.subject_id)
                    )
                ).scalar_one(),
            },
        },
    )
    assert snapshot_only.status_code == 200, snapshot_only.text
    assert snapshot_only.json()["data"]["customer_id"] is None


async def test_the_payload_names_the_parker_and_the_holder(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """WHO, not only which uuid.

    A till cannot resolve a user id: /api/v1/users needs settings.users, which a cashier does
    not hold. So the row that says «علقها …» was undrawable at any width, and a cashier
    standing at a customer's held cart had no way to know which colleague to ask. The name
    travels with the row, resolved where the session that may read the users table exists.
    """
    env = await _env(client, db_session, branch)
    branch_id = branch.id

    parked = await _park(client, env, branch, _cart(env))
    assert parked.status_code == 200, parked.text
    data = parked.json()["data"]
    assert data["created_by"] == str(env.seller.id)
    assert data["created_by_name"] == env.seller.full_name
    # Nobody holds it yet, so there is no holder to name - and the field is null, not the parker.
    assert data["resumed_by_name"] is None

    resumed = await client.post(
        f"/api/v1/pos/parked/{data['id']}/resume",
        params={"branch_id": str(branch_id)},
        headers={"X-CSRF-Token": env.csrf},
        json={},
    )
    assert resumed.status_code == 200, resumed.text
    claimed = resumed.json()["data"]
    assert claimed["resumed_by"] == str(env.seller.id)
    assert claimed["resumed_by_name"] == env.seller.full_name

    # The list resolves both names for every row in one query, and a row with no holder keeps its
    # holder null rather than inheriting the parker's name.
    listed = await client.get(
        "/api/v1/pos/parked",
        params={"branch_id": str(branch_id), "status": "all"},
        headers={"X-CSRF-Token": env.csrf},
    )
    assert listed.status_code == 200, listed.text
    rows = {row["id"]: row for row in listed.json()["data"]}
    assert rows[data["id"]]["created_by_name"] == env.seller.full_name
    assert rows[data["id"]]["resumed_by_name"] == env.seller.full_name


async def test_a_price_that_moves_under_a_held_cart_is_on_the_panel_before_it_is_on_the_invoice(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """THE NUMBER ON THE PANEL IS THE NUMBER ON THE INVOICE.

    A parked cart is a snapshot, not a price reservation: the sale prices from the catalogue
    when it is rung. So a shelf price that moves under a held cart can make the panel read one
    figure and the invoice charge another - the cashier reads 60.00 to a customer and the till
    charges 70.00. The panel could not see today's price at all; the payload now carries
    `current_total` and `current_lines`, and this pins all three facts:

      - the parked total stays the parked total (`expected_total` is history, not a live price);
      - the panel is told what the cart costs TODAY;
      - the invoice equals that current total, and the parked total is refused rather than posted.
    """
    env = await _env(client, db_session, branch)
    branch_id = branch.id

    parked = await _park(client, env, branch, _cart(env), expected_total="60.00")
    assert parked.status_code == 200, parked.text
    row = parked.json()["data"]
    assert row["expected_total"] == "60.00"
    assert row["current_total"] == "60.00", "nothing moved yet: the two figures agree"

    # The shelf price moves under the held cart: two strips were 60.00, they are 70.00 now.
    packaging = (
        await db_session.execute(
            select(MedicationPackaging).where(
                MedicationPackaging.id == uuid.UUID(env.ids["strip_id"])
            )
        )
    ).scalar_one()
    packaging.selling_price = Decimal("35.00")
    # COMMIT, NOT FLUSH: the API answers from its own session, so an uncommitted change is a price
    # that moved in the test and not in the database the request reads.
    await db_session.commit()

    listed = await client.get(
        "/api/v1/pos/parked",
        params={"branch_id": str(branch_id), "status": "all"},
        headers={"X-CSRF-Token": env.csrf},
    )
    assert listed.status_code == 200, listed.text
    rows = {r["id"]: r for r in listed.json()["data"]}
    shown = rows[row["id"]]
    # The rule this test enforces: the panel states what the cart costs now, and the invoice follows
    # the panel. `expected_total` is what it was parked at and stays that; it is not the live price.
    assert shown["expected_total"] == "60.00"
    assert shown["current_total"] == "70.00"
    assert shown["current_lines"] == [{"packaging_id": env.ids["strip_id"], "unit_price": "35.00"}]

    # 1. Ringing what the panel NOW says succeeds, and the invoice carries exactly that figure.
    at_current = await _post(
        client,
        env,
        _sale(
            branch,
            env,
            [{"method": "cash", "amount": shown["current_total"]}],
            expected_total=shown["current_total"],
        ),
    )
    assert at_current.status_code == 200, at_current.text
    invoice = at_current.json()["data"]
    assert (
        invoice["total"] == shown["current_total"]
    ), "the invoice must charge what the panel showed"

    # 2. Ringing the parked total is refused, and the refusal names both numbers rather than posting
    #    a charge the cashier did not read out.
    stale = await _post(
        client,
        env,
        _sale(
            branch,
            env,
            [{"method": "cash", "amount": "60.00"}],
            expected_total="60.00",
        ),
    )
    assert stale.status_code == 409
    # E-PRC-001, NOT E-SYN-001. The two codes answer different conditions and this assertion used
    # to name the wrong one: E-SYN-001 is raised by idempotency (a replay whose payload differs, an
    # ambiguous retry), numbering (the number allocation retried out) and purchases - all "try
    # again" answers. E-PRC-001 is raised in exactly one place, sales_service.py:1449, for a total
    # that moved between the price and the money, and the till reads the sync code as "retry the
    # sale" - which is the one thing this guard exists to prevent.
    assert stale.json()["error"]["code"] == "E-PRC-001"
    # A code without a sentence a cashier can act on is the same problem one layer up, so the
    # message is asserted to name the price rather than a generic conflict.
    message = stale.json()["error"]["message"]
    assert "total changed" in message.lower(), message
    assert "sync" not in message.lower(), message
    details = stale.json()["error"]["details"]
    assert details[0]["expected_total"] == "60.00"
    assert details[0]["server_total"] == "70.00"


async def test_resuming_a_cart_commits_the_row_that_says_who_took_it(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The resume's audit row is committed by the request that returned 200.

    A resumed cart is a claim on a customer's basket, and the trail is the only place
    that says which till took it. Read back through a second connection, so the row
    this asserts on is one PostgreSQL holds rather than one the request still carries.
    """
    from pharmaos_api.db import get_session_factory

    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]

    async with get_session_factory()() as fresh:
        seal = int(
            (
                await fresh.execute(text("SELECT coalesce(max(chain_seq), 0) FROM audit_logs"))
            ).scalar_one()
        )

    resumed = await _resume(client, env.csrf, branch.id, parked["id"])
    assert resumed.status_code == 200, resumed.text

    async with get_session_factory()() as fresh:
        rows = (
            (
                await fresh.execute(
                    text(
                        "SELECT metadata FROM audit_logs"
                        " WHERE action = 'parked_sale.resumed' AND chain_seq > :s"
                        " ORDER BY chain_seq"
                    ).bindparams(s=seal)
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 1, "the resume left no audit row behind"
    assert rows[0]["invoice_id"] is None


async def test_a_resume_that_links_its_invoice_writes_one_resume_and_one_link(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Two things happened, so two codes - not one code written twice.

    The link used to be a second `parked_sale.resumed` told apart by a `linked: true`
    flag, so the trail for one "resume and link" read as a cart claimed twice. An
    operator reading it cannot tell a double tap from this, and the count of resumes is
    the number a supervisor checks.
    """
    env = await _env(client, db_session, branch)
    parked = (await _park(client, env, branch, _cart(env))).json()["data"]

    # The POS re-submits the same cart through the ordinary sale endpoint, then links it.
    sale = (await _post(client, env, _sale(branch, env, [{"method": "cash"}]))).json()["data"]
    resumed = await _resume(client, env.csrf, branch.id, parked["id"], sale["invoice_id"])
    assert resumed.status_code == 200, resumed.text

    rows = (
        await db_session.execute(
            text(
                "SELECT action, metadata FROM audit_logs"
                " WHERE entity_id = :p AND action LIKE 'parked_sale.%' ORDER BY chain_seq"
            ),
            {"p": uuid.UUID(parked["id"])},
        )
    ).all()
    actions = [row[0] for row in rows]
    assert actions.count("parked_sale.resumed") == 1, actions
    assert actions.count("parked_sale.linked") == 1, actions
    linked = next(row[1] for row in rows if row[0] == "parked_sale.linked")
    assert linked["invoice_id"] == sale["invoice_id"]


async def test_a_parked_total_at_or_over_a_thousand_parks_at_the_figure_it_was_given(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """THE BOUNDARY, BOTH SIDES OF IT.

    `expected_total` goes on the wire as a plain amount ("1000.00") and the server parses it with
    Decimal(...). The POS handed this field `formatAmount(netTotal)`, which is Intl with grouping,
    so a cart at or over a thousand went out as "1,000.00" and `Decimal("1,234.50")` raises
    ConversionSyntax - the park failed at the parse while 999.50 parked fine. Both sides of the
    boundary are asserted here, because a fix proved at one figure only shows that one case
    stopped throwing.
    """
    env = await _env(client, db_session, branch)
    for amount in ("999.50", "1000.00", "1234.50"):
        r = await _park(client, env, branch, _cart(env), expected_total=amount)
        assert r.status_code == 200, f"{amount}: {r.text}"
        assert r.json()["data"]["expected_total"] == amount, amount
        parked_id = r.json()["data"]["id"]
        row = (
            await db_session.execute(
                text("SELECT expected_total FROM parked_sales WHERE id = :i"), {"i": parked_id}
            )
        ).scalar_one()
        assert Decimal(str(row)) == Decimal(amount), f"stored {row} for {amount}"
