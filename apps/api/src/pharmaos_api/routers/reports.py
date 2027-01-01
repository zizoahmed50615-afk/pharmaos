"""Analytics reports (Phase 3).

P3-M1 — sales reports (daily / monthly / annual) + CSV export.
P3-M2 — inventory reports: stock level (+ CSV), valuation, movement analysis
         (by type + fast/slow movers). Gated by `reports.inventory` (super_admin,
         branch_manager, pharmacist per CLAUDE.md — a wider tier than
         `reports.sales`, since pharmacists review stock decisions day to day).
P3-M3 — expiry & waste analytics: near-expiry buckets (reused verbatim from
         expiry_alerts) + waste value swept in a date range + a forward
         weekly trend + expired/locked capital (reused from
         batch_status_report). Same reports.inventory gate as M2 — this is
         the same inventory-analytics audience, not a new permission domain.
P3-M4 — profit & loss: net revenue (invoices.subtotal net of VAT, minus
         credit notes), COGS from the unit cost frozen on each
         sale line, invoice_items.unit_cost (decision D3), gross margin per
         item/category/period, and operating net after expenses. Gated by
         FINANCIAL_PERMISSION (super_admin, branch_manager) — margins are
         commercially sensitive pricing data, the same tier as reports.sales.
P3-M5 — supplier performance (PO activity/value, approval→receipt lead time,
         fill & full-supply rates) gated by FINANCIAL_PERMISSION — purchasing
         values are money data. Customer analytics (top spenders, simplified
         RFM, loyalty balances) gated by `reports.sales` — it derives entirely
         from the same invoices the sales reports already cover.

All routes are READ-ONLY (GET), so there is no CSRF or audit surface here.
Aggregation is entirely server-side SQL (decision D2), in `reporting_service`
(sales + P&L + M5) and `inventory_service` (inventory — reuses the Phase-1/2
read models per the P3-M2/M3 plan rather than re-deriving them).
"""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.responses import CsvResponse, ZipResponse
from pharmaos_api.routers.inventory import hide_cost_fields
from pharmaos_api.services import inventory_service as inventory_svc
from pharmaos_api.services import reporting_service as svc
from pharmaos_api.services import tax_bundle_service
from pharmaos_api.services.financial_redaction import FINANCIAL_PERMISSION, can_see_financial

router = APIRouter(prefix="/api/v1", tags=["reports"])

_reports_sales = Depends(require_permission("reports.sales"))
_reports_inventory = Depends(require_permission("reports.inventory"))
_reports_financial = Depends(require_permission(FINANCIAL_PERMISSION))
_reports_export = Depends(require_permission("reports.export"))

_GRANULARITY_PATTERN = "^(day|week|month|year)$"


class MethodBucketData(BaseModel):
    """One tender method's takings: how many, and how much."""

    method: str
    count: int
    total: str


class TrendPointData(BaseModel):
    bucket: str
    count: int
    total: str


class SalesSummaryData(BaseModel):
    """The sales report's totals. Money is a string; counts are ints.

    `basis` on the report itself says VAT is INCLUDED in these figures, which is the
    opposite of the profit-and-loss report and the reason both declare it.
    """

    gross_sales: str
    subtotal: str
    discount_total: str
    tax_total: str
    tax_rate_status: Literal["configured", "exempt", "unread", "not_applicable"]
    refunds_total: str
    #: The part of `refunds_total` that cancelled debt instead of paying money out
    #: (a return of a sale on account). `by_refund_method` is money out per method, so
    #: the identity is: Σ by_refund_method + refunds_debt_relief + refunds_exchange_applied
    #: == refunds_total.
    refunds_debt_relief: str
    #: The part applied to a REPLACEMENT SALE. It used to be summed into `refunds_debt_relief`,
    #: which made that label narrower than its population: `credit` cancels debt and no money
    #: moves, `exchange` keeps the money and moves goods, and one line cannot be true of both.
    #: Declared here as well as computed, or the response model drops it.
    refunds_exchange_applied: str
    net_sales: str
    #: THE DAYS THAT CHANGED AFTER THEY CLOSED (plan ٣.٤/٣.٥). A cancellation issued after its
    #: drawer was counted leaves this report's invoice set, so the period would read smaller
    #: than the number printed at that day's close with nothing to explain it. `settlements_total`
    #: is the signed change (negative), `gross_sales_as_announced` is what the period said when
    #: those days closed. Declared here as well as computed, or the response model drops them -
    #: which is the defect `response_model_keys` exists to catch, and did.
    settlements_total: str
    settlements_count: int
    gross_sales_as_announced: str
    invoice_count: int
    refund_count: int
    avg_invoice: str


