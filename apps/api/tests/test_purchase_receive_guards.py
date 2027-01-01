"""F-BIZ-002 — the goods-in guards: a key that remembers what it received, and a cap
the database enforces.

WHY THIS FILE EXISTS. `purchase_receipt_keys` (20261208000200) turns a second Receive
with the same key into a no-op answer, which closes the double-click. It does not close
the two cases that cost stock:

  1. A KEY THAT IS REUSED FOR A DIFFERENT RECEIPT. Same key, different quantities: the
     second request is answered with the order as it stands and the goods it named are
     never received. The caller sees success, the shelf never gets the stock, and there
     is no row anywhere saying the request was dropped. The other movements in this tree
     answer 409 in that case (services/idempotency.py); a goods-in answered as a no-op.

  2. A CAP THAT LIVES ONLY IN PYTHON. `purchase_service.receive` refuses a cumulative
     receipt past `qty_ordered` with a 422, and that is the only place the rule exists.
     Two tills receiving the same order at once both read `qty_received = 0`, both pass
     the check, and both write their own absolute value - so the batches double and the
     line still reads what one receipt wrote. A direct UPDATE has the same freedom.

So the guards are measured, not asserted in prose:

  * the same key with a different payload is refused with 409 and changes nothing -
    the receipt, the batch count and the stock position are all read after it;
  * a direct write past `qty_ordered` is refused by the database, not by the service;
  * two concurrent receives of one order, through the API, do not together exceed what
    was ordered, and the loser is told why.

A test that only shows the happy path has not tested this.
"""

import asyncio
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_purchases_po_m2 import (  # noqa: F401 - fixtures collected from here
    FUTURE,
    _create_po,
    _make_med,
    _make_supplier,
    _post,
    admin,
    branch,
)

ORDERED = Decimal("15")
SECOND_ORDERED = Decimal("4")


async def _approved_po(
    client: httpx.AsyncClient,
    csrf: str,
    db_session: AsyncSession,
    branch_id: uuid.UUID,
    *,
    lines: int = 1,
) -> tuple[str, list[str], list[str]]:
    """A PO with `lines` lines of one medication each, approved and open for receiving.

    Returns (po_id, purchase_item_ids, medication_ids).
    """
    supplier_id = await _make_supplier(client, csrf)
    meds: list[str] = []
    body: list[dict[str, str]] = []
    for index in range(lines):
        med, pkg = await _make_med(db_session)
        meds.append(med)
        body.append(
            {
                "medication_id": med,
                "packaging_id": pkg,
                "qty_ordered": str(ORDERED if index == 0 else SECOND_ORDERED),
                "unit_cost": "2.00",
            }
        )
    po = (
        await _create_po(
            client, csrf, branch_id=str(branch_id), supplier_id=supplier_id, lines=body
        )
    ).json()["data"]
    po_id = po["id"]
    item_ids = [item["id"] for item in po["items"]]
    await _post(client, csrf, f"/api/v1/purchases/orders/{po_id}/submit")
    approved = await _post(client, csrf, f"/api/v1/purchases/orders/{po_id}/approve")
    assert approved.json()["data"]["status"] == "approved", approved.text
    return po_id, item_ids, meds


async def _receive(
    client: httpx.AsyncClient,
    csrf: str,
    po_id: str,
    *,
    item_id: str,
    quantity: Decimal,
    batch_number: str = "B-1",
    key: str | None = None,
) -> httpx.Response:
    headers = {"X-CSRF-Token": csrf}
    if key is not None:
        headers["Idempotency-Key"] = key
    return await client.post(
        f"/api/v1/purchases/orders/{po_id}/receive",
        headers=headers,
        json={
            "receipts": [
                {
                    "purchase_item_id": item_id,
                    "batch_number": batch_number,
                    "expiry_date": FUTURE,
                    "quantity": str(quantity),
                }
            ]
        },
    )


async def _qty_received(db_session: AsyncSession, item_id: str) -> Decimal:
    return (
        await db_session.execute(
            text("SELECT qty_received FROM purchase_items WHERE id = :i"), {"i": item_id}
        )
    ).scalar_one()


async def _batch_count(db_session: AsyncSession, medication_id: str, branch_id: uuid.UUID) -> int:
    return (
        await db_session.execute(
            text(
                "SELECT count(*) FROM medication_batches "
                "WHERE medication_id = :m AND branch_id = :b AND NOT is_deleted"
            ),
            {"m": medication_id, "b": branch_id},
        )
    ).scalar_one()


async def _key_rows(db_session: AsyncSession, po_id: str) -> int:
    return (
        await db_session.execute(
            text("SELECT count(*) FROM purchase_receipt_keys WHERE purchase_order_id = :p"),
            {"p": po_id},
        )
    ).scalar_one()


# --------------------------------------------------------------------------- #
# A retry is still a retry: the same key with the same payload answers, once.
# --------------------------------------------------------------------------- #


