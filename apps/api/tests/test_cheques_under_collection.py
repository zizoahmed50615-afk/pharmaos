"""A cheque is not money until the bank pays it.

WHY THIS FILE EXISTS. `method = 'cheque'` used to write a supplier_payment ledger row the moment the
paper was handed over, so a post-dated cheque or one still at the bank settled a debt nobody had
paid: the payable fell, the ageing bucket emptied, and the only way back was to edit or delete a
ledger row that the schema refuses to edit. The plan's own acceptance line for row 5.10 is that an
uncollected cheque is not counted as paid, and migration 20261229001500 moves the state into
supplier_cheques while leaving the money in the ledger.

WHAT IS PINNED, EACH AGAINST A CASE THAT WOULD OTHERWISE READ AS A PASS:

  * a cheque payment moves NO ledger row and leaves the payable exactly where it was, and the
    statement carries it as a cheque under collection beside the balance and the figure that
    follows from both;
  * clearing writes exactly ONE payment row and links it, and the invariant runs both ways - every
    cleared cheque has one linked row, and no cheque-linked row exists whose cheque is not cleared;
  * a bounce before clearing writes nothing, because nothing was ever taken off;
  * a bounce after clearing writes a REVERSING row of its own kind and keeps both, with the actor
    and the time on the record, because a bounce is the moment somebody will want to know who
    decided it;
  * the database refuses the three erasures on its own - a delete, a status back to
    under_collection, and a re-pointed clearing row - so the rule survives a second writer.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import purchase_service
from tests.test_receivables_w2 import Env, _env, actor, branch  # noqa: F401
from tests.test_supplier_payment_drawer import _supplier_owed


async def _balance(db_session: AsyncSession, supplier_id: uuid.UUID) -> Decimal:
    return (
        await db_session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE supplier_id = :s AND NOT is_deleted"
            ).bindparams(s=supplier_id)
        )
    ).scalar_one()


async def _pay_by_cheque(
    client,  # type: ignore[no-untyped-def]
    env: Env,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: str,
    number: str,
):  # type: ignore[no-untyped-def]
    """A cheque payment, with the paper's own number as the reference."""
    return await client.post(
        f"/api/v1/purchases/suppliers/{supplier_id}/payments",
        headers={"X-CSRF-Token": env.csrf},
        json={
            "amount": amount,
            "method": "cheque",
            "branch_id": str(branch_id),
            "note": "شيك من المندوب",
            "reference": number,
        },
    )


async def _clear(client, env: Env, cheque_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/v1/purchases/cheques/{cheque_id}/clear",
        headers={"X-CSRF-Token": env.csrf},
    )


async def _bounce(
    client,  # type: ignore[no-untyped-def]
    env: Env,
    cheque_id: uuid.UUID,
    reason: str = "الرصيد لا يكفي",
):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/v1/purchases/cheques/{cheque_id}/bounce",
        headers={"X-CSRF-Token": env.csrf},
        json={"reason": reason},
    )


