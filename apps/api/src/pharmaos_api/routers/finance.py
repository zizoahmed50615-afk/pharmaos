"""Expenses + categories endpoints (P2-M9).

A SINGLE permission (`finance.expenses`) gates every route here — CLAUDE.md's
matrix does not split this domain into view/create/edit tiers the way it does
for prescriptions.*, so there is only one dependency to apply.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal, TypedDict

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import AccountingPeriod, User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import expense_service as svc
from pharmaos_api.services import gl_service, idempotency, period_service
from pharmaos_api.timeutil import pharmacy_today

router = APIRouter(prefix="/api/v1", tags=["finance"])

_finance = Depends(require_permission("finance.expenses"))
# CLOSING AND REOPENING A MONTH IS ITS OWN ACT (20261230009000). `finance.expenses` is what a
# bookkeeper holds - it lets somebody record what was spent. `finance.periods` is the month
# signature, and it is separate so a pharmacy can give one without the other: the person who
# enters the expenses is not necessarily the person who signs the month they add up to.
# Everything else on this router stays behind `finance.expenses`.
_periods = Depends(require_permission("finance.periods"))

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


class PeriodMonthData(BaseModel):
    """One month of one branch, as the screen reads it: signed or not, and what it holds."""

    period_id: uuid.UUID | None
    period_start: dt.date
    period_end: dt.date
    status: str
    closed_at: dt.datetime | None
    closed_by: uuid.UUID | None
    expenses_total: str
    expenses_count: int
    open_drawers: int


class PeriodListData(BaseModel):
    today: dt.date
    #: The months that hold money and were never signed. This is the LIST THE SCREEN LEADS WITH,
    #: not a footnote: a pharmacy that has never closed a month must not be able to miss it.
    unclosed: list[PeriodMonthData]
    periods: list[PeriodMonthData]


class PeriodReadingData(BaseModel):
    """What a month totals RIGHT NOW, so the close button can show it before it is pressed."""

    period_start: dt.date
    period_end: dt.date
    status: str
    expenses_total: str
    expenses_count: int
    #: Which drawers are still open, by business day. A month cannot be signed while a shift in
    #: it is still counting, and the refusal names them rather than saying "somewhere".
    open_drawers: list[dict[str, str]]


class PeriodMonthOut(BaseModel):
    success: Literal[True]
    data: PeriodMonthData


class PeriodListOut(BaseModel):
    success: Literal[True]
    data: PeriodListData


class PeriodReadingOut(BaseModel):
    success: Literal[True]
    data: PeriodReadingData


class PeriodCloseIn(BaseModel):
    branch_id: uuid.UUID
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    #: THE SIGNATURE IS A READING. The person saw a total; if the month moved between reading and
    #: pressing, the close is refused and they read it again. A close that signs a figure nobody
    #: saw is the same lie as announcing a total no count produced.
    expected_total: Decimal


class PeriodReopenIn(BaseModel):
    #: The reason and the name, in the UI as well as the database: the constraint is only a
    #: control if the person typing it feels it.
    reason: str = Field(min_length=5, max_length=500)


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


# ---- The period screen (plan ٥.٣) ----
#
# READING a month is the same permission as the rest of the finance domain (`finance.expenses`):
# anybody who can record what was spent can see what the month adds up to. SIGNING it is a second
# tier, `finance.periods`, added in 20261230009000 - the tier this comment used to argue against,
# and the argument stopped being true the moment the permission existed. A bookkeeper records
# expenses; a manager signs the month. A cashier holds neither.


class MonthReading(TypedDict):
    """What one branch-month totals before anybody signs it.

    The keys were `dict[str, object]`, so every reader of `open_drawers`, `expenses_total` and
    `expenses_count` received an `object` and the type checker could not see the arithmetic or the
    length that was obviously safe. The shape is stated here instead.
    """

    period_start: dt.date
    period_end: dt.date
    status: str
    expenses_total: str
    expenses_count: int
    open_drawers: list[dict[str, str]]


async def _month_reading(
    session: AsyncSession, *, branch_id: uuid.UUID, year: int, month: int
) -> MonthReading:
    start = dt.date(year, month, 1)
    _, end = period_service.month_span(start)
    row = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0), count(*) FROM expenses"
                " WHERE branch_id = :b AND expense_date BETWEEN :s AND :e"
            ),
            {"b": branch_id, "s": start, "e": end},
        )
    ).one()
    drawers = (
        await session.execute(
            text(
                "SELECT id::text, business_day::text FROM cash_sessions"
                " WHERE branch_id = :b AND status = 'open' AND business_day BETWEEN :s AND :e"
                " ORDER BY business_day"
            ),
            {"b": branch_id, "s": start, "e": end},
        )
    ).all()
    period = await period_service.period_for(session, branch_id=branch_id, day=start)
    return {
        "period_start": start,
        "period_end": end,
        "status": period.status if period else "open",
        "expenses_total": f"{row[0]:.2f}",
        "expenses_count": int(row[1]),
        "open_drawers": [{"session_id": d[0], "business_day": d[1]} for d in drawers],
    }


@router.get("/finance/periods", response_model=PeriodListOut)
async def list_periods(
    branch_id: uuid.UUID = Query(...),
    months: int = Query(default=12, ge=1, le=36),
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _finance,
) -> dict[str, object]:
    """The last `months` months for one branch, and the unclosed ones called out separately."""
    today = pharmacy_today()
    periods: list[dict[str, object]] = []
    unclosed: list[dict[str, object]] = []
    cursor = today.replace(day=1)
    for _i in range(months):
        reading = await _month_reading(
            session, branch_id=branch_id, year=cursor.year, month=cursor.month
        )
        period = await period_service.period_for(session, branch_id=branch_id, day=cursor)
        periods.append(
            {
                **reading,
                "open_drawers": len(reading["open_drawers"]),
                "period_id": period.id if period else None,
                "closed_at": period.closed_at if period else None,
                "closed_by": period.closed_by if period else None,
            }
        )
        if reading["status"] != "closed" and reading["expenses_count"]:
            unclosed.append(periods[-1])
        cursor = (cursor - dt.timedelta(days=1)).replace(day=1)
    for row in await period_service.unclosed_past_periods(
        session, branch_id=branch_id, today=today
    ):
        start = row["period_start"]
        if isinstance(start, dt.date) and not any(p["period_start"] == start for p in unclosed):
            unclosed.append(
                {
                    "period_id": None,
                    "period_start": start,
                    "period_end": row["period_end"],
                    "status": "open",
                    "closed_at": None,
                    "closed_by": None,
                    "expenses_total": "0.00",
                    "expenses_count": int(row["expenses"]),
                    "open_drawers": 0,
                }
            )
    return success_envelope({"today": today, "unclosed": unclosed, "periods": periods})


@router.get("/finance/periods/{year}/{month}/reading", response_model=PeriodReadingOut)
async def read_period(
    year: int,
    month: int,
    branch_id: uuid.UUID = Query(...),
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _finance,
) -> dict[str, object]:
    """What the month totals before anybody signs it - the figure the close button shows."""
    reading = await _month_reading(session, branch_id=branch_id, year=year, month=month)
    return success_envelope(reading)


@router.post("/finance/periods/close", response_model=PeriodMonthOut)
async def close_period(
    body: PeriodCloseIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _periods,
) -> dict[str, object]:
    enforce_csrf(request)
    day = dt.date(body.year, body.month, 1)
    reading = await _month_reading(
        session, branch_id=body.branch_id, year=body.year, month=body.month
    )
    if Decimal(reading["expenses_total"]) != body.expected_total:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                f"{body.year}-{body.month:02d} changed since you read it: you read "
                f"{body.expected_total:.2f} and it is {reading['expenses_total']} now. Read it "
                "again before signing it - a signature on a figure nobody saw is not a signature."
            ),
        )
    # The request owns the transaction and commits once when the route returns; flush only.
    period = await period_service.close_period(
        session, actor=user, branch_id=body.branch_id, day=day
    )
    await session.flush()
    refreshed = await _month_reading(
        session, branch_id=body.branch_id, year=body.year, month=body.month
    )
    return success_envelope(
        {
            **refreshed,
            "open_drawers": len(refreshed["open_drawers"]),
            "period_id": period.id,
            "closed_at": period.closed_at,
            "closed_by": period.closed_by,
        }
    )


@router.post("/finance/periods/{period_id}/reopen", response_model=PeriodMonthOut)
async def reopen_period(
    period_id: uuid.UUID,
    body: PeriodReopenIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _periods,
) -> dict[str, object]:
    enforce_csrf(request)
    period = await session.get(AccountingPeriod, period_id)
    if period is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="Unknown period.")
    period = await period_service.reopen_period(
        session, actor=user, period=period, reason=body.reason
    )
    await session.flush()
    reading = await _month_reading(
        session,
        branch_id=period.branch_id,
        year=period.period_start.year,
        month=period.period_start.month,
    )
    return success_envelope(
        {
            **reading,
            "open_drawers": len(reading["open_drawers"]),
            "period_id": period.id,
            "closed_at": period.closed_at,
            "closed_by": period.closed_by,
        }
    )


# --------------------------------- general ledger ---------------------------------


class GlTrialBalanceRow(BaseModel):
    """One account's four figures. Money travels as a string, like every other amount here."""

    code: str
    name_ar: str
    normal_balance: str
    opening: str
    opening_signed: str
    debit: str
    credit: str
    closing: str
    closing_signed: str


