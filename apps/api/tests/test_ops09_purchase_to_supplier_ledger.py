"""OPS-09: a purchase order through a partial receipt to the supplier ledger, reconciled by hand.

The roadmap's acceptance line (docs/ERP-MASTER-ROADMAP-v3-ar.md, V3-5 phase 1):

    تكلفة الوحدة والحساب المستحق يطابقان حسابًا يدويًا   unit cost and the payable match a hand
                                                          count
    المرفوض ليس مخزونًا ولا دينًا                        the
                                                        refused quantity is neither stock nor debt
    idempotency يمنع تكرار الاستلام                       idempotency prevents a duplicate receipt

tests/test_purchase_receipt_document.py proves each of those against one delivery at a time, and
tests/test_purchase_receive_guards.py proves the concurrency and retry guards. This file does not
repeat either: it walks ONE order from order to two deliveries to the supplier's balance, with the
figures written out by hand in the test, so a reader can check the arithmetic without opening the
service.

The numbers, all by hand:
    ordered            10 boxes at 30.00 a box           = 300.00 ordered
    delivery 1          4 accepted + 1 bonus, 1 refused  = 5 boxes on the shelf, 120.00 owed
    delivery 2          5 accepted, nothing refused      = 10 boxes on the shelf, 150.00 owed
    the supplier owes    120.00 + 150.00                 = 270.00, and 10 boxes = 300 tablets

What it does NOT prove: the receiving screen (it sends quantity only today, so a person cannot
enter a refusal yet - that is an interface todo, not this API), the supplier statement's aging,
cheque clearing, and the purchase return that follows a refusal.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_purchase_receipt_document import _item, _payable, _stock
from tests.test_purchases_po_m2 import FUTURE, admin, branch  # noqa: F401 - fixtures
from tests.test_purchases_supply_terms import BOX_FACTOR, ORDERED_BOXES, _approved_po

pytestmark = pytest.mark.asyncio

BOX_COST = Decimal("30.00")


async def _deliver(
    client: httpx.AsyncClient,
    csrf: str,
    po_id: str,
    item_id: str,
    *,
    quantity: str,
    batch_number: str,
    refused: str = "0",
    reason: str | None = None,
    bonus: str = "0",
    key: str | None = None,
    invoice: str | None = None,
) -> httpx.Response:
    line: dict[str, object] = {
        "purchase_item_id": item_id,
        "batch_number": batch_number,
        "expiry_date": FUTURE,
        "quantity": quantity,
        "refused_quantity": refused,
        "bonus_quantity": bonus,
    }
    if reason is not None:
        line["refusal_reason"] = reason
    body: dict[str, object] = {"receipts": [line]}
    if invoice is not None:
        body["supplier_invoice_number"] = invoice
        body["supplier_invoice_date"] = FUTURE
    headers = {"X-CSRF-Token": csrf}
    if key is not None:
        headers["Idempotency-Key"] = key
    return await client.post(
        f"/api/v1/purchases/orders/{po_id}/receive", headers=headers, json=body
    )


async def _post_body(
    client: httpx.AsyncClient, csrf: str, po_id: str, body: dict[str, object], key: str
) -> httpx.Response:
    """Send one prepared goods-in body under a key, so a retry resends the SAME body."""
    return await client.post(
        f"/api/v1/purchases/orders/{po_id}/receive",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": key},
        json=body,
    )


async def test_order_to_partial_receipt_to_the_supplier_ledger(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    client, csrf = admin
    po_id, item_id, medication_id, _barcode = await _approved_po(
        client, csrf, db_session, branch.id, qty=ORDERED_BOXES, unit_cost=BOX_COST
    )

    # DELIVERY 1: four boxes accepted, one free, one refused as damaged. The supplier's
    # invoice covers the four that were paid for. It carries a key, so the retry below is
    # a retry of THIS delivery and not a second one that happens to look like it.
    delivery_key = f"ops09-d1-{uuid.uuid4().hex}"
    first_body: dict[str, object] = {
        "receipts": [
            {
                "purchase_item_id": item_id,
                "batch_number": f"O9-{uuid.uuid4().hex[:6]}",
                "expiry_date": FUTURE,
                "quantity": "4",
                "refused_quantity": "1",
                "refusal_reason": "تالف عند الاستلام",
                "bonus_quantity": "1",
            }
        ],
        "supplier_invoice_number": f"SUP-{uuid.uuid4().hex[:6]}",
        "supplier_invoice_date": FUTURE,
    }
    first = await _post_body(client, csrf, po_id, first_body, delivery_key)
    assert first.status_code == 200, first.text

    stock = await _stock(db_session, medication_id, branch.id)
    assert (
        stock == (Decimal(4) + Decimal(1)) * BOX_FACTOR
    ), f"the shelf holds {stock} tablets: expected 4 accepted + 1 bonus = 5 boxes"
    line = await _item(db_session, item_id)
    assert line["qty_received"] == Decimal(
        4
    ), f"the order says {line['qty_received']} received: the refused box is not received"
    assert line["bonus_quantity"] == Decimal(1), f"bonus on the line: {line['bonus_quantity']}"

    owed = await _payable(db_session, po_id)
    assert (
        owed == Decimal(4) * BOX_COST
    ), f"the payable is {owed}: expected 4 x 30.00 = 120.00 (bonus free, refusal not owed)"

    # A RETRY OF THE SAME DELIVERY, same key: no second batch, no second payable.
    retried = await _post_body(client, csrf, po_id, first_body, delivery_key)
    assert retried.status_code == 200, retried.text
    assert (
        await _stock(db_session, medication_id, branch.id) == stock
    ), "the retried receipt put more stock on the shelf"
    assert await _payable(db_session, po_id) == owed, "the retried receipt owed the supplier again"

    # THE FOUR ILLEGAL SHAPES, refused from outside the service.
    bad = {
        "refused without a reason": {"quantity": "1", "refused": "1", "reason": None},
        "reason without a refusal": {"quantity": "1", "refused": "0", "reason": "لا سبب"},
        "nothing accepted and nothing refused": {"quantity": "0", "refused": "0", "reason": None},
        "negative refusal": {"quantity": "1", "refused": "-1", "reason": "سالب"},
    }
    for label, kwargs in bad.items():
        response = await _deliver(
            client,
            csrf,
            po_id,
            item_id,
            batch_number=f"O9-BAD-{uuid.uuid4().hex[:6]}",
            **kwargs,  # type: ignore[arg-type]
        )
        assert response.status_code == 422, f"{label} was accepted: {response.text}"
    assert (
        await _stock(db_session, medication_id, branch.id) == stock
    ), "a refused shape wrote stock"
    assert await _payable(db_session, po_id) == owed, "a refused shape wrote a payable"

    # DELIVERY 2: the remaining five boxes, nothing refused.
    second = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="5",
        batch_number=f"O9-{uuid.uuid4().hex[:6]}",
        invoice=f"SUP-{uuid.uuid4().hex[:6]}",
    )
    assert second.status_code == 200, second.text

    final_stock = await _stock(db_session, medication_id, branch.id)
    assert (
        final_stock == (Decimal(4) + Decimal(1) + Decimal(5)) * BOX_FACTOR
    ), f"the shelf ends at {final_stock} tablets: expected 10 boxes = 300"
    line = await _item(db_session, item_id)
    assert line["qty_received"] == Decimal(
        9
    ), f"received reads {line['qty_received']}: 4 + 5, with the refused box still refused"

    final_owed = await _payable(db_session, po_id)
    assert (
        final_owed == Decimal(9) * BOX_COST
    ), f"the supplier is owed {final_owed}: expected 9 x 30.00 = 270.00"
    assert (
        final_owed == owed + Decimal(5) * BOX_COST
    ), "the two deliveries' payables do not add up to the order's"
