"""A route may not start costing more queries than it did, without the baseline moving.

The statement count is the cheap measure of "this got slower in a way no assertion would
notice": a route that grows a query per row, or asks for the same row twice, still returns
the right answer and still passes every test about the answer. So the count is recorded per
route in tests/route_query_baseline.json and this test fails when a route rises above it.

The baseline moves only in the same commit as the change that moves it - the same rule as
raw-value-budget.json and suite-manifest.json. Regenerate with:

    PHARMAOS_QUERY_BASELINE=write python -m pytest tests/test_route_query_budget.py

A route that goes DOWN is not a failure; the file records what it was and the next
regeneration lowers it.

Covered: the sale (money, the one that writes), pos search and the expiring-90 counter
(polled by the cart and the tiles). The rest of the money routes - return, exchange, drawer
movement, expense, collection, goods-in receive - are added the same way: drive the route
once through the ASGI client with the counter attached and add its name to `_drive`.
"""

from __future__ import annotations

import json
import os
import pathlib
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import event

from tests.test_pos_api import branch  # noqa: F401  (fixture)
from tests.test_receivables_w2 import _env

BASELINE = pathlib.Path(__file__).resolve().parent / "route_query_baseline.json"
WRITE = os.environ.get("PHARMAOS_QUERY_BASELINE") == "write"


#: The row this test measures against. It is built by tests/pos_catalog_support.py, the
#: same helper test_pos_api uses, so "a searchable medication" has one definition in the
#: suite: the search ranks ids through catalog_search and overlays them through
#: _POS_OVERLAY_SQL, and a seed that differs from the one the search tests use is a second
#: definition that goes stale the first time the matching rules change.
SEARCH_TAG = "qbudgetsearch"
SEARCH_ROWS = 1
#: A medication with no packaging row. It is in the catalog and must not be in the answer.
NO_PACKAGING_TAG = "qbudgetbare"


async def _seed_search_catalog(db_session: Any) -> int:
    """Seed the one row pos/search will return, and return how many now match it.

    The route answers one row per catalogue match, so its byte count is a fact about the
    data. On 17 December 2026 this test failed with "8 -> 9 queries (67 -> 10450 bytes)"
    on the gate's database and passed on a fresh one at the same commit, with the route
    and its model unchanged: the baseline's 67 bytes had been recorded against an empty
    catalog. A fixed row with a unique Arabic name makes the measurement independent of
    what earlier chunks left behind.

    The Arabic name is written with an explicit UPDATE because that is what the search
    matches on, and the helper's own name is shared by every row it makes - searching it
    would return as many rows as the database happens to hold, which is the bug this
    test just had.
    """
    from sqlalchemy import func, select, text

    from pharmaos_api.models import Medication
    from tests.pos_catalog_support import make_pos_med

    name_ar = f"دواء بحث {SEARCH_TAG}"

    async def _count(column: Any, value: str) -> int:
        return (
            await db_session.execute(
                select(func.count()).select_from(Medication).where(column == value)
            )
        ).scalar_one()

    if await _count(Medication.trade_name_ar, name_ar) == 0:
        ids = await make_pos_med(db_session)
        await db_session.execute(
            text(
                "UPDATE medications SET trade_name_ar = :n WHERE id = CAST(:i AS uuid)"
            ).bindparams(n=name_ar, i=ids["med_id"])
        )
        await db_session.commit()

    bare_name = f"دواء بلا تعبئة {NO_PACKAGING_TAG}"
    # Counted by trade_name, which is the column the uniqueness key is on: an earlier run
    # may have left this row with a different Arabic name.
    if await _count(Medication.trade_name, f"{NO_PACKAGING_TAG} 1") == 0:
        db_session.add(Medication(trade_name=f"{NO_PACKAGING_TAG} 1", trade_name_ar=bare_name))
        await db_session.commit()

    return await _count(Medication.trade_name_ar, name_ar)


