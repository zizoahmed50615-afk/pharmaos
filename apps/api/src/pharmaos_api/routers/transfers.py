"""Branch transfer endpoints (20261222140000) — the document, not the interface.

A pharmacy with two branches moves stock between them. The document has three live states and the
endpoints follow them exactly:

    POST /transfers                      draft it          (nothing moves)
    POST /transfers/{id}/send            send it           (out of this branch, in transit)
    POST /transfers/{id}/receive         receive it        (arrives at the other branch)
    POST /transfers/{id}/cancel          cancel a draft    (nothing to put back)

Permission: `inventory.transfer` for every mutation and for the lists — a transfer moves stock out
of a shelf, which is the same authority as adjusting it, and a role that may not see the shelf has
no business moving goods off it. Reads need `inventory.view` as well, because a transfer names
batches this branch holds.

No UI is part of this change: the screens are a separate lane. What is here is the behaviour the
product was missing, and the shape a screen can be built against.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import BranchTransfer, BranchTransferLine, User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import transfer_service as svc
from pharmaos_api.services.financial_redaction import can_see_financial

router = APIRouter(prefix="/api/v1/transfers", tags=["transfers"])

_view = Depends(require_permission("inventory.view"))
_move = Depends(require_permission("inventory.transfer"))


class TransferLineData(BaseModel):
    id: str
    medication_id: str
    source_batch_id: str
    # NULL until the transfer is received: while the goods are in transit there is no batch at the
    # destination to point at.
    receiving_batch_id: str | None
    quantity: str
    # NULL for a caller without `reports.financial`: the cost the receiving branch's stock is
    # valued at is money, and the rule that decides who reads money lives in financial_redaction.
    # Defaulted rather than required so a redacted payload is a valid body, not a validation error.
    unit_cost: str | None = None


class TransferData(BaseModel):
    id: str
    transfer_number: str
    branch_id: str
    to_branch_id: str
    status: str
    business_day: str
    note: str | None
    sent_at: str | None
    received_at: str | None
    cancelled_at: str | None
    lines: list[TransferLineData]


class TransferOut(BaseModel):
    success: Literal[True]
    data: TransferData


class TransferListData(BaseModel):
    items: list[TransferData]
    direction: str


class TransferListOut(BaseModel):
    success: Literal[True]
    data: TransferListData


class InTransitSideData(BaseModel):
    documents: int
    units: str


class InTransitData(BaseModel):
    outgoing: InTransitSideData
    incoming: InTransitSideData


class InTransitOut(BaseModel):
    success: Literal[True]
    data: InTransitData


class TransferLineIn(BaseModel):
    source_batch_id: uuid.UUID
    # Smallest units, like every other stock quantity in this product.
    quantity: Decimal = Field(gt=0, le=Decimal("1000000"), decimal_places=3)


class CreateTransferIn(BaseModel):
    branch_id: uuid.UUID
    to_branch_id: uuid.UUID
    lines: list[TransferLineIn] = Field(min_length=1, max_length=200)
    note: str | None = Field(default=None, max_length=500)


async def _payload(
    session: AsyncSession, transfer: BranchTransfer, *, include_cost: bool
) -> dict[str, object]:
    lines = list(
        (
            await session.execute(
                select(BranchTransferLine)
                .where(
                    BranchTransferLine.transfer_id == transfer.id,
                    BranchTransferLine.is_deleted.is_(False),
                )
                .order_by(BranchTransferLine.created_at, BranchTransferLine.id)
            )
        )
        .scalars()
        .all()
    )
    return svc.view(transfer, lines, include_cost=include_cost)


@router.post("", response_model=TransferOut)
async def create_transfer(
    body: CreateTransferIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _move,
) -> dict[str, object]:
    """Write a transfer down. Nothing leaves a shelf until it is sent."""
    enforce_csrf(request)
    transfer = await svc.create_draft(
        session,
        actor=actor,
        branch_id=body.branch_id,
        to_branch_id=body.to_branch_id,
        lines=[(line.source_batch_id, line.quantity) for line in body.lines],
        note=body.note,
    )
    payload = await _payload(
        session, transfer, include_cost=await can_see_financial(session, actor)
    )
    return success_envelope(payload)


@router.get("", response_model=TransferListOut)
async def list_transfers(
    branch_id: uuid.UUID,
    request: Request,
    status: str | None = Query(default=None, pattern="^(draft|sent|received|cancelled)$"),
    direction: str = Query(default="out", pattern="^(out|in)$"),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """`direction=out` is what this branch sent; `in` is what is coming to it."""
    column = BranchTransfer.to_branch_id if direction == "in" else BranchTransfer.branch_id
    stmt = (
        select(BranchTransfer)
        .where(column == branch_id, BranchTransfer.is_deleted.is_(False))
        .order_by(BranchTransfer.created_at.desc(), BranchTransfer.id.desc())
        .limit(limit)
    )
    if status is not None:
        stmt = stmt.where(BranchTransfer.status == status)
    rows = list((await session.execute(stmt)).scalars().all())
    include_cost = await can_see_financial(session, actor)
    return success_envelope(
        {
            "items": [await _payload(session, row, include_cost=include_cost) for row in rows],
            "direction": direction,
        }
    )


@router.get("/in-transit", response_model=InTransitOut)
async def in_transit(
    branch_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """What has left this branch and not arrived, and what is on its way here.

    Its own figure, on purpose: goods in a car are on nobody's shelf, and folding them into either
    branch's stock would make one branch's count wrong by exactly the amount in transit.
    """
    return success_envelope(await svc.in_transit(session, branch_id=branch_id))


@router.get("/{transfer_id}", response_model=TransferOut)
async def get_transfer(
    transfer_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    transfer = await session.get(BranchTransfer, transfer_id)
    if transfer is None or transfer.is_deleted:
        from pharmaos_api.errors import ApiError, ErrorCode

        raise ApiError(ErrorCode.NOT_FOUND, 404)
    return success_envelope(
        await _payload(session, transfer, include_cost=await can_see_financial(session, actor))
    )


@router.post("/{transfer_id}/send", response_model=TransferOut)
async def send_transfer(
    transfer_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _move,
) -> dict[str, object]:
    enforce_csrf(request)
    transfer = await svc.send(session, actor=actor, transfer_id=transfer_id)
    return success_envelope(
        await _payload(session, transfer, include_cost=await can_see_financial(session, actor))
    )


@router.post("/{transfer_id}/receive", response_model=TransferOut)
async def receive_transfer(
    transfer_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _move,
) -> dict[str, object]:
    enforce_csrf(request)
    transfer = await svc.receive(session, actor=actor, transfer_id=transfer_id)
    return success_envelope(
        await _payload(session, transfer, include_cost=await can_see_financial(session, actor))
    )


@router.post("/{transfer_id}/cancel", response_model=TransferOut)
async def cancel_transfer(
    transfer_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _move,
) -> dict[str, object]:
    enforce_csrf(request)
    transfer = await svc.cancel(session, actor=actor, transfer_id=transfer_id)
    return success_envelope(
        await _payload(session, transfer, include_cost=await can_see_financial(session, actor))
    )
