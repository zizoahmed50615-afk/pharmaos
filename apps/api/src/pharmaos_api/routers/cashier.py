"""Cashier endpoints (P1-M10): cash sessions + Z-report.

Permission tiers per the CLAUDE.md matrix:
  open/current = cashier.open_session (super_admin, branch_manager, cashier)
  close        = cashier.close_session (super_admin, branch_manager) OR the
                 session's OWN cashier. A single-person night shift has no manager
                 present: refusing the cashier their own drawer meant the Z never ran
                 and the next day's figures were computed against a session that should
                 have ended at midnight. The audit records who counted and whether the
                 drawer's owner closed it themselves.
  lists/report = cashier.view_cash (super_admin, branch_manager)
Mutations enforce CSRF. Audited: cash_session.opened / .closed / .discrepancy.
"""

import datetime as dt
import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission, user_has_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import CashMovement, CashSession, User
from pharmaos_api.security.client_identity import client_address
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import audit_service, idempotency, till_service
from pharmaos_api.services import cashier_service as svc
from pharmaos_api.timeutil import pharmacy_today

router = APIRouter(prefix="/api/v1/cashier", tags=["cashier"])

_open = Depends(require_permission("cashier.open_session"))
# The close is not a blanket permission dependency: a cashier may close their OWN drawer, so the
# check runs against the session's owner in the handler (see close_session below).
_close_permission = "cashier.close_session"
_view = Depends(require_permission("cashier.view_cash"))
_move = Depends(require_permission("cashier.cash_movement"))


def _session_json(s: CashSession, closed_by_name: str | None = None) -> dict[str, object]:
    """One drawer session as the API sends it.

    `closed_by` HAS BEEN IN THE DATABASE SINCE THE FIRST MIGRATION AND NO READ SENT IT. The row
    knows who closed the till - cashier_service writes `closed_by` on close and the close response
    returns it - but every read payload here is built by hand and each one carried `closed_at`
    without the name beside it, so the screen could not say who closed a drawer and the two-till
    conflict state could not exist. The name is resolved by the caller with one query for the whole
    result set, never one per row.
    """
    return {
        "id": str(s.id),
        "branch_id": str(s.branch_id),
        "cashier_id": str(s.cashier_id),
        "status": s.status,
        "opening_float": str(s.opening_float),
        "opened_at": s.opened_at.isoformat(),
        "closed_at": s.closed_at.isoformat() if s.closed_at else None,
        "closed_by": str(s.closed_by) if s.closed_by else None,
        "closed_by_name": closed_by_name,
        "expected_cash": str(s.expected_cash) if s.expected_cash is not None else None,
        "counted_cash": str(s.counted_cash) if s.counted_cash is not None else None,
        "discrepancy": str(s.discrepancy) if s.discrepancy is not None else None,
        "closing_notes": s.closing_notes,
        "till_id": str(s.till_id) if s.till_id else None,
    }


class CountTotalData(BaseModel):
    """A count and a money total: the shape every line of the Z report shares.

    `total` is a string because the amount is the row's own two decimals, and a JSON
    float would round a piaster off a report a cashier has to reconcile on paper.
    """

    count: int
    total: str


class CashSessionData(BaseModel):
    """A drawer session. The expected/counted/discrepancy triple is null until close."""

    id: str
    branch_id: str
    cashier_id: str
    status: str
    opening_float: str
    opened_at: str
    closed_at: str | None
    closed_by: str | None
    closed_by_name: str | None
    expected_cash: str | None
    counted_cash: str | None
    discrepancy: str | None
    closing_notes: str | None
    till_id: str | None


