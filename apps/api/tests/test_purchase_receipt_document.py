"""A delivery is a document with its own number, not a set of figures accumulated on a line.

WHY THIS FILE EXISTS. A goods-in used to write N batches, update N purchase lines and post one
payable, and the only row keyed to the request was `purchase_receipt_keys` (20261208000200). So a
delivery had no number of its own, no delivery-note reference, no rejected quantity and nowhere to
record what the driver refused - a gap 20261225000100 named in its own header and deliberately left
for its own change.

What that costs, in the four shapes the change exists for:

  * a pharmacy argues with a distributor about a delivery, and there was nothing that IS the
    delivery: the order is a total, the ledger is a total, the batches are lots;
  * a refusal had two wrong answers - receive it anyway (stock that is not on the shelf, and a
    payable for it) or receive it and adjust afterwards (a delivery that arrived complete and was
    then corrected, which nobody can unpick later);
  * the supply terms accumulated on the purchase line, which is exact within one delivery and a
    BLEND across several;
  * a receipt number is what a pharmacist writes on the paper the driver hands over.

Each test below names the case that fails without the change:

  * two deliveries of one line are two receipts with their own numbers and their own terms, and the
    purchase line's totals are their sum;
  * a refused quantity is on the receipt and nowhere in stock, in qty_received or in the payable;
  * the batch holds what was accepted plus the bonus, never what was ordered;
  * the cost of a sellable unit is right for each delivery taken alone, and the blend the line
    carries is neither of them - which is why the terms belong on the receipt;
  * a refusal with no reason is refused whole, and leaves nothing behind;
  * a delivery where everything was refused is still a document, with no batch and no debt;
  * the database refuses a purchase line whose totals are not the sum of its receipts, and a
    receipt line edited after it was written - the identity is not a convention the service keeps.

Everything runs against a real database through the HTTP API, because the receiving screen is the
contract and because the guard this patch had to satisfy (forbid_financial_update, and the deferred
constraint trigger beside it) is only ever found by running.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.timeutil import pharmacy_today
from tests.test_purchases_po_m2 import (  # noqa: F401 - fixtures collected from here
    FUTURE,
    admin,
    branch,
)
from tests.test_purchases_supply_terms import BOX_FACTOR, ORDERED_BOXES, _approved_po

pytestmark = pytest.mark.asyncio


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
    delivery_note_ref: str | None = None,
    supplier_invoice: tuple[str, str] | None = None,
    received_on: str | None = None,
    **terms: str,
) -> httpx.Response:
    """One goods-in: one line, with the delivery's own facts (20261226000100)."""
    line: dict[str, object] = {
        "purchase_item_id": item_id,
        "batch_number": batch_number,
        "expiry_date": FUTURE,
        "quantity": quantity,
        "refused_quantity": refused,
    }
    if reason is not None:
        line["refusal_reason"] = reason
    line.update(terms)
    body: dict[str, object] = {"receipts": [line]}
    if delivery_note_ref is not None:
        body["delivery_note_ref"] = delivery_note_ref
    if received_on is not None:
        body["received_on"] = received_on
    if supplier_invoice is not None:
        body["supplier_invoice_number"] = supplier_invoice[0]
        body["supplier_invoice_date"] = supplier_invoice[1]
    return await client.post(
        f"/api/v1/purchases/orders/{po_id}/receive",
        headers={"X-CSRF-Token": csrf},
        json=body,
    )


async def _receipts(client: httpx.AsyncClient, po_id: str) -> list[dict[str, object]]:
    """The deliveries recorded against an order, read back through the API."""
    response = await client.get(f"/api/v1/purchases/orders/{po_id}/receipts")
    assert response.status_code == 200, response.text
    return response.json()["data"]["receipts"]


