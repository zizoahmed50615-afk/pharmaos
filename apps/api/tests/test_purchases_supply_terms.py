"""A purchase line records what was actually supplied, and the two figures it produces.

WHY THIS FILE EXISTS. `purchase_items` carried `unit_cost` and `line_total` and nothing else
(20260711001200, widened by 20261204000200). Receiving converted `unit_cost` to the batch price
and booked the payable as `unit_cost x quantity`, so a distributor's "10 + 2" had two bad answers
and no good one:

  * book the debt on twelve units and overstate what is owed by two, or
  * lower the unit price by hand, which makes the line disagree with the approved price it was
    ordered against and corrupts the margin of every sale of that stock.

`bonus_quantity`, `discount_amount` and `freight_amount` (20261225000100) record the delivery, and
`services/purchase_cost_service.py` turns them into the two figures the product needs: the PAYABLE
(what is owed, which must equal the invoice) and the COST PER SELLABLE UNIT (what the stock cost,
which is the batch price). Each test below names the case that fails without the change:

  * a plain receipt is unchanged, so the change is additive and the ordinary delivery still books
    what it booked before;
  * "10 + 2" leaves the payable exactly where it was and drops the cost of each sellable unit,
    and the two free boxes are on the shelf rather than missing;
  * a discount and a freight charge move the payable and the cost in the right directions, and a
    percent is the same money as the amount it stands for;
  * the below-cost guard at the till reads the effective cost, so a line the list price would have
    refused as a loss sells, because it is not a loss;
  * a discount larger than the goods, a discount stated twice, and a reused receipt key with
    different terms are each refused, and the first two leave nothing behind.

Everything runs against a real database: the figures are arithmetic over a real receipt's real
rows, and a stub would prove nothing about them. The purchase side goes through the HTTP API
because that is the contract the receiving screen uses; the sale side calls the service directly,
which is how the below-cost guard is already tested.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    User,
)
from pharmaos_api.services import sales_service
from pharmaos_api.services.sales_service import SaleLine
from tests.test_purchases_po_m2 import (  # noqa: F401 - fixtures collected from here
    FUTURE,
    _create_po,
    _make_supplier,
    _post,
    admin,
    branch,
)
from tests.test_skeleton_sale import cashier  # noqa: F401 - fixture

pytestmark = pytest.mark.asyncio

# A box of three strips of ten tablets: one box is 30 sellable units, so a 30.00 box costs 1.00 a
# tablet at list price. Every figure below is derived from that, and the arithmetic is written out
# at each assertion rather than hidden in a helper.
BOX_FACTOR = Decimal("30")
BOX_COST = Decimal("30.00")
ORDERED_BOXES = Decimal("10")

# What the shelf charges for a strip (ten tablets). Above the effective cost of a "10 + 2"
# delivery (8.33) and below the list cost of a plain one (10.00), which is the whole point: the
# bonus is what makes this line profitable.
STRIP_PRICE = Decimal("9.00")


async def _unit_id(db_session: AsyncSession, name_ar: str) -> uuid.UUID:
    return (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES (:n) "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            ).bindparams(n=name_ar)
        )
    ).scalar_one()


async def _make_box(
    db_session: AsyncSession, *, strip_price: Decimal = STRIP_PRICE
) -> tuple[str, str, str]:
    """A medication sold by the strip inside a box of three strips of ten tablets.

    Returns (medication_id, box_packaging_id, strip_barcode). The box is the level a distributor
    quotes, so it is the level the purchase line is written at, and `smallest_unit_factor` for it
    is 3 x 10 = 30 tablets.
    """
    box_unit = await _unit_id(db_session, "علبة")
    strip_unit = await _unit_id(db_session, "شريط")
    tablet_unit = await _unit_id(db_session, "قرص")

    med = Medication(trade_name=f"SUP {uuid.uuid4().hex[:6]}", trade_name_ar="دواء توريد")
    db_session.add(med)
    await db_session.flush()

    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=box_unit,
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal("90.00"),
        is_default_sale=True,
    )
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=strip_unit,
        name_ar="شريط",
        qty_in_parent=Decimal("3"),
        selling_price=strip_price,
    )
    db_session.add_all(
        [
            box,
            strip,
            MedicationPackaging(
                medication_id=med.id,
                level=3,
                unit_id=tablet_unit,
                name_ar="قرص",
                qty_in_parent=Decimal("10"),
                selling_price=Decimal("1.00"),
            ),
        ]
    )
    await db_session.flush()

    barcode = f"623{uuid.uuid4().int % 10**10:010d}"
    db_session.add(
        MedicationBarcode(
            medication_id=med.id, packaging_id=strip.id, barcode=barcode, is_primary=True
        )
    )
    await db_session.commit()
    return str(med.id), str(box.id), barcode


async def _approved_po(
    client: httpx.AsyncClient,
    csrf: str,
    db_session: AsyncSession,
    branch_id: uuid.UUID,
    *,
    qty: Decimal = ORDERED_BOXES,
    unit_cost: Decimal = BOX_COST,
) -> tuple[str, str, str, str]:
    """One box line, ordered and approved. Returns (po_id, item_id, medication_id, barcode)."""
    medication_id, packaging_id, barcode = await _make_box(db_session)
    supplier_id = await _make_supplier(client, csrf)
    created = await _create_po(
        client,
        csrf,
        branch_id=str(branch_id),
        supplier_id=supplier_id,
        lines=[
            {
                "medication_id": medication_id,
                "packaging_id": packaging_id,
                "qty_ordered": str(qty),
                "unit_cost": str(unit_cost),
            }
        ],
    )
    assert created.status_code == 200, created.text
    po = created.json()["data"]
    po_id = po["id"]
    item_id = po["items"][0]["id"]
    await _post(client, csrf, f"/api/v1/purchases/orders/{po_id}/submit")
    approved = await _post(client, csrf, f"/api/v1/purchases/orders/{po_id}/approve")
    assert approved.json()["data"]["status"] == "approved", approved.text
    return po_id, item_id, medication_id, barcode


async def _receive(
    client: httpx.AsyncClient,
    csrf: str,
    po_id: str,
    item_id: str,
    *,
    quantity: Decimal,
    batch_number: str = "SUP-1",
    key: str | None = None,
    **terms: str,
) -> httpx.Response:
    headers = {"X-CSRF-Token": csrf}
    if key is not None:
        headers["Idempotency-Key"] = key
    line = {
        "purchase_item_id": item_id,
        "batch_number": batch_number,
        "expiry_date": FUTURE,
        "quantity": str(quantity),
    }
    line.update(terms)
    return await client.post(
        f"/api/v1/purchases/orders/{po_id}/receive", headers=headers, json={"receipts": [line]}
    )


async def _batch(
    db_session: AsyncSession, medication_id: str, branch_id: uuid.UUID
) -> dict[str, Decimal]:
    row = (
        await db_session.execute(
            text(
                "SELECT quantity, purchase_price FROM medication_batches"
                " WHERE medication_id = CAST(:m AS uuid)"
                " AND branch_id = CAST(:b AS uuid) AND NOT is_deleted"
                " ORDER BY received_at DESC, id LIMIT 1"
            ).bindparams(m=medication_id, b=branch_id)
        )
    ).one()
    return {"quantity": row[0], "purchase_price": row[1]}


async def _batch_count(db_session: AsyncSession, medication_id: str, branch_id: uuid.UUID) -> int:
    return (
        await db_session.execute(
            text(
                "SELECT count(*) FROM medication_batches"
                " WHERE medication_id = CAST(:m AS uuid)"
                " AND branch_id = CAST(:b AS uuid) AND NOT is_deleted"
            ).bindparams(m=medication_id, b=branch_id)
        )
    ).scalar_one()


async def _payable(db_session: AsyncSession, po_id: str) -> Decimal:
    """What this order added to what the pharmacy owes the supplier."""
    total = (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE purchase_order_id = CAST(:po AS uuid) AND entry_type = 'purchase_invoice'"
                " AND NOT is_deleted"
            ).bindparams(po=po_id)
        )
    ).scalar_one()
    return Decimal(total)


async def _terms(db_session: AsyncSession, item_id: str) -> dict[str, Decimal]:
    row = (
        await db_session.execute(
            text(
                "SELECT qty_received, bonus_quantity, discount_amount, freight_amount"
                " FROM purchase_items WHERE id = CAST(:i AS uuid)"
            ).bindparams(i=item_id)
        )
    ).one()
    return {
        "qty_received": row[0],
        "bonus_quantity": row[1],
        "discount_amount": row[2],
        "freight_amount": row[3],
    }


# ------------------------------ a plain delivery ------------------------------


async def test_a_plain_receipt_costs_the_list_price_per_sellable_unit(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """No terms at all: the cost per unit is still unit_cost / factor, and nothing moves.

    This is the additive case. A patch that quietly changed what an ordinary delivery books would
    rewrite every cost figure already in a pharmacy's reports, so it is asserted first.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _receive(client, csrf, po_id, item_id, quantity=ORDERED_BOXES)
    assert received.status_code == 200, received.text
    line = received.json()["data"]["items"][0]
    assert Decimal(line["bonus_quantity"]) == Decimal("0")
    assert Decimal(line["discount_amount"]) == Decimal("0.00")
    assert Decimal(line["freight_amount"]) == Decimal("0.00")

    batch = await _batch(db_session, medication_id, branch.id)
    assert batch["quantity"] == ORDERED_BOXES * BOX_FACTOR  # 300 tablets
    assert batch["purchase_price"] == Decimal("1.0000")  # 30.00 / 30
    assert await _payable(db_session, po_id) == Decimal("300.00")

    terms = await _terms(db_session, item_id)
    assert terms["qty_received"] == ORDERED_BOXES
    assert terms["bonus_quantity"] == Decimal("0.000")


