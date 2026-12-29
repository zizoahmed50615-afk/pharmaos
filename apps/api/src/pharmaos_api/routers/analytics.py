"""Analytics routes (phase 6) — the figures, and the operations behind each one.

Every route here is a GET: the analytics layer reads, it never writes (the reporting
design's decision D7). Each one is gated on the permission of the data it exposes:

  * `reports.sales` — money and activity figures (sales, employees, returns, debts);
  * `reports.export` — the CSV and XLSX files, which leave the device.

The response models are not decoration. `tests/test_response_models.py` refuses a route
that answers with an untyped dict, because an untyped route is one a client can invent
fields for and a render harness will (that is the `/pos/search` defect, one layer out).

A FIGURE CARRIES ITS DRILL. Every money figure in `executive` and `returns` is a
`FigureData`: the value, and the endpoint plus filters that list its operations. The drill
routes return `totals` computed over the whole filtered set, and
`tests/test_analytics_drill.py` asserts those totals equal the figure.
"""

import datetime as dt
import io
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
from pharmaos_api.responses import CsvResponse
from pharmaos_api.services import analytics_service as svc
from pharmaos_api.services.financial_redaction import can_see_financial, redact_fields

router = APIRouter(prefix="/api/v1", tags=["analytics"])

_reports_sales = Depends(require_permission("reports.sales"))
_reports_export = Depends(require_permission("reports.export"))


class DrillData(BaseModel):
    """How to open a figure: the endpoint and the filters that list its operations."""

    kind: str
    endpoint: str
    params: dict[str, str]


class FigureData(BaseModel):
    """A number and the drill that proves it. `value` is a decimal STRING for money."""

    value: str | int
    drill: DrillData


class MethodBucketData(BaseModel):
    method: str
    count: int
    total: str


class PaginationData(BaseModel):
    skip: int
    limit: int
    total: int


class ExecutiveEmployeeData(BaseModel):
    employee_id: str | None
    name: str | None
    invoice_count: int
    gross_sales: str
    drill: DrillData


class ExecutiveCustomersData(BaseModel):
    buying_customers: int
    average_ticket: str


class ExecutiveInventoryData(BaseModel):
    skus: int
    out_of_stock: int
    low_stock: int


class ExecutiveData(BaseModel):
    branch_id: str
    date_from: str
    date_to: str
    basis: str
    figures: dict[str, FigureData]
    tender_mix: list[MethodBucketData]
    collections_by_method: list[MethodBucketData]
    employees: list[ExecutiveEmployeeData]
    customers: ExecutiveCustomersData
    inventory: ExecutiveInventoryData


class ExecutiveOut(BaseModel):
    success: Literal[True]
    data: ExecutiveData


class EmployeeRowData(BaseModel):
    employee_id: str | None
    name: str | None
    invoice_count: int
    gross_sales: str
    average_sale: str
    discount_total: str
    return_count: int
    returns_total: str
    collection_count: int
    collections_total: str
    cancelled_count: int
    cancelled_total: str
    drill: DrillData


class EmployeeTotalsData(BaseModel):
    gross_sales: str
    returns_total: str
    collections_total: str
    invoice_count: int


class EmployeePerformanceData(BaseModel):
    date_from: str
    date_to: str
    totals: EmployeeTotalsData
    employees: list[EmployeeRowData]


class EmployeePerformanceOut(BaseModel):
    success: Literal[True]
    data: EmployeePerformanceData


class ReturnsSummaryData(BaseModel):
    return_count: int
    return_value: str
    exchange_credit: str
    exchange_count: int
    exchange_return_value: str
    exchange_new_value: str


class ReturnsEmployeeData(BaseModel):
    employee_id: str | None
    name: str | None
    count: int
    total: str
    refund_paid: str
    drill: DrillData


class ReturnsSelfAuthorizedData(BaseModel):
    """Returns with no separate approver: the performer's own `sales.return` was the authority."""

    count: int
    total: str
    refund_paid: str


class ReturnsProductData(BaseModel):
    medication_id: str
    name: str
    name_ar: str | None
    count: int
    qty_smallest: str
    value: str
    reason: str | None
    reason_count: int
    reason_unstated: int


class ReturnsExcludedData(BaseModel):
    """What the figures leave out, named: a voided credit note is a soft-deleted row."""

    voided_count: int
    voided_value: str


