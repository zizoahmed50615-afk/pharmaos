"""The movement carries the cost at the moment value moved, and the report counts what it could not
price.

TWO DIRECTIONS, WHICH IS THE WHOLE POINT OF THE ROW. A movement whose cost is provable gets it; a
movement
whose cost is not provable keeps NULL and appears in stock_movement_cost_coverage by reason, rather
than being
silently zeroed. The rule itself lives in one place - backfill_stock_movement_unit_cost() - and this
test calls
that function rather than restating it, so the test and the product cannot drift apart.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def _branch(session: AsyncSession) -> uuid.UUID:
    return (
        await session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES (:n, 'EG', 'EGP') RETURNING id"
            ),
            {"n": f"فرع {uuid.uuid4().hex[:6]}"},
        )
    ).scalar_one()


async def _medication(session: AsyncSession) -> uuid.UUID:
    return (
        await session.execute(
            text(
                "INSERT INTO medications (trade_name, trade_name_ar) "
                "VALUES (:t, 'دواء') RETURNING id"
            ),
            {"t": f"med-{uuid.uuid4().hex[:6]}"},
        )
    ).scalar_one()


async def _batch(
    session: AsyncSession, branch: uuid.UUID, medication: uuid.UUID, price: str
) -> uuid.UUID:
    return (
        await session.execute(
            text(
                "INSERT INTO medication_batches (branch_id, medication_id, batch_number, "
                "expiry_date, quantity, purchase_price) "
                "VALUES (:b, :m, :n, CURRENT_DATE + 200, 10, :p) RETURNING id"
            ),
            {
                "b": branch,
                "m": medication,
                "n": f"b-{uuid.uuid4().hex[:6]}",
                "p": Decimal(price),
            },
        )
    ).scalar_one()


async def _movement(
    session: AsyncSession,
    branch: uuid.UUID,
    batch: uuid.UUID,
    movement_type: str,
    reference_type: str | None,
) -> uuid.UUID:
    return (
        await session.execute(
            text(
                "INSERT INTO stock_movements (branch_id, batch_id, movement_type, quantity_delta, "
                "reference_type, reference_id) VALUES (:b, :ba, :t, 1, :rt, :ri) RETURNING id"
            ),
            {
                "b": branch,
                "ba": batch,
                "t": movement_type,
                "rt": reference_type,
                "ri": uuid.uuid4() if reference_type == "purchase_order" else None,
            },
        )
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _the_backfill_has_no_backlog(db_session: AsyncSession) -> None:
    """Settle the table-wide backlog before the test, so its own call can only move its own rows.

    ``backfill_stock_movement_unit_cost()`` is TABLE-WIDE, and the API gate runs 237 chunks against
    one database. Rows other chunks left unpriced were therefore still there when these tests called
    it, and both of the figures below were the chunk's backlog rather than this test's rows - run
    53168047692, chunk 210, in the assertions' own words: "assert 75 == 0" and
    "assert (2, 76, -74) == (2, 1, 1)". Settling first is what makes every assertion in this file a
    statement about what THIS test added, which is the rule the gate's chunk isolation states and
    the rule this file broke twice.
    """
    await db_session.execute(text("SELECT backfill_stock_movement_unit_cost()"))


async def _priced_for(session: AsyncSession, batch_ids: list[uuid.UUID]) -> int:
    """How many movements of THESE batches carry a cost - the only population this test owns.

    THE FUNCTION'S OWN RETURN VALUE IS NOT THIS TEST'S CLAIM. `backfill_stock_movement_unit_cost()`
    prices every unpriced movement in the database and returns that count, so on a chunk that ran
    other tests first it returns 79 rather than 1 - measured in the API gate's chunk 210 on run
    53160668988, "the function priced 79 movement(s); exactly one is provable". The claim worth
    making is about the movements this test created, and it is made here.
    """
    return (
        await session.execute(
            text(
                "SELECT count(*) FROM stock_movements "
                "WHERE batch_id = ANY(:batches) AND unit_cost IS NOT NULL"
            ),
            {"batches": batch_ids},
        )
    ).scalar_one()


async def _coverage(session: AsyncSession) -> dict[str, tuple[int, int, int]]:
    """The coverage view, for the three movement types this file cares about."""
    return {
        row.reason: (row.movements, row.with_cost, row.without_cost)
        for row in (
            await session.execute(
                text(
                    "SELECT reason, movements, with_cost, without_cost "
                    "FROM stock_movement_cost_coverage WHERE reason = ANY(:types)"
                ),
                {"types": ["purchase_in", "sale_out", "expiry_writeoff"]},
            )
        )
    }


async def test_the_receipt_movement_carries_the_batch_cost_and_the_rest_stay_null(
    db_session: AsyncSession,
) -> None:
    branch = await _branch(db_session)
    medication = await _medication(db_session)

    # THE VIEW SPANS THE WHOLE TABLE, SO THIS TEST MEASURES WHAT IT ADDED. Absolute counts passed
    # on a clean database and failed the second time the same suite ran against the same one: 172
    # purchase_in movements against an expected 2. A test that only passes on a fresh database
    # fails for the next person, and the numbers it asserts are not about this test at all.
    before = await _coverage(db_session)

    # THE PROVABLE ONE: the purchase_in movement that created this batch, from a purchase order.
    priced = await _batch(db_session, branch, medication, "12.5000")
    receipt = await _movement(db_session, branch, priced, "purchase_in", "purchase_order")

    # THE ONES THAT ARE NOT: a sale from the same batch, an expiry writeoff, and a receipt with no
    # purchase
    # order behind it (a manual goods-in, which is how an opening balance arrives).
    sale = await _movement(db_session, branch, priced, "sale_out", "invoice")
    writeoff = await _movement(db_session, branch, priced, "expiry_writeoff", "system")
    manual_batch = await _batch(db_session, branch, medication, "7.0000")
    manual = await _movement(db_session, branch, manual_batch, "purchase_in", "manual")

    await db_session.execute(text("SELECT backfill_stock_movement_unit_cost()"))
    # EXACTLY ONE OF THIS TEST'S MOVEMENTS IS PROVABLE, and that is the claim - scoped to the two
    # batches this test created rather than to the whole table, which holds other tests' rows.
    assert await _priced_for(db_session, [priced, manual_batch]) == 1

    costs = dict(
        (
            await db_session.execute(
                text("SELECT id, unit_cost FROM stock_movements WHERE id = ANY(:ids)"),
                {"ids": [receipt, sale, writeoff, manual]},
            )
        ).all()
    )
    assert costs[receipt] == Decimal("12.5000"), "the receipt takes the batch's own cost"
    for movement, what in (
        (sale, "a sale from the same batch"),
        (writeoff, "an expiry writeoff"),
        (manual, "a receipt with no purchase order behind it"),
    ):
        assert costs[movement] is None, f"{what} stays NULL, not a plausible number"

    # AND THE REMAINDER IS COUNTED, NOT HIDDEN: every movement is in the coverage view, by its own
    # type.
    after = await _coverage(db_session)

    def added(reason: str) -> tuple[int, int, int]:
        was = before.get(reason, (0, 0, 0))
        now = after.get(reason, (0, 0, 0))
        return (now[0] - was[0], now[1] - was[1], now[2] - was[2])

    assert added("purchase_in") == (2, 1, 1), "both purchase_in movements are counted"
    assert added("sale_out") == (1, 0, 1)
    assert added("expiry_writeoff") == (1, 0, 1)


async def test_a_batch_with_two_receipts_is_not_priced_from_one_of_them(
    db_session: AsyncSession,
) -> None:
    """The narrowed rule's own negative: two purchase_in movements on one batch cannot both be
    priced from
    the batch's single current column, so neither is. That is the guess the row refused to write."""
    branch = await _branch(db_session)
    medication = await _medication(db_session)
    batch = await _batch(db_session, branch, medication, "9.0000")
    first = await _movement(db_session, branch, batch, "purchase_in", "purchase_order")
    second = await _movement(db_session, branch, batch, "purchase_in", "purchase_order")

    written = (
        await db_session.execute(text("SELECT backfill_stock_movement_unit_cost()"))
    ).scalar_one()
    assert written == 0
    costs = dict(
        (
            await db_session.execute(
                text("SELECT id, unit_cost FROM stock_movements WHERE id = ANY(:ids)"),
                {"ids": [first, second]},
            )
        ).all()
    )
    assert costs[first] is None and costs[second] is None