async def _cheque(db_session: AsyncSession, cheque_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return (
        await db_session.execute(
            text(
                "SELECT id, status, ledger_entry_id, bounce_entry_id, cleared_at, cleared_by,"
                " bounced_at, bounced_by, bounce_reason, amount"
                " FROM supplier_cheques WHERE id = :c"
            ).bindparams(c=cheque_id)
        )
    ).one()


async def _payment_rows(db_session: AsyncSession, supplier_id: uuid.UUID) -> list[object]:
    return list(
        (
            await db_session.execute(
                text(
                    "SELECT id, entry_type, amount, method, created_by"
                    " FROM supplier_ledger_entries"
                    " WHERE supplier_id = :s AND entry_type IN"
                    "  ('supplier_payment', 'supplier_payment_reversal')"
                    " ORDER BY created_at"
                ).bindparams(s=supplier_id)
            )
        ).all()
    )


async def test_a_cheque_moves_nothing_until_it_clears(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The payable is the ledger's, and the cheque is not in it.

    The assertion that matters is the pair: the balance is still 250.00 AND no payment row exists.
    A balance that happened to be right for the wrong reason (a payment row plus a matching
    adjustment) would pass the first alone.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)

    paid = await _pay_by_cheque(client, env, branch.id, supplier.id, "100.00", "CHQ-1001")
    assert paid.status_code == 200, paid.text
    data = paid.json()["data"]
    assert data["balance"] == "250.00", "a cheque in hand is not money paid"
    assert data["cheque_status"] == "under_collection"
    assert data["ledger_entry_id"] is None
    assert data["movement_id"] is None and data["cash_session_id"] is None

    assert await _balance(db_session, supplier.id) == Decimal("250.00")
    assert await _payment_rows(db_session, supplier.id) == []


async def test_the_statement_shows_both_numbers_and_says_which_is_which(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """Balance from the ledger, cheques from their own table, and the third figure computed."""
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    assert (
        await _pay_by_cheque(client, env, branch.id, supplier.id, "100.00", "CHQ-1002")
    ).status_code == 200

    statement = await client.get(f"/api/v1/purchases/suppliers/{supplier.id}/statement")
    assert statement.status_code == 200, statement.text
    data = statement.json()["data"]
    assert data["balance"] == "250.00", "the ledger's sum, untouched by the cheque"
    assert data["cheques_under_collection_total"] == "100.00"
    assert data["balance_once_cheques_clear"] == "150.00", "computed, not stored"
    assert [row["cheque_number"] for row in data["cheques_under_collection"]] == ["CHQ-1002"]
    assert "does not move it" in data["balance_basis"]


async def test_clearing_writes_exactly_one_payment_row_and_links_it(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """One cleared cheque, one payment row, and the invariant counted in both directions."""
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    cheque_id = (
        await _pay_by_cheque(client, env, branch.id, supplier.id, "100.00", "CHQ-1003")
    ).json()["data"]["cheque_id"]

    cleared = await _clear(client, env, uuid.UUID(cheque_id))
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["balance"] == "150.00", "the balance falls on the clearing day"

    row = await _cheque(db_session, uuid.UUID(cheque_id))
    assert row.status == "cleared"
    assert row.ledger_entry_id is not None
    assert row.cleared_at is not None and row.cleared_by == env.seller.id

    rows = await _payment_rows(db_session, supplier.id)
    assert len(rows) == 1, "one cheque is one payment row"
    assert rows[0].id == row.ledger_entry_id
    assert rows[0].entry_type == "supplier_payment" and rows[0].amount == Decimal("-100.00")
    assert rows[0].method == "cheque"

    # BOTH DIRECTIONS. The first would pass with a stray unlinked row; the second with a linked row
    # whose cheque is not cleared.
    # A cheque that cleared and then came back KEEPS its payment row (that is the point of the
    # bounce), so the invariant is not "status = cleared" - it is that a cheque which names a money
    # row has cleared at some point, and its clearing time is on the record.
    linked_without_clearing = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM supplier_cheques"
                " WHERE ledger_entry_id IS NOT NULL AND cleared_at IS NULL"
            )
        )
    ).scalar_one()
    assert linked_without_clearing == 0
    cleared_without_link = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM supplier_cheques"
                " WHERE status = 'cleared' AND ledger_entry_id IS NULL"
            )
        )
    ).scalar_one()
    assert cleared_without_link == 0

    twice = await _clear(client, env, uuid.UUID(cheque_id))
    assert twice.status_code == 409, twice.text


