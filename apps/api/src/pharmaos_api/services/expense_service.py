"""Expenses + categories (P2-M9): full CRUD over both, gated by the single
`finance.expenses` permission (CLAUDE.md does not split this domain into
view/create/edit tiers, unlike prescriptions.*).
 Notes:
- expense_categories is GLOBAL (see the migration's module comment — one
  shared chart of expense categories across all branches). Same
  deactivate-don't-delete convention as suppliers: is_active toggle, no
  dedicated delete route (existing expenses keep a valid FK regardless).
- currency_code is ALWAYS derived from the branch server-side (never trusted
  from client input) — same rule as sales_service/purchase_service.
- Deleting an expense IS audited (`expense.deleted`): it is a money record, and
  removing one lifts reported profit, so the trail cannot be a mutable
  updated_by column alone. Creating and editing keep the created_by/updated_by
  convention shared with suppliers/customers/purchase-orders.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any
from typing import cast as t_cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Expense, ExpenseCategory, User
from pharmaos_api.services import (
    audit_service,
    cashier_service,
    financial_redaction,
    idempotency,
    numbering,
    period_service,
)
from pharmaos_api.timeutil import pharmacy_today

MAX_PAGE_SIZE = 100
PAYMENT_METHODS = frozenset({"cash", "card", "bank_transfer"})


# --------------------------------- categories ---------------------------------


def category_out(c: ExpenseCategory) -> dict[str, object]:
    return {
        "id": str(c.id),
        "name_ar": c.name_ar,
        "name_en": c.name_en,
        "is_active": c.is_active,
    }


async def list_categories(
    session: AsyncSession, *, active_only: bool = False
) -> list[dict[str, object]]:
    conditions = [ExpenseCategory.is_deleted.is_(False)]
    if active_only:
        conditions.append(ExpenseCategory.is_active.is_(True))
    rows = (
        (
            await session.execute(
                select(ExpenseCategory).where(*conditions).order_by(ExpenseCategory.name_ar)
            )
        )
        .scalars()
        .all()
    )
    return [category_out(c) for c in rows]


async def get_category(session: AsyncSession, category_id: uuid.UUID) -> ExpenseCategory:
    category = (
        await session.execute(
            select(ExpenseCategory).where(
                ExpenseCategory.id == category_id, ExpenseCategory.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if category is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Expense category not found.")
    return category


async def create_category(
    session: AsyncSession, *, actor: User, name_ar: str, name_en: str | None = None
) -> ExpenseCategory:
    clean = name_ar.strip()
    if not clean:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="name_ar is required.")
    category = ExpenseCategory(
        name_ar=clean,
        name_en=(name_en.strip() or None) if name_en else None,
        created_by=actor.id,
        updated_by=actor.id,
    )
    session.add(category)
    await session.flush()
    await session.refresh(category)
    return category


async def update_category(
    session: AsyncSession, *, actor: User, category: ExpenseCategory, changes: dict[str, Any]
) -> ExpenseCategory:
    """PATCH semantics — only the provided keys are applied."""
    if "name_ar" in changes:
        clean = str(changes["name_ar"] or "").strip()
        if not clean:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="name_ar is required.")
        category.name_ar = clean
    if "name_en" in changes:
        val = changes["name_en"]
        category.name_en = str(val).strip() or None if val else None
    if "is_active" in changes:
        category.is_active = bool(changes["is_active"])
    category.updated_by = actor.id
    await session.flush()
    await session.refresh(category)
    return category


# ---------------------------------- expenses ----------------------------------


def _expense_out(
    e: Expense, category: ExpenseCategory, *, is_reversed: bool = False
) -> dict[str, object]:
    return {
        "id": str(e.id),
        "branch_id": str(e.branch_id),
        "expense_category_id": str(e.expense_category_id),
        "category_name_ar": category.name_ar,
        "category_name_en": category.name_en,
        "amount": str(e.amount),
        "currency_code": e.currency_code,
        "expense_date": e.expense_date.isoformat(),
        "description": e.description,
        "payment_method": e.payment_method,
        # A REVERSED EXPENSE STAYS IN THE LEDGER AND SAYS SO. It is not hidden from a
        # reader who asks for it: the row happened, and the reversal beside it is the
        # correction. `is_reversed` is what lets a screen stop offering edit and delete
        # on a row that already nets to zero.
        "is_reversed": is_reversed,
        "reverses_expense_id": str(e.reverses_expense_id) if e.reverses_expense_id else None,
        "reversal_reason": e.reversal_reason,
        "created_at": e.created_at.isoformat(),
    }


async def _reversed_ids(session: AsyncSession, expense_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these expenses already have a reversal. One query, not one per row."""
    if not expense_ids:
        return set()
    rows = await session.execute(
        select(Expense.reverses_expense_id).where(Expense.reverses_expense_id.in_(expense_ids))
    )
    return {row[0] for row in rows.all() if row[0] is not None}