async def test_the_backfill_writes_nothing_the_second_time_and_the_guard_is_back_on(
    db_session: AsyncSession,
) -> None:
    """THE TWO THINGS THAT KEEP A ONE-TIME WRITE FROM BECOMING AN EDIT PATH.

    The migration suspends trg_stock_movements_no_update for one statement. If it did not come back,
    every
    later UPDATE on this table would be allowed and the append-only rule would be gone - a guard
    switched off
    by the thing that was supposed to use it. And if the backfill could write over an existing
    value, it would
    be a way to revise history. Both are asserted here rather than trusted.
    """
    branch = await _branch(db_session)
    medication = await _medication(db_session)
    priced = await _batch(db_session, branch, medication, "4.2500")
    receipt = await _movement(db_session, branch, priced, "purchase_in", "purchase_order")

    await db_session.execute(text("SELECT backfill_stock_movement_unit_cost()"))
    assert await _priced_for(db_session, [priced]) == 1
    await db_session.execute(text("SELECT backfill_stock_movement_unit_cost()"))
    # THE SECOND RUN WRITES NOTHING FOR THIS BATCH - the population is this test's, so the assertion
    # holds whatever else the chunk's database holds.
    assert await _priced_for(db_session, [priced]) == 1, "a backfill is not an edit path"

    cost = (
        await db_session.execute(
            text("SELECT unit_cost FROM stock_movements WHERE id = :i"), {"i": receipt}
        )
    ).scalar_one()
    assert cost == Decimal("4.2500")

    # THE GUARD IS BACK ON, in the product's own words.
    with pytest.raises(Exception) as refused:
        await db_session.execute(
            text("UPDATE stock_movements SET unit_cost = 1 WHERE id = :i"), {"i": receipt}
        )
    assert "financial rows are append-only" in str(refused.value)
    await db_session.rollback()