async def test_a_bounce_before_clearing_writes_nothing(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """Nothing was ever taken off, so nothing is put back - and the row says why and when."""
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    cheque_id = (
        await _pay_by_cheque(client, env, branch.id, supplier.id, "100.00", "CHQ-1004")
    ).json()["data"]["cheque_id"]

    bounced = await _bounce(client, env, uuid.UUID(cheque_id))
    assert bounced.status_code == 200, bounced.text
    assert bounced.json()["data"]["reversal_entry_id"] is None
    assert bounced.json()["data"]["balance"] == "250.00"

    assert await _payment_rows(db_session, supplier.id) == []
    row = await _cheque(db_session, uuid.UUID(cheque_id))
    assert row.status == "bounced"
    assert row.bounced_at is not None and row.bounced_by == env.seller.id
    assert row.bounce_reason == "الرصيد لا يكفي"


async def test_a_bounce_after_clearing_reverses_and_keeps_both(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The payment stays on the record and a reversing row sits beside it, with its actor.

    A row that was set back to NULL would pass a balance assertion and lose the fact that the money
    left the bank at all, which is the fact a bounce is about.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    cheque_id = (
        await _pay_by_cheque(client, env, branch.id, supplier.id, "100.00", "CHQ-1005")
    ).json()["data"]["cheque_id"]
    assert (await _clear(client, env, uuid.UUID(cheque_id))).status_code == 200

    bounced = await _bounce(client, env, uuid.UUID(cheque_id), reason="شيك مرتجع")
    assert bounced.status_code == 200, bounced.text
    assert bounced.json()["data"]["balance"] == "250.00", "the debt is back where it was"

    rows = await _payment_rows(db_session, supplier.id)
    assert [r.entry_type for r in rows] == ["supplier_payment", "supplier_payment_reversal"]
    assert rows[0].amount == Decimal("-100.00") and rows[1].amount == Decimal("100.00")
    assert rows[1].method == "cheque"
    assert rows[1].created_by == env.seller.id, "who decided the cheque came back"

    row = await _cheque(db_session, uuid.UUID(cheque_id))
    assert row.status == "bounced"
    assert row.ledger_entry_id == rows[0].id, "the clearing row is kept, never cleared"
    assert row.bounce_entry_id == rows[1].id
    assert row.bounced_at is not None and row.bounced_by == env.seller.id


async def test_the_database_refuses_the_three_erasures(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The rule survives a second writer: no delete, no way back, no re-pointed clearing row."""
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)
    cheque_id = (
        await _pay_by_cheque(client, env, branch.id, supplier.id, "100.00", "CHQ-1006")
    ).json()["data"]["cheque_id"]
    assert (await _clear(client, env, uuid.UUID(cheque_id))).status_code == 200

    with pytest.raises(Exception) as deleted:
        await db_session.execute(
            text("DELETE FROM supplier_cheques WHERE id = :c").bindparams(c=uuid.UUID(cheque_id))
        )
    assert "never deleted" in str(deleted.value)
    await db_session.rollback()

    with pytest.raises(Exception) as back:
        await db_session.execute(
            text(
                "UPDATE supplier_cheques SET status = 'under_collection' WHERE id = :c"
            ).bindparams(c=uuid.UUID(cheque_id))
        )
    assert "cleared cheque moves to bounced" in str(back.value)
    await db_session.rollback()

    with pytest.raises(Exception) as repointed:
        await db_session.execute(
            text("UPDATE supplier_cheques SET ledger_entry_id = NULL WHERE id = :c").bindparams(
                c=uuid.UUID(cheque_id)
            )
        )
    assert "not re-pointed" in str(repointed.value)
    await db_session.rollback()


async def test_a_bounced_cheque_leaves_the_order_owed_again(
    client,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:  # type: ignore[no-untyped-def]
    """The orders list and the supplier balance must answer one fact, not two.

    THE DEFECT THIS PINS. `attach_settlement` pools only `supplier_payment` entries. A cleared
    cheque writes one, a bounce writes a `supplier_payment_reversal` beside it, and the balance
    endpoint - which sums the ledger - reads the payable restored. The orders list does not: the
    reversal is not in its pool, so the order the cheque settled still reads "paid". The operator
    reads the orders list, sees a settled order, and pays the distributor a second time.

    Both readers are asserted in the same test on purpose. Either one alone can be right for the
    wrong reason - a balance that happens to match, or a list that happens to be stale.
    """
    env = await _env(client, db_session, branch)
    supplier = await _supplier_owed(db_session, branch.id)  # one invoice, 250.00

    cheque_id = (
        await _pay_by_cheque(client, env, branch.id, supplier.id, "250.00", "CHQ-2001")
    ).json()["data"]["cheque_id"]
    cleared = await _clear(client, env, uuid.UUID(cheque_id))
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["balance"] == "0.00"

    async def settlement() -> dict[str, object]:
        rows, _ = await purchase_service.list_purchase_orders(db_session, branch_id=branch.id)
        await purchase_service.attach_settlement(db_session, rows)
        row = next(r for r in rows if str(r["supplier_id"]) == str(supplier.id))
        return row["settlement"]  # type: ignore[return-value]

    assert (await settlement())["state"] == "paid", "the cleared cheque settled the order"

    bounced = await _bounce(client, env, uuid.UUID(cheque_id))
    assert bounced.status_code == 200, bounced.text
    await db_session.commit()

    # BOTH SCREENS, BECAUSE THE DEFECT IS THAT THEY DISAGREE. The balance endpoint is the supplier
    # card the owner reads; the orders list is the screen he pays from. Asserting either alone is a
    # test that would have passed on the broken code - the balance was right and the list was not.
    card = await client.get(f"/api/v1/purchases/suppliers/{supplier.id}/balance")
    assert card.status_code == 200, card.text
    assert card.json()["data"]["balance"] == "250.00", "the supplier card has the payable back"

    after = await settlement()
    assert after["settled"] == "0.00", "the orders list still counts a reversed payment as paid"
    assert after["outstanding"] == "250.00"
    assert (
        after["state"] == "unpaid"
    ), "the orders list reads paid after the cheque bounced, so the operator pays twice"
    assert await _balance(db_session, supplier.id) == Decimal("250.00")
