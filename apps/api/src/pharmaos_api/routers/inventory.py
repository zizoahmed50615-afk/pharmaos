"""Inventory endpoints (P1-M7): stock-on-hand, batches, receiving, adjustments,
batch status (quarantine/recall), minimal suppliers, and the derived-cache integrity view.

Permission tiers per the CLAUDE.md matrix: view    = inventory.view (all roles)
  receive = inventory.purchase (super_admin, branch_manager)
  adjust / quarantine / rebuild = inventory.adjust (super_admin, branch_manager, pharmacist)
Mutations enforce CSRF; lists are paginated (<=100). Batches remain the ONLY
quantity truth — every mutation flows through inventory_service so a movement is
written and the derived cache stays in the same transaction.
"""

import datetime as dt
import io
import uuid
from decimal import Decimal
from typing import Literal, overload

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import no_branch_error, request_scope
from pharmaos_api.db import get_session, get_session_factory
from pharmaos_api.deps import get_current_user, require_permission, user_has_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import MedicationBatch, User
from pharmaos_api.responses import CsvResponse
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import inventory_service as svc
from pharmaos_api.services import (
    opening_balance_service,
    pack_serial_service,
    receipt_price_service,
)
from pharmaos_api.services.catalog_io_service import check_workbook_archive
from pharmaos_api.services.csv_safe import csv_safe
from pharmaos_api.services.financial_redaction import (
    FINANCIAL_PERMISSION,
    can_see_financial,
    redact_fields,
)
from pharmaos_api.uploads import read_capped

router = APIRouter(prefix="/api/v1", tags=["inventory"])

_view = Depends(require_permission("inventory.view"))
_receive = Depends(require_permission("inventory.purchase"))
_adjust = Depends(require_permission("inventory.adjust"))
_edit = Depends(require_permission("inventory.edit"))
# Decision D53: cost, purchase price and margin are financial data on every
# channel. An action that WRITES a purchase price is behind the same permission
# as reading one — the role that sets cost is the role that answers for margin.
_financial = Depends(require_permission(FINANCIAL_PERMISSION))

# The money fields these payloads carry. The rule that decides who may see them
# lives in services/financial_redaction.py; this is only the list of names this
# module's own responses use, so a cashier still gets stock without cost.
_COST_FIELDS = frozenset(
    {
        "purchase_price",
        "cost",
        "margin",
        "value",
        "total_value",
        "sellable_value",
        "locked_value",
        "expired_value",
    }
)


# THE RETURN TYPE SURVIVES THE CALL, FOR THE CALLERS THAT KNOW WHAT THEY PASSED. Two overloads
# rather than a TypeVar: mypy cannot narrow a TypeVar with isinstance, and the body below narrows on
# dict and list to walk them. A dict in, a dict of the same shape out - the comprehension rebuilds
# it with the same keys and values of the same types - so the route that returns dict[str, object]
# keeps that type instead of losing it to `object` (check-api-types row 20).
@overload
def hide_cost_fields(
    payload: dict[str, object], *, can_fin: bool, extra_fields: tuple[str, ...] = ()
) -> dict[str, object]: ...


@overload
def hide_cost_fields(
    payload: object, *, can_fin: bool, extra_fields: tuple[str, ...] = ()
) -> object: ...


def hide_cost_fields(
    payload: object, *, can_fin: bool, extra_fields: tuple[str, ...] = ()
) -> object:
    """Blank every money field on a delivered payload for a caller without the
    financial permission (decision D53). Delegates the blanking itself to the
    shared `redact_fields`; nested dicts and lists are walked so one call covers
    a report's rows and its totals alike."""
    if can_fin:
        return payload
    money = _COST_FIELDS | set(extra_fields)
    if isinstance(payload, dict):
        present = tuple(key for key in payload if key in money)
        redacted = (
            redact_fields(payload, fields=present, can_see_financial=False)
            if present
            else dict(payload)
        )
        return {
            key: (
                value
                if key in money
                else hide_cost_fields(value, can_fin=False, extra_fields=extra_fields)
            )
            for key, value in (redacted if redacted is not None else payload).items()
        }
    if isinstance(payload, list):
        return [
            hide_cost_fields(item, can_fin=False, extra_fields=extra_fields) for item in payload
        ]
    return payload


def _batch(b: MedicationBatch) -> dict[str, object]:
    return {
        "id": str(b.id),
        "branch_id": str(b.branch_id),
        "medication_id": str(b.medication_id),
        "batch_number": b.batch_number,
        "expiry_date": b.expiry_date.isoformat(),
        "quantity": str(b.quantity),
        # Inside the lot but not sellable until released: a customer return waiting
        # for a pharmacist's inspection (20261217001000).
        "held_quantity": str(b.held_quantity),
        "purchase_price": str(b.purchase_price),
        "supplier_id": str(b.supplier_id) if b.supplier_id else None,
        "status": b.status,
        "received_at": b.received_at.isoformat(),
    }


class ReceiveIn(BaseModel):
    branch_id: uuid.UUID
    medication_id: uuid.UUID
    batch_number: str = Field(min_length=1, max_length=50)
    expiry_date: dt.date
    quantity: Decimal = Field(gt=0, le=Decimal("1000000"), decimal_places=3)
    # 4 dp max; more precision is REJECTED (422), never silently rounded.
    purchase_price: Decimal = Field(ge=0, le=Decimal("1000000"), decimal_places=4)
    # Optional updated selling price at the selected packaging level (or default
    # sale level when packaging_id is omitted).
    selling_price: Decimal | None = Field(
        default=None, ge=0, le=Decimal("1000000"), decimal_places=2
    )
    supplier_id: uuid.UUID | None = None
    # Optional packaging level: when set, quantity/purchase_price are at that
    # level (e.g. boxes) and are converted to the smallest unit for the batch.
    packaging_id: uuid.UUID | None = None
    # P2-M3: 2D-scanned pack serials + their GTIN (both optional).
    gtin: str | None = Field(default=None, max_length=14)
    serials: list[str] = Field(default_factory=list, max_length=1000)
    # Shelf slot for first receipt (M2): normalized first, then written ONLY
    # when the current slot is NULL — never clears or overwrites via receive.
    shelf_location: str | None = Field(default=None, max_length=10)
    # The public price printed on the supplier's invoice, when the operator read
    # one off it. Optional by design: it is the receipt's second witness of the
    # approved price, and a guessed witness is worse than none.
    public_price: Decimal | None = Field(
        default=None, ge=0, le=Decimal("1000000"), decimal_places=2
    )


class AdjustIn(BaseModel):
    quantity_delta: Decimal = Field(le=Decimal("1000000"), ge=Decimal("-1000000"), decimal_places=3)
    reason: str = Field(min_length=1, max_length=500)


class BatchPatchIn(BaseModel):
    purchase_price: Decimal = Field(ge=0, le=Decimal("1000000"), decimal_places=4)
    packaging_id: uuid.UUID | None = None
    # A purchase-price correction is a financial change: the WHY is mandatory (same
    # rule as quantity adjustments) and must contain a non-blank character.
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")


class StatusIn(BaseModel):
    status: str = Field(pattern="^(active|quarantined|expired|recalled|depleted)$")
    reason: str = Field(default="", max_length=500)


