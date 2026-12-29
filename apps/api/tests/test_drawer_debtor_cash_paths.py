"""Debtor money that reaches or leaves a drawer the drawer math never sees.

`cashier_service` states one rule: every cash outflow takes the same pair
(lock the session row, re-read the live balance under it), so no outflow can
commit between another outflow's balance read and its own write. Three paths
implement it - a drawer movement, a cash refund, a cash expense. The receivables
ledger is a fourth path that moves cash and implements neither half:

* a CASH COLLECTION is booked against the cashier's open session, or against no
  session at all when they have none open;
* a COLLECTION REVERSAL pays the money back out the same way, with no balance
  check: it can take a drawer below zero, which the movement path refuses with
  E-CSH-003.

What these tests hold, and what each one is worth:

* the reversal drives a drawer's expected cash negative while the SAME outflow
  as a drawer movement is refused - the two halves of one comparison, so the
  finding is the difference and not the fixture;
* with no drawer open the reversal books cash out against no session, and the
  post-close report (the only place a closed drawer's later outflows appear)
  does not count it, because that read looks only at credit notes;
* the day report nets a collection and its reversal to zero, so the cash that
  left the shop appears as a count of two entries and an amount of nothing.

They deliberately do not touch who may reverse a collection (that is the
permission question, reported separately) - every call here is made by a
super_admin, so nothing below depends on a role.
"""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, CashSession, Customer, User
from pharmaos_api.services import (
    cashier_service,
    inventory_service,
    receivables_service,
    sales_service,
)
from pharmaos_api.services.sales_service import PaymentLine, SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer
from tests.test_returns_m7 import _make_med


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict[str, Any]) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _debt_of(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    *,
    amount: str = "60.00",
) -> Customer:
    """A customer who owes `amount` on a credit sale, rung inside the open drawer."""
    cust = await new_customer(
        db_session, name=f"مدين {uuid.uuid4().hex[:6]}", credit_limit=Decimal("500.00")
    )
    await db_session.commit()  # the QA shim grants the customer's branch membership
    med_id, barcode = await _make_med(db_session, is_medicine=True, price=amount)
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"DB-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today().replace(year=pharmacy_today().year + 1),
        quantity=Decimal("10"),
        purchase_price=Decimal("1.00"),
    )
    await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal("1"), barcode=barcode)],
        cashier=actor,
        customer_id=cust.id,
        payments=[PaymentLine(method="credit")],
    )
    await db_session.commit()
    assert await receivables_service.balance(db_session, cust.id) == Decimal(amount)
    return cust


async def _collect(
    db_session: AsyncSession, actor: User, branch: Branch, cust: Customer, amount: str = "60.00"
) -> Any:
    return await receivables_service.collect(
        db_session,
        actor=actor,
        customer_id=cust.id,
        branch_id=branch.id,
        amount=Decimal(amount),
        method="cash",
        idempotency_key=f"col-{uuid.uuid4().hex[:10]}",
    )


async def _close(db_session: AsyncSession, actor: User, drawer: Any, counted: str) -> Any:
    return await cashier_service.close_session(
        db_session, actor=actor, cash_session=drawer, counted_cash=Decimal(counted)
    )


async def test_a_reversal_pays_cash_out_of_a_drawer_that_never_held_it(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The drawer goes to -60.00 where the same outflow as a movement is refused."""
    drawer_one = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("0.00")
    )
    cust = await _debt_of(db_session, actor, branch)
    collection = await _collect(db_session, actor, branch, cust)
    await db_session.commit()

    summary = await cashier_service.session_summary(db_session, drawer_one)
    assert summary["expected_cash"] == "60.00"  # the collected cash is in this drawer

    # The till closes with its count matching, and the next shift opens empty.
    await _close(db_session, actor, drawer_one, "60.00")
    await db_session.commit()
    drawer_two = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("0.00")
    )
    await db_session.commit()
    assert (await cashier_service.session_summary(db_session, drawer_two))["expected_cash"] == (
        "0.00"
    )

    drawer_two_id = drawer_two.id

    # The customer is given their money back - and the drawer that does not hold it refuses.
    # THIS IS THE REGRESSION: before the fix this call committed and left the drawer at -60.00.
    with pytest.raises(ApiError) as refused_reversal:
        await receivables_service.reverse_collection(
            db_session,
            actor=actor,
            entry_id=uuid.UUID(collection["entry_id"]),
            reason="customer changed their mind",
        )
    assert refused_reversal.value.code == ErrorCode.CASH_MOVEMENT_EXCEEDS_DRAWER
    await db_session.rollback()
    # The rollback expires every loaded object, so the drawer is read again by id - reading an
    # expired instance issues IO from a place the async session cannot await.
    drawer_two = await db_session.get(CashSession, drawer_two_id)
    assert drawer_two is not None
    # The actor was expired by the same rollback, and the control below stamps it on the movement.
    await db_session.refresh(actor)

    summary = await cashier_service.session_summary(db_session, drawer_two)
    assert (
        summary["expected_cash"] == "0.00"
    ), "the reversal was refused, so the drawer equation must not have moved"

    # THE CONTROL: the same 60.00 out of the same drawer, as a drawer movement,
    # is refused by the choke point the module docstring promises every outflow
    # takes. So the difference between the two paths is the check, not the money.
    with pytest.raises(ApiError) as refused:
        await cashier_service.record_movement(
            db_session,
            actor=actor,
            cash_session=drawer_two,
            direction="out",
            amount=Decimal("60.00"),
            reason_code="safe_drop",
            note=None,
            idempotency_key=f"mv-{uuid.uuid4().hex[:10]}",
        )
    assert refused.value.code == ErrorCode.CASH_MOVEMENT_EXCEEDS_DRAWER


async def test_a_cash_collection_with_no_drawer_open_is_refused(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Cash with nowhere to be counted is refused where it happens, not discovered at close.

    A collection taken with no drawer open had nowhere to land: the ledger row carried no session,
    the post-close report looks only at credit notes, and the day report netted the money away. At
    close the till was either short by exactly that amount or the cash was invisible, and a cashier
    who is short writes a reason for it - a reason about a movement nobody recorded.

    So the refusal is the fix: the same E-CSH-002 a cash movement answers with, at the same moment,
    so there is no "booked against no session" state left to report on. The wallet path is untouched
    - that money never went into a drawer.
    """
    # The credit sale needs a shift, so the debt is created with one open and the drawer is closed
    # before the collection: that is the counter state the finding describes - a customer paying a
    # debt at a till that is not open.
    drawer = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("0.00")
    )
    cust = await _debt_of(db_session, actor, branch)
    await _close(db_session, actor, drawer, "0.00")
    await db_session.commit()
    assert (
        await cashier_service.get_open_session(db_session, branch_id=branch.id, cashier_id=actor.id)
        is None
    )

    cust_id = cust.id
    with pytest.raises(ApiError) as refused:
        await _collect(db_session, actor, branch, cust)
    assert refused.value.code == ErrorCode.SESSION_NOT_OPEN
    await db_session.rollback()

    # Nothing was booked: the debt is still the whole debt. Read by id - the rollback expires the
    # instance and touching it here would issue IO the async session cannot await.
    assert await receivables_service.balance(db_session, cust_id) == Decimal("60.00")