# ------------------------------ the "10 + 2" delivery ------------------------------


async def test_ten_plus_two_keeps_the_payable_and_lowers_the_cost_of_a_unit(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """The case the whole change exists for.

    Ten boxes are paid for and twelve arrive. What is owed is ten boxes' price, exactly what the
    distributor will invoice; what each of the twelve boxes on the shelf cost is that money divided
    by twelve. Without this, either the payable says 360.00 (a debt that was never invoiced) or
    somebody types 25.00 as the box price and the line no longer agrees with the approved price.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _receive(
        client, csrf, po_id, item_id, quantity=ORDERED_BOXES, bonus_quantity="2"
    )
    assert received.status_code == 200, received.text

    # THE PAYABLE IS UNCHANGED: ten boxes at 30.00, the free two are not a debt.
    assert await _payable(db_session, po_id) == Decimal("300.00")

    # AND ALL TWELVE BOXES ARE STOCK, at the cost that money bought.
    batch = await _batch(db_session, medication_id, branch.id)
    assert batch["quantity"] == Decimal("12") * BOX_FACTOR  # 360 tablets on the shelf
    assert batch["purchase_price"] == Decimal("0.8333")  # 300.00 / 360

    # The stock value written equals the money owed, to within the price column's four decimals.
    written_value = batch["quantity"] * batch["purchase_price"]
    assert abs(written_value - Decimal("300.00")) < Decimal("0.01") * batch["quantity"]

    terms = await _terms(db_session, item_id)
    # qty_received counts PAID units only, so the cap against qty_ordered still means what it
    # says: a bonus cannot be used to receive more than was ordered.
    assert terms["qty_received"] == ORDERED_BOXES
    assert terms["bonus_quantity"] == Decimal("2.000")


# ------------------------------ discount and freight ------------------------------


async def test_a_discount_and_a_freight_charge_move_the_payable_and_the_unit_cost(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """Both money terms on one line, in the directions they belong.

    A discount is money off the invoice and lowers the cost of each unit; freight is money the
    distributor charged to get the goods here, so it is owed and it is part of what the stock cost.
    A delivery that ignores either one books a payable that is not the invoice, or a cost that is
    not the cost of the goods on the shelf.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _receive(
        client,
        csrf,
        po_id,
        item_id,
        quantity=ORDERED_BOXES,
        discount_amount="25.00",
        freight_amount="15.00",
    )
    assert received.status_code == 200, received.text

    # 10 x 30.00 - 25.00 + 15.00 = 290.00 owed, and 290.00 / 300 tablets = 0.9667 each.
    assert await _payable(db_session, po_id) == Decimal("290.00")
    batch = await _batch(db_session, medication_id, branch.id)
    assert batch["quantity"] == ORDERED_BOXES * BOX_FACTOR
    assert batch["purchase_price"] == Decimal("0.9667")

    terms = await _terms(db_session, item_id)
    assert terms["discount_amount"] == Decimal("25.00")
    assert terms["freight_amount"] == Decimal("15.00")


async def test_all_three_terms_on_one_delivery_still_reconcile_to_the_payable(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """Bonus, discount and freight together, which is where a term gets applied twice or dropped.

    The two halves are each proven above: ten-plus-two keeps the payable and lowers the unit
    cost, and a discount with freight moves both. The combination is not the sum of the halves -
    it is where a discount is taken off the payable but not off the unit cost, or freight is added
    to the unit cost but not to the payable, and either one produces a shelf value that disagrees
    with the money owed
    while every individual number still looks plausible. So the assertion is the one a reader cannot
    make by looking: the value written to the shelf equals the payable, to within a piastre per
    sellable unit.

    10 boxes at 30.00 = 300.00 gross, - 25.00 discount, + 15.00 freight = 290.00 owed. Twelve boxes
    arrive (two free), which is 360 tablets, so each tablet costs 290.00 / 360 = 0.8056.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _receive(
        client,
        csrf,
        po_id,
        item_id,
        quantity=ORDERED_BOXES,
        bonus_quantity="2",
        discount_amount="25.00",
        freight_amount="15.00",
    )
    assert received.status_code == 200, received.text

    payable = await _payable(db_session, po_id)
    assert payable == Decimal("290.00")

    batch = await _batch(db_session, medication_id, branch.id)
    assert batch["quantity"] == (ORDERED_BOXES + 2) * BOX_FACTOR  # twelve boxes, 360 tablets
    assert batch["purchase_price"] == Decimal("0.8056")

    # THE RECONCILIATION, and the one number in this test that a reader cannot check by eye.
    written_value = batch["quantity"] * batch["purchase_price"]
    assert abs(written_value - payable) < Decimal("0.01") * batch["quantity"]

    terms = await _terms(db_session, item_id)
    assert terms["qty_received"] == ORDERED_BOXES  # paid units only; the bonus is not a debt
    assert terms["bonus_quantity"] == Decimal("2.000")
    assert terms["discount_amount"] == Decimal("25.00")
    assert terms["freight_amount"] == Decimal("15.00")


async def test_a_percent_discount_is_the_same_money_as_the_amount_it_stands_for(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """A supplier quotes "10% on the line"; the payable needs the money.

    Ten percent of 300.00 is 30.00, so this delivery books exactly what the same delivery would
    book with `discount_amount: "30.00"`: the percent is how the term was stated, the money is what
    the ledger and the cost basis use, and only the money is stored.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    received = await _receive(
        client, csrf, po_id, item_id, quantity=ORDERED_BOXES, discount_percent="10"
    )
    assert received.status_code == 200, received.text

    assert await _payable(db_session, po_id) == Decimal("270.00")  # 300.00 - 30.00
    batch = await _batch(db_session, medication_id, branch.id)
    assert batch["purchase_price"] == Decimal("0.9000")  # 270.00 / 300

    terms = await _terms(db_session, item_id)
    assert terms["discount_amount"] == Decimal("30.00")


# ------------------------------ what is refused ------------------------------


async def test_a_discount_larger_than_the_line_is_refused_and_writes_nothing(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """A discount bigger than the goods is a negative price, not a discount.

    Left through, the payable would go DOWN for stock that arrived and the supplier would owe the
    pharmacy for the delivery. The refusal has to be before anything is written: a batch that
    exists after a refused receipt is stock nobody was invoiced for.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)
    before = await _batch_count(db_session, medication_id, branch.id)

    refused = await _receive(
        client, csrf, po_id, item_id, quantity=ORDERED_BOXES, discount_amount="400.00"
    )
    assert refused.status_code == 422, refused.text
    assert "larger than the line" in refused.text

    assert await _batch_count(db_session, medication_id, branch.id) == before
    assert await _payable(db_session, po_id) == Decimal("0")


async def test_a_discount_stated_as_an_amount_and_a_percent_is_refused(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """Two statements of one discount is a request whose author disagreed with themselves.

    Accepting one and ignoring the other would book a payable the operator cannot predict from what
    they sent, which is exactly how a discount ends up entered twice on the invoice.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)
    before = await _batch_count(db_session, medication_id, branch.id)

    refused = await _receive(
        client,
        csrf,
        po_id,
        item_id,
        quantity=ORDERED_BOXES,
        discount_amount="25.00",
        discount_percent="10",
    )
    assert refused.status_code == 422, refused.text
    assert "not both" in refused.text
    assert await _batch_count(db_session, medication_id, branch.id) == before


async def test_a_reused_key_with_different_terms_is_a_conflict(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """The receipt key remembers the TERMS, not only the quantities.

    If the payload digest ignored the bonus, a corrected receipt sent with the same key would be
    answered as a no-op with the order as it stands: the caller sees success, the two free boxes
    are never recorded, and no row anywhere says the request was dropped. That silence is the
    defect the quantity field was added to close, and it applies to money the same way.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)
    key = f"sup-{uuid.uuid4().hex}"

    first = await _receive(
        client, csrf, po_id, item_id, quantity=ORDERED_BOXES, key=key, bonus_quantity="2"
    )
    assert first.status_code == 200, first.text
    assert await _payable(db_session, po_id) == Decimal("300.00")

    second = await _receive(
        client, csrf, po_id, item_id, quantity=ORDERED_BOXES, key=key, bonus_quantity="0"
    )
    assert second.status_code == 409, second.text
    # Nothing was received by the second request: one batch, the first one's terms.
    assert await _batch_count(db_session, medication_id, branch.id) == 1
    assert (await _terms(db_session, item_id))["bonus_quantity"] == Decimal("2.000")


# ------------------------------ one line, two deliveries ------------------------------


async def test_a_line_received_twice_accumulates_its_terms(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
):
    """One order line can arrive in two deliveries at different terms, each with its own invoice.

    The line therefore keeps the running actuals, the way qty_received does, and each delivery's
    batch carries the cost of the units in it: the first delivery's cost is not rewritten by the
    second, which is the same rule the sale's COGS snapshot follows.
    """
    client, csrf = admin
    po_id, item_id, medication_id, _ = await _approved_po(client, csrf, db_session, branch.id)

    first = await _receive(
        client,
        csrf,
        po_id,
        item_id,
        quantity=Decimal("5"),
        batch_number="SUP-A",
        bonus_quantity="1",
    )
    assert first.status_code == 200, first.text
    second = await _receive(
        client,
        csrf,
        po_id,
        item_id,
        quantity=Decimal("5"),
        batch_number="SUP-B",
        bonus_quantity="1",
        discount_amount="10.00",
    )
    assert second.status_code == 200, second.text

    terms = await _terms(db_session, item_id)
    assert terms["qty_received"] == ORDERED_BOXES  # paid units only
    assert terms["bonus_quantity"] == Decimal("2.000")
    assert terms["discount_amount"] == Decimal("10.00")
    # 150.00 + (150.00 - 10.00) = 290.00: the two deliveries' invoices, added.
    assert await _payable(db_session, po_id) == Decimal("290.00")

    # Each batch carries its own delivery's cost: 150/180 and 140/180 per tablet.
    prices = (
        (
            await db_session.execute(
                text(
                    "SELECT purchase_price FROM medication_batches"
                    " WHERE medication_id = CAST(:m AS uuid) AND branch_id = CAST(:b AS uuid)"
                    " AND batch_number LIKE 'SUP-%'"
                    " ORDER BY batch_number"
                ).bindparams(m=medication_id, b=branch.id)
            )
        )
        .scalars()
        .all()
    )
    assert prices == [Decimal("0.8333"), Decimal("0.7778")]


# ------------------------------ the guard at the till ------------------------------


async def test_the_below_cost_guard_reads_the_effective_cost_not_the_list_price(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from tests.test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
):
    """A bonus is what makes a thin line sellable, and the till has to see that.

    The strip is priced at 9.00. At the LIST cost of this delivery a strip carries 10.00 of stock,
    so the sale is a 1.00 loss and the till refuses it until a cashier acknowledges the loss. At
    the EFFECTIVE cost of a "10 + 2" delivery it carries 8.33, so the same sale is a profit and
    nothing is refused. If the guard read the list price, this sale would be blocked, and the
    pharmacy would be told its profitable line is a loss on every strip it sells.
    """
    from tests.drawer_support import open_drawer

    client, csrf = admin
    po_id, item_id, medication_id, barcode = await _approved_po(client, csrf, db_session, branch.id)
    received = await _receive(
        client, csrf, po_id, item_id, quantity=ORDERED_BOXES, bonus_quantity="2"
    )
    assert received.status_code == 200, received.text

    # The shelf, the guard and this test all read the same batch price.
    batch = await _batch(db_session, medication_id, branch.id)
    assert batch["purchase_price"] == Decimal("0.8333")
    await open_drawer(db_session, cashier, branch.id)

    # No acknowledgement flag: if the guard compared against the list price this raises
    # SALE_BELOW_COST_ACK_REQUIRED and the test fails here.
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(barcode=barcode, quantity=Decimal("1"))],
        cashier=cashier,
    )
    await db_session.commit()
    assert invoice.total == STRIP_PRICE

    # And the sale froze the effective cost into its COGS snapshot: 10 tablets at 0.8333.
    item = (
        await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id))
    ).scalar_one()
    assert item.unit_cost == Decimal("0.8333")
    assert item.qty_smallest == Decimal("10.000")


async def test_the_below_cost_guard_still_refuses_when_freight_makes_the_line_a_loss(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
    cashier: User,  # noqa: F811 - parameter shadows the pytest fixture cashier (from tests.test_skeleton_sale); the import is how pytest gets it, the name here is how the test asks for it
):
    """The other direction, so the guard is not simply switched off.

    A plain delivery priced at 9.00 a strip costs 10.00 of stock per strip: still a loss, still
    refused. Freight is the sharper case, because it is money that must reach the cost: 10 boxes
    with 100.00 of delivery on them cost 1.0000 a tablet, so the same 9.00 strip is refused. If
    freight were dropped from the cost basis this test fails, which is what stops the bonus test
    from passing for the wrong reason.
    """
    from tests.drawer_support import open_drawer

    client, csrf = admin
    po_id, item_id, medication_id, barcode = await _approved_po(client, csrf, db_session, branch.id)
    received = await _receive(
        client, csrf, po_id, item_id, quantity=ORDERED_BOXES, freight_amount="100.00"
    )
    assert received.status_code == 200, received.text

    # 300.00 of goods + 100.00 of delivery = 400.00 over 300 tablets = 1.3333 each, so a strip
    # (ten tablets) carries 13.33 and a 9.00 sale is a loss.
    batch = await _batch(db_session, medication_id, branch.id)
    assert batch["purchase_price"] == Decimal("1.3333")
    await open_drawer(db_session, cashier, branch.id)

    with pytest.raises(ApiError) as raised:
        await sales_service.create_sale(
            db_session,
            branch_id=branch.id,
            lines=[SaleLine(barcode=barcode, quantity=Decimal("1"))],
            cashier=cashier,
        )
    assert raised.value.code == ErrorCode.SALE_BELOW_COST_ACK_REQUIRED
    await db_session.rollback()