class HoldReleaseIn(BaseModel):
    quantity: Decimal = Field(gt=0, le=Decimal("1000000"), decimal_places=3)
    reason: str = Field(min_length=1, max_length=500)


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class RebuildIn(BaseModel):
    branch_id: uuid.UUID


class StockSettingsIn(BaseModel):
    branch_id: uuid.UUID
    medication_id: uuid.UUID
    reorder_point: Decimal | None = Field(default=None, ge=0, le=Decimal("1000000"))
    min_stock_level: Decimal | None = Field(default=None, ge=0, le=Decimal("1000000"))
    max_stock_level: Decimal | None = Field(default=None, ge=0, le=Decimal("1000000"))
    # No pattern here by design (M2): raw input is normalized FIRST in the
    # service (a-3 -> A3), then pattern-checked. max_length is a cheap guard.
    shelf_location: str | None = Field(default=None, max_length=10)


class InventoryRowData(BaseModel):
    """One stocked product at a branch, as the inventory screen lists it.

    The three policy levels are nullable because a branch that never set a reorder policy has
    no number to report. `selling_price` is the default pack's price, not a cost, so it
    survives the financial redaction that blanks the batch price.
    """

    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    cached_quantity: str
    min_stock_level: str | None
    max_stock_level: str | None
    reorder_point: str | None
    shelf_location: str | None
    low_stock: bool
    selling_price: str | None
    #: The batch rows' own sum, in the cache's definition - the number `drift_check` compares
    #: against, so `stock_disagrees` means real drift rather than expired stock.
    on_hand_quantity: str
    #: What the till can dispense (expired and held lots excluded). Lower than `on_hand_quantity`
    #: whenever the shelf holds expired stock, which is a fact about the shelf, not an error.
    sellable_quantity: str
    #: `cached_quantity != on_hand_quantity`: this row's number is not what the shelf records say.
    stock_disagrees: bool
    #: THE BATCH THE TILL WOULD DISPENSE FIRST, or null when no batch is recorded.
    #:
    #: This field is why the list can draw «كود التشغيلة» in every row. The service selects it, but
    #: a
    #: `response_model` STRIPS anything it does not declare - so without this line the SQL is dead
    #: and
    #: the column renders «بدون كود تشغيلة» on every row of a real install while the fixture, which
    #: bypasses the router, renders codes. That is the shape of a defect no frame can show.
    batch_code: str | None


class InventoryPageMetaData(BaseModel):
    page: int
    total: int
    per_page: int


class BatchData(BaseModel):
    """One lot.

    `purchase_price` is cost: a caller with `inventory.view` but not the financial permission
    receives the batch and its quantities with this field null (decision D53), never a missing
    key. `held_quantity` is stock inside the lot that is not sellable until a pharmacist
    releases it - a customer return waiting for inspection.
    """

    id: str
    branch_id: str
    medication_id: str
    batch_number: str
    expiry_date: str
    quantity: str
    held_quantity: str
    purchase_price: str | None
    supplier_id: str | None
    status: str
    received_at: str


class BranchMinData(BaseModel):
    id: str
    name: str
    currency_code: str


class SupplierMinData(BaseModel):
    """A supplier as the inventory screen needs it: a name to attach to a receipt."""

    id: str
    name: str


class InventoryDriftRowData(BaseModel):
    """One product whose cached quantity disagrees with its batches."""

    medication_id: str
    cached: str
    truth: str


class InventoryDriftData(BaseModel):
    """`ok` is the invariant, not a copy of the list being empty: a client reads one field to
    decide whether to show the banner."""

    drift: list[InventoryDriftRowData]
    ok: bool


class InventoryRebuiltData(BaseModel):
    rows: int


class ExpirySweepData(BaseModel):
    """How many batches this sweep expired. Zero on a second run, which is the point: the
    sweep is idempotent."""

    swept: int


class ExpirySweepAcceptedData(BaseModel):
    """What a caller gets back before the work is done: a run id it can read, and the state that id
    is in. The id is a row, not a handle held in memory - a second process can read it, and a run
    that dies leaves it saying so rather than vanishing."""

    run_id: uuid.UUID
    state: Literal["running"]


class ExpirySweepAcceptedOut(BaseModel):
    success: Literal[True]
    data: ExpirySweepAcceptedData


class MaintenanceRunData(BaseModel):
    """What happened to one run. `state` is running, finished or interrupted, and `swept` is null
    until there is a number to report - which is the difference between "still running" and
    "finished, nothing to sweep"."""

    run_id: uuid.UUID
    state: Literal["running", "finished", "interrupted"]
    swept: int | None
    started_at: str
    finished_at: str | None
    # THE SCOPE THE RUN RAN UNDER, DECLARED BECAUSE THE SERVICE RETURNS IT (2 Jan 2027). The
    # reader refuses a caller whose own scope does not cover this, so it is the field the refusal is
    # made on - and until it was declared here the model dropped it and every client got null.
    # "all" is the global caller's scope, stored as the word rather than as a list of every branch.
    scope: list[str] | Literal["all"] | None


class MaintenanceRunOut(BaseModel):
    success: Literal[True]
    data: MaintenanceRunData


class InventoryAlertsWindowData(BaseModel):
    critical_days: int
    mid_days: int
    warning_days: int


class InventoryAlertBatchData(BaseModel):
    batch_id: str
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    batch_number: str
    expiry_date: str
    days_left: int
    quantity: str
    purchase_price: str | None
    value: str | None
    # WHICH OF THESE IS STILL ON THE SHELF. The expired bucket counts past-date batches whatever
    # their status, so the row has to carry the status or the reader cannot tell stock that must be
    # destroyed from stock that must be removed. Optional so a client that predates the field still
    # parses the payload.
    status: str | None = None


class InventoryAlertBucketData(BaseModel):
    severity: str
    count: int
    total_quantity: str
    total_value: str | None
    batches: list[InventoryAlertBatchData]


class InventoryAlertBucketsData(BaseModel):
    expired: InventoryAlertBucketData
    within_30: InventoryAlertBucketData
    within_60: InventoryAlertBucketData
    within_90: InventoryAlertBucketData


class InventoryAlertsTotalsData(BaseModel):
    count: int
    total_quantity: str
    total_value: str | None


class InventoryExpiryAlertsData(BaseModel):
    """Near-expiry stock, bucketed by urgency, as of `as_of`.

    The money fields are null for a caller without the financial permission and the quantities
    are not: what is expiring is inventory work, what it is worth is not.
    """

    as_of: str
    # ISO time of the last expiry sweep on this branch, or null when there is no record.
    last_sweep_at: str | None = None
    windows: InventoryAlertsWindowData
    buckets: InventoryAlertBucketsData
    totals: InventoryAlertsTotalsData


class BatchStatusRowData(BaseModel):
    count: int
    total_quantity: str
    total_value: str | None


class BatchStatusTotalsData(BaseModel):
    batch_count: int
    total_value: str | None


