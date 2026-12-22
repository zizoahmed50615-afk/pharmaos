"""T5 — a product with no sellable packaging level cannot be sold.

`sales_service._resolve_sale_packaging` refuses such a product with a 422 "No sellable
packaging level.", and nothing posted a sale for one. A catalogue import can leave a
product in exactly this state — packaging rows that exist but none marked sellable —
so the refusal is the only thing between that product and a sale priced at nothing.

Asserted over HTTP, which is the path the till takes: the request is refused with 422
and the refusal books nothing — no invoice, no payment, no stock movement.
"""

import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.drawer_support import open_drawer
from tests.scenario_support import (
    login,
    make_med,
    new_branch,
    sell,
    stock,
    user_with_role,
)


async def _counts(db_session: AsyncSession, branch_id: uuid.UUID) -> tuple[int, int, str]:
    invoices = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM invoices WHERE branch_id = :b").bindparams(b=branch_id)
        )
    ).scalar_one()
    payments = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM payments p JOIN invoices i ON i.id = p.invoice_id"
                " WHERE i.branch_id = :b"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    on_hand = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(quantity), 0) FROM medication_batches"
                " WHERE branch_id = :b AND is_deleted = FALSE"
            ).bindparams(b=branch_id)
        )
    ).scalar_one()
    return invoices, payments, str(on_hand)


async def test_a_product_with_no_sellable_packaging_level_cannot_be_sold(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    branch = await new_branch(db_session)
    ids = await make_med(db_session, sellable_levels=False)
    await stock(db_session, branch.id, ids["med_id"], 30)
    cashier = await user_with_role(db_session, "cashier", branch.id)
    await open_drawer(db_session, cashier, branch.id)
    headers = await login(client, cashier.username)

    before = await _counts(db_session, branch.id)

    # The till scans the strip barcode: a real product, real stock, no sellable level.
    response = await sell(
        client,
        headers,
        branch.id,
        [{"barcode": ids["barcode"], "quantity": "1"}],
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["message"] == "No sellable packaging level."

    after = await _counts(db_session, branch.id)
    assert after == before, "the refused sale booked an invoice, a payment or stock"
    assert after[0] == 0
    assert after[2] == "30.000", "the refused sale moved stock"

    # The named-level path is refused for the same reason, so the refusal is about the
    # product and not about the shape of the line.
    named = await sell(
        client,
        headers,
        branch.id,
        [
            {
                "medication_id": ids["med_id"],
                "packaging_id": ids["strip_id"],
                "quantity": "1",
            }
        ],
    )
    assert named.status_code == 422, named.text
    # A named level goes through the ownership check first, which refuses it by name.
    assert named.json()["error"]["message"] == (
        "Packaging level does not belong to this medication or is not sellable."
    )
    assert (await _counts(db_session, branch.id))[0] == 0
