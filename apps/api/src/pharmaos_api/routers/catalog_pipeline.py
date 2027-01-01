"""Catalog pipeline + identity/price/completeness endpoints (WAVE 3 / slice 1).

  stage / normalize / dedupe / validate / review = catalog.import
  approve / release / rollback                  = catalog.approve
  read batches, ledger, completeness            = inventory.view
  read a pack's price history                   = catalog.export (financial-ish,
                                                  and already super_admin only)

The batch body accepts either parsed rows (`rows`) or an uploaded workbook
(`file`), because the pharmacy's own file is the real input: the Inventory_Import
sheet carries the catalog columns and, when present, the QA_Audit sheet carries
the per-field review state the pipeline stores as provenance.
"""

from __future__ import annotations

import io
import uuid
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import CatalogBatch, CatalogBatchFact, MedicationPackaging, User
from pharmaos_api.money import require_whole_piastre
from pharmaos_api.routers.inventory import hide_cost_fields
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import catalog_completeness_service as completeness
from pharmaos_api.services import catalog_identity_service as identity_service
from pharmaos_api.services import catalog_pipeline as pipeline
from pharmaos_api.services import catalog_price_service as price_service
from pharmaos_api.services.catalog_io_service import check_workbook_archive
from pharmaos_api.services.catalog_pipeline import support as pipeline_support
from pharmaos_api.services.catalog_pipeline.review import ReviewDecision

# THE CONSTANT IS IMPORTED FROM THE MODULE THAT DECLARES IT. inventory re-exported it, and an import
# through a re-export is what check-api-types reported as attr-defined: the name works at runtime
# and the module's own exports do not say it is there. financial_redaction.py:65 is where the string
# is defined, and catalog.py already imports it from there - one source for one permission code.
from pharmaos_api.services.financial_redaction import FINANCIAL_PERMISSION, can_see_financial
from pharmaos_api.services.workbook_sheets import ACCEPTED_ITEM_SHEETS
from pharmaos_api.timeutil import pharmacy_today
from pharmaos_api.uploads import read_capped

router = APIRouter(prefix="/api/v1/catalog", tags=["catalog-pipeline"])

MAX_WORKBOOK_BYTES = 32 * 1024 * 1024

_view = Depends(require_permission("inventory.view"))
_stage = Depends(require_permission("catalog.import"))
_approve = Depends(require_permission("catalog.approve"))


class BatchIn(BaseModel):
    source_kind: str = Field(default="file", max_length=20)
    source_ref: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=500)
    rows: list[dict[str, Any]] | None = None


class DecisionIn(BaseModel):
    fact_id: uuid.UUID
    decision: str = Field(max_length=16)
    reason: str | None = Field(default=None, max_length=300)


class ReviewIn(BaseModel):
    decisions: list[DecisionIn]
    note: str | None = Field(default=None, max_length=500)


class RollbackIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class IdentityIn(BaseModel):
    trade_name_en: str | None = Field(default=None, max_length=255)
    trade_name_ar: str | None = Field(default=None, max_length=255)
    scientific_name: str | None = Field(default=None, max_length=255)
    manufacturer: str | None = Field(default=None, max_length=255)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    classification: str | None = Field(default=None, max_length=100)
    dosage_form: str | None = Field(default=None, max_length=50)
    route: str | None = Field(default=None, max_length=50)
    strength_text: str | None = Field(default=None, max_length=50)


class PriceIn(BaseModel):
    selling_price: Decimal = Field(ge=0, le=Decimal("100000000"))
    purchase_price: Decimal | None = Field(default=None, ge=0, decimal_places=4)
    public_price: Decimal | None = Field(default=None, ge=0)
    price_source: str = Field(default="manual", max_length=20)
    branch_id: uuid.UUID | None = None
    effective_date: str | None = None
    note: str | None = Field(default=None, max_length=500)
    source_url: str | None = Field(default=None, max_length=1000)

    @field_validator("selling_price", "public_price")
    @classmethod
    def _whole_piastre_price(cls, value: Decimal | None) -> Decimal | None:
        """Customer-facing prices are whole piastres (docs/money-rounding.md)."""
        return require_whole_piastre(value, field="price")