class BatchStatusReportData(BaseModel):
    """Batch inventory by status, with the capital split.

    `by_status` stays an open mapping keyed by batch status: the vocabulary lives in the batch
    table, and naming the four statuses would break the day a fifth appears.
    """

    branch_id: str
    by_status: dict[str, BatchStatusRowData]
    sellable_value: str | None
    locked_value: str | None
    totals: BatchStatusTotalsData


class InventoryRowListOut(BaseModel):
    success: Literal[True]
    data: list[InventoryRowData]
    meta: InventoryPageMetaData


class BatchListPriceCheckData(BaseModel):
    """The receipt's price check as the batches list shows it: the comparison a buyer scans while
    looking at a shelf, not the whole check the price-checks screen draws.

    It is its own model rather than a cut-down PriceCheckRowData because the list does not send an
    id, a batch id or a verdict basis - and a model that declared them would promise keys this
    route has never sent. `margin_percent` is null for a caller without the financial permission and
    also when the receipt had no margin to compute.
    """

    selling_price: str
    cost_per_sale_unit: str
    margin_percent: float | None
    public_price_on_file: str | None
    verdict: str
    corroboration: str | None


class BatchListRowData(BatchData):
    """One lot in the batches list, with the product name and the receipt's price check.

    Those three fields exist only on this route: the list joins the medication to name each row
    without a follow-up request per product, and it outer-joins the price check so a buyer sees the
    margin beside the batch. A single batch read back has neither, which is why they are here and
    not on BatchData.
    """

    trade_name: str
    trade_name_ar: str | None
    price_check: BatchListPriceCheckData | None


class BatchListOut(BaseModel):
    success: Literal[True]
    data: list[BatchListRowData]
    meta: InventoryPageMetaData


class BatchListOutLegacy(BaseModel):
    success: Literal[True]
    data: list[BatchData]
    meta: InventoryPageMetaData


class BatchOut(BaseModel):
    success: Literal[True]
    data: BatchData


class BranchMinListOut(BaseModel):
    success: Literal[True]
    data: list[BranchMinData]


class SupplierMinListOut(BaseModel):
    success: Literal[True]
    data: list[SupplierMinData]


class SupplierMinOut(BaseModel):
    success: Literal[True]
    data: SupplierMinData


class InventoryDriftOut(BaseModel):
    success: Literal[True]
    data: InventoryDriftData


class InventoryRebuiltOut(BaseModel):
    success: Literal[True]
    data: InventoryRebuiltData


class InventoryExpiryAlertsOut(BaseModel):
    success: Literal[True]
    data: InventoryExpiryAlertsData


class BatchStatusReportOut(BaseModel):
    success: Literal[True]
    data: BatchStatusReportData


class BatchTraceInvoice(BaseModel):
    """One invoice that carried the batch.

    `customer_name` is null on a walk-in sale, which is most of them: the invoice is real and the
    buyer is not on it. The screen says that as a count rather than drawing an empty column.
    """

    invoice_id: str
    invoice_number: str
    business_day: dt.date
    sold_at: dt.datetime
    status: str
    quantity: Decimal
    qty_smallest: Decimal
    customer_name: str | None


class BatchTraceBatch(BaseModel):
    id: str
    batch_number: str
    expiry_date: dt.date | None
    status: str
    on_hand: Decimal
    medication_id: str
    medication_name: str


class BatchTraceTotals(BaseModel):
    invoices: int
    with_customer: int
    walk_in: int


class BatchTraceData(BaseModel):
    batch: BatchTraceBatch
    invoices: list[BatchTraceInvoice]
    totals: BatchTraceTotals


class BatchTraceOut(BaseModel):
    success: Literal[True]
    data: BatchTraceData


class ExpirySweepOut(BaseModel):
    success: Literal[True]
    data: ExpirySweepData