class ReturnsReasonData(BaseModel):
    reason: str
    count: int
    total: str


class ReturnsConditionData(BaseModel):
    condition: str
    count: int
    qty_smallest: str


class ReturnsReportData(BaseModel):
    date_from: str
    date_to: str
    figures: dict[str, FigureData]
    summary: ReturnsSummaryData
    by_refund_method: list[MethodBucketData]
    #: Who PERFORMED the return (`created_by`) and who AUTHORIZED it (`approved_by`) are two
    #: lists on purpose: a cashier taking the goods back and a manager approving the money
    #: back are different facts, and one merged list would answer neither question.
    by_executor: list[ReturnsEmployeeData]
    by_approver: list[ReturnsEmployeeData]
    self_authorized: ReturnsSelfAuthorizedData
    #: Two rankings of the same lines: by credit value (money) and by count (stocking).
    top_products_by_value: list[ReturnsProductData]
    top_products_by_count: list[ReturnsProductData]
    by_reason: list[ReturnsReasonData]
    by_condition: list[ReturnsConditionData]
    excluded: ReturnsExcludedData


class ReturnsReportOut(BaseModel):
    success: Literal[True]
    data: ReturnsReportData


class DebtTotalsData(BaseModel):
    outstanding: str
    overdue: str
    buckets: dict[str, str]
    debtor_count: int
    open_count: int
    partial_count: int
    settled_count: int
    collections_total: str


class DebtCustomerData(BaseModel):
    customer_id: str
    name: str | None
    phone: str | None
    credit_total: str
    settled_total: str
    outstanding: str
    status: Literal["open", "partial", "settled"]
    oldest_open_day: str | None
    age_days: int | None
    buckets: dict[str, str]


class DebtReportData(BaseModel):
    """`allocation` says how settlements were applied, because the ledger records a
    collection against the customer and not against the invoice it settles."""

    as_of: str
    date_from: str
    date_to: str
    allocation: str
    totals: DebtTotalsData
    collections_by_method: list[MethodBucketData]
    customers: list[DebtCustomerData]


class DebtReportOut(BaseModel):
    success: Literal[True]
    data: DebtReportData


class InvoiceOperationData(BaseModel):
    id: str
    invoice_number: str
    business_day: str
    created_at: str
    total: str
    discount_amount: str
    status: str
    payment_method: str
    customer_id: str | None
    customer_name: str | None
    employee_id: str | None
    employee_name: str | None
    cash_session_id: str | None
    return_count: int
    returned_total: str


class InvoiceOperationsTotalsData(BaseModel):
    invoice_count: int
    gross_sales: str
    discount_total: str
    cancelled_count: int
    refunds_total: str
    net_sales: str


class InvoiceOperationsData(BaseModel):
    date_from: str
    date_to: str
    filters: dict[str, str | None]
    totals: InvoiceOperationsTotalsData
    pagination: PaginationData
    operations: list[InvoiceOperationData]


class InvoiceOperationsOut(BaseModel):
    success: Literal[True]
    data: InvoiceOperationsData


class ReturnOperationData(BaseModel):
    id: str
    return_number: str
    business_day: str
    invoice_id: str
    invoice_number: str
    total: str
    refund_method: str
    reason: str | None
    employee_id: str | None
    employee_name: str | None
    customer_id: str | None
    customer_name: str | None
    exchange_invoice_id: str | None
    exchange_invoice_number: str | None


class ReturnOperationsTotalsData(BaseModel):
    return_count: int
    return_value: str


class ReturnOperationsData(BaseModel):
    totals: ReturnOperationsTotalsData
    pagination: PaginationData
    operations: list[ReturnOperationData]


class ReturnOperationsOut(BaseModel):
    success: Literal[True]
    data: ReturnOperationsData


class LedgerOperationData(BaseModel):
    id: str
    business_day: str
    entry_type: str
    amount: str
    method: str | None
    customer_id: str
    customer_name: str | None
    invoice_id: str | None
    invoice_number: str | None
    return_id: str | None
    employee_id: str | None
    employee_name: str | None
    note: str | None


class LedgerOperationsTotalsData(BaseModel):
    entry_count: int
    amount_total: str
    collected_total: str


class LedgerOperationsData(BaseModel):
    totals: LedgerOperationsTotalsData
    pagination: PaginationData
    operations: list[LedgerOperationData]