class DrawerSummaryData(BaseModel):
    """The live drawer equation for one session.

    Collections are already inside the cash and card totals and are broken out here so
    the drawer math can be explained to a manager without re-reading the ledger.
    """

    # THE PARTS OF cash_count, SO THE TOTAL CAN BE CHECKED RATHER THAN TRUSTED. A cash movement is
    # any cash in or out of the drawer - a sale payment, an instalment of a split payment, a
    # refund, a deposit, a withdrawal - and the screen prints them as a sum. The line read this
    # field and the API never sent it, so the first term rendered as Intl.NumberFormat's NaN string
    # («ليس رقمًا») beside a total of 18: a sentence explaining a number with "not a number". A
    # field the screen reads and the payload does not carry is a hole the type declaration hid.
    cash_payment_count: int
    cash_count: int
    cash_total: str
    cash_refund_count: int
    cash_refunded: str
    card_count: int
    card_total: str
    card_refund_count: int
    card_refunded: str
    cash_collections: str
    card_collections: str
    store_credit_refunded: str
    cash_expense_count: int
    cash_expenses: str
    cash_in_count: int
    cash_in_total: str
    cash_out_count: int
    cash_out_total: str
    #: The part of cash_out_total that settled a distributor's invoice (20261225000400), and how
    #: many payments made it. `session_summary` computes both and this model did not declare them,
    #: so the drawer screen could not say where the cash went - the same drop the day report had,
    #: found by the same structural check one route family over.
    supplier_payment_count: int
    supplier_payments: str
    tendered_total: str
    change_total: str
    # For a closed drawer this is the expected it was closed against, and post_close_cash is what
    # moved since; for an open one the expected is live and the movement is zero. The default is
    # for the routes that answer a movement on an open drawer, where there is no frozen base.
    expected_cash: str
    post_close_cash: str = "0.00"


class CashMovementData(BaseModel):
    """One pay-in or pay-out against a drawer, with the reason code that justified it."""

    id: str
    direction: str
    amount: str
    reason_code: str
    note: str | None
    created_at: str
    created_by: str | None


class CashSessionRowData(BaseModel):
    """A session as the manager list shows it, with the cashier's name joined."""

    id: str
    status: str
    opening_float: str
    opened_at: str
    closed_at: str | None
    closed_by: str | None
    closed_by_name: str | None
    expected_cash: str | None
    counted_cash: str | None
    discrepancy: str | None
    closing_notes: str | None
    cashier_username: str
    cashier_full_name: str


class VatByRateData(BaseModel):
    """One VAT rate's share of the day: sales and returns kept apart (plan ٣.٩).

    `rate` is a NUMBER on the wire, not a string (30 Dec 2026). A rate travels so a screen can
    format it and a client can compute with it; `"14.00"` makes every consumer parse it back, and
    the type rule that walks this surface (`test_percent_fields`) names the three fields here that
    were still strings. The money beside it stays a string on purpose - a decimal amount through a
    float loses cents; a rate is two decimals of a percentage and loses nothing.
    """

    rate: float
    rate_class: str
    sales_net: str
    sales_vat: str
    returns_net: str
    returns_vat: str
    net_vat: str


class DayReportData(BaseModel):
    """The branch's end-of-day totals. Every money line is a string; every count an int."""

    date: str
    #: The branch's e-receipt state for the day, in the sale screen's vocabulary, and
    #: how many of the day's invoices the authority has NOT accepted.
    ereceipt_state: str
    ereceipt_unsigned_count: int
    sessions: list[CashSessionRowData]
    refunds_cash: CountTotalData
    refunds_card: CountTotalData
    refunds_store_credit: CountTotalData
    refunds_debt_relief: CountTotalData
    refunds_exchange: CountTotalData
    total_refunds: str
    credit_sales: CountTotalData
    store_credit_sales: CountTotalData
    exchange_sales: CountTotalData
    collections_cash: CountTotalData
    collections_card: CountTotalData
    #: Debt collected and then handed back, on separate lines (2026-12-24). Netted into one
    #: figure a 60.00 collection and its 60.00 reversal read as count 2, total 0.00, and the
    #: day said nothing happened twice. Declared here as well as computed, or the response
    #: model drops them - the defect response_model_keys exists to catch.
    collection_reversals_cash: CountTotalData
    collection_reversals_card: CountTotalData
    collection_reversals_wallet: CountTotalData
    collection_reversals_bank_transfer: CountTotalData
    net_total_sales: str
    expenses_cash: CountTotalData
    expenses_card: CountTotalData
    expenses_bank_transfer: CountTotalData
    total_expenses: str
    drawer_cash_in: CountTotalData
    drawer_cash_out: CountTotalData
    #: The part of drawer_cash_out that settled a distributor's invoice (20261225000400). Declared
    #: here for the same reason as the tenders below: `day_report` computes it, and a response model
    #: that does not name a field drops it, so the Z report could not say where the cash went.
    supplier_payments: CountTotalData
    cash_in_session: CountTotalData
    card_in_session: CountTotalData
    cash_outside_sessions: CountTotalData
    card_outside_sessions: CountTotalData
    # EVERY TENDER THE PRODUCT ACCEPTS, FOR THE SAME REASON THE SALES REPORT STATES THEM.
    # `day_report` computes these and this model was dropping them, so a pharmacy that takes
    # wallet or bank-transfer money reconciled a drawer against a Z that did not mention either -
    # and the till-to-report comparison the sales report now carries could not be satisfied from
    # the Z at all. The Z is the card an owner reconciles against; a tender missing from it is a
    # tender nobody counts. Pinned by the response-model key test, which reads the wire.
    wallet_in_session: CountTotalData
    wallet_outside_sessions: CountTotalData
    bank_transfer_in_session: CountTotalData
    bank_transfer_outside_sessions: CountTotalData
    collections_wallet: CountTotalData
    collections_bank_transfer: CountTotalData
    refunds_wallet: CountTotalData
    refunds_bank_transfer: CountTotalData
    invoice_count: int
    # The day's VAT. day_report computes it and this model was dropping it, so the
    # Z report carried no tax figure on the wire at all - the number a pharmacy
    # files through the Tax Authority. Pinned by tests/test_z_report_vat_m12.py,
    # which reads the RESPONSE rather than the service's dict.
    vat_on_sales: str
    vat_on_returns: str
    vat_net: str
    #: The rates, separated (plan ٣.٩). A total per rate, each labelled from the branch's own
    #: tax profile; declared here for the same reason as the three figures above - the response
    #: model is what reaches the screen, and a field it does not name is a field the Z drops.
    vat_by_rate: list[VatByRateData] = []
    #: The branch's own settings, as numbers, for the same reason as `rate` above.
    standard_vat_rate: float | None = None
    medicine_vat_rate: float | None = None
    #: What moved this day after its close, and what it said when it closed (plan ٣.٤/٣.٥).
    settlements: CountTotalData
    total_sales_as_announced: str
    #: The expense reversals written after the day's last drawer was counted (plan ٣.٧).
    expenses_reversed_after_close: CountTotalData
    total_sales: str


