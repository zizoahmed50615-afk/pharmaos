"""Quarantine review and coverage — the two screens that make the catalog
trustable (WAVE 3 / slice 3).

  read the held rows, the decided ones and the coverage view   inventory.view
  decide about a held row (accept / correct / reject)          catalog.approve

The split is the same one the pipeline already uses: anybody who works the
inventory can SEE what is waiting and what is missing, and the act of putting a
product into the live catalog stays with the permission that already owns it.
Accepting a held row releases a definition into the catalog exactly as approving a
batch does, so it needs the same signature.

Nothing here returns Arabic or English sentences: reasons, decisions and gaps come
back as stable codes, and the web layer translates them (CLAUDE.md: the API is
bilingual-neutral).
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import catalog_coverage_service as coverage
from pharmaos_api.services import catalog_quarantine_service as quarantine

router = APIRouter(prefix="/api/v1/catalog", tags=["catalog-trust"])

_view = Depends(require_permission("inventory.view"))
_decide = Depends(require_permission("catalog.approve"))


class DecisionIn(BaseModel):
    # 12, not 10: the longest decision this API accepts is `same_product` (12 characters),
    # and the shipped review screen sends exactly that. At 10 the one button that says "it
    # is the product I already have" was refused by the schema before the service that
    # documents the value ever saw it, so the decision could not be made from the UI at all.
    decision: str = Field(max_length=12)
    corrections: dict[str, Any] | None = None
    note: str | None = Field(default=None, max_length=500)


class QuarantineRowData(BaseModel):
    """One row the import held, as the review list shows it.

    `price_egp` is text because that is what it is in the source: the view reads it out of
    the row's payload with `->>`, so it is whatever the spreadsheet cell said, not a parsed
    amount. Every name and code here is nullable because a held row is a row the importer
    could not fully read - that is why it is held.

    `source_row` is nullable for the same reason the rest of the row is: a row can be held
    from a source that has no sheet row number, and the list has to be able to draw it.
    """

    id: str
    batch_id: str
    batch_code: str
    source_ref: str | None
    source_row: int | None
    status: str
    reason_code: str
    reason_detail: str | None
    internal_code: str | None
    trade_name_en: str | None
    trade_name_ar: str | None
    manufacturer: str | None
    scientific_name: str | None
    gtin: str | None
    price_egp: str | None
    was_corrected: bool
    decision: str | None
    decided_at: str | None
    decided_by: str | None
    decided_by_username: str | None
    decided_by_name: str | None
    decision_note: str | None
    medication_id: str | None
    accepted_product: str | None
    duplicate_of_medication_id: str | None
    existing_medication_id: str | None
    existing_product: str | None
    created_at: str


class QuarantineRowDetailData(QuarantineRowData):
    """The row plus the whole payload, so the reviewer sees what they are deciding.

    `holds_without_correction` is the server's own reading of the payload rather than a
    count the client could derive: it says whether this row would still be held after a
    correction, which is the difference between a decision that can be taken now and one
    that cannot.
    """

    payload: dict[str, Any]
    corrected_payload: dict[str, Any] | None
    correctable_fields: list[str]
    holds_without_correction: bool


class QuarantineReasonCountData(BaseModel):
    reason_code: str
    rows: int


class QuarantineCountsData(BaseModel):
    """How much is waiting, by status and by reason - the screen's headline.

    `by_status` stays an open mapping keyed by status: the status vocabulary lives in the
    quarantine table, and a model that named four of them would go wrong the day a fifth
    appears. The three named counts are the ones the screen always shows.
    """

    by_status: dict[str, int]
    held: int
    accepted: int
    rejected: int
    by_reason: list[QuarantineReasonCountData]


class QuarantineBatchNoteData(BaseModel):
    """One sentence a batch carries about the import itself, not about a single row."""

    batch_code: str
    note: str


class QuarantineListData(BaseModel):
    items: list[QuarantineRowData]
    total: int
    counts: QuarantineCountsData
    batch_notes: list[QuarantineBatchNoteData] = []


class QuarantineDecisionData(BaseModel):
    """What one decision did. `product_changed` is true only when the decision put a
    definition into the live catalog, which is the fact the screen reports afterwards."""

    id: str
    status: str
    decision: str
    medication_id: str | None
    product_changed: bool
    # Which of these are set follows the decision, and each one is the fact that decision is for:
    # `existing_product` names the catalog product a `linked` row was recognised as; the other
    # three describe what accepting the row wrote. Null means the decision did not answer that
    # question - not that the answer was zero - so a screen can tell a link from an acceptance
    # instead of rendering two empty rows.
    existing_product: str | None = None
    corrected_fields: list[str] = []
    batch_code: str | None = None
    facts_released: int | None = None


class CoverageAxisData(BaseModel):
    present: int
    missing: int
    present_pct: float


class CoverageAxesData(BaseModel):
    """The four axes kept apart on purpose: a product is not complete because its name
    exists, and a single headline number would hide which axis is empty."""

    identity: CoverageAxisData
    ingredient: CoverageAxisData
    barcode: CoverageAxisData
    price: CoverageAxisData
    packaging: CoverageAxisData


class CoverageGapData(BaseModel):
    """One gap code across the catalog, with the axis it belongs to and the share of
    products carrying it."""

    code: str
    axis: str
    products: int
    pct: float


class CoverageSummaryData(BaseModel):
    products: int
    recorded: int
    unrecorded: int
    saleable: int
    not_saleable: int
    saleable_pct: float
    axes: CoverageAxesData
    gaps: list[CoverageGapData]


class CoverageItemData(BaseModel):
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    sellable_levels: int
    identity_present: bool
    ingredient_present: bool
    barcode_present: bool
    price_present: bool
    packaging_present: bool
    saleable: bool
    missing: list[str]
    missing_axes: list[str]


class CoverageProvenanceData(BaseModel):
    """Where one recorded value came from. There is deliberately no score: the vocabulary
    plus its evidence answers the only question the counter can check - where did this come
    from, when, and is it confirmed."""

    state: str
    source_kind: str
    source_ref: str | None
    source_url: str | None
    recorded_at: str | None
    missing_code: str | None


class CoverageValueData(BaseModel):
    """One field's value and the record it was read from.

    `source` names the record, not the vendor: `product_record` is the product the catalogue
    screen draws. The field is returned only when it holds a value."""

    code: str
    value: str
    source: str


class CoverageItemDetailData(CoverageItemData):
    """`provenance` is keyed `entity_kind.field` because the same field name exists on more
    than one record, and a field with no row is absent rather than filled with a default.
    `values` carries the value behind every field the view reports present, so a count on the
    screen can be checked against the thing the list prints."""

    provenance: dict[str, CoverageProvenanceData]
    values: list[CoverageValueData] = []


class CoverageItemsData(BaseModel):
    items: list[CoverageItemData]
    total: int


class QuarantineListOut(BaseModel):
    success: Literal[True]
    data: QuarantineListData


class QuarantineRowOut(BaseModel):
    success: Literal[True]
    data: QuarantineRowDetailData


class QuarantineDecisionOut(BaseModel):
    success: Literal[True]
    data: QuarantineDecisionData


class CoverageSummaryOut(BaseModel):
    success: Literal[True]
    data: CoverageSummaryData


class CoverageItemsOut(BaseModel):
    success: Literal[True]
    data: CoverageItemsData


class CoverageItemOut(BaseModel):
    success: Literal[True]
    data: CoverageItemDetailData


@router.get("/quarantine", response_model=QuarantineListOut)
async def list_quarantine(
    session: AsyncSession = Depends(get_session, scope="function"),
    status: str = Query(default="quarantined", max_length=12),
    reason: str | None = Query(default=None, max_length=40),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: None = _view,
) -> dict[str, object]:
    """Rows the import held, with why and what a decision would collide with."""
    return success_envelope(
        await quarantine.list_rows(
            session, status=status, reason=reason, search=search, limit=limit, offset=offset
        )
    )


@router.get("/quarantine/{quarantine_id}", response_model=QuarantineRowOut)
async def get_quarantine(
    quarantine_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await quarantine.get_row(session, quarantine_id))


@router.post("/quarantine/{quarantine_id}/decision", response_model=QuarantineDecisionOut)
async def decide_quarantine(
    quarantine_id: uuid.UUID,
    body: DecisionIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _decide,
) -> dict[str, object]:
    """Accept, correct or reject one held row. The decision records who and when."""
    enforce_csrf(request)
    return success_envelope(
        await quarantine.decide(
            session,
            actor=actor,
            quarantine_id=quarantine_id,
            decision=body.decision,
            corrections=body.corrections,
            note=body.note,
        )
    )


@router.get("/coverage", response_model=CoverageSummaryOut)
async def coverage_summary(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """How much of the catalog can be sold today, and what is missing across it."""
    return success_envelope(await coverage.summary(session))


@router.get("/coverage/items", response_model=CoverageItemsOut)
async def coverage_items(
    session: AsyncSession = Depends(get_session, scope="function"),
    missing: str | None = Query(default=None, max_length=40),
    saleable: bool | None = Query(default=None),
    recorded: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(
        await coverage.items(
            session,
            missing=missing,
            saleable=saleable,
            recorded=recorded,
            search=search,
            limit=limit,
            offset=offset,
        )
    )


@router.get("/coverage/items/{medication_id}", response_model=CoverageItemOut)
async def coverage_item(
    medication_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await coverage.item(session, medication_id=medication_id))
