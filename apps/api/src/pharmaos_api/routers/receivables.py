"""Receivables endpoints (WAVE 2 / D-03): debtors, customer account statement,
collections and the per-customer credit limit.

Permissions (packages/shared/permissions.ts):
  view      = receivables.view      (super_admin, branch_manager, pharmacist, cashier)
  collect   = receivables.collect   (super_admin, branch_manager, cashier)
  set limit = receivables.set_limit (super_admin, branch_manager)
Branch isolation: `customer_id` path/body and `branch_id` are registered with the
central branch_scope_guard; mutations also enforce CSRF.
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
from pharmaos_api.services import idempotency, store_credit_service
from pharmaos_api.services import receivables_service as svc

router = APIRouter(prefix="/api/v1", tags=["receivables"])

_view = Depends(require_permission("receivables.view"))
_collect = Depends(require_permission("receivables.collect"))
_set_limit = Depends(require_permission("receivables.set_limit"))


class CollectionIn(BaseModel):
    branch_id: uuid.UUID
    amount: Decimal = Field(gt=0, le=Decimal("10000000"))
    method: str = Field(pattern="^(cash|card|wallet|bank_transfer)$")
    note: str | None = Field(default=None, max_length=200)
    #: The invoices this money settles, in order. Omitted = oldest open document
    #: first. Whatever is not named (or not covered) still settles the oldest.
    invoice_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)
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
    #: The customer's balance across EVERY branch, not only this one. A customer who owes money at
    #: two branches has one debt; the counter that took this payment shows the one number that
    #: decides whether they can be sold to again.
    balance_all_branches: str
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


class ReversalIn(BaseModel):
    #: Why the money is going back. Required: an unexplained reversal is the entry a
    #: reviewer will ask about, and a blank one answers nothing.
    reason: str = Field(min_length=3, max_length=200)


class ReversalData(BaseModel):
    entry_id: str
    reverses: str
    customer_id: str
    amount: str
    method: str | None
    balance: str
    cash_session_id: str | None


class ReversalOut(BaseModel):
    success: Literal[True]
    data: ReversalData


class CollectionOut(BaseModel):
    success: Literal[True]
    data: CollectionData


class CreditLimitOut(BaseModel):
    success: Literal[True]
    data: CreditLimitData


class DebtDocumentData(BaseModel):
    """One document the customer owes on: a credit sale, or a posted opening balance.

    `charged` is what the document added to the debt, `relief` what a credit note
    cancelled on it, `collected` how much of the money the customer has since paid
    has been applied to it, and `outstanding` what is left. `seller_id` /
    `seller_name` name the person who sold it, and are null on an opening balance,
    which no one sold.
    """

    kind: str
    invoice_id: str | None
    invoice_number: str | None
    business_day: str
    age_days: int
    charged: str
    relief: str
    collected: str
    outstanding: str
    seller_id: str | None
    seller_name: str | None


class DebtAgeingData(BaseModel):
    """Who owes what, since when, and who sold it to them.

    `balance` is the customer's ledger balance. `outstanding_total` minus
    `unapplied_credit` equals it: the documents are the balance, split by document,
    and `unapplied_credit` is money the pharmacy holds that no document can claim
    (a customer who is in credit before they buy anything). `allocation` names the rule
    used to put a customer-level collection against a document, so a reader never has
    to guess it.
    """

    customer_id: str
    name: str | None
    as_of: str
    balance: str
    outstanding_total: str
    unapplied_credit: str
    allocation: str
    documents: list[DebtDocumentData]


class DebtAgeingOut(BaseModel):
    success: Literal[True]
    data: DebtAgeingData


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


@router.get("/customers/{customer_id}/debt", response_model=DebtAgeingOut)
async def customer_debt(
    customer_id: uuid.UUID,
    as_of: dt.date | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """The customer's debt split by the document that created it, oldest first.

    The balance alone cannot say since when, and the ledger alone cannot say what
    is still owed on which sale: collections are recorded against the customer,
    not the invoice. This read allocates them (oldest document first) and states
    the rule it used, so the answer is a read rather than a recomputation someone
    has to redo by hand on the counter.
    """
    return success_envelope(await svc.ageing(session, customer_id=customer_id, as_of=as_of))


@router.post("/receivables/collections/{collection_id}/reversal", response_model=ReversalOut)
async def reverse_collection(
    collection_id: uuid.UUID,
    payload: ReversalIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _collect,
) -> dict[str, object]:
    """Undo a collection by writing its reversal, never by deleting it.

    A collection is money that was taken; undoing it is money that went back, and
    both have to stay on the record. The response says the reversal's own id and
    the collection it undoes, so the two are findable from either end.
    """
    enforce_csrf(request)
    result = await svc.reverse_collection(
        session, actor=user, entry_id=collection_id, reason=payload.reason
    )
    return success_envelope(result)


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
        invoice_ids=payload.invoice_ids,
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
