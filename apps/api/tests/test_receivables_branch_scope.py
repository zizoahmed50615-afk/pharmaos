"""A collection in one branch must not settle another branch's debt.

The bug this pins: `collect` authorized that the CUSTOMER belongs to the branch,
then measured the debt with the customer-wide balance. A customer who is a member
of two branches could therefore pay a branch-B invoice at the branch-A counter:
the A drawer showed cash A never earned, and B's receivable disappeared without a
payment ever reaching it. Membership of the customer is not the same permission
as holding the debt.

Same rule in the debtors report, which joined the customer's entries from every
branch and presented the total as this branch's receivable.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import (
    Branch,
    CashSession,
    Customer,
    CustomerBranch,
    Invoice,
    Payment,
    User,
)
from pharmaos_api.services import receivables_service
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


async def _customer(db_session: AsyncSession, *branches: Branch) -> Customer:
    # A customer is two rows since PDPL (20261220000400): the person on data_subjects, the account
    # pointing at them. `Customer(name=...)` is a column that no longer exists, so the fixture goes
    # through the one helper that knows the shape.
    c = await new_customer(
        db_session,
        name=f"عميل {uuid.uuid4().hex[:6]}",
        phone=f"010{uuid.uuid4().int % 10**8:08d}",
        credit_limit=Decimal("500.00"),
        is_active=True,
    )
    # The QA shim in conftest grants memberships on insert, so only add the ones
    # that are genuinely missing rather than colliding with it.
    existing = set(
        (
            await db_session.execute(
                select(CustomerBranch.branch_id).where(CustomerBranch.customer_id == c.id)
            )
        )
        .scalars()
        .all()
    )
    for b in branches:
        if b.id not in existing:
            db_session.add(CustomerBranch(customer_id=c.id, branch_id=b.id))
    await db_session.commit()
    return c


async def _invoice(db_session: AsyncSession, branch: Branch, actor: User) -> Invoice:
    """A zero-value invoice row to hang the ledger entry on.

    The database enforces that an invoice's subtotal equals the net of its lines,
    and this test is about the LEDGER's branch scope, not about selling: the
    invoice here is only the foreign key a credit-sale entry points at, so it
    carries no value and needs no lines.
    """
    inv = Invoice(
        branch_id=branch.id,
        invoice_number=f"INV-{uuid.uuid4().hex[:10]}",
        currency_code="EGP",
        subtotal=Decimal("0"),
        total=Decimal("0"),
        # MandatoryColumnsMixin: every table carries created_by/updated_by, and the
        # database refuses an invoice written without them.
        created_by=actor.id,
        updated_by=actor.id,
        business_day=pharmacy_today(),
    )
    db_session.add(inv)
    await db_session.flush()
    return inv


async def _open_drawer(db_session: AsyncSession, actor: User, branch: Branch) -> None:
    # A CASH COLLECTION NEEDS AN OPEN DRAWER on this tree (409 SESSION_NOT_OPEN): cash that arrives
    # with nowhere to be counted is, at close, either short by that amount or invisible. The patch's
    # tests were written before that rule; opening a drawer here is the test catching up with the
    # product, not the rule being relaxed for a test.
    existing = (
        (
            await db_session.execute(
                select(CashSession).where(
                    CashSession.branch_id == branch.id,
                    CashSession.status == "open",
                    CashSession.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .first()
    )
    if existing is None:
        db_session.add(
            CashSession(
                branch_id=branch.id,
                cashier_id=actor.id,
                status="open",
                opening_float=Decimal("0.00"),
                business_day=pharmacy_today(),
                opened_at=dt.datetime.now(dt.UTC),
            )
        )
        await db_session.commit()


async def _owe(
    db_session: AsyncSession, actor: User, branch: Branch, customer: Customer, amount: Decimal
) -> None:
    await _open_drawer(db_session, actor, branch)
    invoice = await _invoice(db_session, branch, actor)
    await receivables_service.book_credit_sale(
        db_session,
        actor=actor,
        customer_id=customer.id,
        branch_id=branch.id,
        invoice=invoice,
        amount=amount,
    )
    await db_session.commit()


async def test_collection_in_one_branch_cannot_settle_another_branch_debt(
    db_session: AsyncSession, actor: User
) -> None:
    branch_a = await _branch(db_session, "فرع أ")
    branch_b = await _branch(db_session, "فرع ب")
    customer = await _customer(db_session, branch_a, branch_b)

    # The debt lives in B. The customer is a member of A, so A is allowed to
    # serve them — but A holds none of their debt.
    await _owe(db_session, actor, branch_b, customer, Decimal("100.00"))
    assert await receivables_service.balance(db_session, customer.id) == Decimal("100.00")
    assert await receivables_service.balance(
        db_session, customer.id, branch_id=branch_a.id
    ) == Decimal("0.00")

    with pytest.raises(ApiError) as raised:
        await receivables_service.collect(
            db_session,
            actor=actor,
            customer_id=customer.id,
            branch_id=branch_a.id,
            amount=Decimal("100.00"),
            method="cash",
        )
    assert "settles only the debt of the branch" in raised.value.message

    # Nothing moved: no payment in A, and B's debt is untouched.
    paid_in_a = (
        await db_session.execute(
            select(func.count(Payment.id)).where(Payment.branch_id == branch_a.id)
        )
    ).scalar_one()
    assert paid_in_a == 0
    assert await receivables_service.balance(
        db_session, customer.id, branch_id=branch_b.id
    ) == Decimal("100.00")

    # The branch that holds the debt can still take the money.
    result = await receivables_service.collect(
        db_session,
        actor=actor,
        customer_id=customer.id,
        branch_id=branch_b.id,
        amount=Decimal("100.00"),
        method="cash",
    )
    assert result["balance"] == "0.00"
    assert await receivables_service.balance(db_session, customer.id) == Decimal("0.00")


async def test_debtors_report_is_the_branchs_own_debt(
    db_session: AsyncSession, actor: User
) -> None:
    branch_a = await _branch(db_session, "فرع أ")
    branch_b = await _branch(db_session, "فرع ب")
    customer = await _customer(db_session, branch_a, branch_b)
    await _owe(db_session, actor, branch_b, customer, Decimal("100.00"))

    in_a = await receivables_service.debtors(db_session, branch_id=branch_a.id)
    in_b = await receivables_service.debtors(db_session, branch_id=branch_b.id)

    assert in_a["total"] == 0, "branch A holds none of this debt"
    assert Decimal(str(in_a["total_outstanding"])) == Decimal("0")
    assert in_b["total"] == 1
    assert Decimal(str(in_b["total_outstanding"])) == Decimal("100.00")


async def test_a_second_collection_here_cannot_reach_past_the_branchs_debt(
    db_session: AsyncSession, actor: User
) -> None:
    """Paying A's own debt does not unlock B's.

    The balance that caps a collection is the branch's, computed after the first
    collection, so a second attempt has nothing left to settle.
    """
    branch_a = await _branch(db_session, "فرع أ")
    branch_b = await _branch(db_session, "فرع ب")
    customer = await _customer(db_session, branch_a, branch_b)
    await _owe(db_session, actor, branch_a, customer, Decimal("40.00"))
    await _owe(db_session, actor, branch_b, customer, Decimal("60.00"))

    await receivables_service.collect(
        db_session,
        actor=actor,
        customer_id=customer.id,
        branch_id=branch_a.id,
        amount=Decimal("40.00"),
        method="cash",
    )
    with pytest.raises(ApiError):
        await receivables_service.collect(
            db_session,
            actor=actor,
            customer_id=customer.id,
            branch_id=branch_a.id,
            amount=Decimal("60.00"),
            method="cash",
        )
    assert await receivables_service.balance(
        db_session, customer.id, branch_id=branch_b.id
    ) == Decimal("60.00")