def _batch_out(batch: CatalogBatch) -> dict[str, Any]:
    return {
        "id": str(batch.id),
        "batch_code": batch.batch_code,
        "status": batch.status,
        "source_kind": batch.source_kind,
        "source_ref": batch.source_ref,
        "source_checksum": batch.source_checksum,
        "row_count": batch.row_count,
        "fact_count": batch.fact_count,
        "issue_count": batch.issue_count,
        "staged_at": batch.staged_at.isoformat() if batch.staged_at else None,
        "normalized_at": batch.normalized_at.isoformat() if batch.normalized_at else None,
        "deduped_at": batch.deduped_at.isoformat() if batch.deduped_at else None,
        "validated_at": batch.validated_at.isoformat() if batch.validated_at else None,
        "reviewed_at": batch.reviewed_at.isoformat() if batch.reviewed_at else None,
        "approved_at": batch.approved_at.isoformat() if batch.approved_at else None,
        "released_at": batch.released_at.isoformat() if batch.released_at else None,
        "rolled_back_at": batch.rolled_back_at.isoformat() if batch.rolled_back_at else None,
        "rollback_reason": batch.rollback_reason,
        "submitted_by": str(batch.submitted_by) if batch.submitted_by else None,
        "approved_by": str(batch.approved_by) if batch.approved_by else None,
        "released_by": str(batch.released_by) if batch.released_by else None,
    }


def _fact_out(fact: CatalogBatchFact) -> dict[str, Any]:
    return {
        "id": str(fact.id),
        "row_id": str(fact.row_id),
        "entity_kind": fact.entity_kind,
        "field": fact.field,
        "value": fact.value_json,
        "normalized_value": fact.normalized_value,
        "status": fact.status,
        "value_state": fact.value_state,
        "match_level": fact.match_level,
        "decision": fact.decision,
        "decision_reason": fact.decision_reason,
        "issues": fact.issues,
        "provenance": fact.provenance,
        "target_id": str(fact.target_id) if fact.target_id else None,
    }


def _rows_from_workbook(raw: bytes, filename: str) -> list[dict[str, Any]]:
    """Read the pharmacy's workbook: the import sheet plus the QA_Audit ledger.

    The two sheets are merged on the source row number, so every fact the pipeline
    creates can carry the review state and the source URL the audit sheet already
    recorded. A plain CSV/XLSX with only the 18 catalog columns also works: the QA
    columns are then simply absent.
    """
    from openpyxl import load_workbook

    check_workbook_archive(raw)
    workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    if not workbook.sheetnames:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="The workbook has no sheets.")

    # NO FALLBACK TO WHATEVER SHEET IS FIRST. This line used to take the first sheet in the file
    # when the pipeline's own name was absent, so a pharmacy that uploaded a price list or a
    # suppliers sheet got a catalogue built out of it with no complaint - a silent WRONG import,
    # which is worse than a refused one. The accepted names live in
    # services/workbook_sheets.py, and a file with neither is refused by name.
    import_sheet = next(
        (name for name in ACCEPTED_ITEM_SHEETS if name in workbook.sheetnames), None
    )
    if import_sheet is None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "This workbook has no items sheet. Accepted names: "
                f"{', '.join(ACCEPTED_ITEM_SHEETS)}; this file has: "
                f"{', '.join(workbook.sheetnames) or '(no sheets)'}."
            ),
        )
    rows = _sheet_rows(workbook[import_sheet])
    if not rows:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=f"{import_sheet} is empty.")

    audit_sheet = "QA_Audit" if "QA_Audit" in workbook.sheetnames else None
    if audit_sheet:
        audit_rows = _sheet_rows(workbook[audit_sheet])
        by_row: dict[str, dict[str, Any]] = {}
        for audit in audit_rows:
            source_row = audit.get("source_row")
            if source_row is not None:
                by_row[str(source_row)] = audit
        for index, row in enumerate(rows, start=1):
            companion = by_row.get(str(index)) or by_row.get(str(row.get("internal_code")))
            if companion:
                for key, value in companion.items():
                    row.setdefault(key, value)
    for row in rows:
        row["__source_file"] = filename
    return rows


def _sheet_rows(sheet: Any) -> list[dict[str, Any]]:
    iterator = sheet.iter_rows(values_only=True)
    header = next(iterator, None)
    if not header:
        return []
    columns = [str(name).strip() if name is not None else "" for name in header]
    result: list[dict[str, Any]] = []
    for values in iterator:
        if values is None or all(value is None for value in values):
            continue
        row = {
            columns[index]: values[index]
            for index in range(min(len(columns), len(values)))
            if columns[index]
        }
        result.append(row)
    return result


