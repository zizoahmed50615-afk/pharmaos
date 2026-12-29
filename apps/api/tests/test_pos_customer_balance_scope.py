"""The till shows the branch's debt as the figure and the chain total beside it.

The rule, decided 26 Dec 2026: a number on the till that the cashier cannot collect
against is a trap (the collection is branch-scoped now, so the chain total is not
collectable at this counter), and a number that hides what the customer actually owes
is a lie to the person standing there. So the POS customer row carries both: `balance`
is this branch's debt - the figure the collection will settle - and `owed_all_branches`
is the customer's total.

These tests pin the pair at the service boundary, because that is where the wrong
number was chosen before: pos_lookup and pos_customer read the customer-wide balance
and put it in `balance`, so a customer with a debt in branch B looked, at branch A's
till, like a customer who owed A that money.
"""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Invoice, User
from pharmaos_api.services import customer_service, receivables_service
from pharmaos_api.timeutil import pharmacy_today
from tests.customer_support import new_customer


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict[str, Any]) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _branch(db_session: AsyncSession, name: str) -> Branch:
    b = Branch(name=f"{name} {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _owe(
    db_session: AsyncSession, actor: User, branch: Branch, customer_id: uuid.UUID, amount: Decimal
) -> None:
    invoice = Invoice(
        branch_id=branch.id,
        invoice_number=f"INV-{uuid.uuid4().hex[:10]}",
        currency_code="EGP",
        subtotal=Decimal("0"),
        total=Decimal("0"),
        created_by=actor.id,
        updated_by=actor.id,
        business_day=pharmacy_today(),
    )
    db_session.add(invoice)
    await db_session.flush()
    await receivables_service.book_credit_sale(
        db_session,
        actor=actor,
        customer_id=customer_id,
        branch_id=branch.id,
        invoice=invoice,
        amount=amount,
    )
    await db_session.commit()


async def test_the_till_balance_is_the_branchs_debt_and_the_total_rides_beside_it(
    db_session: AsyncSession, actor: User
) -> None:
    branch_a = await _branch(db_session, "فرع أ")
    branch_b = await _branch(db_session, "فرع ب")
    customer = await new_customer(
        db_session,
        name=f"عميل {uuid.uuid4().hex[:6]}",
        phone=None,
        is_active=True,
        credit_limit=Decimal("500.00"),
    )
    await db_session.commit()
    # The debt is in B. The customer is a member of A, so A's till may serve them.
    await _owe(db_session, actor, branch_b, customer.id, Decimal("125.00"))

    at_a = await customer_service.pos_customer(
        db_session, customer_id=customer.id, branch_id=branch_a.id
    )
    assert (
        at_a["balance"] == "0.00"
    ), "branch A is owed nothing, so the figure the A counter can collect is zero"
    assert (
        at_a["owed_all_branches"] == "125.00"
    ), "the customer owes 125 across the business, and the screen must be able to say so"

    at_b = await customer_service.pos_customer(
        db_session, customer_id=customer.id, branch_id=branch_b.id
    )
    assert at_b["balance"] == "125.00"
    assert at_b["owed_all_branches"] == "125.00"


async def test_the_lookup_carries_both_figures_for_every_row(
    db_session: AsyncSession, actor: User
) -> None:
    branch_a = await _branch(db_session, "فرع أ")
    branch_b = await _branch(db_session, "فرع ب")
    phone = f"010{uuid.uuid4().int % 10**8:08d}"
    customer = await new_customer(
        db_session,
        name=f"عميل {uuid.uuid4().hex[:6]}",
        phone=phone,
        credit_limit=Decimal("500.00"),
    )
    await db_session.commit()
    await _owe(db_session, actor, branch_a, customer.id, Decimal("40.00"))
    await _owe(db_session, actor, branch_b, customer.id, Decimal("60.00"))

    rows = await customer_service.pos_lookup(db_session, search=phone, branch_id=branch_a.id)
    assert len(rows) == 1
    assert rows[0]["balance"] == "40.00", "the A counter collects A's 40, not the 100"
    assert rows[0]["owed_all_branches"] == "100.00", "and the customer's total is 100"


async def test_without_a_branch_context_the_two_numbers_agree(
    db_session: AsyncSession, actor: User
) -> None:
    """No till, no branch: the row still answers, and it does not invent a split.

    A till that is not registered has no branch to collect into, so there is nothing to
    lead with. Both fields then carry the customer's total, which is the only true
    statement available - and the screen draws one line instead of two.
    """
    branch_b = await _branch(db_session, "فرع ب")
    customer = await new_customer(
        db_session,
        name=f"عميل {uuid.uuid4().hex[:6]}",
        phone=None,
        is_active=True,
        credit_limit=Decimal("500.00"),
    )
    await db_session.commit()
    await _owe(db_session, actor, branch_b, customer.id, Decimal("75.00"))

    row = await customer_service.pos_customer(db_session, customer_id=customer.id)
    assert row["balance"] == "75.00"
    assert row["owed_all_branches"] == "75.00"