async def _drive(
    client: httpx.AsyncClient,
    db_session: Any,
    branch: Any,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> dict[str, dict[str, int]]:
    env = await _env(client, db_session, branch)
    # The precondition, asserted before anything is measured: if the catalog is not in the
    # state this chunk expects, the failure says so instead of reporting a wrong byte count.
    seeded = await _seed_search_catalog(db_session)
    assert seeded == SEARCH_ROWS, (
        f"the database is not in the state this chunk expects: {seeded} rows carry "
        f"{SEARCH_TAG!r}, and the measurement is against {SEARCH_ROWS}"
    )
    # A medication with no sellable packaging cannot be sold, so it must not be offered.
    # Written down because a fixture that happens to omit packaging would otherwise leave
    # the rule implied rather than stated.
    bare = await client.get(
        "/api/v1/pos/search",
        params={"search": f"تعبئة {NO_PACKAGING_TAG}", "branch_id": str(branch.id)},
    )
    assert bare.status_code == 200, bare.text
    assert bare.json()["data"] == [], (
        "a medication with no sellable packaging row appeared in the POS search answer: "
        f"{bare.json()['data']}"
    )
    # The app's own engine, not the fixture's bind: the routes open their own sessions, and a
    # counter on anything else measures the test, not the route.
    from pharmaos_api.db import get_engine

    engine = get_engine().sync_engine
    measured: dict[str, dict[str, int]] = {}
    # THE STATEMENTS, NOT ONLY THE COUNT. A budget that says "38, expected 34" costs a guess every
    # time; one that names the statements the route added is a diagnosis. Kept for every route so a
    # failure can print them, and printed when a route moves either way, so drift is visible before
    # it fails.
    statements: dict[str, dict[str, int]] = {}

    async def once(name: str, method: str, path: str, **kwargs: Any) -> None:
        counted = {"n": 0}

        seen: list[str] = []

        def _count(_conn: Any, _cursor: Any, statement: str, *_args: Any, **_kwargs: Any) -> None:
            counted["n"] += 1
            seen.append(" ".join(statement.split())[:200])

        event.listen(engine, "before_cursor_execute", _count)
        try:
            headers = {"X-CSRF-Token": env.csrf}
            if method == "post":
                # The sale route refuses without one (E-IDM-001), and a retry-safe key is what
                # a till sends, so the measured request is the one the product actually makes.
                headers["Idempotency-Key"] = f"qbudget-{uuid.uuid4().hex[:16]}"
            response = await getattr(client, method)(path, headers=headers, **kwargs)
        finally:
            event.remove(engine, "before_cursor_execute", _count)
        # A route that answers with an error costs whatever the error path costs, and
        # recording that number would be a baseline for something nobody calls. The count
        # is only meaningful for a 200, so anything else fails here rather than being
        # written down.
        assert (
            response.status_code == 200
        ), f"{name} answered {response.status_code}: {response.text[:200]}"
        measured[name] = {"queries": counted["n"], "bytes": len(response.content)}
        from collections import Counter

        statements[name] = dict(Counter(seen))

    await once(
        "POST /api/v1/pos/sale",
        "post",
        "/api/v1/pos/sale",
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
    await once(
        "GET /api/v1/pos/search",
        "get",
        "/api/v1/pos/search",
        params={"search": f"بحث {SEARCH_TAG}", "branch_id": str(branch.id)},
    )
    await once(
        "GET /api/v1/inventory/counters/expiring-90",
        "get",
        "/api/v1/inventory/counters/expiring-90",
        params={"branch_id": str(branch.id)},
    )
    return measured, statements


async def test_no_route_costs_more_queries_than_its_baseline(
    client: httpx.AsyncClient,
    db_session: Any,
    branch: Any,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    measured, statements = await _drive(client, db_session, branch)

    if WRITE or not BASELINE.exists():
        BASELINE.write_text(json.dumps(measured, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip(f"baseline written to {BASELINE.name}; re-run to compare")

    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    grew = []
    for route, now in sorted(measured.items()):
        was = baseline.get(route)
        if was is None:
            grew.append(
                f"{route}: not in the baseline (now {now['queries']} queries, {now['bytes']} bytes)"
            )
        elif now["queries"] > was["queries"]:
            grew.append(
                f"{route}: {was['queries']} -> {now['queries']} queries "
                f"({was['bytes']} -> {now['bytes']} bytes)"
            )
    # WHAT THE ROUTE ACTUALLY ISSUED, NAMED. The count says a route got more expensive; these lines
    # say what it bought.
    detail = []
    for name in sorted(measured):
        was = baseline.get(name)
        now = measured[name]
        moved = was is not None and (
            now["queries"] != was["queries"] or now["bytes"] != was["bytes"]
        )
        if moved:
            detail.append(f"\n{name}: {was['queries']} -> {now['queries']} queries")
            for text, n in sorted(statements[name].items(), key=lambda kv: (-kv[1], kv[0])):
                detail.append(f"  {n:3d}  {text}")
    assert not grew, (
        "these routes cost more queries than their baseline, and the baseline did not move with "
        "them:\n  "
        + "\n  ".join(grew)
        + "".join(detail)
        + "\nIf the growth is intended, move the baseline in the same commit WITH the statements "
        "named beside the number: PHARMAOS_QUERY_BASELINE=write python -m pytest "
        "tests/test_route_query_budget.py"
    )
    if detail:
        print("route statement drift (the check still passes):" + "".join(detail))
