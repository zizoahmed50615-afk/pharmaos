"""Defect 3: the collection, the walk and the debtors report all name the same branch.

The defect had three faces on one defect: a cashier could name an invoice of another
branch by hand, the default oldest-document walk could settle another branch's older
invoice without anyone naming it, and the debtors report read a raw sum of the ledger,
so a balance that another branch's money had settled still printed as outstanding.

Each test here states what it would have seen if the behaviour were wrong, and asserts
that too, so an absence cannot be mistaken for a feature that is missing.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import (
    Branch,
    Customer,
    CustomerLedgerEntry,
    CustomerPaymentAllocation,
    Invoice,
    User,
)
from pharmaos_api.services import cashier_service, receivables_service
from pharmaos_api.timeutil import pharmacy_today
from tests.test_receivables_w2 import _customer, actor, branch  # noqa: F401


async def _second_branch(db: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db.add(b)
    await db.commit()
    return b


async def _invoice(
    db: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    customer: Customer,
    total: str,
    *,
    day: dt.date,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> Invoice:
    inv = Invoice(
        branch_id=branch.id,
        invoice_number=f"INV-{uuid.uuid4().hex[:8]}",
        business_day=day,
        currency_code="EGP",
        # The invoice row carries the branch fact these tests are about; its amounts are
        # zero because the database checks subtotal against the net of its lines and the
        # ledger below is what says what was charged.
        subtotal=Decimal("0.00"),
        total=Decimal("0.00"),
        customer_id=customer.id,
        created_by=actor.id,
    )
    db.add(inv)
    await db.commit()
    return inv


async def _charged(
    db: AsyncSession,
    *,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    customer: Customer,
    invoice: Invoice,
    amount: str,
    day: dt.date,
) -> CustomerLedgerEntry:
    entry = CustomerLedgerEntry(
        branch_id=branch.id,
        customer_id=customer.id,
        entry_type="credit_sale",
        amount=Decimal(amount),
        invoice_id=invoice.id,
        business_day=day,
        created_by=actor.id,
    )
    db.add(entry)
    await db.commit()
    return entry


async def test_a_collection_cannot_name_another_branchs_invoice(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    other = await _second_branch(db_session)
    customer = await _customer(db_session, branch, limit="500.00")
    yesterday = pharmacy_today() - dt.timedelta(days=1)
    foreign = await _invoice(db_session, other, customer, "60.00", day=yesterday, actor=actor)

    with pytest.raises(ApiError) as err:
        await receivables_service.collect(
            db_session,
            actor=actor,
            customer_id=customer.id,
            branch_id=branch.id,
            amount=Decimal("60.00"),
            method="card",
            invoice_ids=[foreign.id],
        )

    # If the predicate were missing the call would return a collection result instead, so
    # the raise itself is the evidence; the two names are what the cashier needs.
    assert err.value.http_status == 422
    assert branch.name in err.value.message, "the branch the money is taken at is named"
    assert other.name in err.value.message, "and the branch the invoice belongs to"


async def test_the_oldest_document_walk_stays_inside_the_collecting_branch(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    other = await _second_branch(db_session)
    customer = await _customer(db_session, branch, limit="500.00")
    today = pharmacy_today()

    # The other branch's invoice is the OLDER document: without the predicate the walk
    # would reach it first and settle it, which is the defect reached by rule.
    five_days_ago = today - dt.timedelta(days=5)
    older_elsewhere = await _invoice(
        db_session, other, customer, "60.00", day=five_days_ago, actor=actor
    )
    await _charged(
        db_session,
        actor=actor,
        branch=other,
        customer=customer,
        invoice=older_elsewhere,
        amount="60.00",
        day=today - dt.timedelta(days=5),
    )
    here = await _invoice(db_session, branch, customer, "40.00", day=today, actor=actor)
    await _charged(
        db_session,
        actor=actor,
        branch=branch,
        customer=customer,
        invoice=here,
        amount="40.00",
        day=today,
    )
    await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("100.00")
    )

    result = await receivables_service.collect(
        db_session,
        actor=actor,
        customer_id=customer.id,
        branch_id=branch.id,
        amount=Decimal("40.00"),
        method="cash",
    )

    allocation = (
        (
            await db_session.execute(
                select(CustomerPaymentAllocation.invoice_id).where(
                    CustomerPaymentAllocation.collection_entry_id == uuid.UUID(result["entry_id"])
                )
            )
        )
        .scalars()
        .all()
    )
    assert allocation == [here.id], "the money settled this branch's invoice, not the older one"

    outstanding = await receivables_service.outstanding_by_invoice(
        db_session, [older_elsewhere.id, here.id]
    )
    assert outstanding.get(older_elsewhere.id) == Decimal("60.00"), "the other branch's debt stands"
    assert here.id not in outstanding, "and this branch's invoice is settled"


async def test_the_debtors_report_does_not_present_a_settled_balance_as_outstanding(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    other = await _second_branch(db_session)
    today = pharmacy_today()

    # Settled from another branch: the invoice here, the money taken there, and the
    # collection naming this invoice. A raw sum of this branch's ledger sees only the
    # charge, so it printed this customer as a debtor while they owed nothing.
    settled = await _customer(db_session, branch, limit="500.00")
    settled_invoice = await _invoice(db_session, branch, settled, "100.00", day=today, actor=actor)
    await _charged(
        db_session,
        actor=actor,
        branch=branch,
        customer=settled,
        invoice=settled_invoice,
        amount="100.00",
        day=today,
    )
    collection = CustomerLedgerEntry(
        branch_id=other.id,
        customer_id=settled.id,
        entry_type="collection",
        amount=Decimal("-100.00"),
        method="cash",
        business_day=today,
        created_by=actor.id,
    )
    db_session.add(collection)
    await db_session.flush()
    db_session.add(
        CustomerPaymentAllocation(
            branch_id=other.id,
            collection_entry_id=collection.id,
            invoice_id=settled_invoice.id,
            amount=Decimal("100.00"),
            created_by=actor.id,
        )
    )
    await db_session.commit()

    # The control: a customer who really does owe, so a report that returned nothing
    # cannot pass as "correctly empty".
    owing = await _customer(db_session, branch, limit="500.00")
    owing_invoice = await _invoice(db_session, branch, owing, "50.00", day=today, actor=actor)
    await _charged(
        db_session,
        actor=actor,
        branch=branch,
        customer=owing,
        invoice=owing_invoice,
        amount="50.00",
        day=today,
    )

    report = await receivables_service.debtors(db_session, branch_id=branch.id)
    listed = {row["customer_id"]: row["balance"] for row in report["debtors"]}
    assert str(settled.id) not in listed, "a balance settled from another branch is not owed here"
    assert listed.get(str(owing.id)) == "50.00", "and the customer who owes is still listed"
    assert report["total"] == 1 and report["total_outstanding"] == "50.00"
