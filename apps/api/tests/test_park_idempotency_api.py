"""The park route, at the API, with the key where the client now sends it.

Patch 21 proves the CLIENT sends an idempotency header. That is a unit test against a stubbed
fetch, and it cannot tell whether the server accepts the header form - so these tests drive the
route itself, which is the only thing that proves the pair actually meets.

They also answer a question neither client can see: whether the park route's key and the sale
route's key share a stored key space. They do not - the replay lookup is per model, so a park and a
sale may carry the same key without either answering for the other - but they DO share the advisory
lock key, which only serialises them.
"""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.test_parked_sales_w2 import Env, _cart, _env, branch  # noqa: F401  (fixture)


def _park_body(
    env: Env,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_parked_sales_w2); the import is how pytest gets it, the name here is how the test asks for it
    cart: dict,
    **extra: object,  # noqa: F811 - parameter shadows the pytest fixture Env (from tests.test_parked_sales_w2), branch (from tests.test_parked_sales_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> dict[
    str, object
]:  # noqa: F811 - parameter shadows the pytest fixture Env (from tests.test_parked_sales_w2), branch (from tests.test_parked_sales_w2); the import is how pytest gets it, the name here is how the test asks for it
    body: dict[str, object] = {
        "branch_id": str(branch.id),
        "cart": cart,
        "label": "انتظار العميل",
        "expected_total": "60.00",
    }
    body.update(extra)
    return body


async def test_the_park_route_accepts_the_key_in_the_header(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_parked_sales_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The header form is what the client sends after patch 21, so the server must take it."""
    env = await _env(client, db_session, branch)
    key = f"prk-{uuid.uuid4().hex[:16]}"
    r = await client.post(
        "/api/v1/pos/parked",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": key},
        json=_park_body(env, branch, _cart(env)),
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "parked"


async def test_a_park_with_no_key_is_refused_rather_than_guessed(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_parked_sales_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    env = await _env(client, db_session, branch)
    r = await client.post(
        "/api/v1/pos/parked",
        headers={"X-CSRF-Token": env.csrf},
        json=_park_body(env, branch, _cart(env)),
    )
    assert r.status_code == 400, r.text
    assert "E-IDM-001" in r.text


async def test_the_same_key_twice_returns_the_first_park(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_parked_sales_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A double-click must hold one cart, not two."""
    env = await _env(client, db_session, branch)
    key = f"prk-{uuid.uuid4().hex[:16]}"
    headers = {"X-CSRF-Token": env.csrf, "Idempotency-Key": key}
    first = await client.post(
        "/api/v1/pos/parked", headers=headers, json=_park_body(env, branch, _cart(env))
    )
    assert first.status_code == 200, first.text
    again = await client.post(
        "/api/v1/pos/parked", headers=headers, json=_park_body(env, branch, _cart(env))
    )
    assert again.status_code == 200, again.text
    assert again.json()["data"]["id"] == first.json()["data"]["id"]


async def test_a_park_key_does_not_answer_for_a_sale(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_parked_sales_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The two routes keep separate key spaces; the same key must not replay the wrong document."""
    env = await _env(client, db_session, branch)
    key = f"shared-{uuid.uuid4().hex[:16]}"
    parked = await client.post(
        "/api/v1/pos/parked",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": key},
        json=_park_body(env, branch, _cart(env)),
    )
    assert parked.status_code == 200, parked.text

    sale = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": env.csrf, "Idempotency-Key": key},
        json={
            "branch_id": str(branch.id),
            "lines": [
                {
                    "medication_id": env.ids["med_id"],
                    "packaging_id": env.ids["strip_id"],
                    "quantity": "1",
                }
            ],
            "payments": [{"method": "cash", "amount": "30.00"}],
        },
    )
    assert sale.status_code in (200, 201), sale.text
    # A sale, not the parked cart: the park key answered only the park route.
    assert "invoice_number" in sale.text or "invoice_id" in sale.text
