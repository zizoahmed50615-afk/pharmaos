"""Stocktake endpoints (الجرد): session lifecycle + batch-level counting.

Permissions: create/list-detail/lines/count/submit = inventory.count (the
service additionally rejects cashier counts on controlled-substance lines);
approve/cancel = inventory.stocktake_approve (manager-only). CSV export =
inventory.view (blind-masked until review by the shared serializer).
Mutations enforce CSRF; every mutation is audited.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.responses import CsvResponse
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import idempotency
from pharmaos_api.services import stocktake_service as svc

router = APIRouter(prefix="/api/v1/stocktake", tags=["stocktake"])

_count = Depends(require_permission("inventory.count"))
_approve = Depends(require_permission("inventory.stocktake_approve"))
_view = Depends(require_permission("inventory.view"))


class CreateSessionIn(BaseModel):
    branch_id: uuid.UUID
    session_type: str = Field(pattern="^(daily_quick|weekly_cycle|custom)$")
    blind: bool | None = None
    zones: list[str] | None = None
    movers_limit: int = Field(default=30, ge=1, le=200)
    value_limit: int = Field(default=30, ge=1, le=200)
    notes: str | None = Field(default=None, max_length=500)


class CountIn(BaseModel):
    counted_qty: str = Field(pattern=r"^\d+(\.\d{1,3})?$", description="decimal as string")
    reason_code: str | None = Field(
        default=None, pattern="^(miscount|breakage|theft|found|unknown)$"
    )
    note: str | None = Field(default=None, max_length=300)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=2, max_length=300)


class StocktakeSessionData(BaseModel):
    """One stocktake session.

    `blind` matters to a reader: in a blind session the system quantities are withheld until
    review, so a counter cannot anchor on the expected number. `lines_expected` and
    `lines_counted` are the progress a supervisor watches, and every actor and timestamp is null
    until that step has happened.
    """

    id: str
    branch_id: str
    session_type: str
    scope: dict[str, object]
    status: str
    blind: bool
    started_by: str | None
    started_at: str | None
    approved_by: str | None
    approved_at: str | None
    lines_expected: int
    lines_counted: int
    notes: str | None


class StocktakeApprovalData(StocktakeSessionData):
    """A session that has just been approved, plus what the approval did to stock.

    The three counts are the answer the manager came for and they belong to this step alone, which
    is why they are on their own model rather than on every session: `applied` is how many counted
    diffs moved stock, `zero_diff_skipped` is how many lines were counted and matched so nothing
    moved, and `controlled_rows` is how many controlled-substance log rows the approval wrote. A
    submit or a cancel has no such numbers, and declaring them there would have every one of those
    routes send three zeroes that mean nothing.
    """

    applied: int
    zero_diff_skipped: int
    controlled_rows: int


class StocktakeApprovalOut(BaseModel):
    success: Literal[True]
    data: StocktakeApprovalData


class StocktakeSessionDetailData(StocktakeSessionData):
    """`lines_needing_recount` is the review screen's worklist: lines whose batch moved after
    they were counted, which a supervisor settles by recounting rather than by approving a
    number that no longer matches the shelf."""

    lines_needing_recount: int


class StocktakeLineData(BaseModel):
    """One expected line of a count.

    `system_qty_at_count`, `system_qty_current` and `diff` are null in a blind session until
    review, and that null is the point of the mode rather than a gap: the counter is told nothing
    about what the system believes. `counted_qty` is null until somebody counts the line.
    """

    id: str
    session_id: str
    batch_id: str
    medication_id: str
    trade_name: str | None
    trade_name_ar: str | None
    batch_number: str | None
    expiry_date: str | None
    shelf_location: str | None
    controlled_substance: bool
    system_qty_at_count: str | None
    system_qty_current: str | None
    counted_qty: str | None
    diff: str | None
    reason_code: str | None
    note: str | None
    counted_by: str | None
    counted_at: str | None
    flag: str | None


class StocktakeSessionListData(BaseModel):
    items: list[StocktakeSessionData]
    total: int


class StocktakeLineListData(BaseModel):
    items: list[StocktakeLineData]
    total: int


class StocktakeSessionOut(BaseModel):
    success: Literal[True]
    data: StocktakeSessionData


class StocktakeSessionDetailOut(BaseModel):
    success: Literal[True]
    data: StocktakeSessionDetailData


class StocktakeSessionListOut(BaseModel):
    success: Literal[True]
    data: StocktakeSessionListData


class StocktakeLineListOut(BaseModel):
    success: Literal[True]
    data: StocktakeLineListData


class StocktakeLineOut(BaseModel):
    success: Literal[True]
    data: StocktakeLineData


@router.post("/sessions", response_model=StocktakeSessionOut)
async def create_session(
    body: CreateSessionIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _count,
) -> dict[str, object]:
    """Create a stocktake session (scope materialized; counting starts with
    the first recorded count)."""
    enforce_csrf(request)
    return success_envelope(
        await svc.create_session(
            session,
            actor=actor,
            branch_id=body.branch_id,
            session_type=body.session_type,
            blind=body.blind,
            zones=body.zones,
            movers_limit=body.movers_limit,
            value_limit=body.value_limit,
            notes=body.notes,
        )
    )


@router.get("/sessions", response_model=StocktakeSessionListOut)
async def list_sessions(
    branch_id: uuid.UUID = Query(),
    status: str | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    rows, total = await svc.list_sessions(
        session, branch_id=branch_id, status=status, skip=skip, limit=limit
    )
    return success_envelope({"items": rows, "total": total})


@router.get("/sessions/{session_id}", response_model=StocktakeSessionDetailOut)
async def get_session_detail(
    session_id: uuid.UUID,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(
        await svc.get_session_detail(session, branch_id=branch_id, session_id=session_id)
    )


@router.get("/sessions/{session_id}/lines", response_model=StocktakeLineListOut)
async def list_lines(
    session_id: uuid.UUID,
    branch_id: uuid.UUID = Query(),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Lines in shelf-walk order. Blind sessions hide system_qty_at_count/diff
    until review — one serializer for the list, count response and CSV."""
    rows, total = await svc.list_lines(
        session, branch_id=branch_id, session_id=session_id, skip=skip, limit=limit
    )
    return success_envelope({"items": rows, "total": total})


