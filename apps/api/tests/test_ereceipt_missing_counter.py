"""The count of e-receipts the product owes and does not have.

The backlog counts ROWS, so the one case nobody could see was the sale that never got a row.
This counter adds it, and it deliberately counts nothing it cannot see: an unenrolled branch
owes no document, and a sale issued outside the product has no invoice to count.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Invoice, User
from pharmaos_api.models.settings import Settings
from pharmaos_api.services.compliance import ereceipt_service


async def _branch_with_settings(db: AsyncSession, *, enrolled: bool) -> Branch:
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db.add(branch)
    await db.flush()
    db.add(
        Settings(
            branch_id=branch.id,
            pharmacy_name=f"صيدلية {uuid.uuid4().hex[:4]}",
            eta_enrolled=enrolled,
        )
    )
    await db.commit()
    return branch


async def _sale(db: AsyncSession, branch: Branch, user: User) -> Invoice:
    invoice = Invoice(
        branch_id=branch.id,
        invoice_number=f"INV-{uuid.uuid4().hex[:8]}",
        # A sale with no lines: the counter is about whether a document is owed, not about
        # what is in the basket, and the invoice's own check requires subtotal == net of lines.
        subtotal=Decimal("0.00"),
        total=Decimal("0.00"),
        currency_code="EGP",
        payment_method="cash",
        created_by=user.id,
        # A document records the day it belongs to, so a hand-built invoice sets it like
        # any other writer. Nothing derives it later from a clock that may have moved.
        business_day=dt.date(2026, 12, 21),
    )
    db.add(invoice)
    await db.commit()
    return invoice


@pytest.fixture
async def user(db_session: AsyncSession) -> User:
    row = (
        (await db_session.execute(select(User).where(User.username.like("cashier_%"))))
        .scalars()
        .first()
    )
    if row is not None:
        return row
    from pharmaos_api.models import Role
    from pharmaos_api.security.passwords import hash_password

    role = (await db_session.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    row = User(
        username=f"cashier_{uuid.uuid4().hex[:8]}",
        full_name="كاشير العدّاد",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(row)
    await db_session.commit()
    return row


async def test_a_sale_in_an_enrolled_branch_with_no_row_is_counted(
    db_session: AsyncSession, user: User
) -> None:
    branch = await _branch_with_settings(db_session, enrolled=True)
    await _sale(db_session, branch, user)

    counts = await ereceipt_service.missing_receipts(db_session, branch_id=branch.id)
    assert (
        counts["owed_no_row"] == 1
    ), "a sale with no queue row is the case the backlog cannot show"
    assert counts["not_landed"] == 0
    assert counts["total"] == 1


async def test_an_unenrolled_branch_is_not_counted(db_session: AsyncSession, user: User) -> None:
    """No document is owed until the branch is enrolled, so its absence is not a defect."""
    branch = await _branch_with_settings(db_session, enrolled=False)
    await _sale(db_session, branch, user)

    counts = await ereceipt_service.missing_receipts(db_session, branch_id=branch.id)
    assert counts["owed_no_row"] == 0
    assert counts["total"] == 0
    # And the number says what it does not cover, so a reader does not assume it is everything.
    assert "unenrolled_branch" in counts["excluded"]
    assert "issued_outside_the_product" in counts["excluded"]


async def test_a_row_that_never_landed_is_counted_and_a_landed_one_is_not(
    db_session: AsyncSession, user: User
) -> None:
    branch = await _branch_with_settings(db_session, enrolled=True)
    failed = await _sale(db_session, branch, user)
    landed = await _sale(db_session, branch, user)
    await db_session.execute(
        text(
            "INSERT INTO ereceipt_queue (branch_id, invoice_id, document_type, status, created_by) "
            "VALUES (:b, :i, 'receipt', 'failed', :u)"
        ),
        {"b": branch.id, "i": failed.id, "u": user.id},
    )
    await db_session.execute(
        text(
            "INSERT INTO ereceipt_queue (branch_id, invoice_id, document_type, status, created_by) "
            "VALUES (:b, :i, 'receipt', 'validated', :u)"
        ),
        {"b": branch.id, "i": landed.id, "u": user.id},
    )
    await db_session.commit()

    counts = await ereceipt_service.missing_receipts(db_session, branch_id=branch.id)
    assert counts["not_landed"] == 1, "the failed row is the one the operator has to act on"
    assert counts["owed_no_row"] == 0, "both sales have a row now"
    assert counts["total"] == 1


async def test_an_unenrolled_branch_records_the_sales_it_issued_without_a_document(
    db_session: AsyncSession, user: User
) -> None:
    """Not a defect count - the RECORD, so the day the branch enrols it can see the backlog.

    Two sales, two numbers, and a `since` that is the first of them: "how many did we issue
    before we were on the system, and since when" has to be answerable without a migration.
    """
    branch = await _branch_with_settings(db_session, enrolled=False)
    first = await _sale(db_session, branch, user)
    second = await _sale(db_session, branch, user)

    counts = await ereceipt_service.missing_receipts(db_session, branch_id=branch.id)
    backlog = counts["unenrolled_backlog"]
    assert backlog is not None
    assert backlog["count"] == 2
    assert backlog["list_truncated"] is False
    numbers = [row["invoice_number"] for row in backlog["invoices"]]
    assert numbers == [second.invoice_number, first.invoice_number], "newest first"
    assert (
        backlog["since"] == min(first.created_at, second.created_at).date().isoformat()
    ), "since when the record starts"
    # And it is still not a defect: the owed count stays zero for a branch that owes nothing.
    assert counts["total"] == 0


async def test_an_enrolled_branch_has_no_backlog_record(
    db_session: AsyncSession, user: User
) -> None:
    """Two numbers for one population is how they drift apart: enrolled branches use owed_no_row."""
    branch = await _branch_with_settings(db_session, enrolled=True)
    await _sale(db_session, branch, user)

    counts = await ereceipt_service.missing_receipts(db_session, branch_id=branch.id)
    assert counts["unenrolled_backlog"] is None
    assert counts["owed_no_row"] == 1


async def test_the_backlog_list_is_capped_and_says_so(db_session: AsyncSession, user: User) -> None:
    """The count is the whole population; only the list is cut, and it says which it is."""
    branch = await _branch_with_settings(db_session, enrolled=False)
    for _ in range(ereceipt_service._BACKLOG_LIST_LIMIT + 2):
        await _sale(db_session, branch, user)

    backlog = (await ereceipt_service.missing_receipts(db_session, branch_id=branch.id))[
        "unenrolled_backlog"
    ]
    assert backlog["count"] == ereceipt_service._BACKLOG_LIST_LIMIT + 2
    assert len(backlog["invoices"]) == ereceipt_service._BACKLOG_LIST_LIMIT
    assert backlog["list_truncated"] is True