async def _active_category_or_422(session: AsyncSession, category_id: uuid.UUID) -> ExpenseCategory:
    category = await get_category(session, category_id)
    if not category.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Expense category is not active.")
    return category


async def _refuse_a_closed_day(
    session: AsyncSession, *, branch_id: uuid.UUID, expense_date: dt.date
) -> None:
    """A closed day takes no new expense (plan ٣.٧).

    The period lock, applied to the one table it was written for. A day whose drawers have been
    counted and closed has a total somebody has read; adding a row to it afterwards rewrites that
    total with no document behind the change. A correction of an expense that already sits in a
    closed day is a REVERSING ENTRY (the ledger's own rule), and the replacement it posts belongs
    to the open period - so this refuses the row, not the correction, and names the day to use.
    """
    closed = await cashier_service.document_day_is_closed(
        session, branch_id=branch_id, day=expense_date
    )
    if closed:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                f"{expense_date.isoformat()} is closed: its drawer was counted and its totals "
                "were reported. A new expense cannot be posted into a closed day - date it in "
                "the open period, or correct the closed day's own row with a reversing entry."
            ),
        )


async def _refuse_a_closed_period(
    session: AsyncSession, *, branch_id: uuid.UUID, expense_date: dt.date
) -> None:
    """A signed month takes no new expense (plan ٥.٣).

    The day lock above answers "was this day counted?"; this answers "was this month reported?".
    They are different questions with different answers: a month can be signed while a particular
    day had no drawer at all, and a day can be closed in a month nobody has signed. The refusal
    names the month and both ways out - date it in the open period, or reverse the row that is
    already there - because those are the only two moves that keep a reported figure honest.
    """
    if not await period_service.period_is_closed(session, branch_id=branch_id, day=expense_date):
        return
    start, end = period_service.month_span(expense_date)
    raise ApiError(
        ErrorCode.VALIDATION_FAILED,
        409,
        message=(
            f"{start:%Y-%m} is closed: its figures were reported. A new expense cannot be dated "
            "into a closed month - date it in the open period, or reverse the row that is "
            "already there (a reversal is the correcting entry, and it is the only row a closed "
            "month accepts)."
        ),
    )


