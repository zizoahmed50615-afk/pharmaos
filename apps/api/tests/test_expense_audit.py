"""MONEY OUT IS AN AUDITED ACT: booking an expense and correcting one, with both amounts.

Until 25 Dec 2026 the audit trail had `expense.deleted` and nothing else for this domain: an expense
appeared in the ledger and in no trail, and a correction - which reverses the original and books a
new row - left the reversal as the only evidence that anything had moved. A trail with a hole in it
is worse than no trail, because it reads as complete.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.models import Branch, User
from pharmaos_api.models.audit import AuditLog
from pharmaos_api.services import expense_service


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


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """The real branch rule, as the expense suite runs it."""


async def _category(db_session: AsyncSession, actor: User):  # type: ignore[no-untyped-def]
    return await expense_service.create_category(
        db_session, actor=actor, name_ar=f"فئة {uuid.uuid4().hex[:6]}", name_en="Category"
    )


async def _audit_rows(
    db_session: AsyncSession, action: str, entity_id: uuid.UUID
) -> list[AuditLog]:
    """The rows about THIS expense. The database is shared across the file, so a bare action
    filter would count another test's expense and prove nothing about this one."""
    return list(
        (
            await db_session.execute(
                select(AuditLog)
                .where(AuditLog.action == action, AuditLog.entity_id == entity_id)
                .order_by(AuditLog.created_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def test_booking_an_expense_leaves_a_row_naming_the_money(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    category = await _category(db_session, actor)
    expense = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("125.50"),
        expense_date=dt.date(2026, 12, 25),
        description="كهربا",
        payment_method="card",
    )
    await db_session.commit()

    rows = await _audit_rows(db_session, AuditAction.EXPENSE_CREATED, expense.id)
    assert len(rows) == 1, f"a booked expense left {len(rows)} audit rows"
    row = rows[0]
    assert row.entity_type == "expense"
    assert row.entity_id == expense.id
    assert row.branch_id == branch.id
    assert row.actor_user_id == actor.id
    assert row.metadata_["amount"] == "125.50"
    assert row.metadata_["currency"] == "EGP"
    assert row.metadata_["payment_method"] == "card"


async def test_a_correction_carries_both_amounts_and_both_rows(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    category = await _category(db_session, actor)
    original = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("100.00"),
        expense_date=dt.date(2026, 12, 25),
        payment_method="card",
    )
    await db_session.flush()

    corrected = await expense_service.update_expense(
        db_session, actor=actor, expense=original, changes={"amount": Decimal("80.00")}
    )
    await db_session.commit()

    rows = await _audit_rows(db_session, AuditAction.EXPENSE_CORRECTED, original.id)
    assert len(rows) == 1, f"a correction left {len(rows)} audit rows"
    meta = rows[0].metadata_
    assert meta["amount_before"] == "100.00"
    assert meta["amount_after"] == "80.00"
    assert meta["corrected_expense_id"] == str(corrected.id)
    assert rows[0].entity_id == original.id, "the entry is about the row that was corrected"
    assert "amount" in meta["changed"]


async def test_a_description_correction_says_the_money_did_not_move(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    category = await _category(db_session, actor)
    original = await expense_service.create_expense(
        db_session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal("40.00"),
        expense_date=dt.date(2026, 12, 25),
        description="قديم",
        payment_method="card",
    )
    await db_session.flush()

    await expense_service.update_expense(
        db_session, actor=actor, expense=original, changes={"description": "جديد"}
    )
    await db_session.commit()

    rows = await _audit_rows(db_session, AuditAction.EXPENSE_CORRECTED, original.id)
    assert len(rows) == 1
    meta = rows[0].metadata_
    assert meta["changed"] == ["description"]
    assert meta["amount_before"] == meta["amount_after"] == "40.00"
    assert meta["description_before"] == "قديم"
    assert meta["description_after"] == "جديد"
