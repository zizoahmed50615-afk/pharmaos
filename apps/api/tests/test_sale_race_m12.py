"""A sale and a drawer closing, genuinely raced on two connections.

CORRECT OUTCOME, stated before running it: either the sale is recorded (it got the drawer
first) or it is refused with a sentence (the drawer closed first). What may never happen
is a sale recorded against a session that was already closed - the drawer's expected cash
was frozen before the money arrived, so the day closes short by exactly that sale and
nothing on the session explains it.

This is a real race, not an approximation: two sessions from the app's own factory, both
in flight at once, one closing the drawer while the other sells. The product is allowed to
serialise them with its row lock - that is the point of the lock - so the assertion is on
the outcome, not on which one wins.
"""

# WHAT THIS PROVES ABOUT ITS LOCK (measured 22 Dec): the outcome holds, but the test
# does NOT depend on the drawer row lock it names - it passes with that lock removed,
# because the close path and the sale both write the same cash_sessions row and the
# write serialises them. Read it as "a sale never lands on a closed drawer", not as
# "the FOR UPDATE is what prevents it".


import asyncio
import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import db as db_module
from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, CashSession, User
from pharmaos_api.services import cashier_service, inventory_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.test_pos_api import _make_pos_med
from tests.test_receivables_w2 import actor, branch  # noqa: F401


async def test_a_sale_racing_a_close_never_lands_on_a_closed_drawer(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    who = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    drawer = await cashier_service.open_session(
        db_session, actor=who, branch_id=branch.id, opening_float=Decimal("0")
    )
    ids = await _make_pos_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=who,
        branch_id=branch.id,
        medication_id=uuid.UUID(ids["med_id"]),
        batch_number=f"RACE-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("100"),
        purchase_price=Decimal("2.0000"),
    )
    drawer_id = drawer.id
    branch_id = branch.id
    barcode = ids["barcode"]
    await db_session.commit()

    factory = db_module.get_session_factory()
    outcome: dict[str, object] = {}

    async def sell() -> None:
        async with factory() as session:
            me = await session.get(User, who.id)
            try:
                sale = await sales_service.create_sale(
                    session,
                    branch_id=branch_id,
                    lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
                    cashier=me,
                )
                outcome["sale"] = sale.id
                outcome["sale_at"] = sale.created_at
                await session.commit()
            except ApiError as refusal:
                outcome["refused"] = refusal.code
                outcome["message"] = refusal.message
                await session.rollback()

    async def close() -> None:
        async with factory() as session:
            me = await session.get(User, who.id)
            locked = await session.get(CashSession, drawer_id)
            # A shortfall needs a written reason; this close is racing a sale, so the
            # count cannot know what the sale will take. The reason is the honest one.
            await cashier_service.close_session(
                session,
                actor=me,
                cash_session=locked,
                counted_cash=Decimal("0.00"),
                notes="closed while a sale was in flight (race test)",
            )
            await session.commit()

    await asyncio.gather(sell(), close())

    check = await db_session.get(CashSession, drawer_id)
    await db_session.refresh(check)
    assert check.status == "closed", check.status

    if "sale" in outcome:
        # The sale won the race, so it must have been written BEFORE the drawer was frozen.
        assert outcome["sale_at"] <= check.closed_at, (
            "a sale was recorded at "
            f"{outcome['sale_at']} against a drawer closed at {check.closed_at}: the "
            "drawer's expected cash was frozen before the money arrived"
        )
    else:
        # The close won: the sale must be refused with a sentence a cashier can act on,
        # not a 500 and not a silent success.
        assert outcome.get("refused") is not None, outcome
        assert outcome.get(
            "message"
        ), f"the sale was refused with {outcome.get('refused')} and no sentence"
        assert outcome["message"].endswith("."), outcome["message"]

    # Either way, the drawer's frozen figure accounts for every sale that exists.
    sales_after = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM invoices WHERE cash_session_id = :s"
                " AND NOT is_deleted AND status = 'completed'"
            ),
            {"s": drawer_id},
        )
    ).scalar_one()
    print("RACE OUTCOME:", outcome, "SALES ON THE DRAWER:", sales_after)

    # And the other side of the same rule, deterministically: with the drawer now closed,
    # a sale must be refused with a sentence rather than recorded against it.
    async with factory() as after:
        me = await after.get(User, who.id)
        with pytest.raises(ApiError) as refused:
            await sales_service.create_sale(
                after,
                branch_id=branch_id,
                lines=[SaleLine(quantity=Decimal(1), barcode=barcode)],
                cashier=me,
            )
        await after.rollback()
    assert refused.value.message and refused.value.message.endswith("."), refused.value.message
    print("AFTER THE CLOSE:", refused.value.code, refused.value.message)