class CatalogBatchData(BaseModel):
    """One staged batch and the stamp of every stage it has been through.

    Each stage timestamp is null until that stage ran, and null is the honest answer: a
    batch that was never validated is not "validated at zero", and a screen that reads a
    missing stamp as a pass is the failure this shape exists to prevent. The three actor
    fields are null for the same reason - the pipeline records who did each step, and a
    stage nobody has done has nobody to name.
    """

    id: str
    batch_code: str
    status: str
    source_kind: str
    source_ref: str | None
    source_checksum: str | None
    row_count: int
    fact_count: int
    issue_count: int
    staged_at: str
    normalized_at: str | None
    deduped_at: str | None
    validated_at: str | None
    reviewed_at: str | None
    approved_at: str | None
    released_at: str | None
    rolled_back_at: str | None
    rollback_reason: str | None
    submitted_by: str | None
    approved_by: str | None
    released_by: str | None


class CatalogBatchFactData(BaseModel):
    """One field of one row, with the provenance that says where it came from.

    `value` is whatever the sheet held for that field, so it stays open: a strength is a
    number, a trade name is text and a null cell is null, and narrowing it here would be a
    guess about a spreadsheet. `normalized_value` is the pipeline's own reading of it and
    is null when normalization could not produce one.
    """

    id: str
    row_id: str
    entity_kind: str
    field: str
    value: Any
    normalized_value: str | None
    status: str
    value_state: str
    match_level: str
    decision: str | None
    decision_reason: str | None
    issues: list[dict[str, Any]]
    provenance: dict[str, Any]
    target_id: str | None


class CatalogBatchDetailData(CatalogBatchData):
    """The batch, plus its facts when the caller asked for them.

    `facts` is null rather than absent when `include_facts=false`: the caller chose not to
    receive them, and a key that disappears makes every client branch on presence.
    """

    facts: list[CatalogBatchFactData] | None


class CatalogLedgerRowData(BaseModel):
    """One line of the review ledger, in the shape the pharmacy's QA_Audit sheet uses.

    Every fact-derived field is nullable because the ledger view LEFT JOINs rows to facts:
    a row with no facts is still a row, and it has no field, no value and no decision to
    report. `captured_at` is the provenance's own text, not a timestamp column.
    """

    source_row: int
    internal_code: str | None
    trade_name_en: str | None
    trade_name_ar: str | None
    row_status: str
    field: str | None
    value: Any
    value_state: str | None
    match_level: str | None
    fact_status: str | None
    decision: str | None
    source_kind: str | None
    source_ref: str | None
    source_url: str | None
    source_column: str | None
    captured_at: str | None


class CatalogBatchNormalizedData(CatalogBatchData):
    """Normalize: the batch, plus what that pass changed."""

    rows: int
    rejected_rows: int
    facts: int
    issues: int


class CatalogBatchDedupedData(CatalogBatchData):
    duplicates: int
    spelling_flags: int
    scientific_conflicts: int
    pack_unit_conflicts: int
    resolved_targets: int


class CatalogBatchValidatedData(CatalogBatchData):
    ready: int
    invalid: int
    absent: int
    warnings: int


class CatalogBatchReviewedData(CatalogBatchData):
    accepted: int
    rejected: int


class CatalogBatchApprovedData(CatalogBatchData):
    """`facts` is the count that became releasable, and `self_approved` records that the
    same person staged and approved it - a fact the audit trail needs, not a verdict."""

    facts: int
    self_approved: bool


class CatalogBatchReleasedData(CatalogBatchData):
    facts: int
    medications_created: int
    medications_updated: int
    prices: int
    packs: int
    barcodes: int
    #: The packaging shape the release could state. A workbook row names a pack size in only some
    #: of its rows, and the ones it does not name keep ONE level: these four are the figures that
    #: say so instead of letting a dead unit column look like a working one. The release has always
    #: computed them; this model dropped them, so the screen that reports a release could not.
    medicines_with_two_levels: int
    medicines_with_one_level: int
    single_level_by_reason: dict[str, int]
    allocation_remainder_total: str