@router.post("/lines/{line_id}/count", response_model=StocktakeLineOut)
async def record_count(
    line_id: uuid.UUID,
    body: CountIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _count,
) -> dict[str, object]:
    """Record (or re-record) one batch count — batch locked, quantity
    snapshotted under the lock. Controlled lines: pharmacist+ only."""
    enforce_csrf(request)
    from decimal import Decimal

    return success_envelope(
        await svc.record_count(
            session,
            actor=actor,
            line_id=line_id,
            counted_qty=Decimal(body.counted_qty),
            reason_code=body.reason_code,
            note=body.note,
        )
    )


@router.post("/sessions/{session_id}/submit", response_model=StocktakeSessionOut)
async def submit_session(
    session_id: uuid.UUID,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _count,
) -> dict[str, object]:
    """counting -> review (the review screen settles stale lines by recount)."""
    enforce_csrf(request)
    return success_envelope(
        await svc.submit(session, actor=actor, branch_id=branch_id, session_id=session_id)
    )


@router.post("/sessions/{session_id}/approve", response_model=StocktakeApprovalOut)
async def approve_session(
    session_id: uuid.UUID,
    body: ReasonIn,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _approve,
) -> dict[str, object]:
    """Apply all counted diffs in ONE transaction (deadlock-safe, one retry);
    stale lines flag needs_recount instead of failing the session."""
    enforce_csrf(request)
    # THE CLIENT'S RETRY KEY IS READ HERE, because a route that takes one and ignores it is worse
    # than a route that takes none. Optional rather than required, for the reason
    # services/idempotency.py gives: the desktop screens and the API tests approve without one.
    idem_key = idempotency.read_key(
        body_key=None, header_key=request.headers.get("idempotency-key")
    )
    return success_envelope(
        await svc.approve(
            session,
            actor=actor,
            branch_id=branch_id,
            session_id=session_id,
            reason=body.reason,
            idempotency_key=idem_key,
        )
    )


@router.post("/sessions/{session_id}/cancel", response_model=StocktakeSessionOut)
async def cancel_session(
    session_id: uuid.UUID,
    body: ReasonIn,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _approve,
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(
        await svc.cancel(
            session, actor=actor, branch_id=branch_id, session_id=session_id, reason=body.reason
        )
    )


@router.get("/sessions/{session_id}/export.csv", response_class=CsvResponse, response_model=None)
async def export_csv(
    session_id: uuid.UUID,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> CsvResponse:
    """Lines CSV (csv_safe); blind-masked until review like every surface.

    `response_class` is what makes the published schema say text/csv: without it FastAPI
    documents the success body as application/json, and anything generated from the
    contract tries to read a file as JSON.
    """
    filename, content = await svc.export_csv(session, branch_id=branch_id, session_id=session_id)
    return CsvResponse(
        content=content,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