class SupplierPaymentNameData(BaseModel):
    """One distributor named inside a counter's supplier block."""

    supplier_id: str
    name: str
    count: int
    total: str


class SupplierPaymentsData(BaseModel):
    """The part of a counter's cash-out that settled distributor invoices, with the names.

    The branch report answers `CountTotalData` for the same block because its contract is pinned to
    the two figures; the counter's sheet is the one that prints WHO the money went to, which is the
    owner's next question after a short drawer.
    """

    count: int
    total: str
    suppliers: list[SupplierPaymentNameData] = []


class TillRefData(BaseModel):
    id: str
    code: str
    label: str | None


class TillSessionRowData(BaseModel):
    """One session inside a single counter's Z report."""

    session_id: str
    cashier_id: str
    status: str
    opened_at: str
    closed_at: str | None
    closed_by: str | None
    closed_by_name: str | None
    cash_total: str
    card_total: str
    expected_cash: str
    post_close_cash: str
    counted_cash: str | None
    discrepancy: str | None


class TillDayReportData(BaseModel):
    """One counter's Z. Built from that till's own sessions, never filtered out of the
    branch report, so two counters open at once cannot bleed into each other.

    `unattributed_sessions` is the honest remainder: sessions on this branch and day
    that belong to no till, which are never folded into a counter's totals.
    """

    # None when the report is the branch's day because no counter was asked for.
    till: TillRefData | None
    day: str
    sessions: list[TillSessionRowData]
    session_count: int
    cash_total: str
    card_total: str
    cash_in_total: str
    cash_out_total: str
    opening_float_total: str
    cash_expenses_total: str
    expected_cash: str
    post_close_cash: str
    counted_cash: str
    unattributed_sessions: int
    # WHERE THE CASH WENT, ON THE COUNTER'S OWN SHEET. `till_day_report` has computed this block
    # since the supplier-payment fix, and this model - the one the route answers with - did not
    # declare it, so FastAPI dropped it on the way out and the counter card's supplier line could
    # never print. Measured on the served route with a registered counter and a closed shift that
    # paid a distributor 400.00 in cash: cash_out_total 400.00, no supplier_payments key at all.
    supplier_payments: SupplierPaymentsData | None = None


class SessionSealData(BaseModel):
    """The audit seal written when a drawer closed: the line the Z report prints."""

    chain_seq: int
    row_hash: str
    sealed_at: str


class CurrentSessionData(BaseModel):
    """The caller's open session, or two nulls when they have none."""

    session: CashSessionData | None
    summary: DrawerSummaryData | None


class MovementRecordedData(BaseModel):
    movement: CashMovementData
    summary: DrawerSummaryData


class MovementsData(BaseModel):
    items: list[CashMovementData]


