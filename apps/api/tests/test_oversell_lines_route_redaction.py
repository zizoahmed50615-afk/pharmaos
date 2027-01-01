"""The oversell LINES ROUTE answers two different documents to two different callers.

The ratchet (test_cost_surface_ratchet.py) found `data.items[].unit_cost` and
`data.items[].unit_cost_source` on GET /reports/inventory/oversell/lines and no test read the
BODY as a caller without the financial permission. The service already builds the payload without
money when `include_money` is false (test_oversell_variance_lines.py proves that), but a service
that can hide a number and a route that asks it to are two facts, and only the route is what a
caller receives.

So this reads the response over HTTP as two real users on the same document: a pharmacist, who
holds reports.inventory and not reports.financial, and a branch manager, who holds both.
"""

from __future__ import annotations

import pathlib
import sys

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.timeutil import pharmacy_today

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_alerts_m6 import _login, _seed_role_user  # noqa: E402
from test_oversell_variance_lines import _oversell  # noqa: E402
from test_skeleton_sale import _drawer, _make_medication, branch, cashier  # noqa: E402,F401

pytestmark = pytest.mark.asyncio


async def test_unit_cost_is_absent_for_a_caller_without_the_financial_permission(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
    _drawer: object,  # noqa: F811 - parameter shadows the pytest fixture _drawer (from test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    barcode, _ = await _make_medication(db_session, branch, batches=[("B1", 1, 300)])
    await _oversell(db_session, branch, cashier, barcode=barcode, boxes=2)
    today = pharmacy_today().isoformat()
    url = (
        f"/api/v1/reports/inventory/oversell/lines?branch_id={branch.id}"
        f"&date_from={today}&date_to={today}"
    )

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200, me.text
    perms = me.json()["data"]["user"]["permissions"]
    assert "reports.inventory" in perms, perms
    assert "reports.financial" not in perms, perms
    without = await client.get(url)
    assert without.status_code == 200, without.text
    items = without.json()["data"]["items"]
    assert items, "the work list still has to reach the person who walks to the shelf"
    for item in items:
        # THE CONTRACT'S SHAPE, not mine: a response model emits every key it declares
        # (test_response_model_keys forbids a model that drops a key its handler produces), so the
        # cost travels as null - "not for you" - and never as a number. Asserting absence here is
        # what a first version of this test did, and it failed the ratchet that owns this rule.
        assert item["unit_cost"] is None, item.get("unit_cost")
        # Provenance is not money: it says where the frozen cost came from, and the reader who
        # counts the shelf needs to know the row HAS a cost basis even when he may not see it.
        assert item["unit_cost_source"]
        assert item["shortfall"], "the count is not money and must stay"

    await _login(client, await _seed_role_user(db_session, "branch_manager", branch.id))
    with_money = await client.get(url)
    assert with_money.status_code == 200, with_money.text
    shown = with_money.json()["data"]["items"]
    assert (
        shown and "unit_cost" in shown[0]
    ), "the manager holds reports.financial and lost the cost"
