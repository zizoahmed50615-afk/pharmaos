"""Receivables endpoints (WAVE 2 / D-03): debtors, customer account statement,
collections and the per-customer credit limit.

Permissions (packages/shared/permissions.ts):
  view      = receivables.view      (super_admin, branch_manager, pharmacist, cashier)
  collect   = receivables.collect   (super_admin, branch_manager, cashier)
  set limit = receivables.set_limit (super_admin, branch_manager)
Branch isolation: `customer_id` path/body and `branch_id` are registered with the
central branch_scope_guard; mutations also enforce CSRF.
"""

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
from pharmaos_api.services import idempotency, store_credit_service
from pharmaos_api.services import receivables_service as svc

router = APIRouter(prefix="/api/v1", tags=["receivables"])

_view = Depends(require_permission("receivables.view"))
_collect = Depends(require_permission("receivables.collect"))
_set_limit = Depends(require_permission("receivables.set_limit"))


class CollectionIn(BaseModel):
    branch_id: uuid.UUID
    amount: Decimal = Field(gt=0, le=Decimal("10000000"))
    method: str = Field(pattern="^(cash|card)$")
    note: str | None = Field(default=None, max_length=200)
    # F-05: collecting a debt twice is money the customer did not owe.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class CreditLimitIn(BaseModel):
    # null = credit not allowed for this customer.
    credit_limit: Decimal | None = Field(default=None, ge=0, le=Decimal("10000000"))


class DebtorData(BaseModel):
    """A customer who owes money. `credit_limit` is null when none was agreed, and `phone` is
    null for a walk-in account recorded without one."""

    customer_id: str
    name: str
    phone: str | None
    credit_limit: str | None
    balance: str


class DebtorsData(BaseModel):
    """`total_outstanding` is the sum the branch is owed, so a screen never adds the rows itself
    and gets a different number after rounding."""

    total: int
    total_outstanding: str
    debtors: list[DebtorData]


class DebtorsOut(BaseModel):
    success: Literal[True]
    data: DebtorsData


@router.get("/receivables/debtors", response_model=DebtorsOut)
async def list_debtors(
    branch_id: uuid.UUID = Query(),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await svc.debtors(session, branch_id=branch_id, skip=skip, limit=limit))


class LedgerEntryData(BaseModel):
    """One movement on a customer's account: a credit sale, a payment, a return.

    `amount` is signed, and the sign is the meaning: a charge increases what is owed and a
    payment reduces it. `invoice_id` and `return_id` are null for an entry that has neither -
    a manual adjustment - and `method` is null for anything that is not a payment.
    """

    id: str
    entry_type: str
    amount: str
    invoice_id: str | None
    return_id: str | None
    method: str | None
    note: str | None
    created_at: str


class CustomerLedgerData(BaseModel):
    """The statement: the balance, the credit limit and the entries behind them.

    `credit_limit` is null for a customer with no limit set, which is not the same as a limit
    of zero - one means no ceiling was agreed, the other means nothing may be owed.
    """

    customer_id: str
    name: str
    credit_limit: str | None
    balance: str
    # The part of `balance` that rests on an opening balance nobody approved yet, and
    # the credit available with it counted. A screen that shows only `balance` and
    # `credit_limit` hides a debt the pharmacy is about to lend against.
    unapproved_opening: str
    available: str | None
    available_on_posted_only: str | None
    total: int
    entries: list[LedgerEntryData]


class StoreCreditEntryData(BaseModel):
    id: str
    entry_type: str
    amount: str
    invoice_id: str | None
    return_id: str | None
    created_at: str


class StoreCreditStatementData(BaseModel):
    customer_id: str
    balance: str
    entries: list[StoreCreditEntryData]


class CollectionData(BaseModel):
    """A recorded payment against a debt.

    `amount` is the payment as a positive number and `balance` is what remains after it, so a
    client never has to derive either from the other. `cash_session_id` ties the payment to the
    drawer it went into, and is null when no session was open.
    """

    entry_id: str
    customer_id: str
    amount: str
    method: str
    balance: str
    cash_session_id: str | None


class CreditLimitData(BaseModel):
    customer_id: str
    credit_limit: str | None
    balance: str


class CustomerLedgerOut(BaseModel):
    success: Literal[True]
    data: CustomerLedgerData


class StoreCreditStatementOut(BaseModel):
    success: Literal[True]
    data: StoreCreditStatementData


class CollectionOut(BaseModel):
    success: Literal[True]
    data: CollectionData


class CreditLimitOut(BaseModel):
    success: Literal[True]
    data: CreditLimitData


@router.get("/customers/{customer_id}/ledger", response_model=CustomerLedgerOut)
async def customer_ledger(
    customer_id: uuid.UUID,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(
        await svc.statement(session, customer_id=customer_id, skip=skip, limit=limit)
    )


@router.get("/customers/{customer_id}/store-credit", response_model=StoreCreditStatementOut)
async def customer_store_credit(
    customer_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Store-credit balance + entries (issued by returns, spent at the POS)."""
    return success_envelope(
        await store_credit_service.statement(session, customer_id=customer_id, limit=limit)
    )


@router.post("/customers/{customer_id}/collections", response_model=CollectionOut)
async def collect_payment(
    customer_id: uuid.UUID,
    payload: CollectionIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _collect,
) -> dict[str, object]:
    enforce_csrf(request)
    idem_key = idempotency.normalize_key(
        body_key=payload.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    result = await svc.collect(
        session,
        actor=user,
        idempotency_key=idem_key,
        customer_id=customer_id,
        branch_id=payload.branch_id,
        amount=payload.amount,
        method=payload.method,
        note=payload.note,
    )
    return success_envelope(result)


@router.put("/customers/{customer_id}/credit-limit", response_model=CreditLimitOut)
async def update_credit_limit(
    customer_id: uuid.UUID,
    payload: CreditLimitIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _set_limit,
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(
        await svc.set_credit_limit(
            session, actor=user, customer_id=customer_id, limit=payload.credit_limit
        )
    )