class LedgerOperationsOut(BaseModel):
    success: Literal[True]
    data: LedgerOperationsData


class InvoiceLineData(BaseModel):
    id: str
    medication_id: str
    name: str
    name_ar: str | None
    qty_smallest: str
    unit_price: str
    line_total: str
    tax_amount: str
    #: Withheld (null) from a caller without the financial permission - see `invoice_detail`.
    unit_cost: str | None
    line_no: int | None


class InvoiceTenderData(BaseModel):
    method: str
    amount: str
    reference: str | None
    cash_session_id: str | None


class InvoiceReturnData(BaseModel):
    id: str
    return_number: str
    business_day: str
    total: str
    refund_method: str
    reason: str | None
    employee_id: str | None
    employee_name: str | None
    exchange_invoice_id: str | None
    exchange_invoice_number: str | None


class InvoiceCustomerData(BaseModel):
    id: str
    name: str | None
    phone: str | None


class InvoiceEmployeeData(BaseModel):
    id: str | None
    name: str | None


class InvoiceDetailData(BaseModel):
    id: str
    invoice_number: str
    business_day: str
    created_at: str
    status: str
    subtotal: str
    discount_amount: str
    tax_amount: str
    total: str
    payment_method: str
    customer: InvoiceCustomerData | None
    employee: InvoiceEmployeeData
    cash_session_id: str | None
    lines: list[InvoiceLineData]
    tenders: list[InvoiceTenderData]
    returns: list[InvoiceReturnData]


class InvoiceDetailOut(BaseModel):
    success: Literal[True]
    data: InvoiceDetailData


