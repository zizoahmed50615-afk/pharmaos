"""Inventory valuation moves by exactly the implied amount, step by step.

CORRECT FIGURES, stated before reading the report:
  cost value = sum over lots of (quantity - held) x that lot's purchase_price
  sell value = sum over lots of (quantity - held) x the catalog selling price
  margin     = sell value - cost value
and after each stock movement the cost value must differ from the value before it
by exactly the units moved x the lot's cost:
  receive 200 @ 2.00 -> 400.00   (sell 540.00, margin 180.00 at 3.00 each)
  sell 2 units (20)  -> 360.00   (-40.00)
  return 1 unit (10) -> 360.00   (unchanged: a damaged unit never becomes sellable)
  write that 10 off  -> 360.00   (it leaves the lot and the damaged count together)

The per-SKU rows must also add up to the branch total the report prints, which the
report claims it reads from the batch-status report rather than recomputing.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import (
    cashier_service,
    inventory_service,
    return_service,
    sales_service,
)
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _make_pos_med
from tests.test_receivables_w2 import actor, branch  # noqa: F401

COST = Decimal("2.0000")
SELL = Decimal("3.00")  # per smallest unit; a sold unit is 10 of them


def _d(value: object) -> Decimal:
    return Decimal(str(value))


async def _valuation(session: AsyncSession, branch_id: uuid.UUID, med_id: str) -> dict:
    report = await inventory_service.inventory_valuation_report(
        session, branch_id=branch_id, limit=1000
    )
    row = next((i for i in report["items"] if i["medication_id"] == med_id), None)
    return {
        "report": report,
        "row": row,
        "qty": _d(row["quantity"]) if row else Decimal("0"),
        "value": _d(row["value"]) if row else Decimal("0"),
        "sellable_total": _d(report["totals"]["sellable_value"]),
        "items_sum": sum((_d(i["value"]) for i in report["items"]), Decimal("0")),
    }


async def test_valuation_moves_by_exactly_the_implied_amount(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    actor = await db_session.get(  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
        User, uuid.UUID(seeded_user["id"])
    )  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("0")
    )
    ids = await _make_pos_med(db_session)

    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"VAL-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("200"),
        purchase_price=COST,
    )
    await db_session.commit()

    steps: list[tuple[str, dict, Decimal, Decimal]] = []

    def check(label: str, qty: Decimal, value: Decimal) -> None:
        steps.append((label, asdict_state, qty, value))

    state = await _valuation(db_session, branch.id, ids["med_id"])
    asdict_state = state
    check("after receiving 200 at 2.00", Decimal("200"), Decimal("400.00"))

    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(2), barcode=ids["barcode"])],
        cashier=actor,
    )
    await db_session.commit()
    dump = (
        await db_session.execute(
            text(
                "SELECT batch_number, quantity, held_quantity, status, is_deleted,"
                " purchase_price FROM medication_batches WHERE branch_id = :b"
            ),
            {"b": branch.id},
        )
    ).all()
    print("BATCHES AFTER SALE:", dump)
    state = await _valuation(db_session, branch.id, ids["med_id"])
    asdict_state = state
    check("after selling 2 units", Decimal("180"), Decimal("360.00"))

    invoice_id = (
        await db_session.execute(
            text(
                "SELECT id FROM invoices WHERE branch_id = :b AND NOT is_deleted"
                " ORDER BY created_at DESC LIMIT 1"
            ),
            {"b": branch.id},
        )
    ).scalar_one()
    item_id = (
        (
            await db_session.execute(
                text("SELECT id FROM invoice_items WHERE invoice_id = :i AND NOT is_deleted"),
                {"i": invoice_id},
            )
        )
        .scalars()
        .first()
    )
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal(1), condition="damaged"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()
    state = await _valuation(db_session, branch.id, ids["med_id"])
    asdict_state = state
    check("after a damaged return of 1 unit", Decimal("180"), Decimal("360.00"))

    batch_id = (
        await db_session.execute(
            text(
                "SELECT id FROM medication_batches WHERE branch_id = :b"
                " AND medication_id = :m AND NOT is_deleted ORDER BY created_at DESC LIMIT 1"
            ),
            {"b": branch.id, "m": uuid.UUID(ids["med_id"])},
        )
    ).scalar_one()
    await inventory_service.write_off_damaged(
        db_session,
        actor=actor,
        batch_id=batch_id,
        quantity=Decimal(10),
        reason="crushed in transit",
    )
    await db_session.commit()
    state = await _valuation(db_session, branch.id, ids["med_id"])
    asdict_state = state
    check("after writing the damaged units off", Decimal("180"), Decimal("360.00"))

    # --- the walk: each step must land on the figure stated above -------------
    walked = []
    for label, st, want_qty, want_value in steps:
        walked.append(
            f"{label}: qty {st['qty']} (want {want_qty}), "
            f"cost value {st['value']} (want {want_value}), "
            f"items sum {st['items_sum']} vs branch total {st['sellable_total']}"
        )
        assert (st["qty"], st["value"]) == (
            want_qty,
            want_value,
        ), "inventory valuation is wrong\n  " + "\n  ".join(walked)

    # --- the rows add up to the total the report prints ----------------------
    final = steps[-1][1]
    assert final["items_sum"] == final["sellable_total"], (
        f"per-SKU values sum to {final['items_sum']} but the branch total says "
        f"{final['sellable_total']}"
    )

    # --- and the margin is the gap between the two valuations ----------------
    sell_value = final["qty"] * SELL
    cost_value = final["value"]
    assert sell_value == Decimal("540.00"), sell_value
    assert sell_value - cost_value == Decimal("180.00"), sell_value - cost_value