class PostCloseRefundsData(BaseModel):
    """Cash that left this drawer after it was counted, and when this report was produced.

    `as_of` is the point: the frozen figures never change, so a reprint shows a different
    "moved after" figure than the print at close did - and both are true statements about when
    they were made, which is what makes the document a record rather than a claim.
    """

    count: int
    cash_total: str
    as_of: str | None
    closed_at: str | None
    closed_by: str | None
    closed_by_name: str | None
    applies: bool


class SessionReportSummaryData(DrawerSummaryData):
    """The drawer equation as a Z report answers it, with the post-close movement REQUIRED.

    `DrawerSummaryData` gives `post_close_cash` a "0.00" default because the routes that answer a
    movement on an OPEN drawer have no frozen base to measure against, and there zero is the true
    answer. On this route it is never absent - `_report_summary` computes it live whether the sheet
    is stored or not - so the default was doing nothing but hiding an omission, which is exactly
    how the stored Z printed a signed total as though a refund had never left the till (30 Dec
    2026). Re-declared without a default: a payload that has neither the stored field nor the live
    one is refused by the schema instead of answering "0.00" to a question nobody asked.
    """

    post_close_cash: str


class SessionReportData(BaseModel):
    session: CashSessionData
    summary: SessionReportSummaryData
    audit_seal: SessionSealData | None
    post_close: PostCloseRefundsData


class CashSessionOut(BaseModel):
    success: Literal[True]
    data: CashSessionData


class CurrentSessionOut(BaseModel):
    success: Literal[True]
    data: CurrentSessionData


class MovementRecordedOut(BaseModel):
    success: Literal[True]
    data: MovementRecordedData


class MovementsOut(BaseModel):
    success: Literal[True]
    data: MovementsData


class SessionsOut(BaseModel):
    success: Literal[True]
    data: list[CashSessionRowData]


class SessionReportOut(BaseModel):
    success: Literal[True]
    data: SessionReportData


class ZReportOut(BaseModel):
    """One route, two shapes, chosen by `till_id`.

    A branch-wide Z and a single counter's Z are genuinely different documents (one
    lists sessions with names, the other carries the drawer equation and the
    unattributed remainder), so the union is declared rather than flattened into one
    model with every field optional - which would describe neither.
    """

    success: Literal[True]
    data: DayReportData | TillDayReportData


class OpenIn(BaseModel):
    branch_id: uuid.UUID
    opening_float: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1000000"))


class CloseIn(BaseModel):
    counted_cash: Decimal = Field(ge=0, le=Decimal("100000000"))
    notes: str | None = Field(default=None, max_length=500)
    # F-05 for the close: a retry after a lost response must answer the frozen figures rather
    # than 409 SESSION_NOT_OPEN, which is also what a manager closing underneath you answers.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


@router.post("/sessions/open", response_model=CashSessionOut)
async def open_session(
    body: OpenIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _open,
) -> dict[str, object]:
    """Open the cashier's drawer session (one open session per cashier/branch)."""
    enforce_csrf(request)
    # F-06: bind the drawer to the counter it is physically on. The till is
    # resolved from the request's own address (the gateway vouches for it), never
    # from the body — a client cannot claim to be another counter.
    till = await till_service.get_by_address(session, client_address(request))
    row = await svc.open_session(
        session,
        actor=actor,
        branch_id=body.branch_id,
        opening_float=body.opening_float,
        till_id=till.id if till is not None else None,
    )
    return success_envelope(_session_json(row))


@router.get("/sessions/current", response_model=CurrentSessionOut)
async def current_session(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _open,
) -> dict[str, object]:
    """The caller's open session in this branch (+ live drawer summary), or null."""
    row = await svc.get_open_session(session, branch_id=branch_id, cashier_id=actor.id)
    if row is None:
        return success_envelope({"session": None, "summary": None})
    return success_envelope(
        {"session": _session_json(row), "summary": await svc.session_summary(session, row)}
    )


class MovementIn(BaseModel):
    direction: str = Field(pattern="^(in|out)$")
    amount: Decimal = Field(gt=0, le=Decimal("1000000"))
    reason_code: str = Field(min_length=1, max_length=30)
    note: str | None = Field(default=None, max_length=300)
    # F-05: a pay-out retried after a timeout must not leave the drawer twice.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


def _movement_json(m: CashMovement) -> dict[str, object]:
    return {
        "id": str(m.id),
        "direction": m.direction,
        "amount": str(abs(m.amount)),
        "reason_code": m.reason_code,
        "note": m.note,
        "created_at": m.created_at.isoformat(),
        "created_by": str(m.created_by) if m.created_by else None,
    }