@router.get("/reports/analytics/executive", response_model=ExecutiveOut)
async def executive_summary(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.executive_summary(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    return success_envelope(data)


@router.get("/reports/analytics/employees", response_model=EmployeePerformanceOut)
async def employee_performance(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.employee_performance(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    return success_envelope(data)


@router.get("/reports/analytics/returns", response_model=ReturnsReportOut)
async def returns_report(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.returns_report(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    return success_envelope(data)


@router.get("/reports/analytics/debts", response_model=DebtReportOut)
async def debt_report(
    branch_id: uuid.UUID = Query(),
    as_of: dt.date = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.debt_report(
        session, branch_id=branch_id, as_of=as_of, date_from=date_from, date_to=date_to
    )
    return success_envelope(data)


@router.get("/reports/analytics/operations/invoices", response_model=InvoiceOperationsOut)
async def invoice_operations(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    employee_id: uuid.UUID | None = Query(default=None),
    customer_id: uuid.UUID | None = Query(default=None),
    medication_id: uuid.UUID | None = Query(default=None),
    payment_method: str | None = Query(default=None, max_length=20),
    status: Literal["completed", "cancelled"] | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=svc.DEFAULT_PAGE, ge=1, le=svc.MAX_PAGE),
    sort: Literal["business_day", "total", "invoice_number", "created_at"] = Query(
        default="business_day"
    ),
    direction: Literal["asc", "desc"] = Query(default="desc"),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.invoice_operations(
        session,
        svc.InvoiceFilters(
            branch_id=branch_id,
            date_from=date_from,
            date_to=date_to,
            employee_id=employee_id,
            customer_id=customer_id,
            medication_id=medication_id,
            payment_method=payment_method,
            status=status,
        ),
        skip=skip,
        limit=limit,
        sort=sort,
        direction=direction,
    )
    return success_envelope(data)


@router.get("/reports/analytics/operations/returns", response_model=ReturnOperationsOut)
async def return_operations(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    employee_id: uuid.UUID | None = Query(default=None),
    role: Literal["executor", "approver"] = Query(default="executor"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=svc.DEFAULT_PAGE, ge=1, le=svc.MAX_PAGE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.return_operations(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        employee_id=employee_id,
        role=role,
        skip=skip,
        limit=limit,
    )
    return success_envelope(data)


@router.get("/reports/analytics/operations/ledger", response_model=LedgerOperationsOut)
async def ledger_operations(
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    entry_type: Literal["collection", "credit_sale", "return_relief", "opening_balance"] | None = (
        Query(default=None)
    ),
    method: str | None = Query(default=None, max_length=20),
    customer_id: uuid.UUID | None = Query(default=None),
    balance: bool = Query(default=False),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=svc.DEFAULT_PAGE, ge=1, le=svc.MAX_PAGE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_sales,
) -> dict[str, object]:
    data = await svc.ledger_operations(
        session,
        branch_id=branch_id,
        date_from=date_from,
        date_to=date_to,
        entry_type=entry_type,
        method=method,
        customer_id=customer_id,
        balance=balance,
        skip=skip,
        limit=limit,
    )
    return success_envelope(data)


@router.get("/reports/analytics/invoices/{invoice_id}", response_model=InvoiceDetailOut)
async def invoice_detail(
    invoice_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _reports_sales,
) -> dict[str, object]:
    """One invoice's lines, tenders and returns - with COST withheld unless it may be seen.

    `unit_cost` is what the pharmacy pays for the line. It is on this payload because a margin
    figure needs it, and it must not reach a viewer who cannot see financials: a cashier with
    `reports.sales` could open any invoice and read the buying price of every line on it. The rule
    exists in `services/financial_redaction` and is applied here the way the delivery paths apply
    it - blanked, not omitted, so the shape of the response does not depend on who is asking.
    """
    data = await svc.invoice_detail(session, invoice_id=invoice_id)
    if not await can_see_financial(session, actor):
        lines = data.get("lines")
        if isinstance(lines, list):
            data["lines"] = [
                redact_fields(line, fields=("unit_cost",), can_see_financial=False)
                for line in lines
                if isinstance(line, dict)
            ]
    return success_envelope(data)


# --------------------------------------------------------------------------------------
# Exports
# --------------------------------------------------------------------------------------


def _csv(rows: list[list[str]], headers: list[str]) -> str:
    import csv

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return "\ufeff" + buf.getvalue()


def _xlsx(rows: list[list[str]], headers: list[str], sheet: str) -> bytes:
    """An .xlsx workbook: the same table the screen shows, for the person who wants it
    in Excel rather than in the browser. openpyxl is already a dependency (the catalog
    import reads workbooks with it)."""
    from openpyxl import Workbook

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet[:31]
    worksheet.append(headers)
    for row in rows:
        worksheet.append(row)
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _as_table(report: dict[str, object]) -> tuple[list[str], list[list[str]]]:
    """The rows of any analytics report as a flat table: the figures first, then the rows."""
    rows: list[list[str]] = []
    figures = report.get("figures")
    if isinstance(figures, dict):
        for key, figure in figures.items():
            if isinstance(figure, dict):
                rows.append([key, str(figure.get("value"))])
    for key in (
        "employees",
        "customers",
        "by_executor",
        "by_approver",
        "top_products_by_value",
        "top_products_by_count",
        "by_reason",
        "by_condition",
    ):
        section = report.get(key)
        if isinstance(section, list) and section:
            rows.append([])
            rows.append([key])
            for item in section:
                if isinstance(item, dict):
                    rows.append([str(item.get(k, "")) for k in item])
    # `self_authorized` and `excluded` are single rows, not lists, and they are the two the
    # export would otherwise drop: the returns with no separate approver, and what the figures
    # left out. A file that omits them states figures the screen never states.
    for key in ("self_authorized", "excluded"):
        section = report.get(key)
        if isinstance(section, dict) and section:
            rows.append([])
            rows.append([key])
            rows.append([str(section.get(k, "")) for k in section])
    return ["figure", "value"], rows


_EXPORTS = {
    "executive": svc.executive_summary,
    "employees": svc.employee_performance,
    "returns": svc.returns_report,
}


@router.get("/reports/analytics/{report}/export", response_class=CsvResponse, response_model=None)
async def analytics_export(
    report: Literal["executive", "employees", "returns"],
    branch_id: uuid.UUID = Query(),
    date_from: dt.date = Query(),
    date_to: dt.date = Query(),
    format: Literal["csv", "xlsx"] = Query(default="csv"),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _reports_export,
) -> Response:
    data = await _EXPORTS[report](
        session, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    headers, rows = _as_table(data)
    filename = f"{report}_{date_from.isoformat()}_{date_to.isoformat()}"
    if format == "xlsx":
        return Response(
            content=_xlsx(rows, headers, report),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'},
        )
    return CsvResponse(
        content=_csv(rows, headers),
        headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
    )