class CatalogBatchRolledBackData(CatalogBatchData):
    facts: int
    prices_restored: int
    fields_restored: int
    products_soft_deleted: int
    barcodes_soft_deleted: int


class CatalogBatchOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchData


class CatalogBatchListOut(BaseModel):
    success: Literal[True]
    data: list[CatalogBatchData]


class CatalogBatchDetailOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchDetailData


class CatalogLedgerOut(BaseModel):
    success: Literal[True]
    data: list[CatalogLedgerRowData]


class CatalogBatchNormalizedOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchNormalizedData


class CatalogBatchDedupedOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchDedupedData


class CatalogBatchValidatedOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchValidatedData


class CatalogBatchReviewedOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchReviewedData


class CatalogBatchApprovedOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchApprovedData


class CatalogBatchReleasedOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchReleasedData


class CatalogBatchRolledBackOut(BaseModel):
    success: Literal[True]
    data: CatalogBatchRolledBackData


@router.post("/pipeline/batches", response_model=CatalogBatchOut)
async def create_batch(
    request: Request,
    body: BatchIn | None = None,
    file: UploadFile | None = File(default=None),
    source_kind: str | None = Form(default=None),
    source_ref: str | None = Form(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _stage,
) -> dict[str, object]:
    """Stage a batch from parsed rows or from an uploaded workbook."""
    enforce_csrf(request)
    rows: list[dict[str, Any]]
    kind = body.source_kind if body is not None else (source_kind or "file")
    reference = body.source_ref if body is not None else source_ref
    note = body.note if body is not None else None
    if file is not None:
        raw = await read_capped(request, file, MAX_WORKBOOK_BYTES)
        rows = _rows_from_workbook(raw, file.filename or "upload")
        reference = reference or file.filename
        kind = source_kind or kind or "file"
    elif body is not None and body.rows:
        rows = body.rows
    else:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Send either a workbook file or a rows array.",
        )
    batch = await pipeline.stage_source(
        session,
        actor=actor,
        source_kind=kind,
        rows=rows,
        source_ref=reference,
        note=note,
    )
    return success_envelope(_batch_out(batch))


@router.get("/pipeline/batches", response_model=CatalogBatchListOut)
async def list_batches(
    session: AsyncSession = Depends(get_session, scope="function"),
    limit: int = Query(default=50, ge=1, le=200),
    _: None = _view,
) -> dict[str, object]:
    rows = (
        await session.execute(
            select(CatalogBatch)
            .where(CatalogBatch.is_deleted.is_(False))
            .order_by(CatalogBatch.staged_at.desc())
            .limit(limit)
        )
    ).scalars()
    return success_envelope([_batch_out(batch) for batch in rows])


@router.get("/pipeline/batches/{batch_id}", response_model=CatalogBatchDetailOut)
async def get_batch(
    batch_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    include_facts: bool = Query(default=True),
    _: None = _view,
) -> dict[str, object]:
    batch = await pipeline_support.get_batch(session, batch_id)
    payload: dict[str, Any] = _batch_out(batch)
    if include_facts:
        facts = (
            await session.execute(
                select(CatalogBatchFact)
                .where(CatalogBatchFact.batch_id == batch.id)
                .order_by(CatalogBatchFact.created_at, CatalogBatchFact.id)
                .limit(500)
            )
        ).scalars()
        payload["facts"] = [_fact_out(fact) for fact in facts]
    return success_envelope(payload)


@router.get("/pipeline/batches/{batch_id}/ledger", response_model=CatalogLedgerOut)
async def get_ledger(
    batch_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    limit: int = Query(default=200, ge=1, le=1000),
    _: None = _view,
) -> dict[str, object]:
    """The review ledger, in the shape the pharmacy's QA_Audit sheet uses."""
    from sqlalchemy import text

    rows = (
        await session.execute(
            text(
                "SELECT source_row, internal_code, trade_name_en, trade_name_ar, row_status,"
                " field, value_json, value_state, match_level, fact_status, decision,"
                " source_kind, source_ref, source_url, source_column, captured_at"
                " FROM catalog_batch_review_ledger WHERE batch_id = :batch_id"
                " ORDER BY source_row, field LIMIT :limit"
            ).bindparams(batch_id=batch_id, limit=limit)
        )
    ).all()
    return success_envelope(
        [
            {
                "source_row": row[0],
                "internal_code": row[1],
                "trade_name_en": row[2],
                "trade_name_ar": row[3],
                "row_status": row[4],
                "field": row[5],
                "value": row[6],
                "value_state": row[7],
                "match_level": row[8],
                "fact_status": row[9],
                "decision": row[10],
                "source_kind": row[11],
                "source_ref": row[12],
                "source_url": row[13],
                "source_column": row[14],
                "captured_at": row[15],
            }
            for row in rows
        ]
    )