async def _own_or_manager(session: AsyncSession, actor: User, row: CashSession) -> None:
    """The drawer's own cashier, or someone who may close drawers (manager/owner)."""
    if row.cashier_id == actor.id:
        return
    if await user_has_permission(session, actor, "cashier.close_session"):
        return
    raise ApiError(ErrorCode.PERMISSION_DENIED, 403)


async def _own_or_viewer(session: AsyncSession, actor: User, row: CashSession) -> None:
    """The drawer's own cashier, or someone allowed to see the branch's cash (5.15/5.16).

    THE DECISION (plan 5.15, 2026-12-30): a cashier sees their own count and nothing else - not
    another cashier's count and not the pharmacy's total. The count belongs to the person who
    counted it, and showing it to a colleague makes that colleague a witness to mistakes that are
    not theirs.

    Ownership is therefore a permission of its own here, and `cashier.view_cash` is what grants
    everything wider. Before this, the report route asked only for `cashier.view_cash` - which the
    cashier role does NOT hold (packages/db/seeds/rbac_seed.sql:162-174) - so the one person the
    drawer belongs to could not read it at all, while anyone holding the wider permission could read
    every drawer in the branch.
    """
    if row.cashier_id == actor.id:
        return
    if await user_has_permission(session, actor, "cashier.view_cash"):
        return
    raise ApiError(ErrorCode.PERMISSION_DENIED, 403)


async def _require_session_reader(
    session_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
) -> None:
    """`_own_or_viewer` AS A ROUTE DEPENDENCY, SO THE GUARD IS VISIBLE TO THE INVENTORY.

    The rule it enforces is unchanged and stays in `_own_or_viewer`: the drawer's own cashier, or
    someone holding `cashier.view_cash`. What changes is WHERE it runs. Called from inside the
    handler, it is invisible to tests/test_route_guard_inventory.py, whose whole job is to fail
    route that nobody guarded - so the report route read as ungated and the inventory went red on a
    route that was guarded all along. The alternatives were both worse: `cashier.view_cash` as the
    route dependency locks the drawer's own cashier out of their own count (the role does not
    hold it, rbac_seed.sql:162-174), and an UNGATED_BY_DESIGN entry would hide the guard from the
    next reader as well.

    The inventory recognises this function BY EXACT NAME (RECOGNISED_DEPENDENCY_GUARDS), not by
    a substring, so a function that merely sounds like a guard does not count as one.
    """
    row = await svc.get_session(session, session_id)
    await _own_or_viewer(session, actor, row)