class SalesTopItemData(BaseModel):
    medication_id: str
    name: str
    name_ar: str | None
    qty_smallest: str
    revenue: str


class SalesReportData(BaseModel):
    date_from: str
    date_to: str
    granularity: str
    basis: str
    summary: SalesSummaryData
    #: Sales paid with more than one tender in the range. The buckets below are money,
    #: and one split sale sits in two of them, so their counts do not add up to
    #: summary.invoice_count. This is the number that explains the difference.
    mixed_invoice_count: int
    by_payment_method: list[MethodBucketData]
    by_refund_method: list[MethodBucketData]
    trend: list[TrendPointData]
    top_items: list[SalesTopItemData]


class ProfitLossSummaryData(BaseModel):
    """Profit measured on revenue EXCLUDING VAT (`basis` says so on the report).

    `gross_margin_percent` is null when there is no revenue to divide by, which is a
    different fact from a zero margin.
    """

    gross_sales_subtotal: str
    refunds_subtotal: str
    net_revenue: str
    cogs_sold: str
    cogs_returned: str
    net_cogs: str
    gross_profit: str
    gross_margin_percent: float | None
    expenses_total: str
    # WHAT LEFT THE SHELF WITHOUT SELLING (5.12), at the batch's cost. Always present: a month
    # with no loss says 0.00, because that is a figure the owner reads, not a missing one.
    stock_loss: str
    # A LOSS THE BOOKS CANNOT PRICE IS NAMED, NOT SILENTLY ZEROED (5.12). `stock_loss` above counts
    # only what carries a cost; these two say how much left the shelf with none, and why the figure
    # is short. Absent when nothing in the range is unpriceable, so a month with a complete cost
    # carries neither key - the same rule as `cash_differences`, and for the same reason.
    #
    # THE MODEL CARRIED NEITHER, AND THE FIELD STOPPED AT THE ROUTE. The service has produced these
    # keys since the write-off naming landed, and a Pydantic response model silently drops what it
    # does not declare - so the report computed the fact, the handler returned it, and no client
    # ever received it. Caught by the response-key audit on the gate (run 53185980306, chunk 183):
    # "GET /api/v1/reports/profit-loss: drops `data.summary.stock_loss_unpriced_writeoffs`".
    stock_loss_unpriced_writeoffs: dict[str, int | str] | None = None
    # THE FLAG BELONGS ON THE FIGURE THAT INHERITED THE GAP. `operating_profit` is computed from
    # `stock_loss`, so an unpriced write-off makes it higher than the truth by an unknown amount -
    # and a reader who reads the profit line and not the loss line would never know. The service has
    # emitted this flag since the operating-profit exclusion landed; the model did not declare it,
    # so the flag stopped at the route (run 53198692382, chunk 183: "drops
    # `data.summary.operating_profit_excludes_unpriced_writeoffs`").
    operating_profit_excludes_unpriced_writeoffs: bool | None = None
    stock_loss_note: str | None = None
    # NO ZERO LINE (5.4/5.5): a month with no drawer difference carries neither key, so nobody is
    # shown 0.00 beside the profit and left to wonder what it means. `cash_difference_sessions`
    # is always there and says how many sessions were counted at all.
    cash_differences: str | None = None
    cash_difference_sessions: int
    operating_profit: str
    invoice_count: int
    refund_count: int


class ExpenseCategoryData(BaseModel):
    expense_category_id: str
    name_ar: str
    name_en: str | None
    total: str


class CategoryMarginData(BaseModel):
    """One catalogue category's revenue, cost and margin.

    `category_id` is null for the products with no category on file, which is a real
    bucket rather than a missing one.
    """

    category_id: str | None
    name_ar: str | None
    name_en: str | None
    revenue: str
    cogs: str
    profit: str
    margin_percent: float | None