@router.post("/pipeline/batches/{batch_id}/normalize", response_model=CatalogBatchNormalizedOut)
async def normalize_batch(
    batch_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _stage,
) -> dict[str, object]:
    enforce_csrf(request)
    batch = await pipeline_support.get_batch(session, batch_id)
    result = await pipeline.stage_normalize(session, actor=actor, batch=batch)
    return success_envelope({**_batch_out(batch), **result})


@router.post("/pipeline/batches/{batch_id}/dedupe", response_model=CatalogBatchDedupedOut)
async def dedupe_batch(
    batch_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _stage,
) -> dict[str, object]:
    enforce_csrf(request)
    batch = await pipeline_support.get_batch(session, batch_id)
    result = await pipeline.stage_dedupe(session, actor=actor, batch=batch)
    return success_envelope({**_batch_out(batch), **result})


@router.post("/pipeline/batches/{batch_id}/validate", response_model=CatalogBatchValidatedOut)
async def validate_batch(
    batch_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _stage,
) -> dict[str, object]:
    enforce_csrf(request)
    batch = await pipeline_support.get_batch(session, batch_id)
    result = await pipeline.stage_validate(session, actor=actor, batch=batch)
    return success_envelope({**_batch_out(batch), **result})


@router.post("/pipeline/batches/{batch_id}/review", response_model=CatalogBatchReviewedOut)
async def review_batch(
    batch_id: uuid.UUID,
    body: ReviewIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _stage,
) -> dict[str, object]:
    enforce_csrf(request)
    batch = await pipeline_support.get_batch(session, batch_id)
    result = await pipeline.stage_review(
        session,
        actor=actor,
        batch=batch,
        decisions=[
            ReviewDecision(fact_id=item.fact_id, decision=item.decision, reason=item.reason)
            for item in body.decisions
        ],
        note=body.note,
    )
    return success_envelope({**_batch_out(batch), **result})


@router.post("/pipeline/batches/{batch_id}/approve", response_model=CatalogBatchApprovedOut)
async def approve_batch(
    batch_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _approve,
) -> dict[str, object]:
    enforce_csrf(request)
    batch = await pipeline_support.get_batch(session, batch_id)
    result = await pipeline.stage_approve(session, actor=actor, batch=batch)
    return success_envelope({**_batch_out(batch), **result})


@router.post("/pipeline/batches/{batch_id}/release", response_model=CatalogBatchReleasedOut)
async def release_batch(
    batch_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _approve,
) -> dict[str, object]:
    enforce_csrf(request)
    batch = await pipeline_support.get_batch(session, batch_id)
    result = await pipeline.stage_release(session, actor=actor, batch=batch)
    return success_envelope({**_batch_out(batch), **result})


@router.post("/pipeline/batches/{batch_id}/rollback", response_model=CatalogBatchRolledBackOut)
async def rollback_batch(
    batch_id: uuid.UUID,
    body: RollbackIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _approve,
) -> dict[str, object]:
    enforce_csrf(request)
    batch = await pipeline_support.get_batch(session, batch_id)
    result = await pipeline.stage_rollback(session, actor=actor, batch=batch, reason=body.reason)
    return success_envelope({**_batch_out(batch), **result})


class ProductIdentityData(BaseModel):
    """The definition of a product, separate from its packaging and its price.

    `identity_version` is the count of corrections, so a screen can say "third correction"
    rather than showing a name with no history. Every descriptive field is nullable because
    a definition the pharmacy typed in has only the fields they filled.
    """

    id: str
    medication_id: str
    trade_name_en: str
    trade_name_ar: str | None
    scientific_name: str | None
    manufacturer: str | None
    country_code: str | None
    classification: str | None
    dosage_form: str | None
    route: str | None
    strength_text: str | None
    eda_registration_no: str | None
    identity_source: str
    identity_version: int


class ProductIngredientData(BaseModel):
    position: int
    name: str
    strength_value: str | None
    strength_unit: str | None
    is_primary: bool