async def create_expense(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    expense_category_id: uuid.UUID,
    amount: Decimal,
    expense_date: dt.date,
    description: str | None = None,
    payment_method: str = "cash",
    idempotency_key: str | None = None,
) -> Expense:
    if amount <= 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Amount must be positive.")
    if payment_method not in PAYMENT_METHODS:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown payment method.")
    branch = await session.get(Branch, branch_id)
    if branch is None or branch.is_deleted:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")
    await _active_category_or_422(session, expense_category_id)
    await _refuse_a_closed_day(session, branch_id=branch_id, expense_date=expense_date)
    await _refuse_a_closed_period(session, branch_id=branch_id, expense_date=expense_date)

    # F-05: an expense is money out; a retry must not book it twice.
    idem_fingerprint: str | None = None
    if idempotency_key is not None:
        idem_fingerprint = idempotency.fingerprint(
            {
                "branch_id": str(branch_id),
                "expense_category_id": str(expense_category_id),
                "amount": str(amount),
                "expense_date": expense_date.isoformat(),
                "description": (description.strip() or None) if description else None,
                "payment_method": payment_method,
            }
        )
        await idempotency.lock(session, branch_id=branch_id, actor_id=actor.id, key=idempotency_key)
        existing = await idempotency.replay(
            session,
            Expense,
            branch_id=branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=idem_fingerprint,
            conflict_message="Idempotency key was already used for a different expense.",
        )
        if existing is not None:
            return t_cast(Expense, existing)

    # C5: a CASH expense taken from the drawer links to the actor's open session (if any) so it
    # reduces that session's expected cash. Card/bank-transfer expenses never touch the drawer, so
    # they carry no session link. Cash leaving the drawer is serialised through the same choke point
    # as a pay-out (lock the session row, then check the live balance under it): without it a cash
    # expense racing a refund or a movement could take the drawer below zero, and the shortage would
    # surface as a phantom overage at close.
    cash_session_id: uuid.UUID | None = None
    if payment_method == "cash":
        drawer = await cashier_service.lock_open_session(
            session, branch_id=branch_id, cashier_id=actor.id
        )
        if drawer is not None:
            await cashier_service.require_drawer_covers(
                session, drawer=drawer, amount=amount, outflow="expense"
            )
            cash_session_id = drawer.id

    # A DOCUMENT NUMBER, FROM THE ONE RULE (20261229000800). The expense used to have none, so two
    # expenses on one day were told apart by their amount and their note - and the accountant's
    # "which expense?" had nothing to quote. insert_numbered is the same allocator the invoice, the
    # credit note and the purchase order use, including the single recovery from a counter that has
    # fallen behind the table.
    expense = await numbering.insert_numbered(
        session,
        branch_id=branch_id,
        doc_type=numbering.EXPENSE,
        constraint="uq_expenses_number",
        allocate=lambda: numbering.next_number(
            session, branch_id=branch_id, doc_type=numbering.EXPENSE
        ),
        build=lambda number: Expense(
            branch_id=branch_id,
            expense_number=number,
            expense_category_id=expense_category_id,
            amount=amount,
            currency_code=branch.currency_code,
            expense_date=expense_date,
            description=(description.strip() or None) if description else None,
            payment_method=payment_method,
            cash_session_id=cash_session_id,
            created_by=actor.id,
            updated_by=actor.id,
            idempotency_key=idempotency_key,
            idempotency_fingerprint=idem_fingerprint,
        ),
        conflict_message="Expense number collision — retry the expense.",
    )
    # insert_numbered returns Any (it builds whatever the caller's lambda builds); the cast states
    # the type this function's own signature promises, and mypy's strict ratchet requires it.
    expense = t_cast(Expense, expense)
    await session.flush()
    await session.refresh(expense)
    # BOOKED MONEY IS AN AUDITED ACT, in the caller's transaction: a row in the ledger with no
    # row in the trail is a payment nobody can account for later.
    await audit_service.record(
        session,
        AuditAction.EXPENSE_CREATED,
        actor=actor,
        branch_id=expense.branch_id,
        entity_type="expense",
        entity_id=expense.id,
        metadata={
            "amount": str(expense.amount),
            "currency": expense.currency_code,
            "expense_category_id": str(expense.expense_category_id),
            "expense_date": expense.expense_date.isoformat(),
            "payment_method": expense.payment_method,
            "cash_session_id": str(expense.cash_session_id) if expense.cash_session_id else None,
        },
    )
    return expense


