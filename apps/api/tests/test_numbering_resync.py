"""The savepoint in insert_numbered, and the morning it exists for.

A restored backup brings the documents and not the counters: the counter row for
the day is missing or behind, so the next allocation hands out a number the table
already holds. The UNIQUE(branch_id, invoice_number) index refuses it, and the old
answer was 409 plus "retry the sale" - but the retry recomputed the same number
from the same rows, so it answered 409 for the rest of the day. A pharmacy that
restores overnight cannot sell in the morning.

The recovery is resync-then-retry, and the retry can only happen inside the same
request if the failed INSERT is confined to a savepoint: without one the unique
violation aborts the request's transaction and there is nothing left to retry in.

This test plants the disagreement the way a restore does - counter below the table
- and requires a sale, with the next number, not a 409.
"""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.drawer_support import open_drawer_for_username
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_pos_api import _make_pos_med, _stock_tablets, branch, cashier  # noqa: F401


async def test_a_counter_behind_the_table_still_sells(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    cashier,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    seller = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, seller)
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    await db_session.commit()

    body = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "1"}
        ],
        "idempotency_key": f"resync-{uuid.uuid4().hex}",
    }
    first = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": csrf}, json=body)
    assert first.status_code == 200, first.text
    first_number = first.json()["data"]["invoice_number"]

    # A second sale, so the table holds 0001 and 0002.
    body["idempotency_key"] = f"resync-{uuid.uuid4().hex}"
    second_sale = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": csrf}, json=body)
    assert second_sale.status_code == 200, second_sale.text

    # The restore: the documents are here, the counter is behind them. One means the
    # next allocation is 0002, which the table already holds - the collision this
    # test is about, and it has to actually happen or the test only asserts that a
    # plain sale works.
    await db_session.execute(
        text(
            "UPDATE document_number_counters SET last_value = 1 "
            "WHERE branch_id = :b AND doc_type = 'invoice'"
        ),
        {"b": branch.id},
    )
    await db_session.commit()

    body["idempotency_key"] = f"resync-{uuid.uuid4().hex}"
    second = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": csrf}, json=body)
    # Not a 409: the counter is moved past the table and the sale goes through.
    assert second.status_code == 200, second.text
    second_number = second.json()["data"]["invoice_number"]
    assert second_number != first_number

    numbers = (
        (
            await db_session.execute(
                text("SELECT invoice_number FROM invoices WHERE branch_id = :b"),
                {"b": branch.id},
            )
        )
        .scalars()
        .all()
    )
    assert len(numbers) == len(set(numbers)), f"a number was issued twice: {numbers}"

    # And the counter is now past the table, so the next sale is a plain one.
    last_value = (
        await db_session.execute(
            text(
                "SELECT last_value FROM document_number_counters "
                "WHERE branch_id = :b AND doc_type = 'invoice'"
            ),
            {"b": branch.id},
        )
    ).scalar_one()
    highest = max(int(n.rsplit("-", 1)[1]) for n in numbers)
    assert int(last_value) >= highest