class ProductPackIdentityData(BaseModel):
    """One packaging level's identity fields. `gtin` is nullable because most Egyptian
    packs have none and inventing one would be worse than leaving it empty."""

    packaging_id: str
    pack_size: str
    pack_unit: str | None
    base_unit: str | None
    base_unit_qty: str
    gtin: str | None
    pack_source: str


class ProductIdentityDetailData(BaseModel):
    identity: ProductIdentityData
    ingredients: list[ProductIngredientData]
    packs: list[ProductPackIdentityData]


class ProductIdentityWrittenData(BaseModel):
    """What a correction returned: the identity it wrote and its new version number."""

    id: str
    identity_version: int
    trade_name_en: str


class PriceVersionData(BaseModel):
    """One price version. A version is closed by a later one, never overwritten, so
    `superseded_at` is what tells a screen whether this is the price to charge.

    `approved_by` and `approved_kind` are null for a price recorded without approval, and
    the money fields are strings because that is what the service quantizes them to.
    """

    id: str
    version_no: int
    selling_price: str
    previous_selling_price: str | None
    purchase_price: str | None
    public_price: str | None
    price_source: str
    effective_date: str
    last_verified_at: str | None
    approved_by: str | None
    approved_kind: str | None
    superseded_at: str | None
    branch_id: str | None
    batch_id: str | None
    note: str | None


class PriceVersionWrittenData(BaseModel):
    id: str
    version_no: int
    selling_price: str
    previous_selling_price: str | None


class CompletenessItemData(BaseModel):
    """One product's four completeness axes, each in a `complete` and a `verified` form.

    The two are different questions: a barcode exists, or a barcode was verified against a
    source. Collapsing them would let a typed-in guess read as a checked fact.
    """

    medication_id: str
    trade_name: str
    sellable_levels: int
    identity_complete: bool
    packaging_complete: bool
    barcode_complete: bool
    price_complete: bool
    identity_verified: bool
    packaging_verified: bool
    barcode_verified: bool
    price_verified: bool


class CompletenessAxisData(BaseModel):
    complete: int
    verified: int
    complete_pct: float
    verified_pct: float


class CompletenessAxesData(BaseModel):
    identity: CompletenessAxisData
    packaging: CompletenessAxisData
    barcode: CompletenessAxisData
    price: CompletenessAxisData


class BranchCompletenessData(BaseModel):
    """`overall_pct` is the mean of the four axes, not a share of items: a branch where
    every barcode is missing but every price is set is not 75% complete, and the four axes
    above it are what a manager acts on."""

    branch_id: str
    items_total: int
    items_fully_complete: int
    fully_complete_pct: float
    axes: CompletenessAxesData
    overall_pct: float
    worst_items: list[CompletenessItemData]


class ProductIdentityOut(BaseModel):
    success: Literal[True]
    data: ProductIdentityDetailData


class ProductIdentityWrittenOut(BaseModel):
    success: Literal[True]
    data: ProductIdentityWrittenData


class PriceHistoryOut(BaseModel):
    success: Literal[True]
    data: list[PriceVersionData]


class PriceVersionWrittenOut(BaseModel):
    success: Literal[True]
    data: PriceVersionWrittenData


class CompletenessItemsOut(BaseModel):
    success: Literal[True]
    data: list[CompletenessItemData]


class BranchCompletenessOut(BaseModel):
    success: Literal[True]
    data: BranchCompletenessData


class CompletenessItemOut(BaseModel):
    success: Literal[True]
    data: CompletenessItemData