async def get_expense(session: AsyncSession, expense_id: uuid.UUID) -> Expense:
    expense = (
        await session.execute(
            select(Expense).where(Expense.id == expense_id, Expense.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if expense is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Expense not found.")
    return expense


async def get_expense_out(session: AsyncSession, expense_id: uuid.UUID) -> dict[str, object]:
    row = (
        await session.execute(
            select(Expense, ExpenseCategory)
            .join(ExpenseCategory, ExpenseCategory.id == Expense.expense_category_id)
            .where(Expense.id == expense_id, Expense.is_deleted.is_(False))
        )
    ).first()
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Expense not found.")
    expense, category = row
    reversed_ids = await _reversed_ids(session, [expense.id])
    return _expense_out(expense, category, is_reversed=expense.id in reversed_ids)


async def reverse_expense(
    session: AsyncSession, *, actor: User, expense: Expense, reason: str
) -> Expense:
    """Post the reversing entry for `expense`: the same expense, opposite sign.

    THE CORRECTION IS A ROW, NOT AN EDIT. Both `update_expense` and `delete_expense`
    end here, because an expense that has been booked cannot stop having been booked:
    what changed is that it was reversed.

    The reversal carries the original's branch, category, date, method and drawer, so
    every grouping a report uses nets to zero through the SUM(amount) that already
    exists - there is no second subtraction to keep in step, and the same list is
    enforced in the database by expenses_reversal_paired(), so this function is not
    the only thing holding the pair together.

    A REVERSAL IS DATED IN THE OPEN PERIOD WHEN THE ROW IT CORRECTS IS IN A CLOSED ONE
    (plan 5.3, 20261230009000). The closed month's total is what somebody signed, and it
    stays that: the correction lands in the open month, which then carries both the
    reversal and the replacement. While the original's month is still open, the reversal
    keeps the original's own date and drawer, so a correction inside one open month still
    nets to zero where it was booked.

    A cash expense's reversal is money back INTO a drawer, and cash that comes back has
    to go into a drawer that is open, because that is where the money physically is. So a
    cash reversal of a row in a closed month names the actor's OPEN drawer and is refused,
    with a sentence naming what is missing, when there is none. Linking it to the closed
    shift instead would leave that shift's frozen `expected_cash` and its live
    recomputation permanently disagreeing by the reversal.
    """
    if expense.reverses_expense_id is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="This row is itself a reversal; reverse the expense it corrected instead.",
        )
    existing = (
        await session.execute(select(Expense.id).where(Expense.reverses_expense_id == expense.id))
    ).scalar_one_or_none()
    if existing is not None:
        raise ApiError(
            ErrorCode.EXPENSE_ALREADY_REVERSED,
            409,
            message="This expense has already been reversed.",
        )
    reason = (reason or "").strip()
    if not reason:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A reversal must say why.")

    # A REVERSAL IS A DOCUMENT TOO (20261229000800): the paper that takes money back has to be
    # quotable, and reusing the original's number would make one number point at two rows.
    # WHERE THE CORRECTION LANDS. A row in a closed month is corrected in the OPEN month:
    # the signed month's total never moves again. A row in an open month keeps its own date
    # and drawer, which is the behaviour every existing correction already relies on.
    original_month_is_closed = await period_service.period_is_closed(
        session, branch_id=expense.branch_id, day=expense.expense_date
    )
    reversal_date = expense.expense_date
    reversal_session_id = expense.cash_session_id
    if original_month_is_closed:
        reversal_date = pharmacy_today()
        if await period_service.period_is_closed(
            session, branch_id=expense.branch_id, day=reversal_date
        ):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message=(
                    "This expense sits in a closed month, so its reversal has to be dated in an "
                    f"open one, and {reversal_date:%Y-%m} is closed as well. Reopen that month "
                    "first (finance > periods > reopen, with a reason), then reverse this expense."
                ),
            )
        if expense.payment_method == "cash" and expense.cash_session_id is not None:
            open_drawer = await cashier_service.get_open_session(
                session, branch_id=expense.branch_id, cashier_id=actor.id
            )
            if open_drawer is None:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED,
                    409,
                    message=(
                        "No drawer is open to receive this cash. The expense sits in a closed "
                        "month and was paid out of a drawer that has since been counted, so the "
                        "money goes back into a drawer that is open now: open a shift "
                        "(cashier > open session) and reverse the expense again."
                    ),
                )
            reversal_session_id = open_drawer.id
        else:
            reversal_session_id = None

    reversal = await numbering.insert_numbered(
        session,
        branch_id=expense.branch_id,
        doc_type=numbering.EXPENSE,
        constraint="uq_expenses_number",
        allocate=lambda: numbering.next_number(
            session, branch_id=expense.branch_id, doc_type=numbering.EXPENSE
        ),
        build=lambda number: Expense(
            branch_id=expense.branch_id,
            expense_number=number,
            expense_category_id=expense.expense_category_id,
            amount=-Decimal(expense.amount),
            currency_code=expense.currency_code,
            expense_date=reversal_date,
            description=f"Reversal of {expense.id}",
            payment_method=expense.payment_method,
            cash_session_id=reversal_session_id,
            reverses_expense_id=expense.id,
            reversal_reason=reason[:500],
            created_by=actor.id,
            updated_by=actor.id,
        ),
        conflict_message="Expense number collision — retry the reversal.",
    )
    reversal = t_cast(Expense, reversal)
    await session.flush()
    await session.refresh(reversal)
    return reversal


