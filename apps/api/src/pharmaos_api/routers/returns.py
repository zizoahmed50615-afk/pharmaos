"""Returns / credit notes (P2-M7).

  create   = sales.return (super_admin, branch_manager, pharmacist) + CSRF
  view     = sales.view (all roles)
A return never modifies the original invoice (CLAUDE.md rule 14); it puts stock
back and records a negative payment (refund) — all in the service layer.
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
from pharmaos_api.services import cancellation_service, idempotency
from pharmaos_api.services import return_service as svc

router = APIRouter(prefix="/api/v1", tags=["returns"])

_view = Depends(require_permission("sales.view"))
_return = Depends(require_permission("sales.return"))
_cancel = Depends(require_permission("sales.cancel"))


class ReturnLineIn(BaseModel):
    invoice_item_id: uuid.UUID
    quantity: Decimal = Field(gt=0, le=Decimal("100000"), decimal_places=3)
    # The owner's rule (app chat 2026-12-15 18:11): a return refunds the money, and
    # the quantity returns to stock only if the item came back in the same sound
    # condition. Required, with no server-side default: the screen shows "sound"
    # preselected and one tap marks it damaged, so the client always states it.
    condition: Literal["sound", "damaged"]


class ExchangeData(BaseModel):
    """The replacement sale, when what came back was an exchange.

    `difference` is what the customer paid or was refunded on top of the credit, and
    `settlement_method` says how - the two facts a manager needs to see that an exchange kept the
    sale rather than handing the money back.
    """

    id: str
    new_invoice_id: str
    #: The printed number, because a pharmacist reads numbers and not UUIDs.
    new_invoice_number: str | None = None
    return_total: str
    new_total: str
    difference: str
    settlement_method: str | None = None


class ReturnSummaryData(BaseModel):
    """One credit note as the returns list shows it.

    Money is a string because it is what the row holds at two decimals; the original
    invoice number travels with it because a pharmacist works from the printed
    number, not from a UUID.
    """

    id: str
    return_number: str
    original_invoice_id: str
    original_invoice_number: str
    currency_code: str
    subtotal: str
    tax_amount: str
    total: str
    refund_method: str
    reason: str | None
    customer_id: str | None
    # A UUID IS NOT SOMETHING A PHARMACIST CAN READ OUT. The name travels beside the id, from the
    # same join, so the screen never has to resolve one to say whose return this was.
    customer_name: str | None = None
    # WHICH DRAWER PAID IT. A cash refund leaves a drawer that is counted at shift close, and until
    # this field existed nothing tied the two together.
    cash_session_id: str | None = None
    # WHO RECORDED IT. `created_by` is on MandatoryAuditMixin, so every table has it; the first
    # question in
    # a refund dispute is which pharmacist took the pack back.
    created_by: str | None = None
    # EXCHANGE OR RETURN ONLY. An exchange keeps the sale and a return gives the money back, and
    # until these fields existed the history could not tell them apart - the exchanges row was
    # written and never read.
    kind: Literal["exchange", "return_only"] = "return_only"
    exchange_credit: str = "0.00"
    exchange: ExchangeData | None = None
    # THE FISCAL REFERENCE. A credit note is a fiscal document in Egypt: `eta_uuid` is the
    # authority's own reference for this note and `original_eta_uuid` is the one for the invoice it
    # was issued against. Null means the submission has not been made or answered - not that the
    # return is unrecorded.
    eta_uuid: str | None = None
    original_eta_uuid: str | None = None
    created_at: str


class ReturnItemData(BaseModel):
    """One returned line: what went back on the shelf, at the price it was sold.

    `condition` is what the pharmacist said about the pack when it came back, and
    `stock_disposition` is what the build did with it: `restocked` for a sound line,
    `damaged_not_sellable` for one that never returns to sellable stock. Both are
    null on a return recorded before 20261218000100, which is the honest answer for
    a row nobody asked about.
    """

    id: str
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    packaging_name_ar: str | None
    quantity: str
    unit_price: str
    line_total: str
    # WHICH LOT WENT BACK ON THE SHELF. `restocked` recorded without a lot cannot be defended in a
    # FEFO audit, and an expired pack restored to sellable stock would be invisible in the record.
    # Null means NO BATCH EXISTED - a returned slice from an oversold line - not that nobody looked.
    batch_id: str | None = None
    lot: str | None = None
    expiry: str | None = None
    tax_amount: str
    condition: str | None
    stock_disposition: str | None


class ReturnDetailData(ReturnSummaryData):
    items: list[ReturnItemData]
    # Where the refund went: a sale paid partly with store credit sends that part
    # back to the customer's balance, so the receipt has to say which is which
    # ({"cash": "30.00", "store_credit": "30.00"}).
    refund_parts: dict[str, str] = {}


class ReturnableLineData(BaseModel):
    """What is still returnable on one invoice line, and what it was sold for."""

    invoice_item_id: str
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    packaging_name_ar: str | None
    unit_price: str
    tax_rate: float
    sold_qty: str
    returned_qty: str
    returnable_qty: str


class ReturnableData(BaseModel):
    """The invoice a return starts from, with `paid_ratio` for the refund preview.

    `paid_ratio` is the fraction of each line's price actually paid after a loyalty
    redemption (1 when there was none), which is what lets the screen show the refund
    before the pharmacist commits to it.
    """

    invoice_id: str
    invoice_number: str
    invoice_type: str
    status: str
    currency_code: str
    paid_ratio: float
    lines: list[ReturnableLineData]


class ReturnOut(BaseModel):
    success: Literal[True]
    data: ReturnDetailData


class ReturnableOut(BaseModel):
    success: Literal[True]
    data: ReturnableData


class ReturnsListOut(BaseModel):
    success: Literal[True]
    data: list[ReturnSummaryData]
    meta: dict[str, int]


class ReturnIn(BaseModel):
    original_invoice_id: uuid.UUID
    lines: list[ReturnLineIn] = Field(min_length=1, max_length=200)
    reason: str | None = Field(default=None, max_length=500)
    # Kept in step with return_service._REFUND_METHODS. The returns lane is making
    # this route read the service's single list; until then the two must agree, and a
    # wallet sale that cannot be refunded to the wallet is the failure they disagree on.
    refund_method: str = Field(
        default="cash", pattern="^(cash|card|wallet|bank_transfer|store_credit)$"
    )
    # A manager's override for a refund in a tender the sale did not take. Required only when
    # the tender differs; the reason is what makes the override auditable rather than a flag.
    tender_override_reason: str | None = Field(default=None, min_length=10, max_length=300)
    # F-05: client-generated retry key; a repeat returns the original credit note.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)
    # 20261223000600: a SECOND person who authorized this return, when one did. Optional, because
    # a pharmacist acting under their own sales.return is the normal case and records no separate
    # approval rather than inventing one.
    approved_by_username: str | None = Field(default=None, max_length=50)
    # EDA: the pack serials this return takes back. Each named pack reverses the dispense event
    # that reported it; naming none leaves the dispense standing and records that on the line.
    # THIS FIELD WAS LOST IN A MERGE and the route kept reading body.serials, so every return
    # through this endpoint raised AttributeError - a customer-facing path, and the reversal
    # tests did not catch it because they call the service directly.
    serials: list[str] = Field(default_factory=list, max_length=200)


@router.get("/invoices/lookup", response_model=ReturnableOut)
async def lookup_invoice(
    branch_id: uuid.UUID = Query(),
    invoice_number: str = Query(min_length=1, max_length=30),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Resolve a human-facing invoice number (as printed on the receipt) and
    return its returnable lines — the entry point for the returns UI."""
    return success_envelope(
        await svc.get_returnable_by_number(
            session, branch_id=branch_id, invoice_number=invoice_number
        )
    )