@router.get("/medications/{medication_id}/identity", response_model=ProductIdentityOut)
async def get_identity(
    medication_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    identity = await identity_service.get_identity(session, medication_id)
    if identity is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="This product has no identity record.")
    ingredients = await identity_service.get_ingredients(session, identity.id)
    packs = await identity_service.get_pack_identities(session, medication_id)
    return success_envelope(
        {
            "identity": {
                "id": str(identity.id),
                "medication_id": str(identity.medication_id),
                "trade_name_en": identity.trade_name_en,
                "trade_name_ar": identity.trade_name_ar,
                "scientific_name": identity.scientific_name,
                "manufacturer": identity.manufacturer,
                "country_code": identity.country_code,
                "classification": identity.classification,
                "dosage_form": identity.dosage_form,
                "route": identity.route,
                "strength_text": identity.strength_text,
                "eda_registration_no": identity.eda_registration_no,
                "identity_source": identity.identity_source,
                "identity_version": identity.identity_version,
            },
            "ingredients": [
                {
                    "position": item.position,
                    "name": item.ingredient_name,
                    "strength_value": (
                        str(item.strength_value) if item.strength_value is not None else None
                    ),
                    "strength_unit": item.strength_unit,
                    "is_primary": item.is_primary,
                }
                for item in ingredients
            ],
            "packs": [
                {
                    "packaging_id": str(pack.packaging_id),
                    "pack_size": str(pack.pack_size),
                    "pack_unit": pack.pack_unit,
                    "base_unit": pack.base_unit,
                    "base_unit_qty": str(pack.base_unit_qty),
                    "gtin": pack.gtin,
                    "pack_source": pack.pack_source,
                }
                for pack in packs
            ],
        }
    )


@router.put("/medications/{medication_id}/identity", response_model=ProductIdentityWrittenOut)
async def put_identity(
    medication_id: uuid.UUID,
    body: IdentityIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _stage,
) -> dict[str, object]:
    """Correct the definition. This path cannot touch a price: it has no price."""
    enforce_csrf(request)
    from pharmaos_api.models import Medication

    medication = (
        await session.execute(select(Medication).where(Medication.id == medication_id))
    ).scalar_one_or_none()
    if medication is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="Medication not found.")
    values = {key: value for key, value in body.model_dump().items() if value is not None}
    identity = await identity_service.upsert_identity(
        session, actor=actor, medication=medication, values=values, source="manual"
    )
    return success_envelope(
        {
            "id": str(identity.id),
            "identity_version": identity.identity_version,
            "trade_name_en": identity.trade_name_en,
        }
    )


@router.get("/packaging/{packaging_id}/prices", response_model=PriceHistoryOut)
async def get_prices(
    packaging_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    branch_id: uuid.UUID | None = Query(default=None),
    _: None = _view,
) -> dict[str, object]:
    versions = await price_service.price_history(
        session, packaging_id=packaging_id, branch_id=branch_id
    )
    return success_envelope(
        [
            {
                "id": str(version.id),
                "version_no": version.version_no,
                "selling_price": str(version.selling_price),
                "previous_selling_price": (
                    str(version.previous_selling_price)
                    if version.previous_selling_price is not None
                    else None
                ),
                "purchase_price": (
                    str(version.purchase_price) if version.purchase_price is not None else None
                ),
                "public_price": (
                    str(version.public_price) if version.public_price is not None else None
                ),
                "price_source": version.price_source,
                "effective_date": version.effective_date.isoformat(),
                "last_verified_at": (
                    version.last_verified_at.isoformat() if version.last_verified_at else None
                ),
                "approved_by": str(version.approved_by) if version.approved_by else None,
                "approved_kind": version.approved_kind,
                "superseded_at": (
                    version.superseded_at.isoformat() if version.superseded_at else None
                ),
                "branch_id": str(version.branch_id) if version.branch_id else None,
                "batch_id": str(version.batch_id) if version.batch_id else None,
                "note": version.note,
            }
            for version in versions
        ]
    )


