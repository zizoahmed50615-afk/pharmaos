# ruff: noqa: F811, F401
"""P18: a write-off that adds nothing to stock_loss is NAMED, not silently worth zero.

The line in reporting_service.profit_loss_report values what left the shelf without
selling at the cost each unit carried. Two things can make that value say nothing
about stock that is physically gone, and this file proves both directions of both.

  ZERO IS THE REACHABLE CASE, NOT NULL. medication_batches.purchase_price is NOT
  NULL and stock_movements.batch_id is NOT NULL under a NO ACTION foreign key, so
  an expiry write-off always joins a batch, and that batch always has a price. What
  it may not have is a price anyone ever entered: a lot received at 0.00 - an
  opening balance with no invoice, a delivery booked before the invoice arrived -
  prices the write-off at 0.00, and the report used to say "stock loss 0.00" about
  a box that went in the bin. The count, the quantity and the batches are now in
  the report beside the number, so a zero that means "not recorded" cannot be read
  as a month with no loss.

  THE MOVEMENT'S OWN COST WINS. The batch price is a mutable column
  (inventory_service.update_batch_purchase_price corrects it, audited). Reading it
  for a write-off that already happened means a price correction typed in today
  rewrites a closed month's stock loss and its profit - the same defect the COGS
  line closed by reading the frozen per-line cost. Where the movement carries its
  own unit_cost (20270101010000, written by the one-time backfill) that cost is
  used and the batch price is not consulted.

Arm three is the plant: with the naming removed, the first arm must fail. It is
recorded in the branch's report with the number it produced, because a plant that
cannot fail proves nothing about the assertion it is meant to move.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, MedicationBatch, User
from pharmaos_api.services import inventory_service, reporting_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _make_pos_med
from tests.test_receivables_w2 import actor, branch  # noqa: F401


def _d(value: object) -> Decimal:
    return Decimal(str(value))


async def _receive(
    db_session: AsyncSession, actor: User, branch_id: uuid.UUID, ids: dict[str, str], price: str
) -> uuid.UUID:
    """One lot at `price`, returned as the batch id. 0.00 is a real price: a lot whose
    cost was never entered still has to sit on the shelf and still expires."""
    batch_number = f"SL-{uuid.uuid4().hex[:8]}"
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch_id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=batch_number,
        expiry_date=pharmacy_today() + dt.timedelta(days=400),
        quantity=Decimal("10"),
        purchase_price=Decimal(price),
    )
    return (
        await db_session.execute(
            text(
                "SELECT id FROM medication_batches WHERE branch_id = :b AND batch_number = :n"
            ).bindparams(b=branch_id, n=batch_number)
        )
    ).scalar_one()


async def _write_off(
    db_session: AsyncSession, actor: User, batch_id: uuid.UUID, quantity: str
) -> None:
    # The lot is made past its date first: the write-off refuses a lot that has not reached it,
    # and that refusal is the guard working, not the thing under test.
    await db_session.execute(
        text("UPDATE medication_batches SET expiry_date = CURRENT_DATE - 1 WHERE id = :id"),
        {"id": batch_id},
    )
    await db_session.commit()
    await inventory_service.write_off_expired(
        db_session, actor=actor, batch_id=batch_id, quantity=Decimal(quantity), reason="تلف"
    )


async def _report(db_session: AsyncSession, branch_id: uuid.UUID) -> dict:
    return await reporting_service.profit_loss_report(
        db_session, branch_id=branch_id, date_from=pharmacy_today(), date_to=pharmacy_today()
    )


async def test_a_writeoff_on_a_lot_with_no_cost_is_named_not_silent(
    db_session: AsyncSession, seeded_user: dict, branch: Branch
) -> None:
    """Arm one, the positive case. 4 units of a lot priced 0.00 are destroyed.

    The money line cannot invent a value for them - there is none on the record - so
    it reports 0.00 and, before this change, said nothing else. The report must now
    carry the count, the quantity and the batch, and a sentence a reader can act on.
    """
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    ids = await _make_pos_med(db_session)
    batch_id = await _receive(db_session, actor, branch.id, ids, "0.00")
    # THE COST'S PROVENANCE IS THE FACT UNDER TEST. A lot whose price nobody recorded is
    # 'unknown' (20270101030000), and its write-off movement carries NULL - not the 0.00 the batch
    # holds. A 0.00 that a person DID assert is a different thing and is covered by arm two.
    await db_session.execute(
        text("UPDATE medication_batches SET cost_source = 'unknown' WHERE id = :id"),
        {"id": batch_id},
    )
    await db_session.commit()

    before = await _report(db_session, branch.id)
    assert before["summary"]["stock_loss"] == "0.00"
    assert "stock_loss_unpriced_writeoffs" not in before["summary"]
    assert "stock_loss_note" not in before["summary"]

    await _write_off(db_session, actor, batch_id, "4")
    after = await _report(db_session, branch.id)

    # The number is still 0.00, and that is not the defect: the defect was that the
    # report let 0.00 be the whole answer.
    assert _d(after["summary"]["stock_loss"]) - _d(before["summary"]["stock_loss"]) == Decimal(
        "0.00"
    )
    unpriced = after["summary"]["stock_loss_unpriced_writeoffs"]
    assert unpriced["movements"] == 1
    assert unpriced["quantity"] == "4.00"
    assert unpriced["batches"] == 1
    note = after["summary"]["stock_loss_note"]
    assert note.startswith("1 write-off movement(s)")
    assert "stock_loss" in note
    # And it does not claim the value IS zero - it says the value is not in the books.
    assert "not in the books" in note
    # THE FIGURE ABOVE THE ROW CARRIES THE GAP TOO. stock_loss is a SUM over priced rows, so the
    # unpriced write-off is ignored by it and operating_profit inherits that: a reader who reads
    # the profit line and not the loss line must still be told the number is short.
    assert after["summary"]["operating_profit_excludes_unpriced_writeoffs"] is True
    assert "operating_profit is higher than the truth" in note
    # And it is absent when nothing was excluded - a flag that is always on says nothing.
    assert "operating_profit_excludes_unpriced_writeoffs" not in before["summary"]


async def test_a_priced_writeoff_is_counted_and_not_named(
    db_session: AsyncSession, seeded_user: dict, branch: Branch
) -> None:
    """Arm two, the negative case. The naming must not fire on a write-off that has a cost.

    Without this arm the first one is satisfied by a report that names every write-off,
    which would make the note meaningless.
    """
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    ids = await _make_pos_med(db_session)
    batch_id = await _receive(db_session, actor, branch.id, ids, "7.50")

    before = await _report(db_session, branch.id)
    await _write_off(db_session, actor, batch_id, "4")
    after = await _report(db_session, branch.id)

    # 4 units at the batch's 7.50 = 30.00, on the line the owner reads.
    assert _d(after["summary"]["stock_loss"]) - _d(before["summary"]["stock_loss"]) == Decimal(
        "30.00"
    )
    # And nothing about it is unnamed: a write-off with a cost is fully in the number.
    assert "stock_loss_unpriced_writeoffs" not in after["summary"]
    assert "stock_loss_note" not in after["summary"]


async def test_a_genuine_zero_a_person_asserted_is_not_an_alarm(
    db_session: AsyncSession, seeded_user: dict, branch: Branch
) -> None:
    """Arm two's other half, and the reason the predicate is NULL rather than zero.

    A lot that really did cost nothing - a donation, a bonus line - is priced 0.00 by a person who
    knows it, so its cost_source is 'manual' and its write-off carries 0.00. Naming that as "value
    not in the books" would be a false alarm about a number somebody did record.
    """
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    ids = await _make_pos_med(db_session)
    batch_id = await _receive(db_session, actor, branch.id, ids, "0.00")
    await _write_off(db_session, actor, batch_id, "4")
    after = await _report(db_session, branch.id)

    assert after["summary"]["stock_loss"] == "0.00"
    assert "stock_loss_unpriced_writeoffs" not in after["summary"]
    assert "stock_loss_note" not in after["summary"]


async def test_the_movements_own_cost_wins_over_a_repriced_batch(
    db_session: AsyncSession, seeded_user: dict, branch: Branch
) -> None:
    """Arm three: the frozen cost, not the mutable batch price.

    A lot costs 7.50 and 4 units are destroyed. The batch is then corrected to 20.00 -
    the product's own audited correction, `update_batch_purchase_price`, is what a
    pharmacy does when the invoice arrives at a different price. Yesterday's stock loss
    is 30.00 and must stay 30.00.

    The movement carries its own unit_cost here the way the one-time backfill writes it
    (20270101020000): a by-name suspension of trg_stock_movements_no_update for the one
    statement, in the test's own transaction, exactly as that migration does it. The
    trigger is re-enabled before the assertion so a later write in this test is not
    running without its guard.
    """
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    ids = await _make_pos_med(db_session)
    batch_id = await _receive(db_session, actor, branch.id, ids, "7.50")
    before = await _report(db_session, branch.id)
    await _write_off(db_session, actor, batch_id, "4")

    await db_session.execute(
        text("ALTER TABLE stock_movements DISABLE TRIGGER trg_stock_movements_no_update")
    )
    await db_session.execute(
        text(
            "UPDATE stock_movements SET unit_cost = 7.5000"
            " WHERE batch_id = :b AND movement_type = 'expiry_writeoff'"
        ),
        {"b": batch_id},
    )
    await db_session.execute(
        text("ALTER TABLE stock_movements ENABLE TRIGGER trg_stock_movements_no_update")
    )
    batch_row = await db_session.get(MedicationBatch, batch_id)
    await inventory_service.update_batch_purchase_price(
        db_session,
        actor=actor,
        batch=batch_row,
        purchase_price=Decimal("20.0000"),
        reason="فاتورة المورد وصلت بسعر مختلف",
    )

    after = await _report(db_session, branch.id)

    # 4 units at the cost they carried when they moved = 30.00. At the corrected 20.00 it
    # would read 80.00, which is a different month's number on a closed month's report.
    assert _d(after["summary"]["stock_loss"]) - _d(before["summary"]["stock_loss"]) == Decimal(
        "30.00"
    )