class ProfitItemData(BaseModel):
    medication_id: str
    name: str | None
    name_ar: str | None
    qty_smallest: str
    revenue: str
    cogs: str
    profit: str
    margin_percent: float | None


class ProfitTrendData(BaseModel):
    bucket: str
    revenue: str
    cogs: str
    gross_profit: str
    expenses: str


class ProfitLossReportData(BaseModel):
    date_from: str
    date_to: str
    granularity: str
    basis: str
    summary: ProfitLossSummaryData
    by_expense_category: list[ExpenseCategoryData]
    by_category: list[CategoryMarginData]
    top_items: list[ProfitItemData]
    trend: list[ProfitTrendData]


class SalesReportOut(BaseModel):
    success: Literal[True]
    data: SalesReportData


class ProfitLossReportOut(BaseModel):
    success: Literal[True]
    data: ProfitLossReportData


@router.get("/reports/sales", response_model=SalesReportOut)
async def sales_report(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    granularity: str = Query(default="day", pattern=_GRANULARITY_PATTERN),
    top_limit: int = Query(default=10, ge=1, le=50),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.sales_report(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
        top_limit=top_limit,
    )
    return success_envelope(data)


@router.get("/reports/sales/export", response_class=CsvResponse, response_model=None)
async def sales_report_export(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    granularity: str = Query(default="day", pattern=_GRANULARITY_PATTERN),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_export,
) -> Response:
    csv_text = await svc.sales_report_csv(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
    )
    filename = f"sales_{date_from.isoformat()}_{date_to.isoformat()}_{granularity}.csv"
    return CsvResponse(
        content=csv_text,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/reports/profit-loss", response_model=ProfitLossReportOut)
async def profit_loss_report(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    granularity: str = Query(default="day", pattern=_GRANULARITY_PATTERN),
    top_limit: int = Query(default=10, ge=1, le=50),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_financial,
) -> dict[str, object]:
    data = await svc.profit_loss_report(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
        top_limit=top_limit,
    )
    return success_envelope(data)


@router.get("/reports/profit-loss/export", response_class=CsvResponse, response_model=None)
async def profit_loss_report_export(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    granularity: str = Query(default="day", pattern=_GRANULARITY_PATTERN),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_export,
) -> Response:
    csv_text = await svc.profit_loss_csv(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        granularity=granularity,
    )
    filename = f"profit_loss_{date_from.isoformat()}_{date_to.isoformat()}_{granularity}.csv"
    return CsvResponse(
        content=csv_text,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class SupplierPerformanceRowData(BaseModel):
    """One distributor's purchasing record over the window.

    The three rates are nullable because each is a division: no ordered quantity, no
    delivered order or no received order means there is no rate to report, and printing
    zero would read as a supplier who delivered nothing.
    """

    supplier_id: str
    name: str
    po_count: int
    ordered_value: str
    received_value: str
    fill_rate_percent: float | None
    full_supply_rate_percent: float | None
    avg_lead_time_days: str | None


class SupplierPerformanceSummaryData(BaseModel):
    """The portfolio-wide rates, which are weighted differently from the per-row ones.

    Fill is quantity-weighted, full supply is order-weighted, and the lead time is an
    order-weighted average (sums over counts), not an average of the averages above.
    """

    supplier_count: int
    po_count: int
    total_ordered_value: str
    total_received_value: str
    fill_rate_percent: float | None
    full_supply_rate_percent: float | None
    avg_lead_time_days: str | None
    received_po_count: int


class SupplierPerformanceReportData(BaseModel):
    date_from: str
    date_to: str
    summary: SupplierPerformanceSummaryData
    suppliers: list[SupplierPerformanceRowData]


class ReportPaginationData(BaseModel):
    skip: int
    limit: int
    total: int


class CustomerAnalyticsRowData(BaseModel):
    """One customer's spend over the window, with recency and the loyalty balance.

    `last_purchase` is null for a customer who bought nothing in the window, and
    `recency_days` carries the number the screen sorts by.
    """

    customer_id: str
    name: str
    phone: str | None
    invoice_count: int
    refund_count: int
    gross_spend: str
    refunds_total: str
    net_spend: str
    last_purchase: str | None
    recency_days: int
    loyalty_points: int


class CustomerAnalyticsSummaryData(BaseModel):
    customer_count: int
    invoice_count: int
    refund_count: int
    gross_spend: str
    refunds_total: str
    net_spend: str
    avg_spend_per_customer: str | None


class CustomerAnalyticsReportData(BaseModel):
    date_from: str
    date_to: str
    basis: str
    pagination: ReportPaginationData
    summary: CustomerAnalyticsSummaryData
    customers: list[CustomerAnalyticsRowData]


class SupplierPerformanceReportOut(BaseModel):
    success: Literal[True]
    data: SupplierPerformanceReportData


class CustomerAnalyticsReportOut(BaseModel):
    success: Literal[True]
    data: CustomerAnalyticsReportData


@router.get("/reports/suppliers/performance", response_model=SupplierPerformanceReportOut)
async def supplier_performance_report(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    limit: int = Query(default=50, ge=1, le=inventory_svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_financial,
) -> dict[str, object]:
    data = await svc.supplier_performance_report(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to, limit=limit
    )
    return success_envelope(data)


@router.get(
    "/reports/suppliers/performance/export", response_class=CsvResponse, response_model=None
)
async def supplier_performance_report_export(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_export,
) -> Response:
    csv_text = await svc.supplier_performance_csv(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    filename = f"supplier_performance_{date_from.isoformat()}_{date_to.isoformat()}.csv"
    return CsvResponse(
        content=csv_text,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/reports/customers/analytics", response_model=CustomerAnalyticsReportOut)
async def customer_analytics_report(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    top_limit: int = Query(default=10, ge=1, le=50),
    skip: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.customer_analytics_report(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        top_limit=top_limit,
        skip=skip,
    )
    return success_envelope(data)


@router.get("/reports/customers/analytics/export", response_class=CsvResponse, response_model=None)
async def customer_analytics_report_export(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_export,
) -> Response:
    csv_text = await svc.customer_analytics_csv(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    filename = f"customer_analytics_{date_from.isoformat()}_{date_to.isoformat()}.csv"
    return CsvResponse(
        content=csv_text,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class StockLevelItemData(BaseModel):
    """One SKU's shelf position, its reorder policy and the status the screen colours by.

    The three policy levels are nullable because a branch that never set a reorder
    policy has no number to report, and the status below already says what that means.
    `selling_price` is the default pack's price, not a cost, so it survives the financial
    redaction that blanks the valuation report.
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
    status: Literal["ok", "low_stock", "out_of_stock"]


class StockLevelSummaryData(BaseModel):
    """Branch-wide counts, not the page's counts: the summary describes the branch
    while `items` is one page of it."""

    total_skus: int
    low_stock_count: int
    out_of_stock_count: int


class StockLevelReportData(BaseModel):
    branch_id: str
    items: list[StockLevelItemData]
    pagination: ReportPaginationData
    summary: StockLevelSummaryData


class StockLevelReportOut(BaseModel):
    success: Literal[True]
    data: StockLevelReportData


class StockVarianceItemData(BaseModel):
    id: str
    created_at: str
    invoice_number: str
    invoice_at: str
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    batch_number: str
    # The LEDGER's sellable count before the line, in smallest units. Negative when an
    # earlier over-sale already took it below zero - correct, and the reason this report
    # exists. The POS clamps at zero; this screen must not.
    on_hand_before: str
    quantity_sold: str
    shortfall: str
    cashier_name: str | None


class StockVarianceSummaryData(BaseModel):
    count: int
    shortfall_total: str
    negative_on_hand: int


class StockVarianceReportData(BaseModel):
    branch_id: str
    items: list[StockVarianceItemData]
    pagination: ReportPaginationData
    summary: StockVarianceSummaryData


class InventoryValuationItemData(BaseModel):
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    quantity: str
    value: str


class InventoryValuationTotalsData(BaseModel):
    sellable_value: str
    locked_value: str


class InventoryValuationReportData(BaseModel):
    """The whole report is cost, which is why the route is gated on the financial
    permission rather than reports.inventory: these values are never blanked, because a
    caller without the permission does not reach this route at all."""

    branch_id: str
    items: list[InventoryValuationItemData]
    pagination: ReportPaginationData
    totals: InventoryValuationTotalsData


class InventoryValuationReportOut(BaseModel):
    success: Literal[True]
    data: InventoryValuationReportData


class MovementTypeBucketData(BaseModel):
    count: int
    net_quantity: str


class MovementByTypeData(BaseModel):
    """Every movement type in the ledger vocabulary, always present and zero-filled.

    These fields mirror `_MOVEMENT_TYPES` in inventory_service; a type added there has to
    be added here, which is the point of spelling them out rather than typing the mapping
    loosely - the promise the service makes is that a caller never has to special-case an
    absent type. The response-key audit is what enforces it: adding `opening_in` and
    `sale_cancelled` to the tuple without adding them here failed
    test_response_key_audit_cycle with a Drop for each one, which is the guard working.
    """

    purchase_in: MovementTypeBucketData
    sale_out: MovementTypeBucketData
    # A voided sale. Its own bucket because the stock came back and no revenue was taken.
    sale_cancelled: MovementTypeBucketData
    return_in: MovementTypeBucketData
    return_out: MovementTypeBucketData
    adjustment: MovementTypeBucketData
    quarantine: MovementTypeBucketData
    expiry_writeoff: MovementTypeBucketData
    transfer_in: MovementTypeBucketData
    transfer_out: MovementTypeBucketData
    # Stock that arrived as a beginning - the catalogue import and the legacy cutover - rather than
    # as a purchase. Zero for a pharmacy that has never imported.
    opening_in: MovementTypeBucketData


class FastMoverData(BaseModel):
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    qty_sold: str


class SlowMoverData(BaseModel):
    """A currently-stocked SKU with its net sold volume, zero included: the row exists
    precisely because nothing moved."""

    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    cached_quantity: str
    qty_sold: str


class InTransitSideData(BaseModel):
    """One direction's goods on the road: how many documents, how many units.

    Its own figure rather than a movement bucket. A unit in transit has left the sending branch and
    has not arrived at the receiving one, so it is on neither shelf - and a report that folded it
    into either would be wrong by exactly the amount in a car (20261222140000).
    """

    documents: int
    units: str


class InTransitData(BaseModel):
    """Both directions, named rather than `in`/`out` so neither is a reserved word on the wire."""

    # What this branch has sent that has not arrived.
    outgoing: InTransitSideData
    # What is on its way to this branch.
    incoming: InTransitSideData


class MovementReportData(BaseModel):
    date_from: str
    date_to: str
    total_movements: int
    by_type: MovementByTypeData
    fast_movers: list[FastMoverData]
    slow_movers: list[SlowMoverData]
    # Goods between branches: on nobody's shelf, so their own figure.
    in_transit: InTransitData


class MovementReportOut(BaseModel):
    success: Literal[True]
    data: MovementReportData


class ExpiryBucketBatchData(BaseModel):
    """A near-expiry batch. `purchase_price` and `value` are cost and are null for a
    caller without the financial permission (decision D53); the quantity and the expiry
    date are not."""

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


class ExpiryBucketData(BaseModel):
    severity: str
    count: int
    total_quantity: str
    total_value: str | None
    batches: list[ExpiryBucketBatchData]


class ExpiryBucketsData(BaseModel):
    """The four buckets `expiry_alerts` always returns, in severity order."""

    expired: ExpiryBucketData
    within_30: ExpiryBucketData
    within_60: ExpiryBucketData
    within_90: ExpiryBucketData


class ExpiryWasteSweptData(BaseModel):
    count: int
    quantity: str
    value: str | None


class ExpiryTrendPointData(BaseModel):
    week: int
    count: int
    quantity: str
    value: str | None


class ExpiryWasteReportData(BaseModel):
    """Two different time semantics in one report, which the model keeps visible:
    `buckets` and `trend` are always as of today, while `waste_swept` answers for
    [date_from, date_to] only. `as_of` is the day the first two were measured."""

    date_from: str
    date_to: str
    as_of: str
    buckets: ExpiryBucketsData
    expired_value: str | None
    locked_value: str | None
    waste_swept: ExpiryWasteSweptData
    trend: list[ExpiryTrendPointData]


class ExpiryWasteReportOut(BaseModel):
    success: Literal[True]
    data: ExpiryWasteReportData


@router.get("/reports/inventory/stock-level", response_model=StockLevelReportOut)
async def stock_level_report(
    branch_id: uuid.UUID = Query(),
    low_stock_only: bool = Query(default=False),
    sort: str = Query(default="stock", pattern="^(stock|location)$"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=inventory_svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_inventory,
) -> dict[str, object]:
    data = await inventory_svc.stock_level_report(
        session,
        branch_id=branch_id,
        low_stock_only=low_stock_only,
        sort=sort,
        skip=skip,
        limit=limit,
    )
    return success_envelope(data)


@router.get(
    "/reports/inventory/stock-level/export", response_class=CsvResponse, response_model=None
)
async def stock_level_report_export(
    branch_id: uuid.UUID = Query(),
    low_stock_only: bool = Query(default=False),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_export,
) -> Response:
    csv_text = await inventory_svc.stock_level_report_csv(
        session, branch_id=branch_id, low_stock_only=low_stock_only
    )
    return CsvResponse(
        content=csv_text,
        headers={"Content-Disposition": 'attachment; filename="stock_level.csv"'},
    )


@router.get("/reports/inventory/valuation", response_model=InventoryValuationReportOut)
async def inventory_valuation_report(
    branch_id: uuid.UUID = Query(),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=inventory_svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_financial,
) -> dict[str, object]:
    """Per-SKU valuation (quantity x purchase price) — the whole report IS cost,
    so the report itself requires the financial permission (decision D53).

    Gated by FINANCIAL_PERMISSION rather than reports.inventory: a pharmacist
    still reads stock levels, movement and expiry buckets, but not the capital
    tied up in the shelves."""
    data = await inventory_svc.inventory_valuation_report(
        session, branch_id=branch_id, skip=skip, limit=limit
    )
    return success_envelope(data)


class OversellReportItemData(BaseModel):
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    lines: int
    shortfall_quantity: str
    returned_quantity: str
    outstanding_quantity: str
    value: str
    outstanding_value: str


class OversellReportData(BaseModel):
    """How wrong the stock map was, and how much of it is still unaccounted for.

    shortfall_* is what the sales recorded in the period; returned_* is what customers have
    since handed back; outstanding_* is the difference. The report carries all three because a
    figure that summed the frozen shortfall alone would keep reporting units that have already
    come back.
    """

    branch_id: str
    date_from: str
    date_to: str
    line_count: int
    shortfall_quantity: str
    returned_quantity: str
    outstanding_quantity: str
    value: str
    outstanding_value: str
    items: list[OversellReportItemData]


class OversellReportOut(BaseModel):
    success: Literal[True]
    data: OversellReportData


class OversellLineData(BaseModel):
    """One oversold sale line, as the compliance view reads it.

    The money fields are Optional because the payload is BUILT without them for a reader who
    may not see money, rather than blanked afterwards: a field that is never created cannot be
    forgotten by the next person who adds one beside it.
    """

    variance_id: str
    acknowledged_at: str
    invoice_id: str
    invoice_number: str
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    quantity_sold: str
    quantity_allocated: str
    shortfall: str
    shortfall_returned: str
    outstanding: str
    # Where the frozen cost came from: branch_last_batch, other_branch_last_batch or none.
    # Provenance is not money, so it travels with every caller.
    unit_cost_source: str
    acknowledged_by: str | None
    unit_cost: str | None = None
    shortfall_value: str | None = None
    outstanding_value: str | None = None


class OversellLinesData(BaseModel):
    """The oversold lines for a period, and the totals over the SAME filter.

    shortfall_quantity is how wrong the map was in the period; returned_quantity has since come
    back; outstanding_quantity is the difference and the only one that still needs a count.
    """

    branch_id: str
    date_from: str
    date_to: str
    q: str | None
    skip: int
    limit: int
    line_count: int
    shortfall_quantity: str
    returned_quantity: str
    #: Units whose cost nobody recorded, so no value can be put on them. Produced only for a
    #: caller allowed to see money, and dropped by this model until 21 Dec 2026 - the screen
    #: showed a value it could not explain.
    uncosted_units: str | None = None
    outstanding_quantity: str
    value: str | None = None
    outstanding_value: str | None = None
    items: list[OversellLineData]


class OversellLinesOut(BaseModel):
    success: Literal[True]
    data: OversellLinesData


# THE SCHEMA WAS PUTTING THE COST BACK. `inventory_svc.oversell_variance_lines` builds the item
# without the three money keys when the caller may not see them, and this model declared them
# `str | None = None`, so FastAPI filled each one in as null: a caller without reports.financial
# received `unit_cost: null` where the service meant "not for you". A field that is always present
# and sometimes null reads as unknown, which is the same lie as the zero this payload was built to
# avoid. `response_model_exclude_none` is the narrow fix: the keys the service did not build are
# not emitted, and the keys it did build (including unit_cost_source, which is provenance and not
# money) travel unchanged.
@router.get(
    "/reports/inventory/oversell/lines",
    response_model=OversellLinesOut,
)
async def oversell_variance_lines(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date | None = Query(default=None),
    date_to: dt.date | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=inventory_svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _reports_inventory,
) -> dict[str, object]:
    """The oversold sale lines themselves, so somebody can go and count.

    Gated by `reports.inventory` and NOT by the financial permission, which is the opposite of
    `/reports/inventory/oversell` beside it and deliberate: that report ranks by value, so the
    whole report is money. This one is a work list - which sale, which medicine, how many units
    the shelf did not have, how many came back - and a pharmacist who may not see cost is
    exactly the person who walks to the shelf. So the counts travel for every caller and the
    three money fields are omitted for a caller without the financial permission.

    No on-hand-before column exists here, by decision: the stock row goes to zero and never
    negative, so there is no negative to reconcile against and nothing to correct the count TO.
    The shortfall is the number that says a count is needed; the correction is physical.
    """
    data = await inventory_svc.oversell_variance_lines(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        q=q,
        skip=skip,
        limit=limit,
        include_money=await can_see_financial(session, actor),
    )
    return success_envelope(data)


@router.get("/reports/inventory/oversell", response_model=OversellReportOut)
async def oversell_report(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_financial,
) -> dict[str, object]:
    """Oversell quantity and value for the period — the number that says how wrong the map is.

    Gated by the financial permission for the same reason valuation is: the row carries cost and
    value, and the whole report is money."""
    data = await inventory_svc.oversell_report(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to, limit=limit
    )
    return success_envelope(data)


@router.get("/reports/inventory/movement", response_model=MovementReportOut)
async def inventory_movement_report(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    mover_limit: int = Query(default=10, ge=1, le=50),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_inventory,
) -> dict[str, object]:
    data = await inventory_svc.movement_report(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        mover_limit=mover_limit,
    )
    return success_envelope(data)


@router.get(
    "/reports/inventory/expiry-waste",
    response_model=ExpiryWasteReportOut,
)
async def inventory_expiry_waste_report(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _reports_inventory,
) -> dict[str, object]:
    """Expiry & waste analytics. Buckets and the forward trend are stock; the
    waste/expired/locked figures are cost, so they are blanked for a caller
    without the financial permission (decision D53)."""
    data = await inventory_svc.expiry_waste_report(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    return success_envelope(hide_cost_fields(data, can_fin=await can_see_financial(session, actor)))


@router.get("/reports/tax-inspection-bundle", response_class=ZipResponse, response_model=None)
async def tax_inspection_bundle(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_export,
) -> Response:
    """F-10: one zip an inspector can take away — registers, VAT summary, hashes.

    Read-only and re-derivable: the same period produces the same numbers, which
    is what makes it usable as evidence. Gated by `reports.export`, the same tier
    that already lets someone take the books out of the building.
    """
    payload, filename = await tax_bundle_service.build_bundle(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    return ZipResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