async def _item(db_session: AsyncSession, item_id: str) -> dict[str, Decimal]:
    row = (
        await db_session.execute(
            text(
                "SELECT qty_received, qty_ordered, bonus_quantity, discount_amount, freight_amount"
                " FROM purchase_items WHERE id = CAST(:i AS uuid)"
            ).bindparams(i=item_id)
        )
    ).one()
    return {
        "qty_received": row[0],
        "qty_ordered": row[1],
        "bonus_quantity": row[2],
        "discount_amount": row[3],
        "freight_amount": row[4],
    }


async def _stock(db_session: AsyncSession, medication_id: str, branch_id: uuid.UUID) -> Decimal:
    """Every sellable unit of this product in this branch, across every lot."""
    return (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(quantity), 0) FROM medication_batches"
                " WHERE medication_id = CAST(:m AS uuid) AND branch_id = CAST(:b AS uuid)"
                " AND NOT is_deleted"
            ).bindparams(m=medication_id, b=branch_id)
        )
    ).scalar_one()


async def _payable(db_session: AsyncSession, po_id: str) -> Decimal:
    return Decimal(
        (
            await db_session.execute(
                text(
                    "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                    " WHERE purchase_order_id = CAST(:po AS uuid)"
                    " AND entry_type = 'purchase_invoice' AND NOT is_deleted"
                ).bindparams(po=po_id)
            )
        ).scalar_one()
    )


async def test_two_deliveries_are_two_receipts_whose_terms_add_up(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """One line, two deliveries, two different sets of terms.

    Before this, the second delivery's discount and freight were added to the first's on the
    purchase line, and nothing said which delivery carried which. Now each delivery is a document
    with its own number, its own note and its own money, and the line's totals are their sum - which
    is the identity the whole change exists for.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    first = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="6",
        batch_number="RCP-A",
        bonus_quantity="1",
        delivery_note_ref="DN-88121",
    )
    assert first.status_code == 200, first.text
    first_receipt = first.json()["data"]["receipt"]
    assert first_receipt["delivery_note_ref"] == "DN-88121"
    assert Decimal(first_receipt["payable_amount"]) == Decimal("180.00")  # 6 x 30.00

    second = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="4",
        batch_number="RCP-B",
        discount_amount="30",
        freight_amount="10",
        delivery_note_ref="DN-88122",
    )
    assert second.status_code == 200, second.text
    second_receipt = second.json()["data"]["receipt"]
    assert Decimal(second_receipt["payable_amount"]) == Decimal("100.00")  # 120 - 30 + 10

    # TWO DOCUMENTS, each with its own number, sequential within the branch and the day.
    assert first_receipt["receipt_number"] != second_receipt["receipt_number"]
    assert first_receipt["receipt_number"].startswith("RCP-")
    assert second_receipt["receipt_number"] > first_receipt["receipt_number"]

    # AND THE LINE IS THEIR SUM, not a figure somebody typed.
    item = await _item(db_session, item_id)
    assert item["qty_received"] == Decimal("10.000")
    assert item["bonus_quantity"] == Decimal("1.000")
    assert item["discount_amount"] == Decimal("30.00")
    assert item["freight_amount"] == Decimal("10.00")
    assert await _payable(db_session, po_id) == Decimal("280.00")  # 180 + 100

    # The read a pharmacist opens when the distributor's statement disagrees.
    receipts = await _receipts(client, po_id)
    assert [r["receipt_number"] for r in receipts] == [
        first_receipt["receipt_number"],
        second_receipt["receipt_number"],
    ]
    total = Decimal(receipts[0]["payable_amount"]) + Decimal(receipts[1]["payable_amount"])
    assert total == await _payable(db_session, po_id)


async def test_a_refused_quantity_is_on_the_receipt_and_nowhere_in_stock(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """Ten boxes ordered, eight accepted, two refused, one free.

    The two refused boxes are not stock, not received and not owed. The batch holds nine boxes
    (eight paid plus the free one), which is what the shelf has, and the receipt says two were
    refused and why - the fact the old path had nowhere to put.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="8",
        batch_number="RCP-REFUSED",
        refused="2",
        reason="cartons crushed in transit",
        bonus_quantity="1",
    )
    assert received.status_code == 200, received.text
    line = received.json()["data"]["receipt"]["lines"][0]
    assert Decimal(line["accepted_quantity"]) == Decimal("8.000")
    assert Decimal(line["refused_quantity"]) == Decimal("2.000")
    assert line["refusal_reason"] == "cartons crushed in transit"

    # THE BATCH IS WHAT THE SHELF HAS: accepted plus the free box, never what was ordered.
    assert await _stock(db_session, medication_id, branch.id) == Decimal("270.000")  # 9 x 30
    item = await _item(db_session, item_id)
    assert item["qty_received"] == Decimal("8.000")  # accepted only
    assert item["qty_ordered"] == ORDERED_BOXES  # untouched: a refusal is not a correction
    # AND THE DEBT IS THE EIGHT THAT ARRIVED, not the ten that were ordered.
    assert await _payable(db_session, po_id) == Decimal("240.00")


