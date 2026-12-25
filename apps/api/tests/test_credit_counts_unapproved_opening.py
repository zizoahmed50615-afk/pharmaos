"""Credit counts an unapproved opening balance, and says that it did.

The rule: a draft never reaches the ledger, which is right for the books and wrong
for a credit decision. A customer who already owes five thousand would look like
they owe nothing, and the pharmacy would lend again at the moment its records are
least verified. Counting it silently is the other failure - the product would trust
a figure nobody signed - so both numbers are returned and the refusal names the
part that rests on the unapproved claim.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import opening_balance_service as opening
from pharmaos_api.services import receivables_service as svc
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _customer(db_session: AsyncSession, limit: str) -> uuid.UUID:
    return (
        await db_session.execute(
            text(
                # A customer is an ACCOUNT for a person: the name lives on data_subjects since
                # 20261220000400, and customers.name has not existed since that migration.
                "WITH s AS (INSERT INTO data_subjects (full_name) VALUES (:n) RETURNING id) "
                "INSERT INTO customers (subject_id, credit_limit) SELECT id, :l FROM s "
                "RETURNING id"
            ).bindparams(n=f"عميل {uuid.uuid4().hex[:6]}", l=Decimal(limit))
        )
    ).scalar_one()


async def test_a_draft_counts_against_the_ceiling_and_the_number_says_so(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    customer = await _customer(db_session, "2000.00")
    # 500 that nobody has approved yet.
    await opening.save_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        side="customer",
        lines=[opening.OpeningLine(party_id=customer, amount=Decimal("500.00"))],
        switch_date=dt.date(2026, 12, 18),
        currency_code="EGP",
    )
    # And 900 already on the books: an opening balance that WAS approved. Posted
    # directly because the service rightly refuses to touch a side that has traded.
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries"
            " (branch_id, customer_id, entry_type, amount, note, business_day, created_by)"
            " VALUES (:b, :c, 'opening_balance', 900.00, 'approved at cutover', :d, :u)"
        ).bindparams(b=branch.id, c=customer, u=actor.id, d=pharmacy_today())
    )
    await db_session.commit()

    position = await svc.credit_position(db_session, customer, Decimal("2000.00"))
    assert position["balance"] == "900.00"
    assert position["unapproved_opening"] == "500.00"
    # 2000 - 900 - 500. Counting the draft is what makes this 600 and not 1100.
    assert position["available"] == "600.00"
    # ...and the figure it would be if the draft were ignored, so a screen can say
    # how much of the headroom rests on something nobody signed.
    assert position["available_on_posted_only"] == "1100.00"

    # A second customer with no draft is unaffected: the draft is theirs, not the branch's.
    other = await _customer(db_session, "2000.00")
    other_position = await svc.credit_position(db_session, other, Decimal("2000.00"))
    assert other_position["unapproved_opening"] == "0.00"
    assert other_position["available"] == "2000.00"


async def test_the_statement_shows_both_numbers(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    customer = await _customer(db_session, "1000.00")
    await opening.save_draft(
        db_session,
        actor=actor,
        branch_id=branch.id,
        side="customer",
        lines=[opening.OpeningLine(party_id=customer, amount=Decimal("300.00"))],
        switch_date=dt.date(2026, 12, 18),
        currency_code="EGP",
    )
    statement = await svc.statement(db_session, customer_id=customer)
    assert statement["balance"] == "0.00"
    assert statement["unapproved_opening"] == "300.00"
    assert statement["available"] == "700.00"
    assert statement["available_on_posted_only"] == "1000.00"


async def test_a_customer_with_no_limit_gets_null_availability_not_zero(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """No limit agreed is not a limit of zero - the same distinction the limit itself keeps."""
    customer = await _customer(db_session, "1000.00")
    await db_session.execute(
        text("UPDATE customers SET credit_limit = NULL WHERE id = :c").bindparams(c=customer)
    )
    position = await svc.credit_position(db_session, customer, None)
    assert position["available"] is None
    assert position["available_on_posted_only"] is None