@router.post("/sessions/{session_id}/movements", response_model=MovementRecordedOut)
async def record_movement(
    session_id: uuid.UUID,
    body: MovementIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _move,
) -> dict[str, object]:
    """Pay cash into / out of an open drawer (reason required; audited)."""
    enforce_csrf(request)
    idem_key = idempotency.normalize_key(
        body_key=body.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    row = await svc.get_session(session, session_id)
    await _own_or_manager(session, actor, row)
    mv = await svc.record_movement(
        session,
        actor=actor,
        idempotency_key=idem_key,
        cash_session=row,
        direction=body.direction,
        amount=body.amount,
        reason_code=body.reason_code,
        note=body.note,
    )
    return success_envelope(
        {"movement": _movement_json(mv), "summary": await svc.session_summary(session, row)}
    )


@router.get("/sessions/{session_id}/movements", response_model=MovementsOut)
async def list_movements(
    session_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _move,
) -> dict[str, object]:
    row = await svc.get_session(session, session_id)
    await _own_or_manager(session, actor, row)
    items = await svc.list_movements(session, row)
    return success_envelope({"items": [_movement_json(m) for m in items]})


@router.post("/sessions/{session_id}/close", response_model=CashSessionOut)
async def close_session(
    session_id: uuid.UUID,
    body: CloseIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
) -> dict[str, object]:
    """Close a drawer with the physical count — freezes the Z numbers + audits.

    A manager may close any drawer in their branch (cashier.close_session); a cashier may close
    their own, because a night shift with one person on it has nobody else to count the drawer.
    """
    enforce_csrf(request)
    row = await svc.get_session(session, session_id)
    if row.cashier_id != actor.id and not await user_has_permission(
        session, actor, _close_permission
    ):
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
    key = idempotency.read_key(
        body_key=body.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    row = await svc.close_session(
        session,
        actor=actor,
        cash_session=row,
        counted_cash=body.counted_cash,
        notes=body.notes,
        idempotency_key=key,
    )
    # THE CLOSER IS THE ACTOR, so the name needs no query: this is the one read where the person
    # asking is the person who closed the drawer.
    return success_envelope(_session_json(row, actor.full_name or actor.username))


@router.get("/sessions", response_model=SessionsOut)
async def list_sessions(
    branch_id: uuid.UUID = Query(),
    day: dt.date | None = Query(default=None),
    status: str | None = Query(default=None, pattern="^(open|closed)$"),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(
        await svc.list_sessions(session, branch_id=branch_id, day=day, status=status)
    )


def _report_summary(row, live: Mapping[str, object]) -> dict[str, object]:
    """The Z's summary: the stored sheet when there is one, plus what moved after it.

    Both paths print a frozen `expected_cash` beside a live `post_close_cash`; they differ only in
    WHICH figures are frozen. A closed session with a stored document reports the document it
    printed (counts, totals, the expected it was closed against); one closed before that column
    existed falls back to the live summary with the frozen expected, which is what `_frozen_summary`
    has always done.
    """
    if row.z_document:
        expected, post_close = svc.reported_expected(row, live)
        summary = dict(row.z_document)
        summary.setdefault("expected_cash", str(expected))
        summary["post_close_cash"] = str(post_close)
        return summary
    return _frozen_summary(row, live)


def _frozen_summary(row, summary: Mapping[str, object]) -> dict[str, object]:
    """A closed drawer reports the expected it was closed against, plus what moved after.

    `session_summary` is live by design (it is the drawer's running truth), so printing it beside
    `cash_sessions.discrepancy` - frozen at close - gives three figures that stop adding up as soon
    as a cash refund lands on the closed session.
    """
    expected, post_close = svc.reported_expected(row, summary)
    return {**summary, "expected_cash": str(expected), "post_close_cash": str(post_close)}


@router.get("/sessions/{session_id}/report", response_model=SessionReportOut)
async def session_report(
    session_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(_require_session_reader),
) -> dict[str, object]:
    """Z snapshot for one session: frozen numbers once closed, live while open.

    Readable by the drawer's own cashier (their count) and by anyone holding `cashier.view_cash`
    (the branch's cash). Not by a colleague: see `_own_or_viewer`.
    """
    # THE GUARD ALREADY RAN, as a dependency: see `_require_session_reader`. The row is read again
    # because the dependency's copy is not passed to a handler - one primary-key lookup, and the
    # alternative is a handler that takes a row it must not be able to see without the check.
    row = await svc.get_session(session, session_id)
    closer = (await svc.closed_by_display(session, {row.closed_by})).get(row.closed_by)
    live_summary = await svc.session_summary(session, row)
    return success_envelope(
        {
            "session": _session_json(row, closer),
            # THE STORED SHEET WINS (20261229001400), AND THE MOVEMENT SINCE IT IS STILL SAID
            # (30 Dec 2026). The stored document was computed AT the close, so it carries no
            # `post_close_cash` at all - serving it as-is let `DrawerSummaryData` fill that field
            # with its "0.00" default, and the screen's "the drawer should hold X, less what moved
            # after the count" line printed the signed figure as though a refund taken out of this
            # drawer afterwards had never happened. The sheet stays the sheet: its counts, totals
            # and expected are the ones that were signed. The single figure that is ABOUT the time
            # after it is computed live, which is the same rule `_frozen_summary` applies when
            # there is no stored document to serve.
            "summary": _report_summary(row, live_summary),
            # Cash that left this drawer after it was counted, with the moment this report was
            # produced - the frozen figures stay frozen and the movement is visible beside them.
            "post_close": await svc.post_close_refunds(session, row, closer),
            # F-03: the audit seal taken when this drawer closed. It prints on the
            # Z report, so the ledger's length at close exists on paper.
            "audit_seal": await audit_service.session_seal(session, row.id),
        }
    )


@router.get("/z-report", response_model=ZReportOut)
async def z_report(
    branch_id: uuid.UUID = Query(),
    day: dt.date | None = Query(default=None),
    till_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """End-of-day totals for the branch (defaults to the local today)."""
    report_day = day or pharmacy_today()
    if till_id is not None:
        # F-06: one counter's Z. Two tills open at the same time keep separate
        # reports because each is built from that till's own sessions.
        return success_envelope(
            await svc.till_day_report(session, branch_id=branch_id, till_id=till_id, day=report_day)
        )
    return success_envelope(await svc.day_report(session, branch_id=branch_id, day=report_day))
