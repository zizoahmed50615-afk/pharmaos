"""Expenses + categories endpoints (P2-M9).

A SINGLE permission (`finance.expenses`) gates every route here — CLAUDE.md's
matrix does not split this domain into view/create/edit tiers the way it does
for prescriptions.*, so there is only one dependency to apply.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import expense_service as svc
from pharmaos_api.services import idempotency

router = APIRouter(prefix="/api/v1", tags=["finance"])

_finance = Depends(require_permission("finance.expenses"))

_PAYMENT_METHOD_PATTERN = "^(cash|card|bank_transfer)$"


class ExpenseCategoryIn(BaseModel):
    name_ar: str = Field(min_length=1, max_length=120)
    name_en: str | None = Field(default=None, max_length=120)


class ExpenseCategoryPatchIn(BaseModel):
    name_ar: str | None = Field(default=None, min_length=1, max_length=120)
    name_en: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None


class ExpenseIn(BaseModel):
    branch_id: uuid.UUID
    expense_category_id: uuid.UUID
    amount: Decimal = Field(gt=0, le=Decimal("10000000"))
    expense_date: dt.date
    description: str | None = Field(default=None, max_length=500)
    payment_method: str = Field(default="cash", pattern=_PAYMENT_METHOD_PATTERN)
    # F-05: an expense is money out; a retry must not book it twice.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class ExpensePatchIn(BaseModel):
    expense_category_id: uuid.UUID | None = None
    amount: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"))
    expense_date: dt.date | None = None
    description: str | None = Field(default=None, max_length=500)
    payment_method: str | None = Field(default=None, pattern=_PAYMENT_METHOD_PATTERN)


# --------------------------------- categories ---------------------------------


class ExpenseCategoryData(BaseModel):
    """One expense category. `name_en` is nullable - a pharmacy that only ever typed the Arabic
    name has no English one, and inventing one would put a translation nobody chose on a report."""

    id: str
    name_ar: str
    name_en: str | None
    is_active: bool


class ExpenseData(BaseModel):
    """One recorded expense, with its category's names attached.

    `amount` is a string because it is a stored decimal, and the category names travel with the
    row so a report never has to join to label a line.
    """

    id: str
    branch_id: str
    expense_category_id: str
    category_name_ar: str
    category_name_en: str | None
    amount: str
    currency_code: str
    expense_date: str
    description: str | None
    payment_method: str
    created_at: str
    # THE SERVICE PRODUCES THESE AND THE MODEL DROPPED THEM. _expense_out has returned
    # `is_reversed` and `reversal_reason` since the ledger correction work, and this model did not
    # declare them, so FastAPI filtered both away and every screen received an expense with no way
    # to know it had been corrected - the edit and delete controls stayed offered on a reversed row.
    # Found by test_response_key_audit_cycle, which compares what handlers produce against what
    # their response models declare. Nothing failed loudly, which is the point.
    is_reversed: bool = False
    #: Set on the reversing row itself: which expense it corrects. A screen that lists expenses
    #: needs it to tell a reversal from an ordinary row, and the model was dropping it too.
    reverses_expense_id: str | None = None
    reversal_reason: str | None = None


class ExpensePageMetaData(BaseModel):
    page: int
    total: int
    per_page: int


class ExpenseDeletedData(BaseModel):
    """What a DELETE did: the expense was REVERSED, not removed.

    The field used to be `deleted: true`, which described the row as gone when the row
    was still there and the ledger held a reversal beside it. The pair is the answer:
    `reversed` says the expense no longer counts, `reversal_id` is the row that says why.
    """

    reversed: bool
    reversal_id: str


class ExpenseCategoryListOut(BaseModel):
    success: Literal[True]
    data: list[ExpenseCategoryData]


class ExpenseCategoryOut(BaseModel):
    success: Literal[True]
    data: ExpenseCategoryData


class ExpenseListOut(BaseModel):
    success: Literal[True]
    data: list[ExpenseData]
    meta: ExpensePageMetaData


class ExpenseOut(BaseModel):
    success: Literal[True]
    data: ExpenseData


class ExpenseDeletedOut(BaseModel):
    success: Literal[True]
    data: ExpenseDeletedData


@router.get("/finance/expense-categories", response_model=ExpenseCategoryListOut)
async def list_expense_categories(
    active_only: bool = Query(default=False),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _finance,
) -> dict[str, object]:
    rows = await svc.list_categories(session, active_only=active_only)
    return success_envelope(rows)


@router.post("/finance/expense-categories", response_model=ExpenseCategoryOut)
async def create_expense_category(
    body: ExpenseCategoryIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _finance,
) -> dict[str, object]:
    enforce_csrf(request)
    category = await svc.create_category(
        session, actor=actor, name_ar=body.name_ar, name_en=body.name_en
    )
    return success_envelope(svc.category_out(category))


@router.patch("/finance/expense-categories/{category_id}", response_model=ExpenseCategoryOut)
async def update_expense_category(
    category_id: uuid.UUID,
    body: ExpenseCategoryPatchIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _finance,
) -> dict[str, object]:
    enforce_csrf(request)
    category = await svc.get_category(session, category_id)
    updated = await svc.update_category(
        session, actor=actor, category=category, changes=body.model_dump(exclude_unset=True)
    )
    return success_envelope(svc.category_out(updated))


# ---------------------------------- expenses ----------------------------------


@router.get("/finance/expenses", response_model=ExpenseListOut)
async def list_expenses(
    branch_id: uuid.UUID = Query(),
    category_id: uuid.UUID | None = Query(default=None),
    date_from: dt.date | None = Query(default=None),
    date_to: dt.date | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _finance,
) -> dict[str, object]:
    rows, total = await svc.list_expenses(
        session,
        branch_id=branch_id,
        category_id=category_id,
        date_from=date_from,
        date_to=date_to,
        skip=skip,
        limit=limit,
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


@router.post("/finance/expenses", response_model=ExpenseOut)
async def create_expense(
    body: ExpenseIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _finance,
) -> dict[str, object]:
    enforce_csrf(request)
    idem_key = idempotency.normalize_key(
        body_key=body.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    expense = await svc.create_expense(
        session,
        actor=actor,
        idempotency_key=idem_key,
        branch_id=body.branch_id,
        expense_category_id=body.expense_category_id,
        amount=body.amount,
        expense_date=body.expense_date,
        description=body.description,
        payment_method=body.payment_method,
    )
    return success_envelope(await svc.get_expense_out(session, expense.id))


@router.get("/finance/expenses/{expense_id}", response_model=ExpenseOut)
async def get_expense(
    expense_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _finance,
) -> dict[str, object]:
    return success_envelope(await svc.get_expense_out(session, expense_id))


@router.patch("/finance/expenses/{expense_id}", response_model=ExpenseOut)
async def update_expense(
    expense_id: uuid.UUID,
    body: ExpensePatchIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _finance,
) -> dict[str, object]:
    enforce_csrf(request)
    expense = await svc.get_expense(session, expense_id)
    # A correction returns the CORRECTED row, which is a new row: the original is
    # reversed, not rewritten. A description-only edit returns the same row.
    corrected = await svc.update_expense(
        session, actor=actor, expense=expense, changes=body.model_dump(exclude_unset=True)
    )
    return success_envelope(await svc.get_expense_out(session, corrected.id))


@router.delete("/finance/expenses/{expense_id}", response_model=ExpenseDeletedOut)
async def delete_expense(
    expense_id: uuid.UUID,
    request: Request,
    reason: str | None = Query(default=None, max_length=500),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _finance,
) -> dict[str, object]:
    """Reverse the expense. The row stays; the reversal is what takes it out of the totals."""
    enforce_csrf(request)
    expense = await svc.get_expense(session, expense_id)
    reversal = await svc.delete_expense(session, actor=actor, expense=expense, reason=reason)
    return success_envelope({"reversed": True, "reversal_id": str(reversal.id)})
