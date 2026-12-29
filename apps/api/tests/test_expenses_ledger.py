"""An expense is a ledger row: it is reversed, never edited and never deleted.

`expenses` was in neither financial guard list, so the one money table a pharmacist
touches every day was the only one with no protection at all: PATCH rewrote `amount`
in place and DELETE took the row out of every total with nothing behind it.

These tests hold both halves of the fix apart:

* the write paths now CORRECT BY REVERSING - the row in hand stays, a negative row
  beside it takes it out of every total, and a correction adds the corrected row;
* the database refuses the old shape for every role - a DELETE, an UPDATE of a money
  column, a second reversal, and a reversal that is not the exact negative of the row
  it claims to reverse.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Expense, ExpenseCategory, User
from pharmaos_api.services import expense_service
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


@pytest.fixture
async def rent(db_session: AsyncSession) -> ExpenseCategory:
    c = ExpenseCategory(name_ar=f"إيجار {uuid.uuid4().hex[:6]}", is_active=True)
    db_session.add(c)
    await db_session.commit()
    return c


@pytest.fixture
async def repairs(db_session: AsyncSession) -> ExpenseCategory:
    c = ExpenseCategory(name_ar=f"صيانة {uuid.uuid4().hex[:6]}", is_active=True)
    db_session.add(c)
    await db_session.commit()
    return c


async def _expense(
    session: AsyncSession,
    actor: User,
    branch: Branch,
    category: ExpenseCategory,
    amount: str = "100.00",
) -> Expense:
    return await expense_service.create_expense(
        session,
        actor=actor,
        branch_id=branch.id,
        expense_category_id=category.id,
        amount=Decimal(amount),
        expense_date=pharmacy_today(),
        payment_method="cash",
    )


async def _ledger(session: AsyncSession, branch_id: uuid.UUID) -> tuple[int, Decimal]:
    """Every row the branch has, reversals included: the number a report sums."""
    row = (
        await session.execute(
            select(func.count(Expense.id), func.coalesce(func.sum(Expense.amount), 0)).where(
                Expense.branch_id == branch_id
            )
        )
    ).one()
    return int(row[0]), Decimal(row[1])


async def test_a_correction_reverses_the_row_and_the_ledger_nets(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    rent: ExpenseCategory,
    repairs: ExpenseCategory,
) -> None:
    """The correction is a NEW row, and the original is still there with its reversal."""
    original = await _expense(db_session, actor, branch, rent)

    corrected = await expense_service.update_expense(
        db_session,
        actor=actor,
        expense=original,
        changes={
            "amount": Decimal("175.50"),
            "expense_category_id": repairs.id,
            "payment_method": "bank_transfer",
        },
    )

    assert corrected.id != original.id
    assert corrected.amount == Decimal("175.50")
    assert corrected.expense_category_id == repairs.id
    assert corrected.payment_method == "bank_transfer"

    # Three rows, and they net to the corrected amount - the ledger says what happened,
    # including that 100.00 was booked and taken back out.
    count, net = await _ledger(db_session, branch.id)
    assert count == 3 and net == Decimal("175.50")

    # The original is readable and says it was reversed; the reversal is the exact negative.
    original_out = await expense_service.get_expense_out(db_session, original.id)
    assert original_out["is_reversed"] is True
    reversal = (
        await db_session.execute(select(Expense).where(Expense.reverses_expense_id == original.id))
    ).scalar_one()
    assert reversal.amount == Decimal("-100.00")
    assert reversal.reversal_reason == "corrected"
    assert reversal.expense_category_id == original.expense_category_id
    assert reversal.expense_date == original.expense_date

    # The working list shows the expense that counts, not the pair.
    rows, total = await expense_service.list_expenses(db_session, branch_id=branch.id)
    assert total == 1 and [r["id"] for r in rows] == [str(corrected.id)]

    # Asking for the history gives the reversed original back, flagged.
    with_history, history_total = await expense_service.list_expenses(
        db_session, branch_id=branch.id, include_reversed=True
    )
    assert history_total == 2
    assert {r["id"] for r in with_history} == {str(original.id), str(corrected.id)}
    assert {r["is_reversed"] for r in with_history} == {True, False}


async def test_a_delete_is_a_reversal_and_the_row_stays(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    original = await _expense(db_session, actor, branch, rent)

    reversal = await expense_service.delete_expense(
        db_session, actor=actor, expense=original, reason="entered twice"
    )

    assert reversal.amount == Decimal("-100.00")
    assert reversal.reversal_reason == "entered twice"

    count, net = await _ledger(db_session, branch.id)
    assert count == 2 and net == Decimal("0.00")

    rows, total = await expense_service.list_expenses(db_session, branch_id=branch.id)
    assert total == 0 and rows == []

    # The row did not go anywhere: it is still readable, and it says why it stopped counting.
    still_there = await expense_service.get_expense_out(db_session, original.id)
    assert still_there["is_reversed"] is True
    assert still_there["reverses_expense_id"] is None


async def test_a_description_only_edit_stays_in_place(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    """A description is not money: it explains the row and cannot move a total."""
    original = await _expense(db_session, actor, branch, rent)

    edited = await expense_service.update_expense(
        db_session, actor=actor, expense=original, changes={"description": "  August rent  "}
    )

    assert edited.id == original.id
    assert edited.description == "August rent"
    count, net = await _ledger(db_session, branch.id)
    assert count == 1 and net == Decimal("100.00")


async def test_a_second_reversal_is_refused_by_the_service_and_by_the_database(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    original = await _expense(db_session, actor, branch, rent)
    await expense_service.delete_expense(db_session, actor=actor, expense=original)

    with pytest.raises(ApiError) as refused:
        await expense_service.delete_expense(db_session, actor=actor, expense=original)
    assert refused.value.code == ErrorCode.EXPENSE_ALREADY_REVERSED

    # And a caller that never loads the service cannot do it either: one reversal per
    # expense is a unique index, not a convention.
    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            await db_session.execute(
                text("""
                    INSERT INTO expenses (branch_id, expense_category_id, amount,
                                          currency_code, expense_date, payment_method,
                                          reverses_expense_id, reversal_reason)
                    VALUES (:b, :c, -100.00, 'EGP', :d, 'cash', :orig, 'again')
                    """),
                {"b": branch.id, "c": rent.id, "d": pharmacy_today(), "orig": original.id},
            )


async def test_the_database_refuses_an_edit_of_a_money_column(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    original = await _expense(db_session, actor, branch, rent)

    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text("UPDATE expenses SET amount = 1.00 WHERE id = :i"), {"i": original.id}
            )
    assert "append-only" in str(refused.value)

    # is_deleted is frozen too: a row does not leave the ledger by disappearing.
    with pytest.raises(DBAPIError) as refused_soft:
        async with db_session.begin_nested():
            await db_session.execute(
                text("UPDATE expenses SET is_deleted = TRUE WHERE id = :i"), {"i": original.id}
            )
    assert "append-only" in str(refused_soft.value)


async def test_the_database_refuses_a_delete(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    original = await _expense(db_session, actor, branch, rent)

    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(text("DELETE FROM expenses WHERE id = :i"), {"i": original.id})
    assert "append-only" in str(refused.value)


async def test_a_negative_expense_with_no_origin_is_refused(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    """`amount <> 0` alone would allow a reduction that points at nothing.

    A negative row with no reversal pointer lowers every report it touches and has no
    original to check it against, which is worse than the positive row the sign rule was
    written for: nobody reading the ledger can tell what it corrected. The database
    refuses it, not the service.
    """
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text("""
                    INSERT INTO expenses (branch_id, expense_category_id, amount,
                                          currency_code, expense_date, payment_method)
                    VALUES (:b, :c, -100.00, 'EGP', :d, 'cash')
                    """),
                {"b": branch.id, "c": rent.id, "d": pharmacy_today()},
            )
    assert "must name the row it reverses" in str(refused.value)


async def test_a_positive_row_cannot_claim_to_be_a_reversal(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    """The other direction: a pointer with a positive amount is an expense in disguise.

    It would take the one reversal slot for that expense (the unique index), so the real
    correction could never be written.
    """
    original = await _expense(db_session, actor, branch, rent)

    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text("""
                    INSERT INTO expenses (branch_id, expense_category_id, amount,
                                          currency_code, expense_date, payment_method,
                                          reverses_expense_id, reversal_reason)
                    VALUES (:b, :c, 100.00, 'EGP', :d, 'cash', :orig, 'not a reversal')
                    """),
                {"b": branch.id, "c": rent.id, "d": pharmacy_today(), "orig": original.id},
            )
    assert "but is not negative" in str(refused.value)


async def test_a_reversal_must_be_the_exact_negative_of_the_row_it_names(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    rent: ExpenseCategory,
    repairs: ExpenseCategory,
) -> None:
    original = await _expense(db_session, actor, branch, rent)

    # Not the exact negation: a partial reversal is a second amount nobody recorded, and it
    # would leave the expense half-corrected with no row that says so. (A POSITIVE row with a
    # pointer never reaches this check - the sign rule above refuses it first, which
    # test_a_positive_row_cannot_claim_to_be_a_reversal holds.)
    with pytest.raises(DBAPIError) as refused:
        async with db_session.begin_nested():
            await db_session.execute(
                text("""
                    INSERT INTO expenses (branch_id, expense_category_id, amount,
                                          currency_code, expense_date, payment_method,
                                          reverses_expense_id, reversal_reason)
                    VALUES (:b, :c, -50.00, 'EGP', :d, 'cash', :orig, 'half')
                    """),
                {"b": branch.id, "c": rent.id, "d": pharmacy_today(), "orig": original.id},
            )
    assert "must be exactly" in str(refused.value)

    # Another category: it would net in the branch total and not in the category roll-up.
    with pytest.raises(DBAPIError) as refused_bucket:
        async with db_session.begin_nested():
            await db_session.execute(
                text("""
                    INSERT INTO expenses (branch_id, expense_category_id, amount,
                                          currency_code, expense_date, payment_method,
                                          reverses_expense_id, reversal_reason)
                    VALUES (:b, :c, -100.00, 'EGP', :d, 'cash', :orig, 'wrong bucket')
                    """),
                {"b": branch.id, "c": repairs.id, "d": pharmacy_today(), "orig": original.id},
            )
    assert "another bucket" in str(refused_bucket.value)

    # No reason: the correction has to say why.
    with pytest.raises(DBAPIError) as refused_reason:
        async with db_session.begin_nested():
            await db_session.execute(
                text("""
                    INSERT INTO expenses (branch_id, expense_category_id, amount,
                                          currency_code, expense_date, payment_method,
                                          reverses_expense_id, reversal_reason)
                    VALUES (:b, :c, -100.00, 'EGP', :d, 'cash', :orig, '   ')
                    """),
                {"b": branch.id, "c": rent.id, "d": pharmacy_today(), "orig": original.id},
            )
    assert "must say why" in str(refused_reason.value)


# --- 5.2: an expense carries a document number ------------------------------------------


async def test_a_new_expense_carries_a_number_from_the_one_rule(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    """EXP-YYYYMMDD-NNNN, from the same counter as a sale, a credit note and a purchase order.

    The expense had no number at all, so two on one day were told apart by their amount and their
    note - and the accountant's "which expense?" had nothing to quote.
    """
    import re

    first = await _expense(db_session, actor, branch, rent, "100.00")
    second = await _expense(db_session, actor, branch, rent, "250.00")

    pattern = re.compile(r"^EXP-\d{8}-\d{4}$")
    assert first.expense_number is not None, "the expense was written with no document number"
    assert pattern.match(first.expense_number), first.expense_number
    assert pattern.match(second.expense_number or ""), second.expense_number
    assert first.expense_number != second.expense_number

    # The sequence is the counter's, not a count of rows: the second is one above the first.
    first_seq = int(first.expense_number.rsplit("-", 1)[1])
    second_seq = int((second.expense_number or "").rsplit("-", 1)[1])
    assert second_seq == first_seq + 1

    # And it is the day's number, the same day the document belongs to.
    assert first.expense_number.split("-")[1] == pharmacy_today().strftime("%Y%m%d")


async def test_a_reversal_carries_its_own_number(
    db_session: AsyncSession, actor: User, branch: Branch, rent: ExpenseCategory
) -> None:
    """A reversal is a document in its own right: the paper that takes money back has to be quotable
    too, and reusing the original's number would make one number point at two rows.
    """
    original = await _expense(db_session, actor, branch, rent, "100.00")
    reversal = await expense_service.reverse_expense(
        db_session,
        actor=actor,
        expense=original,
        reason="سداد مكرر",
    )
    assert reversal.expense_number
    assert reversal.expense_number != original.expense_number