class GlTrialBalanceData(BaseModel):
    start: dt.date | None
    end: dt.date | None
    branch_id: str | None
    rows: list[GlTrialBalanceRow]
    total_debit: str
    total_credit: str
    #: Whether the period's total debit and total credit match. A trial balance that does not close
    #: is a ledger that does not add up, and the report says so rather than letting the reader add
    #: the column up and wonder.
    closes: bool


class GlTrialBalanceOut(BaseModel):
    success: Literal[True]
    data: GlTrialBalanceData


def _money(value: Decimal) -> str:
    return f"{value:.4f}"


@router.get("/finance/gl/trial-balance", response_model=GlTrialBalanceOut)
async def gl_trial_balance(
    start: dt.date | None = Query(default=None),
    end: dt.date | None = Query(default=None),
    branch_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _finance,
) -> dict[str, object]:
    """FIN-D02: opening / debit movement / credit movement / closing, for one period and scope.

    THE ROUTE ADDS NO ARITHMETIC. It formats what ``gl_service.trial_balance`` returns and states
    whether the totals match; a second implementation here is how a screen and a report end up
    disagreeing about the same ledger.
    """
    rows = await gl_service.trial_balance(session, branch_id=branch_id, start=start, end=end)
    total_debit = sum((row["debit"] for row in rows), Decimal("0"))
    total_credit = sum((row["credit"] for row in rows), Decimal("0"))
    return success_envelope(
        {
            "start": start,
            "end": end,
            "branch_id": str(branch_id) if branch_id is not None else None,
            "rows": [
                {
                    "code": row["code"],
                    "name_ar": row["name_ar"],
                    "normal_balance": row["normal_balance"],
                    "opening": _money(row["opening"]),
                    "opening_signed": _money(row["opening_signed"]),
                    "debit": _money(row["debit"]),
                    "credit": _money(row["credit"]),
                    "closing": _money(row["closing"]),
                    "closing_signed": _money(row["closing_signed"]),
                }
                for row in rows
            ],
            "total_debit": _money(total_debit),
            "total_credit": _money(total_credit),
            "closes": total_debit == total_credit,
        }
    )
