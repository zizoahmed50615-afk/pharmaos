"""The audit trail's read endpoints — the records section's own screen (سجل التدقيق).

GET /api/v1/audit/log        — one page of the trail, with the window's totals
GET /api/v1/audit/actors     — who appears in the window (the actor filter)
GET /api/v1/audit/integrity  — does the hash chain still hold (the verify button)

All three are reads and require `reports.audit`, the permission the product already
defines for the audit report (super_admin). Nothing here writes: the trail is
append-only and this router has no mutation, so there is no CSRF surface.

`integrity` is deliberately NOT folded into the page response. Verifying the chain
walks every row that has ever been written, which on a pharmacy's second year is
hundreds of thousands of them; a screen that ran it on load would make opening the
trail the slowest thing in the product. The page shows the chain's cheap facts
(how many rows, the newest position) and the verify is a button a person presses.
"""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import request_scope
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models.user import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import audit_query_service as svc
from pharmaos_api.services import audit_service

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])

# The owner's own view of the ledger. A branch manager's narrower read (their
# branch's trail, without the security families) is a permission-matrix decision
# that belongs to the owner, not to this router.
_guard = Depends(require_permission("reports.audit"))


class AuditRowOut(BaseModel):
    """One entry, as a person reads it.

    `metadata` travels whole because it is the row's evidence: the reason a
    concession was approved, the price before and after, the invoice number. The
    screen labels the keys it knows and prints the rest by name rather than
    dropping them, so an unknown key is visible instead of silently absent.
    """

    id: str
    chain_seq: int | None
    created_at: str | None
    action: str
    family: str
    actor_username: str | None
    actor_full_name: str | None
    branch_id: str | None
    branch_name: str | None
    entity_type: str | None
    entity_id: str | None
    entity_reference: str | None
    amount: str | None
    currency_code: str | None
    metadata: dict[str, object]
    ip_address: str | None


class AuditFamilyCountOut(BaseModel):
    family: str
    count: int


class AuditSummaryOut(BaseModel):
    entries: int
    # What the list is a sample of: the date and branch window with no other filter applied.
    # The screen prints it beside the filtered count when the two differ, because a total
    # that is only its own sample makes an incomplete answer look like the whole record.
    window_entries: int
    actors: int
    first_at: str | None
    last_at: str | None
    head_seq: int | None
    families: list[AuditFamilyCountOut]


class AuditWindowOut(BaseModel):
    date_from: str
    date_to: str


class AuditPageData(BaseModel):
    rows: list[AuditRowOut]
    window: AuditWindowOut
    total: int
    next_cursor: int | None
    summary: AuditSummaryOut
    #: The ordering the server actually applied. The handler returns it and the model used to
    #: drop it, so a screen showing "-seq" had no way to say how the page was ordered - and a
    #: reader comparing two pages could not tell a different sort from a different window.
    sort: str


class AuditPageOut(BaseModel):
    success: Literal[True]
    data: AuditPageData


class AuditActorOut(BaseModel):
    username: str
    full_name: str | None
    count: int


class AuditActorsOut(BaseModel):
    success: Literal[True]
    data: list[AuditActorOut]


class AuditIntegrityOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


@router.get("/log", response_model=AuditPageOut)
async def audit_log(
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    branch_id: uuid.UUID | None = Query(default=None),
    actor: str | None = Query(default=None),
    family: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    seq: int | None = Query(default=None, ge=1),
    sort: str = Query(default="-seq", max_length=16),
    cursor: int | None = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _guard,
) -> dict[str, object]:
    data = await svc.list_entries(
        session,
        date_from=date_from,
        date_to=date_to,
        branch_id=branch_id,
        actor=actor,
        family=family,
        search=q,
        seq=seq,
        sort=sort,
        cursor=cursor,
        limit=limit,
        allowed=scope,
    )
    return success_envelope(data)


class AuditEntryPositionData(BaseModel):
    chain_seq: int | None


class AuditEntryPositionOut(BaseModel):
    success: Literal[True]
    data: AuditEntryPositionData


@router.get("/entry/{entry_id}", response_model=AuditEntryPositionOut)
async def audit_entry_position(
    entry_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    """Where an entry sits in the chain - readable only after its transaction committed."""
    return success_envelope({"chain_seq": await svc.entry_position(session, entry_id)})


@router.get("/actors", response_model=AuditActorsOut)
async def audit_actors(
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    branch_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _guard,
) -> dict[str, object]:
    return success_envelope(
        await svc.actors(
            session,
            date_from=date_from,
            date_to=date_to,
            branch_id=branch_id,
            allowed=scope,
        )
    )


@router.get("/integrity", response_model=AuditIntegrityOut)
async def audit_integrity(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _guard,
) -> dict[str, object]:
    """The chain, checked now, because a person asked.

    Same answer as the health screen's `/system-health/audit-integrity` — one
    service, one verdict — reached from the screen that is about the ledger rather
    than from the screen that is about the machine.
    """
    return success_envelope(await audit_service.integrity(session))


class AuditExportIn(BaseModel):
    """What the reader took: the window, the narrowing, the order, and how many entries."""

    date_from: dt.date
    date_to: dt.date
    branch_id: uuid.UUID | None = None
    actor: str | None = None
    family: str | None = None
    q: str | None = None
    seq: int | None = None
    sort: str = "-seq"
    rows: int = 0
    format: str = "csv"


class AuditExportData(BaseModel):
    entry_id: str
    # The chain assigns the position at commit, so it is not knowable inside the request.
    # The field stays in the contract and is null until a reader asks the trail for it.
    chain_seq: int | None
    recorded: bool


class AuditExportOut(BaseModel):
    success: Literal[True]
    data: AuditExportData


@router.post("/log/export", response_model=AuditExportOut)
async def record_export(
    request: Request,
    body: AuditExportIn,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _guard,
) -> dict[str, object]:
    """The export is an event in the ledger.

    The file is built on the screen - it carries the Arabic labels the product's own
    vocabulary defines - but the fact that it was taken is written here, by the chain
    service, with the window, the filters and the row count. A screen that hands out a copy
    of the record and leaves no trace is the one gap a compliance reader finds first.
    """
    enforce_csrf(request)
    entry_id = await audit_service.record_export(
        session,
        actor=actor,
        branch_id=body.branch_id,
        metadata={
            "date_from": body.date_from.isoformat(),
            "date_to": body.date_to.isoformat(),
            "branch_id": str(body.branch_id) if body.branch_id else None,
            "actor": body.actor,
            "family": body.family,
            "q": body.q,
            "seq": body.seq,
            "sort": body.sort,
            "rows": body.rows,
            "format": body.format,
        },
    )
    # The request owns the transaction and commits once when the route returns; an explicit
    # commit here is refused by design, so the row is flushed by the writer and lands with
    # the rest of the request's work.
    return success_envelope({"entry_id": str(entry_id), "chain_seq": None, "recorded": True})