#: The fields that can move a total. Everything else about an expense is either
#: frozen by the update guard or, for `description`, not money.
_FINANCIAL_FIELDS = frozenset({"expense_category_id", "amount", "expense_date", "payment_method"})


async def update_expense(
    session: AsyncSession, *, actor: User, expense: Expense, changes: dict[str, Any]
) -> Expense:
    """A correction, not an edit.

    `description` is the only field that moves in place: it explains the row and
    cannot change a total. Every field that CAN move a total - amount, category, date,
    method - is corrected the way the ledger corrects things: the row in hand is
    reversed, and the corrected expense is a new row. The caller gets the corrected
    row back; the original stays with its reversal beside it, so a report of what was
    booked that day still adds up.

    Everything is validated BEFORE the reversal is written: a refused correction must
    not leave a reversal in the ledger with no corrected row to explain it.
    """
    financial = financial_redaction.keep_only(changes, _FINANCIAL_FIELDS)
    if not financial:
        if "description" in changes:
            val = changes["description"]
            before = expense.description
            expense.description = str(val).strip() or None if val else None
            expense.updated_by = actor.id
            await session.flush()
            # The amounts did not move, and the row says so with both of them equal rather than
            # leaving a reader to work out whether "corrected" meant money.
            await audit_service.record(
                session,
                AuditAction.EXPENSE_CORRECTED,
                actor=actor,
                branch_id=expense.branch_id,
                entity_type="expense",
                entity_id=expense.id,
                metadata={
                    "changed": ["description"],
                    "amount_before": str(expense.amount),
                    "amount_after": str(expense.amount),
                    "description_before": before,
                    "description_after": expense.description,
                },
            )
            await session.refresh(expense)
        return expense

    merged: dict[str, Any] = {
        "expense_category_id": expense.expense_category_id,
        "amount": Decimal(expense.amount),
        "expense_date": expense.expense_date,
        "description": expense.description,
        "payment_method": expense.payment_method,
    }
    if "expense_category_id" in financial:
        category_id = uuid.UUID(str(financial["expense_category_id"]))
        await _active_category_or_422(session, category_id)
        merged["expense_category_id"] = category_id
    if "amount" in financial:
        amount = Decimal(str(financial["amount"]))
        if amount <= 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Amount must be positive.")
        merged["amount"] = amount
    if "expense_date" in financial:
        merged["expense_date"] = financial["expense_date"]
    if "payment_method" in financial:
        method = str(financial["payment_method"])
        if method not in PAYMENT_METHODS:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown payment method.")
        merged["payment_method"] = method
    if "description" in changes:
        val = changes["description"]
        merged["description"] = str(val).strip() or None if val else None

    # THE PERIOD LOCK ON THE EXPENSE (plan ٣.٧). The row in a closed day is corrected by the
    # reversing pair below, never by an edit; the CORRECTED row it produces is a new expense, and
    # a new expense may not be posted into a day that has already been announced. The refusal
    # lands before the reversal is written, so a refused correction leaves no orphan entry.
    await _refuse_a_closed_day(
        session, branch_id=expense.branch_id, expense_date=merged["expense_date"]
    )
    await _refuse_a_closed_period(
        session, branch_id=expense.branch_id, expense_date=merged["expense_date"]
    )

    # The drawer only pays the DIFFERENCE. The reversal puts the old amount back, so
    # the cash actually leaving the drawer is what the correction adds - and when the
    # correction moves an expense into cash for the first time, all of it does.
    corrected_method = merged["payment_method"]
    cash_session_id: uuid.UUID | None = None
    if corrected_method == "cash":
        if expense.payment_method == "cash":
            cash_session_id = expense.cash_session_id
            delta = merged["amount"] - Decimal(expense.amount)
        else:
            delta = merged["amount"]
        drawer = await cashier_service.lock_open_session(
            session, branch_id=expense.branch_id, cashier_id=actor.id
        )
        if drawer is not None:
            if delta > 0:
                await cashier_service.require_drawer_covers(
                    session, drawer=drawer, amount=delta, outflow="expense"
                )
            cash_session_id = drawer.id

    await reverse_expense(session, actor=actor, expense=expense, reason="corrected")

    corrected = Expense(
        branch_id=expense.branch_id,
        currency_code=expense.currency_code,
        cash_session_id=cash_session_id,
        created_by=actor.id,
        updated_by=actor.id,
        **merged,
    )
    session.add(corrected)
    await session.flush()
    await session.refresh(corrected)
    # THE CORRECTION NAMES BOTH SIDES AND BOTH ROWS. The original is reversed rather than edited,
    # so a reader who only has this entry must be able to see what was booked, what replaced it,
    # and which two rows carry them.
    await audit_service.record(
        session,
        AuditAction.EXPENSE_CORRECTED,
        actor=actor,
        branch_id=expense.branch_id,
        entity_type="expense",
        entity_id=expense.id,
        metadata={
            "changed": sorted(financial),
            "amount_before": str(expense.amount),
            "amount_after": str(corrected.amount),
            "currency": expense.currency_code,
            "expense_category_id_before": str(expense.expense_category_id),
            "expense_category_id_after": str(corrected.expense_category_id),
            "expense_date_before": expense.expense_date.isoformat(),
            "expense_date_after": corrected.expense_date.isoformat(),
            "payment_method_before": expense.payment_method,
            "payment_method_after": corrected.payment_method,
            "corrected_expense_id": str(corrected.id),
        },
    )
    return corrected