async def test_a_retry_with_the_same_key_and_payload_stays_a_no_op(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    client, csrf = admin
    po_id, items, meds = await _approved_po(client, csrf, db_session, branch.id)
    key = f"recv-{uuid.uuid4().hex}"

    first = await _receive(client, csrf, po_id, item_id=items[0], quantity=Decimal("5"), key=key)
    assert first.status_code == 200, first.text

    retry = await _receive(client, csrf, po_id, item_id=items[0], quantity=Decimal("5"), key=key)
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"]["items"][0]["qty_received"] == "5.000"
    assert await _qty_received(db_session, items[0]) == Decimal("5.000")
    assert await _batch_count(db_session, meds[0], branch.id) == 1
    assert await _key_rows(db_session, po_id) == 1


# --------------------------------------------------------------------------- #
# The case that matters: the same key with a DIFFERENT payload.
# --------------------------------------------------------------------------- #


async def test_the_same_key_with_a_different_payload_is_refused_and_changes_nothing(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """A second receipt under a key that already received something else.

    This is the shape of a real double-receive: the operator corrects the quantities
    and presses Receive again, the screen replays the key it minted for the first
    attempt, and the corrected quantities must not be swallowed as a success.
    """
    client, csrf = admin
    po_id, items, meds = await _approved_po(client, csrf, db_session, branch.id)
    key = f"recv-{uuid.uuid4().hex}"

    first = await _receive(
        client, csrf, po_id, item_id=items[0], quantity=Decimal("5"), batch_number="B-1", key=key
    )
    assert first.status_code == 200, first.text

    # Same key, different payload: a different quantity AND a different batch.
    clash = await _receive(
        client, csrf, po_id, item_id=items[0], quantity=Decimal("7"), batch_number="B-2", key=key
    )
    assert clash.status_code == 409, clash.text
    assert clash.json()["error"]["code"] == "E-SYN-001"

    # The refusal left the receipt exactly as it was: nothing received twice, no batch
    # invented, no stock. Read the database, not only the response.
    assert await _qty_received(db_session, items[0]) == Decimal("5.000")
    assert await _batch_count(db_session, meds[0], branch.id) == 1
    assert await _key_rows(db_session, po_id) == 1


async def test_the_same_key_on_a_second_line_of_the_same_order_is_a_conflict(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """The key identifies ONE receipt, not one order.

    A key reused for a different line of the same PO is the same mistake in a different
    place, and the comparison is over the whole payload, so it is refused the same way.
    """
    client, csrf = admin
    po_id, items, meds = await _approved_po(client, csrf, db_session, branch.id, lines=2)
    key = f"recv-{uuid.uuid4().hex}"

    first = await _receive(client, csrf, po_id, item_id=items[0], quantity=Decimal("5"), key=key)
    assert first.status_code == 200, first.text

    clash = await _receive(client, csrf, po_id, item_id=items[1], quantity=SECOND_ORDERED, key=key)
    assert clash.status_code == 409, clash.text
    assert clash.json()["error"]["code"] == "E-SYN-001"
    assert await _qty_received(db_session, items[0]) == Decimal("5.000")
    assert await _qty_received(db_session, items[1]) == Decimal("0.000")
    assert await _batch_count(db_session, meds[0], branch.id) == 1
    assert await _batch_count(db_session, meds[1], branch.id) == 0


# --------------------------------------------------------------------------- #
# The cap is the database's, not only the service's.
# --------------------------------------------------------------------------- #


async def test_a_direct_write_cannot_receive_more_than_was_ordered(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """No service, no guard: the constraint is what refuses this.

    A support fix in SQL, a partial restore or a hand-run script never passes through
    `purchase_service.receive`, and the rule has to hold there too.
    """
    client, csrf = admin
    po_id, items, _ = await _approved_po(client, csrf, db_session, branch.id)

    with pytest.raises(DBAPIError) as caught:
        await db_session.execute(
            text("UPDATE purchase_items SET qty_received = qty_ordered + 1 WHERE id = :i"),
            {"i": items[0]},
        )
        await db_session.commit()
    assert "chk_po_item_qty" in str(caught.value), caught.value
    await db_session.rollback()
    assert await _qty_received(db_session, items[0]) == Decimal("0.000")


# --------------------------------------------------------------------------- #
# Two tills, one order, at the same moment.
# --------------------------------------------------------------------------- #


async def test_two_concurrent_receives_cannot_together_exceed_what_was_ordered(
    admin,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    branch,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_purchases_po_m2); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """Each request is a full receipt of the order; only one may land.

    Fired through the API with two distinct keys, because two keys is what two tills
    send - the idempotency table cannot save this case, and the earlier version of this
    path let both through: both read `qty_received = 0`, both passed the cumulative
    check, and the stock doubled while the line recorded one receipt.
    """
    client, csrf = admin
    po_id, items, meds = await _approved_po(client, csrf, db_session, branch.id)

    responses = await asyncio.gather(
        _receive(
            client,
            csrf,
            po_id,
            item_id=items[0],
            quantity=ORDERED,
            batch_number=f"B-{uuid.uuid4().hex[:6]}",
            key=f"recv-{uuid.uuid4().hex}",
        ),
        _receive(
            client,
            csrf,
            po_id,
            item_id=items[0],
            quantity=ORDERED,
            batch_number=f"B-{uuid.uuid4().hex[:6]}",
            key=f"recv-{uuid.uuid4().hex}",
        ),
    )
    codes = sorted(r.status_code for r in responses)
    received = await _qty_received(db_session, items[0])
    batches = await _batch_count(db_session, meds[0], branch.id)
    assert codes == [200, 422], (
        f"both receipts were answered {codes}; the order records {received} of {ORDERED} "
        f"received in {batches} batch(es)"
    )

    # The order received what was ordered, once: not twice the stock, not a lost update
    # where two batches arrived and the line recorded one.
    assert received == ORDERED
    assert batches == 1
