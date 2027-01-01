"""The compliance sentence belongs on the pharmacist's screen, not the customer's paper.

A branch that is not enrolled for the e-receipt used to print a sentence about its
own tax registration on the receipt the customer takes home. The customer's copy
carries what the customer bought and paid; the pharmacy's registration status is
the pharmacy's problem, and at a busy counter that line starts an argument.

The sentence is not deleted - it moves to the sale response, where the person who
can act on it sees it.
"""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from tests.drawer_support import open_drawer_for_username
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_pos_api import _make_pos_med, _stock_tablets, branch, cashier  # noqa: F401


async def test_the_customer_receipt_has_no_compliance_note_but_the_sale_response_does(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    cashier,  # noqa: F811 - parameter shadows the pytest fixture cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    seller = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, seller)
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    body = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "1"}
        ],
    }
    sale = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": "receipt-note-1"},
        json=body,
    )
    assert sale.status_code == 200, sale.text
    data = sale.json()["data"]

    # The screen gets the sentence (this branch is not enrolled).
    assert "ereceipt_note" in data
    assert data["ereceipt_note"], data
    assert "الإيصال الإلكتروني" in data["ereceipt_note"]

    # The paper does not.
    receipt = await client.get(
        f"/api/v1/pos/invoices/{data['invoice_id']}/receipt", headers={"X-CSRF-Token": csrf}
    )
    assert receipt.status_code == 200, receipt.text
    paper = receipt.json()["data"]
    assert paper.get("ereceipt_note") in (None, ""), paper.get("ereceipt_note")