async def test_a_delivery_where_everything_was_refused_is_still_a_document(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """The driver turned up and took it all back.

    That is a delivery, and it is the one a pharmacy most needs a record of. It writes a receipt
    with nothing accepted and the reason, no batch, no movement and no debt - and it does not
    advance the order, because the goods are still owed.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="0",
        batch_number="RCP-NOTHING",
        refused="10",
        reason="wrong product entirely",
    )
    assert received.status_code == 200, received.text
    receipt = received.json()["data"]["receipt"]
    assert Decimal(receipt["payable_amount"]) == Decimal("0.00")
    line = receipt["lines"][0]
    assert Decimal(line["accepted_quantity"]) == Decimal("0.000")
    assert Decimal(line["refused_quantity"]) == Decimal("10.000")
    assert line["pack_factor"] is None  # nothing to convert

    assert await _stock(db_session, medication_id, branch.id) == Decimal("0.000")
    item = await _item(db_session, item_id)
    assert item["qty_received"] == Decimal("0.000")
    assert await _payable(db_session, po_id) == Decimal("0.00")
    assert received.json()["data"]["status"] == "approved"  # nothing arrived, so nothing advanced


async def test_a_refusal_without_a_reason_is_refused_and_nothing_is_written(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """A refusal nobody can explain is a number the pharmacy cannot answer with.

    The whole goods-in is refused - no batch, no receipt, no line moved - because a receipt that
    booked half a delivery is worse than one that booked none.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    refused = await _deliver(
        client, csrf, po_id, item_id, quantity="8", batch_number="RCP-NOREASON", refused="2"
    )
    assert refused.status_code == 422, refused.text
    assert "say why" in refused.text

    assert await _stock(db_session, medication_id, branch.id) == Decimal("0.000")
    item = await _item(db_session, item_id)
    assert item["qty_received"] == Decimal("0.000")
    assert item["qty_ordered"] == ORDERED_BOXES
    assert await _receipts(client, po_id) == []


# ------------------------------ what one delivery cost ------------------------------


async def test_the_cost_of_a_sellable_unit_is_right_for_each_delivery_alone(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """Two deliveries at two different costs per box, and the blend the line carries is neither.

    This is the arithmetic reason the terms belong on the receipt. Delivery one: six boxes plus one
    free, no discount - 180.00 for 210 tablets. Delivery two: four boxes, 30.00 off and 10.00 of
    freight - 100.00 for 120 tablets. Taken alone each is a real cost; averaged over the line the
    pharmacy gets 0.8484, a number no invoice ever stated.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    first = await _deliver(
        client, csrf, po_id, item_id, quantity="6", batch_number="COST-A", bonus_quantity="1"
    )
    assert first.status_code == 200, first.text
    first_line = first.json()["data"]["receipt"]["lines"][0]
    # 180.00 / (7 x 30) = 0.857142... -> 0.8571 at the column's four decimals.
    assert Decimal(first_line["cost_per_smallest_unit"]) == Decimal("0.8571")
    assert Decimal(first_line["payable_amount"]) == Decimal("180.00")
    assert Decimal(first_line["pack_factor"]) == BOX_FACTOR

    second = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="4",
        batch_number="COST-B",
        discount_amount="30",
        freight_amount="10",
    )
    assert second.status_code == 200, second.text
    second_line = second.json()["data"]["receipt"]["lines"][0]
    # 100.00 / (4 x 30) = 0.8333...
    assert Decimal(second_line["cost_per_smallest_unit"]) == Decimal("0.8333")
    assert Decimal(second_line["payable_amount"]) == Decimal("100.00")

    # Each batch carries its own delivery's cost, not a figure averaged over the line.
    prices = {
        row[0]
        for row in (
            await db_session.execute(
                text(
                    "SELECT purchase_price FROM medication_batches"
                    " WHERE medication_id = CAST(:m AS uuid) AND branch_id = CAST(:b AS uuid)"
                    " AND NOT is_deleted"
                ).bindparams(m=medication_id, b=branch.id)
            )
        ).all()
    }
    assert prices == {Decimal("0.8571"), Decimal("0.8333")}

    # And the blend the line's own totals would give is a third number, which is exactly why it
    # cannot be the cost of anything: 280.00 / (11 x 30) = 0.8485.
    item = await _item(db_session, item_id)
    blended = (
        Decimal("280.00") / ((item["qty_received"] + item["bonus_quantity"]) * BOX_FACTOR)
    ).quantize(Decimal("0.0001"))
    assert blended == Decimal("0.8485")
    assert blended not in prices


# ------------------------------ the identity is the database's ------------------------------


async def test_the_database_refuses_a_purchase_line_that_is_not_the_sum_of_its_receipts(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """qty_received edited by hand into a figure its receipts do not add up to.

    This is the one column forbid_financial_update lets move, so without the deferred constraint
    trigger a support fix, a partial restore or a script could invent received stock and nothing
    would notice. The commit is what refuses it, because the line and its receipt are written in
    one transaction and in either order.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _deliver(client, csrf, po_id, item_id, quantity="4", batch_number="IDENTITY")
    assert received.status_code == 200, received.text

    await db_session.execute(
        text(
            "UPDATE purchase_items SET qty_received = qty_received + 1"
            " WHERE id = CAST(:i AS uuid)"
        ).bindparams(i=item_id)
    )
    with pytest.raises(DBAPIError) as refusal:
        await db_session.commit()
    assert "sum of its receipts" in str(refusal.value)


async def test_a_receipt_line_cannot_be_edited_after_it_is_written(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """A delivery says what happened at the door, and what happened at the door does not change.

    The receipt runs the tree's own append-only guard, so a corrected refusal is a new document
    rather than an edit - the same rule invoices and payments follow.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="8",
        batch_number="APPEND",
        refused="2",
        reason="two cartons crushed",
    )
    assert received.status_code == 200, received.text
    line_id = received.json()["data"]["receipt"]["lines"][0]["id"]

    # The guard is a BEFORE UPDATE trigger, so the statement itself is what refuses it.
    with pytest.raises(DBAPIError) as refusal:
        await db_session.execute(
            text(
                "UPDATE purchase_receipt_lines SET refused_quantity = 0, refusal_reason = NULL"
                " WHERE id = CAST(:l AS uuid)"
            ).bindparams(l=line_id)
        )
    assert "append-only" in str(refusal.value)


async def test_a_receipt_dated_after_the_pharmacy_day_is_refused(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """Goods cannot arrive tomorrow.

    `received_on` is the pharmacy's day the goods arrived (20261226000100), and a document dated
    in the future is a document nobody can reconcile. An earlier day is accepted: goods that
    arrived last night and are being entered this morning are the ordinary case.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)
    tomorrow = (pharmacy_today() + dt.timedelta(days=1)).isoformat()

    refused = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="2",
        batch_number="FUTURE-DAY",
        received_on=tomorrow,
    )
    assert refused.status_code == 422, refused.text
    assert "has not happened" in refused.text

    yesterday = (pharmacy_today() - dt.timedelta(days=1)).isoformat()
    accepted = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="2",
        batch_number="YESTERDAY",
        received_on=yesterday,
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["receipt"]["received_on"] == yesterday


# --- 5.8: the distributor's own invoice on the ledger row ---------------------------------


async def test_the_payable_carries_the_distributors_invoice_number_and_date(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """THE STATEMENT QUOTES THEIR INVOICE, NOT OUR DELIVERY NOTE.

    The payable carried the pharmacy's own day and a note reading "PO PO-...", so a distributor's
    end-of-month statement - which lists their invoice numbers - could only be matched by amount and
    date. Two deliveries on one day were told apart by luck.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)
    number = f"INV-{uuid.uuid4().hex[:6].upper()}"
    delivered = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="4",
        batch_number="RCP-INV",
        supplier_invoice=(number, "2026-12-20"),
    )
    assert delivered.status_code == 200, delivered.text

    row = (
        await db_session.execute(
            text(
                "SELECT supplier_invoice_number, supplier_invoice_date FROM supplier_ledger_entries"
                " WHERE branch_id = :b AND entry_type = 'purchase_invoice'"
                " ORDER BY created_at DESC LIMIT 1"
            ).bindparams(b=branch.id)
        )
    ).one()
    assert row.supplier_invoice_number == number
    assert row.supplier_invoice_date.isoformat() == "2026-12-20"


# --- 5.9: the due date is recorded at issue, from the terms in force then -------------------


async def test_the_due_date_is_recorded_from_the_terms_and_does_not_move_later(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """A due date is agreed once. Changing the supplier's terms afterwards must not move it.

    `payment_terms` is free text ("30 يوم"), so nothing could turn it into a date - and a due date
    guessed at read time would be a debt the pharmacy does not owe on the day it says. So the terms
    are a NUMBER, and the date is computed from the day the debt belongs to and stored on the row.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)
    await db_session.execute(
        text(
            "UPDATE suppliers SET payment_terms_days = 30 WHERE id ="
            " (SELECT supplier_id FROM purchase_orders WHERE id = CAST(:po AS uuid))"
        ).bindparams(po=po_id)
    )
    await db_session.commit()

    delivered = await _deliver(
        client,
        csrf,
        po_id,
        item_id,
        quantity="2",
        batch_number="RCP-DUE",
        supplier_invoice=(f"INV-{uuid.uuid4().hex[:6].upper()}", "2026-12-20"),
    )
    assert delivered.status_code == 200, delivered.text

    row = (
        await db_session.execute(
            text(
                "SELECT due_date FROM supplier_ledger_entries"
                " WHERE branch_id = :b AND entry_type = 'purchase_invoice'"
                " ORDER BY created_at DESC LIMIT 1"
            ).bindparams(b=branch.id)
        )
    ).scalar_one()
    assert row is not None, "the debt was written with no due date although the terms were on file"
    assert row.isoformat() == "2027-01-19"  # 20 Dec + 30 days

    # The terms move; the agreed date does not.
    await db_session.execute(
        text(
            "UPDATE suppliers SET payment_terms_days = 60 WHERE id ="
            " (SELECT supplier_id FROM purchase_orders WHERE id = CAST(:po AS uuid))"
        ).bindparams(po=po_id)
    )
    await db_session.commit()
    still = (
        await db_session.execute(
            text(
                "SELECT due_date FROM supplier_ledger_entries"
                " WHERE branch_id = :b AND entry_type = 'purchase_invoice'"
                " ORDER BY created_at DESC LIMIT 1"
            ).bindparams(b=branch.id)
        )
    ).scalar_one()
    assert still.isoformat() == "2027-01-19"