@router.get("/invoices/{invoice_id}/returnable", response_model=ReturnableOut)
async def returnable(
    invoice_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Per-line sold / returned / still-returnable quantities for the return UI."""
    return success_envelope(await svc.get_returnable(session, invoice_id))


@router.post("/returns", response_model=ReturnOut)
async def create_return(
    body: ReturnIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _return,
) -> dict[str, object]:
    enforce_csrf(request)
    # F-05: required, not optional — a credit note pays money out, and a retry
    # after a timeout must land on the note it already created.
    #
    # Checked FIRST, before any business validation, and that order is the
    # contract: the key is part of the request envelope, not of the body's
    # content, so "you sent no key" is a constant answer — never something that
    # depends on which invoice or quantity happens to be in the request. A caller
    # that forgets the key learns it the same way whatever it sent.
    idem_key = idempotency.normalize_key(
        body_key=body.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    credit_note = await svc.create_return(
        session,
        actor=actor,
        idempotency_key=idem_key,
        original_invoice_id=body.original_invoice_id,
        lines=[
            svc.ReturnLine(
                invoice_item_id=x.invoice_item_id,
                quantity=x.quantity,
                condition=x.condition,
            )
            for x in body.lines
        ],
        reason=body.reason,
        refund_method=body.refund_method,
        serials=body.serials,
        tender_override_reason=body.tender_override_reason,
        approved_by_username=body.approved_by_username,
    )
    return success_envelope(await svc.get_return(session, credit_note.id))


@router.get("/returns", response_model=ReturnsListOut)
async def list_returns(
    branch_id: uuid.UUID = Query(),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    date_from: dt.date | None = Query(default=None),
    date_to: dt.date | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    refund_method: str | None = Query(default=None, max_length=30),
    kind: str | None = Query(default=None, pattern="^(exchange|return_only)$"),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """The branch's credit notes, filtered by the questions a manager asks of a history.

    `kind=exchange` and `kind=return_only` are the owner's own distinction, and the filter reads
    the same two facts the row's `kind` field does, so a filtered list and the field cannot
    disagree.
    """
    rows, total = await svc.list_returns(
        session,
        branch_id=branch_id,
        skip=skip,
        limit=limit,
        date_from=date_from,
        date_to=date_to,
        search=search,
        refund_method=refund_method,
        kind=kind,
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


@router.get("/returns/{return_id}", response_model=ReturnOut)
async def get_return(
    return_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await svc.get_return(session, return_id))


class CancelInvoiceIn(BaseModel):
    """Why the sale is being undone, and who authorized it when the seller is the one undoing it."""

    reason: str = Field(min_length=3, max_length=500)
    #: Required when the caller sold the invoice: the seller may not approve their own
    #: cancellation (`services/cancellation_service.py`), and the database holds the same rule.
    approved_by_username: str | None = Field(default=None, max_length=50)


class CancelInvoiceOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


@router.post("/invoices/{invoice_id}/cancel", response_model=CancelInvoiceOut)
async def cancel_invoice(
    invoice_id: uuid.UUID,
    body: CancelInvoiceIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _cancel,
) -> dict[str, object]:
    """Cancel an invoice that should not have been issued.

    Stock back to its lot, one negative payment per tender, loyalty points back where they were,
    and the reason and the approver on the cancellation record and in the ledger. An invoice with
    a credit note, a debt, store credit or a submitted e-receipt is refused with the document to
    use instead — see the service for why each of those is a different flow.

    It lives beside the return route on purpose: both answer "this sale was wrong", and a caller
    should find the two answers in one place rather than one here and one under /pos.
    """
    enforce_csrf(request)
    return success_envelope(
        await cancellation_service.cancel_invoice(
            session,
            actor=actor,
            invoice_id=invoice_id,
            reason=body.reason,
            approved_by_username=body.approved_by_username,
            commit=False,
        )
    )