@router.post("/packaging/{packaging_id}/prices", response_model=PriceVersionWrittenOut)
async def post_price(
    packaging_id: uuid.UUID,
    body: PriceIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _stage,
) -> dict[str, object]:
    """Record a new price version. The old one is closed, never overwritten."""
    enforce_csrf(request)
    packaging = (
        await session.execute(
            select(MedicationPackaging).where(
                MedicationPackaging.id == packaging_id,
                MedicationPackaging.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if packaging is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="Packaging level not found.")
    import datetime as dt

    effective = (
        dt.date.fromisoformat(body.effective_date) if body.effective_date else pharmacy_today()
    )
    version = await price_service.record_price(
        session,
        actor=actor,
        packaging_id=packaging_id,
        selling_price=body.selling_price,
        purchase_price=body.purchase_price,
        public_price=body.public_price,
        price_source=body.price_source,
        branch_id=body.branch_id,
        effective_date=effective,
        note=body.note,
        source_url=body.source_url,
        last_verified_at=dt.datetime.now(dt.UTC) if body.source_url else None,
    )
    return success_envelope(
        {
            "id": str(version.id),
            "version_no": version.version_no,
            "selling_price": str(version.selling_price),
            "previous_selling_price": (
                str(version.previous_selling_price)
                if version.previous_selling_price is not None
                else None
            ),
        }
    )


@router.get("/completeness/items", response_model=CompletenessItemsOut)
async def completeness_items(
    session: AsyncSession = Depends(get_session, scope="function"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(await completeness.item_rows(session, limit=limit, offset=offset))


@router.get("/completeness/branch/{branch_id}", response_model=BranchCompletenessOut)
async def completeness_branch(
    branch_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    worst: int = Query(default=10, ge=0, le=100),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(
        await completeness.branch_dashboard(session, branch_id=branch_id, limit=worst)
    )


@router.get("/completeness/items/{medication_id}", response_model=CompletenessItemOut)
async def completeness_item(
    medication_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    item = await completeness.item_completeness(session, medication_id=medication_id)
    if item is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="No completeness row for this product.")
    return success_envelope(item)


class PriceBelowCostRowData(BaseModel):
    """One price that was set below cost, and who accepted it."""

    id: str
    packaging_id: str
    medication_id: str | None
    branch_id: str | None
    selling_price: str
    # Blanked for a caller without the financial permission (D53): the row still says a loss was
    # accepted, which is what inventory.view buys, and the two numbers that say how much are gone.
    cost: str | None
    difference: str | None
    price_source: str
    approved_kind: str
    acknowledged_by: str | None
    acknowledged_at: str


class PriceBelowCostOut(BaseModel):
    success: Literal[True]
    data: PriceBelowCostData


class PriceBelowCostData(BaseModel):
    """The rows, and the count of all of them under the same predicate."""

    total: int
    rows: list[PriceBelowCostRowData]


@router.get("/price-below-cost", response_model=PriceBelowCostOut)
async def price_below_cost_listing(
    approved_kind: str | None = Query(
        default=None,
        pattern="^(user|import)$",
        description="user = somebody set the price; import = a bulk catalogue path accepted it.",
    ),
    branch_id: uuid.UUID | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    actor: User = Depends(get_current_user),
    _: None = _view,
    __: None = Depends(require_permission(FINANCIAL_PERMISSION)),
) -> dict[str, object]:
    """The prices SET below cost, with the count of all of them.

    This is how "what did the import accept at a loss" is answered after the fact: `total` is
    counted with the same predicate as the rows, so the number a person reads and the page
    behind it cannot disagree. A filter that matches nothing is a successful answer with
    total 0, not a failure — an import that accepted no losses is good news, and it must not
    look like an error.

    The sale-side twin (a cashier accepting a loss) is not here: it is a different act, in
    below_cost_acknowledgements. Both are read together through the below_cost_ledger view.

    FINANCIAL DATA, SO THE FINANCIAL PERMISSION IS REQUIRED. `inventory.view` was the only guard,
    which let a cashier read what the pharmacy paid for every item priced at a loss; the sibling
    rule in routers/inventory.py is that the role that sets a cost is the role that answers for
    margin. The rows are still passed through `hide_cost_fields` below, so a future relaxation of
    this permission does not silently hand the numbers back.
    """
    # THE ENVELOPE IS A DICT, AND SAYING SO IS WHAT KEEPS THE RETURN TYPE. success_envelope answers
    # Any, so without this annotation hide_cost_fields is called with Any and the route returns Any
    # to a function declared dict[str, object] - the row moved from return-value to no-any-return
    # when the overloads went in, which is the same defect one step earlier.
    payload: dict[str, object] = success_envelope(
        await price_service.list_price_below_cost(
            session,
            approved_kind=approved_kind,
            branch_id=branch_id,
            skip=skip,
            limit=limit,
        )
    )
    # D53, AND THIS ROUTE WAS THE ONE PLACE IN THIS MODULE THE RULE WAS NOT APPLIED. What it
    # lists is what the pharmacy PAID: `cost` is the number and `difference` is the same number
    # by subtraction, because `selling_price` sits beside it on the row. `inventory.view` is not
    # the financial permission, so a cashier reaches this route; both fields are blanked
    # together, because blanking one and leaving the other hands the cost over in two pieces.
    return hide_cost_fields(
        payload,
        can_fin=await can_see_financial(session, actor),
        extra_fields=("difference",),
    )
