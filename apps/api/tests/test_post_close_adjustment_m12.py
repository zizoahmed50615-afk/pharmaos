"""A cash refund after the drawer closed is a NAMED ADJUSTMENT, not an unexplained gap.

The rule (owner's decision, 19 Dec): a customer returning medicine after closing is real,
so the refund is allowed - and it belongs to the drawer the money came out of. What may
never happen is a closed session whose figures quietly change. So:

  expected_cash and counted_cash stay frozen, exactly as they were at the close
  the refund appears as post_close_cash, with an as_of LATER than closed_at
  the day report's branch total is the sum of its sessions' post-close figures

This is the rule an inspector asks about: without the named line, the Z and the drawer
count differ and nothing on the page says why.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, CashSession, User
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


async def test_a_cash_refund_after_the_close_is_a_named_adjustment(
    db_session: AsyncSession, seeded_user: dict, branch: Branch  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The attack: sell for cash, close and count the drawer, then return the goods.

    The rule: a closed drawer is a frozen figure. A refund after the close must not
    change what that session reported as its cash, or the count the pharmacist signed
    becomes a lie after the fact.
    """
    who = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    drawer = await cashier_service.open_session(
        db_session, actor=who, branch_id=branch.id, opening_float=Decimal("100.00")
    )
    ids = await _make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=who,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"CL-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("100"),
        purchase_price=Decimal("2.0000"),
    )
    await db_session.commit()
    sale = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(1), barcode=ids["barcode"])],
        cashier=who,
    )
    sale_id = sale.id
    await db_session.commit()
    closed = await cashier_service.close_session(
        db_session, actor=who, cash_session=drawer, counted_cash=Decimal("130.00")
    )
    closed_expected = Decimal(str(closed.expected_cash))
    drawer_id = drawer.id
    await db_session.commit()

    item = (
        (
            await db_session.execute(
                text("SELECT id FROM invoice_items WHERE invoice_id = :i AND NOT is_deleted"),
                {"i": sale_id},
            )
        )
        .scalars()
        .first()
    )
    note = await return_service.create_return(
        db_session,
        actor=who,
        original_invoice_id=sale_id,
        lines=[
            return_service.ReturnLine(invoice_item_id=item, quantity=Decimal(1), condition="sound")
        ],
        refund_method="cash",
    )
    refunded = note.total
    await db_session.commit()

    frozen = await db_session.get(CashSession, drawer_id)
    await db_session.refresh(frozen)
    assert Decimal(str(frozen.expected_cash)) == closed_expected, (
        "the refund moved the closed session's expected cash: "
        f"{closed_expected} -> {frozen.expected_cash}"
    )
    assert Decimal(str(frozen.counted_cash)) == Decimal("130.00"), frozen.counted_cash

    moved = await cashier_service.post_close_refunds(db_session, frozen)
    assert moved["applies"] is True, moved
    # The section states the size of what moved (30.00 for a 30.00 refund); the Z's own
    # running total carries the sign, because it is a term in the drawer equation.
    assert (
        Decimal(moved["cash_total"]) == refunded
    ), f"the post-close section reports {moved['cash_total']} for a {refunded} refund"
    assert moved["as_of"] is not None and moved["closed_at"] is not None, moved
    assert moved["as_of"] > moved["closed_at"], (
        "the adjustment's as_of is not later than the close: "
        f"{moved['as_of']} vs {moved['closed_at']}"
    )

    # The Z the screen renders is till_day_report (the day_report above it is the branch-wide
    # sales view and carries no post-close section at all - which is what my first version of
    # this test tripped over).
    day = await cashier_service.till_day_report(
        db_session, branch_id=branch.id, till_id=frozen.till_id, day=pharmacy_today()
    )
    per_session = [Decimal(str(row["post_close_cash"])) for row in day["sessions"]]
    assert Decimal(str(day["post_close_cash"])) == sum(per_session, Decimal("0")), (
        "the day report's post-close total is not the sum of its sessions: "
        f"{day['post_close_cash']} vs {per_session}"
    )
    assert Decimal(str(day["post_close_cash"])) <= -refunded, day["post_close_cash"]