async def delete_expense(
    session: AsyncSession, *, actor: User, expense: Expense, reason: str | None = None
) -> Expense:
    """`DELETE /finance/expenses/{id}` reverses the expense; it does not remove it.

    The row stays, because it happened: the day it was booked was short by exactly
    that amount, and a row that vanishes takes the explanation with it. What changes
    is that the ledger now holds the reversal too, so every total that summed the
    expense sums it back out. The audit entry names the reversal.
    """
    reversal = await reverse_expense(
        session, actor=actor, expense=expense, reason=reason or "removed by a user, no reason given"
    )
    await audit_service.record(
        session,
        AuditAction.EXPENSE_DELETED,
        actor=actor,
        branch_id=expense.branch_id,
        entity_type="expense",
        entity_id=expense.id,
        metadata={
            "amount": str(expense.amount),
            "currency": expense.currency_code,
            "expense_date": expense.expense_date.isoformat(),
            "payment_method": expense.payment_method,
            "reversal_id": str(reversal.id),
            "reversal_reason": reversal.reversal_reason,
        },
    )
    await session.flush()
    return reversal


async def list_expenses(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    category_id: uuid.UUID | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    skip: int = 0,
    limit: int = 50,
    include_reversed: bool = False,
) -> tuple[list[dict[str, object]], int]:
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    # A reversal is the mechanism, not a second expense to read: the working list shows
    # the expenses that still count. The ledger keeps both rows, and every total sums
    # both, so the net is right without a negative line for a reader to interpret.
    # `include_reversed` is how a caller asks for the history back.
    conditions = [
        Expense.branch_id == branch_id,
        Expense.is_deleted.is_(False),
        Expense.reverses_expense_id.is_(None),
    ]
    if category_id is not None:
        conditions.append(Expense.expense_category_id == category_id)
    if date_from is not None:
        conditions.append(Expense.expense_date >= date_from)
    if date_to is not None:
        conditions.append(Expense.expense_date <= date_to)
    if not include_reversed:
        # The page's count has to agree with the rows it pages through, or a list that
        # shows three expenses says four.
        conditions.append(
            Expense.id.not_in(
                select(Expense.reverses_expense_id).where(Expense.reverses_expense_id.is_not(None))
            )
        )
    total = (await session.execute(select(func.count(Expense.id)).where(*conditions))).scalar_one()
    rows = (
        await session.execute(
            select(Expense, ExpenseCategory)
            .join(ExpenseCategory, ExpenseCategory.id == Expense.expense_category_id)
            .where(*conditions)
            .order_by(Expense.expense_date.desc(), Expense.created_at.desc(), Expense.id)
            .offset(max(skip, 0))
            .limit(capped)
        )
    ).all()
    reversed_ids = await _reversed_ids(session, [e.id for e, _c in rows])
    out = [
        _expense_out(e, c, is_reversed=e.id in reversed_ids)
        for e, c in rows
        if include_reversed or e.id not in reversed_ids
    ]
    return out, int(total)
