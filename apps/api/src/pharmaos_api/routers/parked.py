"""Parked-sale endpoints (WAVE 2 / B18) — "تعليق البيع".

  park / resume / requeue / cancel = sales.create (the cashier holding the
                           counter parks and claims their own cart; a requeue
                           also admits a manager, enforced in the service)
  list / get             = sales.view

Nothing here moves money or stock: a parked cart is a note to self, and the sale
it becomes is the ordinary /pos/sale call.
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
from pharmaos_api.services import idempotency
from pharmaos_api.services import parked_sale_service as svc

router = APIRouter(prefix="/api/v1/pos/parked", tags=["parked-sales"])

_sell = Depends(require_permission("sales.create"))
_view = Depends(require_permission("sales.view"))


class ParkedSaleData(BaseModel):
    """A held cart. `cart` is the POS payload verbatim, which is why it stays a map.

    Nothing here has moved money or stock: the row is a note to self, and the sale it
    becomes is the ordinary /pos/sale call.
    """

    id: str
    branch_id: str
    status: str
    label: str | None
    customer_id: str | None
    cart: dict[str, object]
    line_count: int
    expected_total: str | None
    currency_code: str | None
    parked_at: str
    resumed_at: str | None
    resumed_by: str | None
    cancelled_at: str | None
    resumed_invoice_id: str | None
    created_by: str | None
    # WHO, not only which id. The till cannot resolve a user id (see
    # parked_sale_service.display_names),
    # and a held cart whose parker is unknown is a cart nobody knows whose colleague to ask about.
    created_by_name: str | None = None
    resumed_by_name: str | None = None
    # WHAT IT RINGS UP AT TODAY, beside what it was parked at. A parked cart is a snapshot, not a
    # price reservation, so the two can disagree; the screen shows both when they do.
    current_total: str | None = None
    current_lines: list[dict[str, str]] = Field(default_factory=list)


class ParkedSaleOut(BaseModel):
    success: Literal[True]
    data: ParkedSaleData


class ParkedListOut(BaseModel):
    success: Literal[True]
    data: list[ParkedSaleData]
    meta: dict[str, int]


class ParkIn(BaseModel):
    branch_id: uuid.UUID
    cart: dict[str, object]
    label: str | None = Field(default=None, max_length=120)
    customer_id: uuid.UUID | None = None
    expected_total: Decimal | None = Field(default=None, ge=0, le=Decimal("100000000"))
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    # F-05: a double-tap on "hold" must not leave two identical carts.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class ResumeIn(BaseModel):
    invoice_id: uuid.UUID | None = None


class CancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class RequeueIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


@router.post("", response_model=ParkedSaleOut)
async def park_sale(
    body: ParkIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _sell,
) -> dict[str, object]:
    """Hold the current cart (books nothing)."""
    enforce_csrf(request)
    idem_key = idempotency.normalize_key(
        body_key=body.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    row = await svc.park(
        session,
        actor=actor,
        idempotency_key=idem_key,
        branch_id=body.branch_id,
        cart=body.cart,
        label=body.label,
        customer_id=body.customer_id,
        expected_total=body.expected_total,
        currency_code=body.currency_code,
    )
    return success_envelope(await svc.row_json(session, row))


@router.get("", response_model=ParkedListOut)
async def list_parked(
    branch_id: uuid.UUID = Query(),
    status: str = Query(default="parked", pattern="^(parked|resumed|cancelled|all)$"),
    limit: int = Query(default=100, ge=1, le=200),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    rows = await svc.list_parked(session, branch_id=branch_id, status=status, limit=limit)
    return success_envelope(rows, meta={"page": 1, "total": len(rows), "per_page": limit})


@router.get("/{parked_id}", response_model=ParkedSaleOut)
async def get_parked(
    parked_id: uuid.UUID,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await svc.get_parked(session, parked_id=parked_id, branch_id=branch_id))


@router.post("/{parked_id}/resume", response_model=ParkedSaleOut)
async def resume_parked(
    parked_id: uuid.UUID,
    body: ResumeIn,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _sell,
) -> dict[str, object]:
    """Take the cart back to the counter (optionally linking the invoice it became)."""
    enforce_csrf(request)
    return success_envelope(
        await svc.resume(
            session,
            actor=actor,
            parked_id=parked_id,
            branch_id=branch_id,
            invoice_id=body.invoice_id,
        )
    )


@router.post("/{parked_id}/requeue", response_model=ParkedSaleOut)
async def requeue_parked(
    parked_id: uuid.UUID,
    body: RequeueIn,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _sell,
) -> dict[str, object]:
    """Release a claimed cart back to the queue (the till that took it, or a manager)."""
    enforce_csrf(request)
    return success_envelope(
        await svc.requeue(
            session, actor=actor, parked_id=parked_id, branch_id=branch_id, reason=body.reason
        )
    )


@router.post("/{parked_id}/cancel", response_model=ParkedSaleOut)
async def cancel_parked(
    parked_id: uuid.UUID,
    body: CancelIn,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _sell,
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(
        await svc.cancel(
            session, actor=actor, parked_id=parked_id, branch_id=branch_id, reason=body.reason
        )
    )
