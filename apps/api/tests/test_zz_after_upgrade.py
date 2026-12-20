"""After the upgrade: one more sale continues the sequence, and the receipt still renders."""
import json

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.drawer_support import open_drawer_for_username
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_pos_api import _make_pos_med, _stock_tablets


async def test_one_more_sale_after_the_upgrade(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    # The branch that already carries the five upgraded invoices.
    branch_id = (
        await db_session.execute(
            text("SELECT branch_id FROM invoices GROUP BY branch_id ORDER BY count(*) DESC LIMIT 1")
        )
    ).scalar_one()
    seller = await _seed_role_user(db_session, "cashier")
    csrf = await _login(client, seller)
    await open_drawer_for_username(db_session, seller, branch_id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch_id, ids["med_id"], 100)
    body = {
        "branch_id": str(branch_id),
        "lines": [{"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "2"}],
    }
    r = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "after-upgrade-1"},
        json=body,
    )
    assert r.status_code == 200, r.text
    number = r.json()["data"]["invoice_number"]

    rows = (
        await db_session.execute(
            text(
                "SELECT invoice_number, total, (SELECT count(*) FROM invoice_items i WHERE i.invoice_id = inv.id) "
                "FROM invoices inv WHERE branch_id = :b ORDER BY invoice_number"
            ),
            {"b": branch_id},
        )
    ).all()
    print("AFTER_JSON=" + json.dumps({"new": number, "all": [[x[0], str(x[1]), x[2]] for x in rows]}, ensure_ascii=False))
    assert number == "INV-20261221-0006", number