@router.get("/inventory", response_model=InventoryRowListOut)
async def list_inventory(
    branch_id: uuid.UUID = Query(),
    search: str | None = Query(default=None, max_length=120),
    low_stock: bool = Query(default=False),
    shelf: str | None = Query(default=None, max_length=10),
    zone: str | None = Query(default=None, max_length=1),
    sort: str = Query(default="stock", pattern="^(stock|location)$"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Stock on hand per medication for a branch (from the derived cache).

    `shelf` filters one exact slot (normalized first); `zone` filters one
    letter prefix; `sort=location` walks the shelves numerically for
    stocktaking instead of the default low-stock-first order."""
    rows, total = await svc.list_inventory(
        session,
        branch_id=branch_id,
        search=search,
        low_stock_only=low_stock,
        shelf=shelf,
        zone=zone,
        sort=sort,
        skip=skip,
        limit=limit,
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


class PriceCheckRowData(BaseModel):
    """One receipt price check: what a pack cost against what it sells for, and whether the
    public price on file agrees.

    `gap_egp`, `margin_percent`, `move_ratio` and the two public prices are nullable because
    each can be unknown for a given check - no public price on file is not a gap of zero.

    `unit_cost`, `cost_per_sale_unit` and `margin_percent` are ALSO null for a caller without
    the financial permission (D53): what the pharmacy paid for a pack is margin data, and this
    route blanked it for nobody until 2026-12-17. The rest of the row - the selling price, the
    verdict, the public prices - is price, not cost, and is not blanked.
    """

    id: str
    batch_id: str
    packaging_id: str
    medication_id: str
    unit_cost: str | None
    pack_factor: str
    cost_per_sale_unit: str | None
    selling_price: str
    margin_percent: float | None
    public_price_on_file: str | None
    public_price_observed: str | None
    gap_egp: str | None
    verdict: str
    verdict_basis: str
    corroboration: str
    # The column is nullable, so the flag is too - that was a defect the gate found.
    exact_match: bool | None
    # A ratio is a rate: a number on the wire under the one-type rule, formatted where shown.
    move_ratio: float | None
    corroborated: bool
    created_at: str | None
    trade_name: str
    trade_name_ar: str | None
    batch_number: str
    pack_name_ar: str | None
    supplier_name: str | None


class ReceivedBatchData(BatchData):
    """A lot that has just been received, plus the price check the receipt triggered.

    `price_check` is null when the receipt raised no check - the ordinary case for a batch whose
    cost and selling price agree with what is on file. It is on its own model rather than on
    BatchData because a batch read back later never carries it: the check belongs to the moment of
    receipt, and putting it on every batch would send a null that means "not checked now" on routes
    where it was never checked at all.
    """

    price_check: PriceCheckRowData | None = None


class ReceivedBatchOut(BaseModel):
    success: Literal[True]
    data: ReceivedBatchData


class PriceCheckMetaData(BaseModel):
    count: int
    per_page: int


class PriceCheckListOut(BaseModel):
    success: Literal[True]
    data: list[PriceCheckRowData]
    meta: PriceCheckMetaData


class PackSerialData(BaseModel):
    """One tracked pack serial: the 2D track-and-trace trail captured at receive and linked at
    dispense. `dispensed_invoice_id` is null until it is sold."""

    id: str
    batch_id: str
    serial_number: str
    gtin: str | None
    status: str
    dispensed_invoice_id: str | None
    tt_report_status: str


class PackSerialListOut(BaseModel):
    success: Literal[True]
    data: list[PackSerialData]
    meta: InventoryPageMetaData


class StockSettingsData(BaseModel):
    """The reorder policy and shelf slot for one product in one branch. Every threshold is
    nullable: an unset policy is a policy, not a zero."""

    branch_id: str
    medication_id: str
    cached_quantity: str
    reorder_point: str | None
    min_stock_level: str | None
    max_stock_level: str | None
    shelf_location: str | None


class StockSettingsOut(BaseModel):
    success: Literal[True]
    data: StockSettingsData


class ShelfAppliedRowData(BaseModel):
    row: int
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    shelf: str


class ShelfRejectedRowData(BaseModel):
    """A row the import refused, with the code and reason a person can act on. `key` and
    `shelf` are null when the row was empty before either could be read."""

    row: int
    key: str | None
    shelf: str | None
    code: str
    reason: str


class ShelfImportData(BaseModel):
    """The result of a bulk shelf assignment: what was applied, what was refused, and the
    totals - the same keys in both modes.

    `dry_run` defaults to true on this route, so the preview is the common case and the
    model used to describe only the execute path: `applied` and `rows` were missing from
    every preview, which 500'd. Both modes now send both pairs. A preview applies nothing,
    so `applied` is 0 and `rows` is empty there, while `valid`/`valid_count` say what
    would be applied; an execute sends the resolved rows in `valid` as well as the ones
    that landed in `rows`, because "resolvable" and "written" are different facts.
    """

    branch_id: str
    dry_run: bool
    total: int
    applied: int
    rows: list[ShelfAppliedRowData]
    valid_count: int
    valid: list[ShelfAppliedRowData]
    rejected: list[ShelfRejectedRowData]


class ShelfImportOut(BaseModel):
    success: Literal[True]
    data: ShelfImportData


@router.get(
    "/inventory/price-checks",
    response_model=PriceCheckListOut,
)
async def list_price_checks(
    branch_id: uuid.UUID = Query(),
    verdict: str | None = Query(
        default=None, pattern="^(match|above_approved|below_approved|no_public_price)$"
    ),
    corroboration: str | None = Query(
        default=None, pattern="^(confirms|contradicts|first_observation|none)$"
    ),
    medication_id: uuid.UUID | None = Query(default=None),
    since: dt.date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Receipt price checks, newest first: the gaps and the corroborations.

    The cost fields are blanked for a caller without the financial permission (D53).

    A gap is never applied, so this list IS the follow-up: filter
    verdict=above_approved for the legally risky direction,
    verdict=below_approved for the margin calls, and corroboration=confirms to
    see which prices a supplier invoice has confirmed.
    """
    rows = await receipt_price_service.list_checks(
        session,
        branch_id=branch_id,
        verdict=verdict,
        corroboration=corroboration,
        medication_id=medication_id,
        since=since,
        limit=limit,
    )
    # D53, and this route was the one place in this router where the rule was not applied:
    # `unit_cost` and `cost_per_sale_unit` are what the pharmacy paid, and a cashier reading
    # them is margin data leaving the building. They are blanked here like every sibling
    # surface, with `extra_fields` because the shared cost vocabulary names neither.
    can_fin = await can_see_financial(session, actor)
    return success_envelope(
        hide_cost_fields(rows, can_fin=can_fin, extra_fields=("unit_cost", "cost_per_sale_unit")),
        meta={"count": len(rows), "per_page": limit},
    )


@router.get("/inventory/batches", response_model=BatchListOut)
async def list_batches(
    branch_id: uuid.UUID = Query(),
    medication_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=20),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Batches for a branch in FEFO order; optionally scoped to one medication."""
    rows, total = await svc.list_batches(
        session,
        branch_id=branch_id,
        medication_id=medication_id,
        status=status,
        skip=skip,
        limit=limit,
    )
    # D53: a batch row carries the unit purchase price. A cashier (inventory.view
    # without the financial permission) still gets the batch and its quantity; the price
    # arrives blanked, from the same shared rule the mobile channel uses.
    can_fin = await can_see_financial(session, actor)
    return success_envelope(
        hide_cost_fields(rows, can_fin=can_fin),
        meta={"page": skip // limit + 1, "total": total, "per_page": limit},
    )


@router.post("/inventory/receive", response_model=ReceivedBatchOut)
async def receive_stock(
    body: ReceiveIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _receive,
    _fin: None = _financial,
) -> dict[str, object]:
    """Receive a batch (prefill from a 2D GS1 scan via /catalog/parse-gs1).

    Receiving SETS the batch's purchase price, so it is a financial write
    (decision D53) as well as a stock one: the financial permission is required on
    top of `inventory.purchase`, exactly like the price-correction endpoint."""
    enforce_csrf(request)
    # THE KEY THE CLIENT HAS BEEN SENDING ALL ALONG. apiFetch attaches an Idempotency-Key to every
    # mutating request; this route threw it away, so a retry after a lost response received the same
    # delivery twice. Optional here (the desktop receive screen sends none today) - see
    # services/idempotency.py for why requiredness is the caller's decision.
    from pharmaos_api.services import idempotency as idem

    idem_key = idem.read_key(body_key=None, header_key=request.headers.get("idempotency-key"))
    if body.selling_price is not None and not await user_has_permission(
        session, actor, "inventory.edit"
    ):
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
    batch = await svc.receive_stock(
        session,
        actor=actor,
        branch_id=body.branch_id,
        medication_id=body.medication_id,
        batch_number=body.batch_number,
        expiry_date=body.expiry_date,
        quantity=body.quantity,
        purchase_price=body.purchase_price,
        selling_price=body.selling_price,
        supplier_id=body.supplier_id,
        packaging_id=body.packaging_id,
        gtin=body.gtin,
        serials=body.serials,
        shelf_location=body.shelf_location,
        public_price=body.public_price,
        idempotency_key=idem_key,
    )
    body_out = _batch(batch)
    check = await receipt_price_service.for_batch(session, batch.id)
    if check is not None:
        body_out["price_check"] = await receipt_price_service.describe(session, check)
    return success_envelope(body_out)


@router.patch("/inventory/batches/{batch_id}", response_model=BatchOut)
async def update_batch_purchase_price(
    batch_id: uuid.UUID,
    body: BatchPatchIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _receive,
    _fin: None = _financial,
) -> dict[str, object]:
    """Correct a batch's unit purchase price (inventory.purchase + the financial permission;
    reason mandatory; audited).

    Decision D53: writing cost is financial data on every channel, so the price
    correction carries the financial permission as well as the stock one.

    Forward-looking only: sales already made keep the unit cost frozen on their
    invoice lines (invoice_items.unit_cost), so reported profit never changes.
    """
    enforce_csrf(request)
    batch = await svc.get_batch(session, batch_id, for_update=True)
    batch = await svc.update_batch_purchase_price(
        session,
        actor=actor,
        batch=batch,
        purchase_price=body.purchase_price,
        packaging_id=body.packaging_id,
        reason=body.reason,
    )
    return success_envelope(_batch(batch))


@router.post(
    "/inventory/batches/{batch_id}/adjust",
    response_model=BatchOut,
)
async def adjust_batch(
    batch_id: uuid.UUID,
    body: AdjustIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _adjust,
) -> dict[str, object]:
    """Manual adjustment (count correction / damage) — reason is mandatory, audited."""
    enforce_csrf(request)
    # F2: lock the row — absolute-quantity write must not race a concurrent sale.
    batch = await svc.get_batch(session, batch_id, for_update=True)
    # THE KEY THE CLIENT ALREADY SENDS (20261227000600): a double-click adjusts twice without it.
    from pharmaos_api.services import idempotency as idem

    idem_key = idem.read_key(body_key=None, header_key=request.headers.get("idempotency-key"))
    batch = await svc.adjust_batch(
        session,
        actor=actor,
        batch=batch,
        quantity_delta=body.quantity_delta,
        reason=body.reason,
        idempotency_key=idem_key,
    )
    # D53: a pharmacist holds inventory.adjust without the financial permission — the
    # adjusted batch comes back with its quantity but not its purchase price.
    return success_envelope(
        hide_cost_fields(_batch(batch), can_fin=await can_see_financial(session, actor))
    )


@router.post(
    "/inventory/batches/{batch_id}/status",
    response_model=BatchOut,
)
async def set_batch_status(
    batch_id: uuid.UUID,
    body: StatusIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _adjust,
) -> dict[str, object]:
    """Change batch status. Quarantine/recall removes the batch from sellable stock."""
    enforce_csrf(request)
    # F2: lock the row — status + cache must not race a concurrent sale.
    batch = await svc.get_batch(session, batch_id, for_update=True)
    batch = await svc.set_batch_status(
        session, actor=actor, batch=batch, status=body.status, reason=body.reason
    )
    return success_envelope(
        hide_cost_fields(_batch(batch), can_fin=await can_see_financial(session, actor))
    )


@router.post(
    "/inventory/batches/{batch_id}/release-hold",
    response_model=BatchOut,
)
async def release_batch_hold(
    batch_id: uuid.UUID,
    body: HoldReleaseIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _adjust,
) -> dict[str, object]:
    """Release units held on a batch back to sellable stock (the inspection decision).

    A returned unit lands in the lot it was sold from and is held there until
    somebody looks at it (20261217001000). This is that decision, recorded as a
    movement plus an audit row; the batch's physical quantity does not change.
    """
    enforce_csrf(request)
    batch = await svc.get_batch(session, batch_id, for_update=True)
    batch = await svc.release_hold(
        session, actor=actor, batch=batch, quantity=body.quantity, reason=body.reason
    )
    return success_envelope(
        hide_cost_fields(_batch(batch), can_fin=await can_see_financial(session, actor))
    )


@router.get("/inventory/branches", response_model=BranchMinListOut)
async def list_branches(
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _view,
) -> dict[str, object]:
    """Active branches for operational selection (inventory is branch-scoped)."""
    rows = await svc.list_branches_min(session)
    if scope is not None:  # F-001: members see only their own branches
        rows = [r for r in rows if uuid.UUID(r["id"]) in scope]
    return success_envelope(rows)


@router.get("/inventory/suppliers", response_model=SupplierMinListOut)
async def list_suppliers(
    session: AsyncSession = Depends(get_session, scope="function"), _: None = _view
) -> dict[str, object]:
    return success_envelope(await svc.list_suppliers(session))


@router.post("/inventory/suppliers", response_model=SupplierMinOut)
async def create_supplier(
    body: SupplierIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _receive,
) -> dict[str, object]:
    enforce_csrf(request)
    return success_envelope(await svc.create_supplier(session, actor=actor, name=body.name))


@router.get("/inventory/serials", response_model=PackSerialListOut)
async def list_serials(
    branch_id: uuid.UUID = Query(),
    batch_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=20),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=pack_serial_service.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Pack serials for a branch (optionally scoped to a batch/status) — the 2D
    track-and-trace trail captured at receive and linked at dispense."""
    rows, total = await pack_serial_service.list_serials(
        session, branch_id=branch_id, batch_id=batch_id, status=status, skip=skip, limit=limit
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


class ShelfContentRowData(BaseModel):
    """One batch of a medicine RECORDED on this shelf.

    The batch fields are nullable because the join is a LEFT one: a medicine whose slot is set
    but which has no batch row still belongs on the shelf answer, with the quantity and the
    expiry unknown rather than absent. The grain is a batch of a medicine recorded here, not a
    batch proven to be here - `basis` on the parent says so in words.
    """

    medication_id: uuid.UUID
    trade_name_ar: str | None
    trade_name: str
    batch_id: uuid.UUID | None
    batch_number: str | None
    expiry_date: dt.date | None
    quantity: Decimal | None
    status: str | None
    shelf_location: str | None


class ShelfContentsData(BaseModel):
    shelf: str
    #: What the rows are, in words, so a caller cannot mistake the grain.
    basis: str
    medicines: int
    rows: list[ShelfContentRowData]


class ShelfContentsOut(BaseModel):
    success: Literal[True]
    data: ShelfContentsData


class ShelfHistoryRowData(BaseModel):
    """One recorded shelf move: when, by whom, from where to where, and from which writer."""

    created_at: dt.datetime
    actor_username: str | None
    shelf_old: str | None
    shelf_new: str | None
    source: str | None


class ShelfHistoryOut(BaseModel):
    success: Literal[True]
    data: list[ShelfHistoryRowData]


@router.get("/inventory/shelf-contents", response_model=ShelfContentsOut)
async def get_shelf_contents(
    branch_id: uuid.UUID = Query(),
    shelf: str = Query(min_length=1, max_length=16),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """What is recorded on one shelf, at batch grain.

    The stock list filters by shelf and returns MEDICINES with a total; this answers the physical
    question a person standing at the shelf asks - which batches, expiring when, how many - and says
    in its `basis` field that a batch carries no shelf of its own, so the answer is batches of the
    medicines recorded there, not batches proven to be there."""
    return success_envelope(await svc.shelf_contents(session, branch_id=branch_id, shelf=shelf))


@router.get("/inventory/shelf-history", response_model=ShelfHistoryOut)
async def get_shelf_history(
    branch_id: uuid.UUID = Query(),
    medication_id: uuid.UUID = Query(),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Where this medication's slot has been, and who moved it.

    Read from the audit trail the two writers already populate, so the history cannot
    drift from the moves it describes. Scoped to `inventory.view` rather than
    `reports.audit`: the person who has to put the box back on the right shelf is the
    person holding the box, and the records section is super_admin only."""
    return success_envelope(
        await svc.shelf_history(
            session, branch_id=branch_id, medication_id=medication_id, limit=limit
        )
    )


@router.patch("/inventory/settings", response_model=StockSettingsOut)
async def update_stock_settings(
    body: StockSettingsIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    """Set reorder point / min / max / shelf for one medication in a branch.

    Quantity is never touched here (batches stay the sole truth); at least one
    field is required. Audited as settings-changed with old/new shelf values.
    Clear contract, all four fields: absent key = no change; explicit null =
    clear to NULL. Shelf values are normalized first (a-3 -> A3), then validated."""
    enforce_csrf(request)
    # ABSENT IS NOT NULL. model_dump(exclude_unset=True) keeps the difference, and passing
    # _UNSET for a key the caller did not send is what carries it into the service: absent means
    # no change, an explicit null means clear. Flattening both to None here is what made "empty
    # this box" unexpressible on the wire.
    changes = body.model_dump(exclude_unset=True)
    return success_envelope(
        await svc.update_stock_settings(
            session,
            actor=actor,
            branch_id=body.branch_id,
            medication_id=body.medication_id,
            reorder_point=changes.get("reorder_point", svc._UNSET),
            min_stock_level=changes.get("min_stock_level", svc._UNSET),
            max_stock_level=changes.get("max_stock_level", svc._UNSET),
            shelf_location=changes.get("shelf_location", svc._UNSET),
        )
    )


@router.post("/inventory/shelf-import", response_model=ShelfImportOut)
async def import_shelf_locations(
    request: Request,
    branch_id: uuid.UUID = Form(),
    dry_run: bool = Form(default=True),
    file: UploadFile = File(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _edit,
) -> dict[str, object]:
    """Bulk shelf assignment from an .xlsx file (columns: barcode_or_name,
    shelf) — the physical stocktake sheet.

    dry_run=true (default) previews without writing; execute re-validates
    fully (a preview may be stale). Caps: 2MB file, 2000 data rows.
    Medication matching is barcode-exact, else exact-name-or-reject —
    never fuzzy. inventory.edit + CSRF."""
    enforce_csrf(request)
    raw = await read_capped(request, file, svc.SHELF_IMPORT_MAX_BYTES)
    try:
        import openpyxl

        check_workbook_archive(raw)
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        iterator = ws.iter_rows(values_only=True)
        header_row = next(iterator, None)
        if header_row is None:
            # an EMPTY sheet used to surface as the generic "Unreadable
            # workbook." — name the actual problem instead (F5).
            raise ValueError("sheet is empty: expected a header row")
        header = [str(h).strip().lower() if h is not None else "" for h in header_row]
        missing = [c for c in svc.SHELF_IMPORT_COLUMNS if c not in header]
        if missing:
            raise ValueError(f"missing columns: {missing}")
        idx = {name: header.index(name) for name in svc.SHELF_IMPORT_COLUMNS}
        rows: list[dict[str, str]] = []
        for values in iterator:
            if all(v is None or str(v).strip() == "" for v in values):
                continue
            rows.append(
                {
                    name: ("" if values[i] is None else str(values[i]).strip())
                    for name, i in idx.items()
                    if i < len(values)
                }
            )
            if len(rows) > svc.SHELF_IMPORT_MAX_ROWS:
                raise ValueError("too many rows")
        wb.close()
    except ValueError as e:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=str(e)) from e
    except Exception as e:  # noqa: BLE001 — unreadable workbook, any backend error
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unreadable workbook.") from e
    return success_envelope(
        await svc.import_shelf_locations(
            session, actor=actor, branch_id=branch_id, rows=rows, dry_run=dry_run
        )
    )


@router.get("/inventory/drift", response_model=InventoryDriftOut)
async def check_drift(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Cache-integrity view: rows where cached_quantity != SUM(active batches)."""
    drift = await svc.drift_check(session, branch_id)
    return success_envelope({"drift": drift, "ok": not drift})


@router.post("/inventory/rebuild", response_model=InventoryRebuiltOut)
async def rebuild_cache(
    body: RebuildIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _adjust,
) -> dict[str, object]:
    """Rebuild the derived cache from batch truth for a branch (safe; idempotent)."""
    enforce_csrf(request)
    rows = await svc.rebuild_cache(session, body.branch_id)
    return success_envelope({"rows": rows})


# ------------------------------ batch tracking (M4) ------------------------------


@router.get(
    "/inventory/expiry-alerts",
    response_model=InventoryExpiryAlertsOut,
)
async def expiry_alerts(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Near-expiry alerts for a branch's active stock, bucketed 30 / 60 / 90 days
    (+ an already-expired bucket). Severities follow CLAUDE.md ALERT_RULES.

    D53: the bucket values (quantity x purchase price) are cost, so they are
    blanked for a caller without the financial permission; the batch list, dates and
    quantities stay."""
    data = await svc.expiry_alerts(session, branch_id=branch_id)
    return success_envelope(hide_cost_fields(data, can_fin=await can_see_financial(session, actor)))


class LotTraceOut(BaseModel):
    """A recall names a lot, so this shape lists the batches that carried the number as well as the
    invoices - a reader has to be able to see that one lot arrived in more than one delivery."""

    success: Literal[True]
    data: dict[str, object]


@router.get("/inventory/lots/trace", response_model=LotTraceOut)
async def trace_lot(
    batch_number: str = Query(min_length=1, max_length=64),
    branch_id: uuid.UUID = Query(),
    limit: int = Query(default=500, ge=1, le=2000),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Where the sold units of a LOT went, across every batch in the branch carrying that number.

    The second shape, and the one a recall notice can actually be typed into: the notice names a
    lot, and a lot can arrive in two deliveries with two expiries. The union is counted in invoices,
    not lines.
    """
    del actor
    result = await svc.trace_lot_forward(
        session, branch_id=branch_id, batch_number=batch_number, limit=limit
    )
    if result is None:
        raise ApiError(
            ErrorCode.NOT_FOUND,
            404,
            message="no batch in this branch carries that lot number",
        )
    return {"success": True, "data": result}


@router.get("/inventory/batches/{batch_id}/trace", response_model=BatchTraceOut)
async def trace_batch(
    batch_id: uuid.UUID,
    branch_id: uuid.UUID = Query(),
    limit: int = Query(default=500, ge=1, le=2000),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Where the sold units of this batch went: the invoices that carried it.

    The other half of traceability. Every other batch route is about the box on the shelf - list
    it, adjust it, hold it, write it off, report its value - and none of them can answer a recall,
    which asks about the boxes that left the building. Read-only: tracing a lot must never change
    it.
    """
    del actor
    result = await svc.trace_batch_forward(
        session, branch_id=branch_id, batch_id=batch_id, limit=limit
    )
    if result is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="batch not found in this branch")
    return {"success": True, "data": result}


@router.get("/inventory/batch-report", response_model=BatchStatusReportOut)
async def batch_report(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Batch inventory by status (count / quantity / value) with the sellable vs.
    locked-up (quarantined + expired + recalled) capital split.

    D53: counts and quantities are stock; the capital figures are cost. A caller
    without the financial permission gets the same report with the money fields blank."""
    data = await svc.batch_status_report(session, branch_id=branch_id)
    return success_envelope(hide_cost_fields(data, can_fin=await can_see_financial(session, actor)))


class DamagedWriteOffIn(BaseModel):
    quantity: Decimal = Field(gt=0)
    reason: str = Field(min_length=1, max_length=500)


class DamagedWriteOffData(BaseModel):
    """What the lot looks like after the destruction.

    `sellable` is quantity minus held, and it does not change: the units destroyed were
    never sellable, so destroying them does not make the shelf smaller in the only figure
    a sale reads.
    """

    batch_id: str
    quantity: str
    held_quantity: str
    damaged_quantity: str
    sellable: str


class DamagedWriteOffOut(BaseModel):
    success: Literal[True]
    data: DamagedWriteOffData


@router.post("/inventory/batches/{batch_id}/write-off-damaged", response_model=DamagedWriteOffOut)
async def write_off_damaged(
    batch_id: uuid.UUID,
    body: DamagedWriteOffIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _adjust,
) -> dict[str, object]:
    """Destroy damaged units: they leave the lot, the hold and the damaged count together.

    The exit a damaged return needs. `release_hold` refuses it and an adjustment may
    not cut the lot below the hold, so without this the units stay in the count for
    ever and the pharmacy's stock is overstated by everything it has thrown away.
    """
    enforce_csrf(request)
    # THE KEY THE CLIENT HAS SENT SINCE e0e1f568, read here for the same reason adjust_batch reads
    # it: a double-click destroys the stock twice on the books.
    from pharmaos_api.services import idempotency as idem

    idem_key = idem.read_key(body_key=None, header_key=request.headers.get("idempotency-key"))
    return success_envelope(
        await svc.write_off_damaged(
            session,
            actor=actor,
            batch_id=batch_id,
            quantity=body.quantity,
            reason=body.reason,
            idempotency_key=idem_key,
        )
    )


class ExpiredWriteOffIn(BaseModel):
    quantity: Decimal = Field(gt=0)
    reason: str = Field(min_length=1, max_length=500)


class ExpiredWriteOffData(BaseModel):
    """What the lot looks like after the expired units are destroyed.

    `sellable` is quantity minus held and it moves DOWN by the quantity destroyed, because
    an expired unit was still in the count: it is the count, not the hold, that shrinks.
    """

    batch_id: str
    quantity: str
    held_quantity: str
    sellable: str


class ExpiredWriteOffOut(BaseModel):
    success: Literal[True]
    data: ExpiredWriteOffData


@router.post("/inventory/batches/{batch_id}/write-off-expired", response_model=ExpiredWriteOffOut)
async def write_off_expired(
    batch_id: uuid.UUID,
    body: ExpiredWriteOffIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _adjust,
) -> dict[str, object]:
    """Destroy expired units on a person's instruction.

    The sweep marks a lot expired and leaves the units in the count, because it runs
    unattended at boot and cannot know whether the box is still on the shelf. A person
    standing in front of that box knows. This is the act that takes the units out, on
    the record, with a reason and with the cause written into a field a report groups
    by - not into the sentence somebody typed.
    """
    enforce_csrf(request)
    from pharmaos_api.services import idempotency as idem

    idem_key = idem.read_key(body_key=None, header_key=request.headers.get("idempotency-key"))
    return success_envelope(
        await svc.write_off_expired(
            session,
            actor=actor,
            batch_id=batch_id,
            quantity=body.quantity,
            reason=body.reason,
            idempotency_key=idem_key,
        )
    )


@router.post("/inventory/expiry-sweep", response_model=ExpirySweepAcceptedOut, status_code=202)
async def expiry_sweep(
    request: Request,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    user: User = Depends(get_current_user),
    _: None = _adjust,
) -> dict[str, object]:
    """Start the auto-quarantine policy on demand and answer with the run, not the result.

    THE SWEEP IS NOT A REQUEST-SCOPED UNIT OF WORK. Its whole design is that it commits per chunk so
    the row locks it holds are bounded; a request owns one transaction and commits it once. Those
    two
    cannot both be true, and the guard in db.py is right to refuse the attempt - measured 2 Jan
    2027, `CommitOutsideBoundaryError` from the manual route on `test_batch_tracking_m4` and
    `test_query_plans`. So the request starts the run and answers 202; the work happens in its
    own
    session, and holding the HTTP request open for the length of a sweep would reintroduce at the
    HTTP layer exactly the blocking this shape removes at the row layer.

    The row is written BEFORE the answer, in its own transaction, because an id that is not yet a
    row is an id a second process cannot read."""
    enforce_csrf(request)
    # A SWEEP SCOPED TO NO BRANCHES IS NOT A SWEEP, AND IT IS REFUSED HERE RATHER THAN
    # RECORDED. A user with no active membership gets frozenset() from accessible_branch_ids, and a
    # run row written for it would carry scope [] - a scope that means "nothing" to the writer and
    # that the reader would have to defend against meaning "everything". Two states that look
    # identical to a reader are one state too many: the account gets the sentence with the remedy in
    # it (E-AUTH-006), and the reader still refuses an empty scope for the rows written earlier.
    if scope is not None and not scope:
        raise no_branch_error(user)
    # trigger="manual": a person pressed this, and the header's «آخر حجر تلقائي» is about what
    # the product did on its own. Recorded either way - a run is a run.
    factory = get_session_factory()
    async with factory() as run_session:
        run_id = await svc.start_expiry_sweep(
            run_session, allowed_branch_ids=scope, trigger="manual"
        )
    background.add_task(_run_expiry_sweep, run_id, scope)
    return success_envelope({"run_id": str(run_id), "state": "running"})


async def _run_expiry_sweep(run_id: uuid.UUID, scope: frozenset[uuid.UUID] | None) -> None:
    """The work, in a session of its own. Its commits are per chunk and that is the point."""
    factory = get_session_factory()
    async with factory() as session:
        await svc.expiry_sweep(session, allowed_branch_ids=scope, trigger="manual", run_id=run_id)


@router.get("/inventory/maintenance-runs/{run_id}", response_model=MaintenanceRunOut)
async def read_maintenance_run(
    run_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _adjust,
) -> dict[str, object]:
    """What happened to one expiry sweep, read from its row.

    THE RUN ID IS NOT A CAPABILITY. The row carries the branch scope the sweep ran under, and a
    caller whose own scope does not cover it gets the same 404 as a caller who guessed an id that
    does not exist: one pharmacy must not be able to read another's run by trying ids. The role
    check is the sweep's own (`inventory.adjust`), because a caller who may not start one has no
    business reading one."""
    row = await svc.read_expiry_run(session, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no such run")
    stored = row.get("scope")
    # A RUN WHOSE SCOPE CANNOT BE READ IS NOT A RUN THIS CALLER MAY SEE. The first version built
    # `set(stored or [])`, so an unreadable scope became the empty set, the subset test passed, and
    # every caller could read the run: mypy caught the type on that line and the logic was wrong on
    # the same line. Absent is not "no branches", and it is not "all branches" either.
    # THE RULE IS ABOUT A SCOPED CALLER, SO A GLOBAL ONE IS NOT SUBJECT TO IT. `scope is None`
    # means the caller reaches every branch (accessible_branch_ids returns None for super_admin),
    # and such a caller reading a row whose scope is unreadable is how somebody finds out the row is
    # broken - refusing them would hide the defect from the only person who can fix it.
    if scope is not None and stored != "all":
        if not isinstance(stored, list):
            raise HTTPException(status_code=404, detail="no such run")
        allowed = {str(b) for b in stored}
        # AN EMPTY SCOPE IS "NO BRANCHES", NOT "EVERY BRANCH". `allowed.issubset(...)` is vacuously
        # true for the empty set, so a run whose stored scope is [] was readable by every scoped
        # caller - the same hole as an unreadable scope, one value along, and reachable:
        # accessible_branch_ids returns frozenset() for a user with no membership, and
        # start_expiry_sweep writes sorted() of it. Fail closed here, and let the writer refuse that
        # sweep in the first place.
        if not allowed or not allowed.issubset({str(b) for b in scope}):
            raise HTTPException(status_code=404, detail="no such run")
    return success_envelope(row)


# --------------------------------------------------------------------------- #
# Opening balances: a claim until approved, a fact after, history once locked
# (20261218000200; the owner's rule accepted 2026-12-14 23:50).
# --------------------------------------------------------------------------- #

_opening_approve = Depends(require_permission("inventory.opening_approve"))


class OpeningLineIn(BaseModel):
    #: Null on the operational sides (cash, stock, capital): they name no party. The service refuses
    #: a party there, so a client cannot silently file a branch figure against a customer.
    party_id: uuid.UUID | None = None
    amount: Decimal


class OpeningDraftIn(BaseModel):
    branch_id: uuid.UUID
    #: 5.14: the two party sides plus the three the branch states about itself. The operational
    #: sides carry ONE line and no party, and approving them posts no ledger entries.
    side: Literal["customer", "supplier", "cash", "stock", "capital"]
    switch_date: dt.date
    currency_code: str = Field(min_length=3, max_length=3)
    note: str | None = Field(default=None, max_length=500)
    lines: list[OpeningLineIn] = Field(min_length=1, max_length=5000)


class OpeningReverseIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class OpeningSideOut(BaseModel):
    """One side of a branch's opening balance, exactly as the service builds it.

    Every field is nullable that the service can leave null, and the state is an
    enumerated set rather than a free string, because the screen switches on it: "not
    approved yet" and "nothing recorded" must never be rendered as a zero balance.
    """

    side: Literal["customer", "supplier", "cash", "stock", "capital"]
    state: Literal["none", "draft", "approved", "locked", "reversed", "predates_approval"]
    id: str | None
    version: int | None
    currency_code: str | None
    switch_date: str | None
    total_amount: str | None
    note: str | None
    approved_by: str | None
    #: The approver's NAME, so a screen renders a person and not a UUID. A row's id is a fact about
    #: a row; "who signed this" is a fact about a person, and only the name answers it.
    approved_by_name: str | None = None
    approved_at: str | None
    self_approved: bool
    reversed_at: str | None
    reversal_reason: str | None
    posted_total: str
    posted_rows: int
    #: The operational comparison for the sides 5.14 names: what the tree computes (stock at batch
    #: cost) beside what was recorded, and the difference. Null where this tree has no figure to
    #: compare against, so "not computable" is never read as "matches".
    operational_total: str | None = None
    difference: str | None = None
    locked: bool


class OpeningStateOut(BaseModel):
    """Both sides, which is what the screen reads in one request."""

    branch_id: str
    sides: list[OpeningSideOut]


class OpeningSideEnvelope(BaseModel):
    success: Literal[True]
    data: OpeningSideOut


class OpeningStateEnvelope(BaseModel):
    success: Literal[True]
    data: OpeningStateOut


@router.get("/inventory/opening", response_model=OpeningStateEnvelope)
async def opening_state(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Both sides, each with the state a screen has to render - including
    'predates_approval' and 'none', because "not approved yet" and "nothing recorded"
    must never be shown as a zero balance."""
    return success_envelope(await opening_balance_service.get_state(session, branch_id=branch_id))


@router.get("/inventory/opening/export", response_class=CsvResponse, response_model=None)
async def opening_export(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> Response:
    """Every side of the branch's opening balances as a CSV, one row per side (5.14).

    THE ROW'S THIRD CLAUSE HAD NOTHING TO LAND IN. "The balances are recorded, their sum matches
    the operational balances, AND THEY APPEAR IN THE EXPORT" - and there was no export: the opening
    balances were readable one screen at a time, so an accountant taking the switch figures away
    had to retype them. This is that export: the five sides, each with the state a reader has to
    see (a draft is not a figure), the recorded total, what is actually posted, and - for stock -
    what the shelves are worth at cost and the difference.

    The state column is not decoration: a CSV of numbers that does not say which of them a person
    signed is the same defect the screen avoids, in a file that travels further.
    """
    state = await opening_balance_service.get_state(session, branch_id=branch_id)
    columns = (
        "side",
        "state",
        "total_amount",
        "posted_total",
        "posted_rows",
        "operational_total",
        "difference",
        "switch_date",
        "approved_at",
        "approved_by",
        "locked",
    )
    rows = [",".join(columns)]
    for side in state["sides"]:
        # THE APPROVER'S NAME IN THE COLUMN THAT SAYS WHO APPROVED IT. This file travels to an
        # accountant, and a UUID in it is the same lie the screen printed before its first frame
        # caught it: a fact about a row where the reader asked about a person. The id is the
        # fallback only for a row whose user is gone, where no name exists to print.
        readable = dict(side)
        readable["approved_by"] = side.get("approved_by_name") or side.get("approved_by")
        rows.append(
            ",".join(
                csv_safe(str(readable[column]) if readable.get(column) is not None else "")
                for column in columns
            )
        )
    return CsvResponse(
        content="\n".join(rows) + "\n",
        headers={"Content-Disposition": 'attachment; filename="opening_balances.csv"'},
    )


@router.post("/inventory/opening/draft", response_model=OpeningSideEnvelope)
async def opening_draft(
    body: OpeningDraftIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _adjust,
) -> dict[str, object]:
    """Stage or replace the claim. Never touches the ledger."""
    enforce_csrf(request)
    return success_envelope(
        await opening_balance_service.save_draft(
            session,
            actor=actor,
            branch_id=body.branch_id,
            side=body.side,
            lines=[
                opening_balance_service.OpeningLine(party_id=line.party_id, amount=line.amount)
                for line in body.lines
            ],
            switch_date=body.switch_date,
            currency_code=body.currency_code,
            note=body.note,
        )
    )


@router.post("/inventory/opening/{balance_id}/approve", response_model=OpeningSideEnvelope)
async def opening_approve(
    balance_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _opening_approve,
) -> dict[str, object]:
    """Turn the claim into a fact: the ledger entries post here, and nowhere else."""
    enforce_csrf(request)
    # THE CLIENT'S RETRY KEY IS READ HERE. A route that takes a key and ignores it is worse than one
    # that takes none: the header on the wire makes a reviewer stop looking for the guard. Optional
    # rather than required, for the reason services/idempotency.py gives.
    from pharmaos_api.services import idempotency as idem

    idem_key = idem.read_key(body_key=None, header_key=request.headers.get("idempotency-key"))
    return success_envelope(
        await opening_balance_service.approve(
            session, actor=actor, balance_id=balance_id, idempotency_key=idem_key
        )
    )


@router.post("/inventory/opening/{balance_id}/reverse", response_model=OpeningSideEnvelope)
async def opening_reverse(
    balance_id: uuid.UUID,
    body: OpeningReverseIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _opening_approve,
) -> dict[str, object]:
    """Correct an approved balance that is still correctable, as a document.

    Reachable from a screen on purpose: a correction that needs an API call is a
    correction that does not happen, and the number stays wrong.
    """
    enforce_csrf(request)
    return success_envelope(
        await opening_balance_service.reverse(
            session, actor=actor, balance_id=balance_id, reason=body.reason
        )
    )
