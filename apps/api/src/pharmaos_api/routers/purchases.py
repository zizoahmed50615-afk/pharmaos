"""Purchasing endpoints: supplier management (P2-M1) + purchase orders (P2-M2).
 Permission tiers (CLAUDE.md matrix):
  view              = purchases.view    (super_admin, branch_manager, pharmacist)
  create/edit/submit/cancel = purchases.create (super_admin, branch_manager)
  approve           = purchases.approve (super_admin, branch_manager)
  receive (goods-in)= purchases.receive (super_admin, branch_manager, pharmacist)
Mutations enforce CSRF; lists are paginated (<=100).
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import request_scope
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.routers.inventory import hide_cost_fields
from pharmaos_api.security.client_identity import client_address
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import idempotency, till_service
from pharmaos_api.services import purchase_return_service as prsvc
from pharmaos_api.services import purchase_service as posvc
from pharmaos_api.services import purchasing_engine as eng
from pharmaos_api.services import supplier_service as svc
from pharmaos_api.services.financial_redaction import can_see_financial, redact_fields
from pharmaos_api.timeutil import pharmacy_today

router = APIRouter(prefix="/api/v1", tags=["purchases"])

_view = Depends(require_permission("purchases.view"))
_manage = Depends(require_permission("purchases.create"))
_approve = Depends(require_permission("purchases.approve"))
_receive = Depends(require_permission("purchases.receive"))

# Decision D53: an order line carries unit_cost and line_total, and goods-in
# writes each batch's purchase price from it. Receiving stays open to whoever
# holds purchases.receive today (goods-in at the door is an operation, and the
# cost was chosen on the order by a manager), so the RULE is applied to the
# delivered payload instead: a caller without the financial permission gets the
# order back with its cost fields blanked.
# The money on a delivery document (20261226000100). A caller without the financial permission
# gets the receipt - its number, its note, its day, who signed, what was accepted and what was
# refused - with the money blanked, exactly as an order line is delivered (D53).
_RECEIPT_COST_FIELDS = (
    "unit_cost",
    "gross_amount",
    "discount_amount",
    "freight_amount",
    "payable_amount",
    "cost_per_smallest_unit",
)

_PO_COST_FIELDS = (
    "unit_cost",
    "line_total",
    "subtotal",
    "tax_amount",
    "total",
    # What is billed and what is still owed on the order is money in the same
    # sense as the total: a caller who may not see cost may not see the debt
    # either, so the whole settlement block is blanked with the rest.
    "settlement",
    # What was taken off the line and what it cost to deliver it (20261225000100):
    # together with the unit cost they are the arithmetic behind the payable, so
    # they are cost figures and not stock facts.
    "discount_amount",
    "freight_amount",
)

_MAX = Decimal("1000000")


# ------------------------------ suppliers (P2-M1) ------------------------------


class SupplierCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    contact_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    tax_registration_no: str | None = Field(default=None, max_length=50)
    payment_terms: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)


class SupplierUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    contact_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    tax_registration_no: str | None = Field(default=None, max_length=50)
    payment_terms: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)


class SupplierData(BaseModel):
    """A distributor. `payment_terms` is free text ("30 يوم"), which is why nothing in
    the product computes an overdue date from it.
    """

    id: str
    name: str
    contact_name: str | None
    phone: str | None
    email: str | None
    address: str | None
    tax_registration_no: str | None
    payment_terms: str | None
    notes: str | None
    is_active: bool


class SupplierBalanceData(BaseModel):
    """What is owed to a supplier, and how many payments were ever recorded.

    `payments_recorded` is part of the answer because while it is zero the balance is a
    running total of everything ever bought, not what is currently owed.
    """

    supplier_id: str
    balance: str
    payments_recorded: int


class SupplierPaymentRecordedData(BaseModel):
    supplier_id: str
    balance: str
    #: Which ledger row this payment is, and - when it was cash - which drawer it left. Both are
    #: returned so the caller can prove the two halves exist instead of trusting that they do.
    #:
    #: NULL WHEN THE PAYMENT WAS A CHEQUE (20261229001500): a cheque in hand writes no ledger row,
    #: so there is no row to name and the balance it returns is deliberately the unchanged one. The
    #: cheque's own id and state are what the caller proves instead. Typed nullable rather than
    #: defaulted, because a caller that receives null must be able to see that it is null - the
    #: response model dropped this key's null and FastAPI refused the whole response before.
    ledger_entry_id: str | None
    cash_session_id: str | None
    movement_id: str | None
    cheque_id: str | None = None
    cheque_status: str | None = None


class SettlementData(BaseModel):
    """What the supplier ledger billed on an order, and how much of it is paid.

    `state` distinguishes an order nobody has billed yet (`uninvoiced`, nothing owed)
    from one that is unpaid, which is a different fact and must not print as one.
    """

    state: str
    invoiced: str
    settled: str
    outstanding: str


class PurchaseItemData(BaseModel):
    """One order line, named for the receiving screen so it needs no follow-up call.

    The money fields are nullable on purpose: a caller without the financial permission
    receives the same row with cost, line total and settlement nulled (decision D53),
    so null here means "not shown to you", never zero. `bonus_quantity` is a quantity and
    is always shown, like `qty_received`: what it reveals about the terms is nothing
    without the cost beside it, and the cost is the field that is hidden.
    """

    id: str
    medication_id: str
    packaging_id: str
    qty_ordered: str
    qty_received: str
    unit_cost: str | None
    line_total: str | None
    bonus_quantity: str
    discount_amount: str | None
    freight_amount: str | None
    packaging_name_ar: str | None
    packaging_level: int | None
    medication_name_ar: str | None
    medication_name: str | None


class PurchaseOrderRowData(BaseModel):
    """An order as a list shows it: the header and its settlement, without the lines."""

    id: str
    branch_id: str
    supplier_id: str
    po_number: str
    status: str
    order_date: str
    expected_date: str | None
    currency_code: str
    subtotal: str | None
    tax_amount: str | None
    total: str | None
    notes: str | None
    approved_by: str | None
    approved_at: str | None
    created_at: str
    settlement: SettlementData | None


class PurchaseOrderData(PurchaseOrderRowData):
    """One order with its lines.

    `settlement` is inherited as a REQUIRED field: every order response carries the
    block, including a freshly created one (which reads `uninvoiced`). It is nullable
    because a caller without the financial permission receives it nulled - null means
    "not shown to you", and a missing key is now impossible.
    """

    items: list[PurchaseItemData]


class SupplierOut(BaseModel):
    success: Literal[True]
    data: SupplierData


class SuppliersOut(BaseModel):
    success: Literal[True]
    data: list[SupplierData]
    meta: dict[str, int]


class SupplierBalanceOut(BaseModel):
    success: Literal[True]
    data: SupplierBalanceData


class SupplierPaymentRecordedOut(BaseModel):
    success: Literal[True]
    data: SupplierPaymentRecordedData


class PurchaseReceiptLineData(BaseModel):
    """One purchase line as one delivery delivered it.

    The money fields are nullable for the same reason an order line's are (D53): a caller without
    the financial permission receives the row with the money nulled, so null means "not shown to
    you" and never zero. The quantities and the refusal are always shown - a refusal is a fact
    about the delivery, not a figure.
    """

    id: str
    purchase_item_id: str
    accepted_quantity: str
    bonus_quantity: str
    refused_quantity: str
    refusal_reason: str | None
    unit_cost: str | None
    pack_factor: str | None
    gross_amount: str | None
    discount_amount: str | None
    freight_amount: str | None
    payable_amount: str | None
    cost_per_smallest_unit: str | None
    batch_id: str | None
    is_backfilled: bool


class PurchaseReceiptData(BaseModel):
    """A delivery as a document: its number, its note, its day, who received it, its lines."""

    id: str
    purchase_order_id: str
    branch_id: str
    supplier_id: str | None
    receipt_number: str
    delivery_note_ref: str | None
    received_on: str
    received_by: str | None
    note: str | None
    is_backfilled: bool
    payable_amount: str | None
    lines: list[PurchaseReceiptLineData]


class PurchaseReceiptsData(BaseModel):
    purchase_order_id: str
    receipts: list[PurchaseReceiptData]


class PurchaseOrderReceivedData(PurchaseOrderData):
    """The order as it now stands, plus the delivery document this goods-in wrote.

    `receipt` is required here and absent on the plain order responses: the receive endpoint always
    writes one, so a null would be a lie about the endpoint rather than a fact about the delivery.
    """

    receipt: PurchaseReceiptData


class PurchaseOrderOut(BaseModel):
    success: Literal[True]
    data: PurchaseOrderData


class PurchaseOrderReceivedOut(BaseModel):
    success: Literal[True]
    data: PurchaseOrderReceivedData


class PurchaseReceiptsOut(BaseModel):
    success: Literal[True]
    data: PurchaseReceiptsData


class PurchaseOrdersOut(BaseModel):
    success: Literal[True]
    data: list[PurchaseOrderRowData]
    meta: dict[str, int]


@router.get("/purchases/suppliers", response_model=SuppliersOut)
async def list_suppliers(
    search: str | None = Query(default=None, max_length=120),
    active_only: bool = Query(default=False),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=svc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    rows, total = await svc.list_suppliers(
        session, search=search, active_only=active_only, skip=skip, limit=limit
    )
    return success_envelope(
        rows, meta={"page": skip // limit + 1, "total": total, "per_page": limit}
    )


@router.get("/purchases/suppliers/{supplier_id}", response_model=SupplierOut)
async def get_supplier(
    supplier_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    return success_envelope(svc.to_dict(await svc.get_supplier(session, supplier_id)))


@router.post("/purchases/suppliers", response_model=SupplierOut)
async def create_supplier(
    body: SupplierCreateIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    enforce_csrf(request)
    supplier = await svc.create_supplier(
        session, actor=actor, **body.model_dump(exclude_unset=True)
    )
    return success_envelope(svc.to_dict(supplier))


class SupplierPaymentIn(BaseModel):
    amount: Decimal = Field(gt=0)
    method: str = Field(pattern="^(cash|bank|cheque)$")
    branch_id: uuid.UUID
    note: str = Field(default="", max_length=200)
    reference: str = Field(default="", max_length=60)
    #: A retry key, in the body for a caller that does not send headers. The header wins nowhere -
    #: idempotency.read_key takes the body first - and a request with neither is still accepted here
    #: because the desktop client and the tests predate the key; a request WITH one is answered from
    #: the row it already wrote (20261227000400).
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


class SupplierStatementOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


@router.get("/purchases/suppliers/{supplier_id}/statement", response_model=SupplierStatementOut)
async def get_supplier_statement(
    supplier_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """The distributor's statement: every entry, in order, with the balance after each one.

    5.10. The balance endpoint answers one number; this answers the page the owner lays beside the
    distributor's own statement - and since each row now carries the distributor's invoice number,
    its date and the agreed due date, the two can be compared line by line rather than by total.
    """
    from pharmaos_api.services import supplier_service

    return success_envelope(
        await supplier_service.statement(
            session, supplier_id=supplier_id, date_from=date_from, date_to=date_to
        )
    )


@router.get("/purchases/suppliers/{supplier_id}/balance", response_model=SupplierBalanceOut)
async def get_supplier_balance(
    supplier_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """What we owe this distributor, and whether anything has ever been paid.

    payments_recorded is part of the answer on purpose: while nothing in the
    product writes a supplier payment, the balance is a running total of
    everything ever bought, and presenting that as what is currently owed would
    be a plausible-looking number nobody investigates.
    """
    from sqlalchemy import text

    row = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) AS balance,"
                " COUNT(*) FILTER (WHERE entry_type = 'supplier_payment') AS payments"
                " FROM supplier_ledger_entries"
                " WHERE supplier_id = :s AND NOT is_deleted"
            ).bindparams(s=supplier_id)
        )
    ).one()
    return success_envelope(
        {
            "supplier_id": str(supplier_id),
            "balance": str(row[0]),
            "payments_recorded": int(row[1]),
        }
    )


@router.post(
    "/purchases/suppliers/{supplier_id}/payments", response_model=SupplierPaymentRecordedOut
)
async def record_supplier_payment(
    supplier_id: uuid.UUID,
    body: SupplierPaymentIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
    __: None = Depends(require_permission("cashier.cash_movement")),
) -> dict[str, object]:
    """Record money paid to a distributor: the negative entry that makes the
    balance fall. Without it the supplier ledger only ever grows.

    A CASH PAYMENT ALSO LEAVES THE DRAWER, so it needs both permissions: it writes the ledger row
    (purchases.create) and a cash movement (cashier.cash_movement). Every role that holds the first
    also holds the second today, so this removes nothing from anyone who could already do it - it
    only stops a role customised to take cash out of a drawer without the drawer permission from
    doing it through the supplier screen instead.

    The till is resolved from the client's address, not from the body, for the reason the sale
    resolves it that way: it decides WHICH drawer the notes came out of.
    """
    enforce_csrf(request)
    till = await till_service.get_by_address(session, client_address(request))
    # THE KEY THE CLIENT HAS BEEN SENDING SINCE e0e1f568, finally read. read_key rather than
    # normalize_key on purpose: normalize_key REFUSES a request that carries no key, and this route
    # has callers that send none today (the desktop payment form among them). Refusing them would
    # turn a fix for a double-click into an outage, so the key is honoured when it is there and the
    # absence of one is the old behaviour rather than a new 400. Requiring it is a separate decision
    # about every caller, not something to smuggle in with this fix.
    idem_key = idempotency.read_key(
        body_key=body.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    paid = await svc.pay_supplier(
        session,
        actor=actor,
        branch_id=body.branch_id,
        supplier_id=supplier_id,
        amount=body.amount,
        method=body.method,
        note=body.note,
        reference=body.reference,
        till_id=till.id if till is not None else None,
        idempotency_key=idem_key,
    )
    await session.flush()
    return success_envelope(paid)


class ChequeActionOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


class ChequeBounceIn(BaseModel):
    reason: str = Field(default="", max_length=200)


class SupplierPaymentReversalIn(BaseModel):
    #: Why the money came back. Required, and it is stored on the reversal row rather than in a
    #: note: an unexplained reversal is the entry a reviewer asks about, and a reason in free text
    #: is a reason nobody can query.
    reason: str = Field(min_length=3, max_length=200)


class SupplierPaymentReversalOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


@router.post(
    "/purchases/suppliers/{supplier_id}/payments/{payment_entry_id}/reverse",
    response_model=SupplierPaymentReversalOut,
)
async def reverse_supplier_payment(
    supplier_id: uuid.UUID,
    payment_entry_id: uuid.UUID,
    body: SupplierPaymentReversalIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = Depends(require_permission("purchases.reverse_payment")),
    __: None = Depends(require_permission("cashier.cash_movement")),
) -> dict[str, object]:
    """Undo a supplier payment by writing its reversal, never by deleting it.

    TWO PERMISSIONS, for the reason the payment route carries two: reversing a CASH payment puts
    money back into a drawer, so a role that may reverse but may not touch the drawer must not be
    able to move cash sideways through this route. A bank or cheque reversal touches no drawer and
    still needs both, because the route cannot know which it is before it reads the row.

    THE PARAMETER IS `payment_entry_id`, NOT `entry_id`: `entry_id` already belongs to the audit
    chain in branch_access.ENTITY_PATH_PARAMS, and a name reused across routers would make the
    branch guard check the wrong table - the exact bug that map exists to prevent.
    """
    enforce_csrf(request)
    return success_envelope(
        await svc.reverse_payment(
            session,
            actor=actor,
            supplier_id=supplier_id,
            entry_id=payment_entry_id,
            reason=body.reason,
        )
    )


@router.post("/purchases/cheques/{cheque_id}/clear", response_model=ChequeActionOut)
async def clear_supplier_cheque(
    cheque_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    """The bank paid the cheque: the payment row is written now and the payable falls now.

    Part 5, row 5.10 (20261229001500). No drawer is touched - a cheque is not cash in the till - so
    this asks for the purchases permission and not the cash-movement one; asking for the drawer
    permission here would be a key for a door that is not in this room.
    """
    enforce_csrf(request)
    from pharmaos_api.services import supplier_service

    return success_envelope(
        await supplier_service.clear_cheque(session, actor=actor, cheque_id=cheque_id)
    )


@router.post("/purchases/cheques/{cheque_id}/bounce", response_model=ChequeActionOut)
async def bounce_supplier_cheque(
    cheque_id: uuid.UUID,
    body: ChequeBounceIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    """The bank sent the cheque back. Nothing is erased: an uncleared cheque simply leaves the
    under-collection list, and a cleared one gets a reversing row beside the payment it reverses.
    """
    enforce_csrf(request)
    from pharmaos_api.services import supplier_service

    return success_envelope(
        await supplier_service.bounce_cheque(
            session, actor=actor, cheque_id=cheque_id, reason=body.reason
        )
    )


class SupplierCashWithoutADrawerOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


@router.get(
    "/purchases/supplier-payments/without-a-drawer",
    response_model=SupplierCashWithoutADrawerOut,
)
async def supplier_payments_without_a_drawer(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """Cash paid to distributors that no drawer ever saw, recorded before 20261225000400.

    READ-ONLY, AND DELIBERATELY NOT A BACKFILL. Those payments belong to shifts that are closed,
    and a close is a record: the session that held the money is not derivable from the ledger row
    (a branch can open several sessions in a day), and a movement cannot be posted to a closed
    drawer at all. So this names the gap - count, total, the days it spans and the rows - instead
    of writing history that would silently rewrite what a shift's frozen figures were built from.
    Zero rows is the answer that says the pharmacy's cash payments all went through a drawer.
    """
    return success_envelope(await svc.cash_payments_without_a_drawer(session, branch_id=branch_id))


@router.patch("/purchases/suppliers/{supplier_id}", response_model=SupplierOut)
async def update_supplier(
    supplier_id: uuid.UUID,
    body: SupplierUpdateIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    enforce_csrf(request)
    supplier = await svc.get_supplier(session, supplier_id)
    supplier = await svc.update_supplier(
        session, actor=actor, supplier=supplier, changes=body.model_dump(exclude_unset=True)
    )
    return success_envelope(svc.to_dict(supplier))


# ------------------------------ purchase orders (P2-M2) ------------------------------


class PurchaseLineIn(BaseModel):
    medication_id: uuid.UUID
    packaging_id: uuid.UUID
    qty_ordered: Decimal = Field(gt=0, le=_MAX)
    # 4 dp (cost of one smallest unit); more precision is REJECTED, never rounded.
    unit_cost: Decimal = Field(ge=0, le=_MAX, decimal_places=4)


class PurchaseOrderCreateIn(BaseModel):
    branch_id: uuid.UUID
    supplier_id: uuid.UUID
    expected_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    #: The tax the distributor's invoice carries, typed in at entry (plan ٣.٨ / ٥.٧). It is
    #: RECORDED and shown, never derived: whether it is recoverable is the pharmacy's own tax
    #: position, and a product that assumed either answer would be filing on its behalf.
    #: Omitted means zero, which is what an order with no invoice yet honestly carries.
    tax_amount: Decimal = Field(
        default=Decimal("0.00"), ge=0, le=Decimal("99999999.99"), decimal_places=2
    )
    lines: list[PurchaseLineIn] = Field(min_length=1)


class ReceiptLineIn(BaseModel):
    """One line of a goods-in.

    `quantity` is what was ACCEPTED: the units that go on the shelf and that the pharmacy pays
    for. `refused_quantity` is what the driver took back, with `refusal_reason` saying why
    (20261226000100). A line may be entirely refused - quantity 0 with a refused quantity and a
    reason is a delivery that happened and brought nothing, which is a fact worth recording.
    """

    purchase_item_id: uuid.UUID
    batch_number: str = Field(min_length=1, max_length=50)
    expiry_date: date
    quantity: Decimal = Field(ge=0, le=_MAX, decimal_places=3)
    # P2-M3: 2D-scanned pack serials + their GTIN (both optional).
    gtin: str | None = Field(default=None, max_length=14)
    serials: list[str] = Field(default_factory=list, max_length=1000)
    # The public price printed on the supplier's invoice for this line, when the
    # operator read one off it. Optional: evidence, never a guess.
    public_price: Decimal | None = Field(default=None, ge=0, le=_MAX, decimal_places=2)
    # What the delivery actually contained beyond the units being paid for
    # (20261225000100), all optional and all at this line's own packaging level. The bonus
    # is free stock and does not touch the payable; the discount is money off and the
    # freight money on. A line carries its discount as an amount OR a percent - the service
    # refuses both at once rather than picking one.
    bonus_quantity: Decimal = Field(default=Decimal("0"), ge=0, le=_MAX, decimal_places=3)
    discount_amount: Decimal | None = Field(default=None, ge=0, le=_MAX, decimal_places=2)
    discount_percent: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    freight_amount: Decimal = Field(default=Decimal("0"), ge=0, le=_MAX, decimal_places=2)
    # What the driver refused, at this line's packaging level, and the reason he gave. A refusal is
    # a fact about the delivery: it is not stock, it is not owed, and it does not touch qty_ordered
    # (the pharmacy still wants those units).
    refused_quantity: Decimal = Field(default=Decimal("0"), ge=0, le=_MAX, decimal_places=3)
    refusal_reason: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _records_what_arrived(self) -> "ReceiptLineIn":
        """A line says what arrived: accepted units, refused units, or both.

        The same rule the service and the database hold (chk_receipt_line_records_something), and
        it is here so the shape of a request is refused before it reaches either. A line that
        accepted nothing and refused nothing is a row about nothing.
        """
        if self.quantity == 0 and self.refused_quantity == 0:
            raise ValueError(
                "a receipt line records what arrived: send the accepted units, the refused units "
                "with the reason, or both"
            )
        return self


class ReceiveIn(BaseModel):
    receipts: list[ReceiptLineIn] = Field(min_length=1)
    # Goods-in idempotency: send the same key when retrying a receipt (or from
    # both edges of a double-click) and the second request answers with the PO as
    # it stands instead of receiving the goods again.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)
    # The delivery's own facts (20261226000100). `delivery_note_ref` is the reference printed on
    # the driver's paper - what a pharmacist reads back when the statement disagrees - and
    # `received_on` is the pharmacy's day the goods arrived. Omitted, the server takes the
    # pharmacy's today; sent, it may be an earlier day (goods that arrived last night and are being
    # entered this morning) and is refused when it has not happened yet.
    delivery_note_ref: str | None = Field(default=None, max_length=60)
    received_on: date | None = None
    # THE DISTRIBUTOR'S OWN INVOICE (20261229001100). The driver's paper carries the delivery note
    # AND the distributor's invoice, and the statement that arrives at the end of the month quotes
    # the invoice number, not the delivery note. Recorded on the ledger row the delivery creates, so
    # the statement can be matched to the debt it settles.
    supplier_invoice_number: str | None = Field(default=None, max_length=60)
    supplier_invoice_date: date | None = None


async def _order_response(
    session: AsyncSession, po_id: uuid.UUID, *, actor: User | None = None
) -> dict[str, Any]:
    """One order as the caller may see it (decision D53 blanks the money fields
    for a caller without the financial permission).

    dict[str, Any] RATHER THAN dict[str, object], BECAUSE THE BODY IS AN ENVELOPE. The caller writes
    into
    it - `order["data"]["receipt"] = ...` after a goods-in - and with `object` as the value type
    that write
    is an indexed assignment on an object, which mypy reports as an index error. The value really is
    a
    nested envelope (success_envelope's own return type), and the write is the route adding the one
    fact
    the goods-in produced. Narrowing the parameter instead would have been a cast that says nothing.
    """
    po = await posvc.get_purchase_order(session, po_id)
    body = await posvc.to_dict(session, po, await posvc.get_items(session, po_id))
    await posvc.attach_settlement(session, [body])
    if actor is None:
        return success_envelope(body)
    return success_envelope(
        hide_cost_fields(
            body,
            can_fin=await can_see_financial(session, actor),
            extra_fields=_PO_COST_FIELDS,
        )
    )


@router.get("/purchases/orders", response_model=PurchaseOrdersOut)
async def list_orders(
    branch_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=20),
    supplier_id: uuid.UUID | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=posvc.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    rows, total = await posvc.list_purchase_orders(
        session,
        branch_id=branch_id,
        status=status,
        supplier_id=supplier_id,
        skip=skip,
        limit=limit,
        allowed_branch_ids=scope,
    )
    # What is still owed on each order is read from the supplier ledger for the
    # page's orders only: a list of a hundred orders must not turn into a hundred
    # queries, and the allocation needs the supplier's whole ledger anyway.
    await posvc.attach_settlement(session, rows)
    return success_envelope(
        hide_cost_fields(
            rows,
            can_fin=await can_see_financial(session, actor),
            extra_fields=_PO_COST_FIELDS,
        ),
        meta={"page": skip // limit + 1, "total": total, "per_page": limit},
    )


@router.get("/purchases/orders/{po_id}", response_model=PurchaseOrderOut)
async def get_order(
    po_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    return await _order_response(session, po_id, actor=actor)


@router.post("/purchases/orders", response_model=PurchaseOrderOut)
async def create_order(
    body: PurchaseOrderCreateIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    enforce_csrf(request)
    po, items = await posvc.create_purchase_order(
        session,
        actor=actor,
        branch_id=body.branch_id,
        supplier_id=body.supplier_id,
        expected_date=body.expected_date,
        notes=body.notes,
        tax_amount=body.tax_amount,
        lines=[
            posvc.PurchaseLineIn(
                medication_id=line.medication_id,
                packaging_id=line.packaging_id,
                qty_ordered=line.qty_ordered,
                unit_cost=line.unit_cost,
            )
            for line in body.lines
        ],
    )
    # The settlement block belongs on an order whatever created it. This route used to
    # return the order without it while every other order response carried it, so a
    # client had to handle a missing key on one endpoint and not on the others. The
    # order is freshly created and unbilled, so the block reads `uninvoiced` - which is
    # a fact about the order, not an absence of one.
    order = await posvc.to_dict(session, po, items)
    await posvc.attach_settlement(session, [order])
    return success_envelope(order)


@router.post("/purchases/orders/{po_id}/submit", response_model=PurchaseOrderOut)
async def submit_order(
    po_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    enforce_csrf(request)
    po = await posvc.get_purchase_order(session, po_id)
    await posvc.submit(session, actor=actor, po=po)
    return await _order_response(session, po_id)


@router.post("/purchases/orders/{po_id}/approve", response_model=PurchaseOrderOut)
async def approve_order(
    po_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _approve,
) -> dict[str, object]:
    enforce_csrf(request)
    po = await posvc.get_purchase_order(session, po_id)
    await posvc.approve(session, actor=actor, po=po)
    return await _order_response(session, po_id)


@router.post("/purchases/orders/{po_id}/cancel", response_model=PurchaseOrderOut)
async def cancel_order(
    po_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    enforce_csrf(request)
    po = await posvc.get_purchase_order(session, po_id)
    await posvc.cancel(session, actor=actor, po=po)
    return await _order_response(session, po_id)


@router.get("/purchases/orders/{po_id}/receipts", response_model=PurchaseReceiptsOut)
async def list_order_receipts(
    po_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Every delivery recorded against this order, with what was accepted and what was refused.

    The read a pharmacist opens when a distributor's statement disagrees. The order is checked
    first, so an unknown id is a 404 rather than an empty list that reads like "nothing arrived".
    """
    po = await posvc.get_purchase_order(session, po_id)
    receipts = await posvc.receipts_for_order(session, po.id)
    return success_envelope(
        hide_cost_fields(
            {"purchase_order_id": str(po.id), "receipts": receipts},
            can_fin=await can_see_financial(session, actor),
            extra_fields=_RECEIPT_COST_FIELDS,
        )
    )


@router.post("/purchases/orders/{po_id}/receive", response_model=PurchaseOrderReceivedOut)
async def receive_order(
    po_id: uuid.UUID,
    body: ReceiveIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _receive,
) -> dict[str, object]:
    enforce_csrf(request)
    # The retry key may arrive in the body field or the Idempotency-Key header, and
    # the body wins - the one rule every movement shares (services/idempotency.py).
    # read_key rather than normalize_key because a goods-in without a key is still a
    # valid request: the desktop receive screen sends none today, so requiring one
    # here would answer 400 to every goods-in from the app.
    idem_key = idempotency.read_key(
        body_key=body.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    po = await posvc.get_purchase_order(session, po_id)
    goods_in = await posvc.receive(
        session,
        actor=actor,
        po=po,
        receipts=[
            posvc.ReceiptLineIn(
                purchase_item_id=line.purchase_item_id,
                batch_number=line.batch_number,
                expiry_date=line.expiry_date,
                quantity=line.quantity,
                gtin=line.gtin,
                serials=line.serials,
                public_price=line.public_price,
                bonus_quantity=line.bonus_quantity,
                discount_amount=line.discount_amount,
                discount_percent=line.discount_percent,
                freight_amount=line.freight_amount,
                refused_quantity=line.refused_quantity,
                refusal_reason=line.refusal_reason,
            )
            for line in body.receipts
        ],
        idempotency_key=idem_key,
        delivery_note_ref=body.delivery_note_ref,
        received_on=body.received_on,
        supplier_invoice_number=body.supplier_invoice_number,
        supplier_invoice_date=body.supplier_invoice_date,
    )
    # The order as the caller may see it, plus the delivery document this goods-in wrote. The
    # receipt is returned because its number is what a pharmacist writes on the driver's paper:
    # a goods-in that answers only with the order leaves the one fact a human uses unsaid.
    order = await _order_response(session, po_id, actor=actor)
    can_fin = await can_see_financial(session, actor)
    order["data"]["receipt"] = hide_cost_fields(
        goods_in.receipt, can_fin=can_fin, extra_fields=_RECEIPT_COST_FIELDS
    )
    return order


# --------------------------------------------------------------------------- #
# Purchase returns: stock back to the distributor, and the payable going down
# (20261218000300). A draft moves nothing; posting takes the units and the money
# in one transaction.
# --------------------------------------------------------------------------- #


class PurchaseReturnLineIn(BaseModel):
    batch_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    reason: str | None = Field(default=None, max_length=200)


class PurchaseReturnIn(BaseModel):
    branch_id: uuid.UUID
    supplier_id: uuid.UUID
    return_date: date
    reason: str | None = Field(default=None, max_length=500)
    purchase_order_id: uuid.UUID | None = None
    lines: list[PurchaseReturnLineIn] = Field(min_length=1, max_length=500)


class PurchaseReturnCancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class PurchaseReturnLineData(BaseModel):
    """One line of a return: the lot the units came from, how many, and what they cost.

    `amount` is the line's cost, not its selling price: a return reduces a payable, and
    a pharmacy does not get back what it would have charged a patient.
    """

    id: str
    medication_id: str
    batch_id: str
    quantity: str
    unit_cost: str | None
    amount: str | None


class PurchaseReturnData(BaseModel):
    """A return document, draft, posted or cancelled.

    `posted_at` and `cancel_reason` are null until the document reaches that state, and
    they are declared here rather than omitted because a screen reads them to decide
    whether to offer Post or Cancel at all.
    """

    id: str
    branch_id: str
    supplier_id: str
    purchase_order_id: str | None
    status: str
    return_date: str
    reason: str | None
    currency_code: str
    total_amount: str | None
    posted_at: str | None
    cancel_reason: str | None
    lines: list[PurchaseReturnLineData]


class PurchaseReturnRowData(BaseModel):
    """A return as the list shows it: the header, without the lines."""

    id: str
    supplier_id: str
    status: str
    return_date: str
    total_amount: str | None
    currency_code: str


class PurchaseReturnsData(BaseModel):
    """The list and its count, together so a screen cannot show a total from one set
    and rows from another."""

    count: int
    returns: list[PurchaseReturnRowData]


class PurchaseReturnOut(BaseModel):
    success: Literal[True]
    data: PurchaseReturnData


class PurchaseReturnsOut(BaseModel):
    success: Literal[True]
    data: PurchaseReturnsData


#: The cost fields on a return line. `amount` goes with `unit_cost` because it is the same
#: fact multiplied by a quantity the caller can read, so leaving it would hand the cost back
#: by division.
_RETURN_COST_FIELDS = ("unit_cost", "amount")

#: The document's own money figure, blanked for the same caller. It is not a separate
#: decision from the line cost: on a single-line return the total divided by the quantity
#: IS the unit cost, so keeping it would hand the number back by arithmetic.
_RETURN_DOCUMENT_COST_FIELDS = ("total_amount",)


def _redact_return_lines(body: dict[str, Any], *, can_fin: bool) -> dict[str, Any]:
    """Blank the line cost fields for a caller without the financial permission (D53).

    The document total goes with the lines, because on a single-line return it is the
    line cost multiplied by the quantity the caller can read - blanking the line and
    keeping the total would hand the cost back by division.
    """
    if can_fin:
        return body
    redacted = (
        redact_fields(body, fields=_RETURN_DOCUMENT_COST_FIELDS, can_see_financial=False) or body
    )
    lines = body.get("lines")
    if not isinstance(lines, list):
        return redacted
    redacted = dict(redacted)
    redacted["lines"] = [
        redact_fields(line, fields=_RETURN_COST_FIELDS, can_see_financial=False) for line in lines
    ]
    return redacted


async def _return_response(
    session: AsyncSession, purchase_return_id: uuid.UUID, *, actor: User
) -> dict[str, object]:
    """One return as this caller may see it."""
    return success_envelope(
        _redact_return_lines(
            await prsvc.get(session, return_id=purchase_return_id),
            can_fin=await can_see_financial(session, actor),
        )
    )


@router.get("/purchases/returns", response_model=PurchaseReturnsOut)
async def list_purchase_returns(
    branch_id: uuid.UUID = Query(),
    supplier_id: uuid.UUID | None = Query(default=None),
    status: Literal["draft", "posted", "cancelled"] | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """Returns, newest first. A posted one already reduced the payable."""
    listed = await prsvc.list_returns(
        session, branch_id=branch_id, supplier_id=supplier_id, status=status
    )
    if not await can_see_financial(session, actor):
        # Both keys written out rather than a spread: the response-model audit reads the keys a
        # handler produces, and a spread over a name hides them, which would make the model's
        # `count` look like a field nothing sends.
        listed = {
            "count": listed["count"],
            "returns": [
                redact_fields(row, fields=_RETURN_DOCUMENT_COST_FIELDS, can_see_financial=False)
                for row in listed["returns"]
            ],
        }
    return success_envelope(listed)


@router.get("/purchases/returns/{purchase_return_id}", response_model=PurchaseReturnOut)
async def get_purchase_return(
    purchase_return_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    return await _return_response(session, purchase_return_id, actor=actor)


@router.post("/purchases/returns", response_model=PurchaseReturnOut)
async def create_purchase_return(
    body: PurchaseReturnIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    """Stage a return. Nothing leaves the shelf and nothing moves in the ledger."""
    enforce_csrf(request)
    created = await prsvc.create_draft(
        session,
        actor=actor,
        branch_id=body.branch_id,
        supplier_id=body.supplier_id,
        lines=[
            prsvc.PurchaseReturnLine(
                batch_id=line.batch_id, quantity=line.quantity, reason=line.reason
            )
            for line in body.lines
        ],
        return_date=body.return_date,
        reason=body.reason,
        purchase_order_id=body.purchase_order_id,
    )
    return await _return_response(session, uuid.UUID(created["id"]), actor=actor)


@router.post("/purchases/returns/{purchase_return_id}/post", response_model=PurchaseReturnOut)
async def post_purchase_return(
    purchase_return_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    """The moment: the units leave the batch and the payable goes down by their cost."""
    enforce_csrf(request)
    # THE CLIENT'S RETRY KEY IS READ HERE, because a route that takes one and ignores it is worse
    # than a route that takes none: a reviewer sees the header and stops looking for the guard.
    # Optional rather than required, for the reason services/idempotency.py gives: the desktop
    # screens and the API tests post without one, and a required key here would turn every one of
    # them into a 400 on the day this landed.
    idem_key = idempotency.read_key(
        body_key=None, header_key=request.headers.get("idempotency-key")
    )
    await prsvc.post(session, actor=actor, return_id=purchase_return_id, idempotency_key=idem_key)
    return await _return_response(session, purchase_return_id, actor=actor)


@router.post("/purchases/returns/{purchase_return_id}/cancel", response_model=PurchaseReturnOut)
async def cancel_purchase_return(
    purchase_return_id: uuid.UUID,
    body: PurchaseReturnCancelIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _manage,
) -> dict[str, object]:
    enforce_csrf(request)
    await prsvc.cancel(session, actor=actor, return_id=purchase_return_id, reason=body.reason)
    return await _return_response(session, purchase_return_id, actor=actor)


# ------------------------ replenishment (the purchasing engine) ------------------------


class ReplenishmentRowData(BaseModel):
    """One product the buyer has to decide about, with every figure behind the verdict.

    Quantities are SMALLEST UNITS (tablets), which is what batches hold, what a sale
    line's `qty_smallest` means and what `purchase_items` becomes once its packaging
    factor is applied - so two figures on this row can be compared without a
    conversion nobody wrote down.

    The row carries its own arithmetic on purpose. `days_of_cover` is
    `sellable_quantity` over `demand_units` divided by the days those units came
    from, so a reader can recompute it; `days_of_cover_basis` says why it is null
    when it is null, and on a branch that has never sold anything it is null on
    every row rather than a number built from nothing.

    `expired_quantity` and `expiring_quantity` are the two reasons `sellable_quantity`
    can be far below what the stock screen shows: an expired lot stays in the cache
    until somebody presses the expiry sweep.
    """

    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    shelf_location: str | None
    sellable_quantity: str
    expired_quantity: str
    expiring_quantity: str
    next_expiry_date: str | None
    days_to_expiry: int | None
    on_order_quantity: str
    awaiting_approval_quantity: str
    open_order_count: int
    next_expected_date: str | None
    reorder_point: str | None
    min_stock_level: str | None
    max_stock_level: str | None
    reorder_threshold: str | None
    position_quantity: str
    units_to_reorder_point: str | None
    sold_units: str
    returned_units: str
    demand_units: str
    demand_days: int
    demand_window_days: int
    days_of_cover: str | None
    days_of_cover_basis: str
    reasons: list[str]
    severity: int
    #: The pack this product is bought in, and where that answer came from (2026-12-24):
    #: `catalogue` when a `default_purchase` flag said so, `assumed_largest` when the row is using
    #: the largest pack the catalogue records because nothing marks a purchase pack yet, `none`
    #: when the product has no packaging chain to buy in - in which case the id and the factor are
    #: null and the screen must say so rather than print a pack nobody can check.
    purchase_packaging_id: str | None
    purchase_pack_name: str | None
    pack_factor: str | None
    purchase_pack_source: str


class ReplenishmentPageMetaData(BaseModel):
    """What the page is, and what it was computed from.

    `population` is how many tracked products the read covered - the denominator
    behind `total` - because a count without it reads as "this many products in the
    pharmacy" rather than "this many of them need a decision". `as_of_day`,
    `window_days` and `expiry_days` are the three inputs a reader needs to explain
    any figure on the page.
    """

    page: int
    total: int
    per_page: int
    population: int
    as_of_day: str
    window_days: int
    expiry_days: int
    #: Which rule produced this page, and which version of it (2026-12-24). A plan a person saves
    #: has to name both, or the record cannot be compared with a later run of a rule that changed.
    rule_name: str
    rule_version: str


class ReplenishmentPlanOut(BaseModel):
    success: Literal[True]
    data: list[ReplenishmentRowData]
    meta: ReplenishmentPageMetaData


@router.get("/purchases/replenishment", response_model=ReplenishmentPlanOut)
async def replenishment_plan(
    branch_id: uuid.UUID = Query(),
    window_days: int = Query(
        default=eng.DEMAND_WINDOW_DAYS, ge=eng.MIN_DEMAND_WINDOW_DAYS, le=eng.MAX_DEMAND_WINDOW_DAYS
    ),
    expiry_days: int = Query(default=eng.EXPIRY_WARNING_DAYS, ge=1, le=365),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=eng.MAX_PAGE_SIZE),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _view,
) -> dict[str, object]:
    """What to buy at this branch, and why - the exception list, worst loss first.

    Availability of what customers ask for comes before margin here, so the order is:
    out of stock with recorded demand, then below the branch's own reorder point,
    then stock expiring inside the window, then overstock, then out of stock with no
    recorded demand.

    Works with NO sales history: `days_of_cover` is null with
    `days_of_cover_basis = "no_sales_in_window"` and the rest of the row is still
    answered from stock, batches, the branch's policy and open orders. No forecast, no
    safety stock by formula - those need 60-90 days of real sales at this pharmacy and
    would be a number dressed as knowledge until then.
    """
    # One day for the query and for the answer: reading the clock twice can put the
    # figures on one side of midnight and the meta on the other.
    day = pharmacy_today()
    rows, total, population = await eng.build_plan(
        session,
        branch_id=branch_id,
        window_days=window_days,
        expiry_days=expiry_days,
        today=day,
        skip=skip,
        limit=limit,
    )
    return success_envelope(
        rows,
        meta={
            "page": skip // limit + 1,
            "total": total,
            "per_page": limit,
            "population": population,
            "as_of_day": day.isoformat(),
            "window_days": window_days,
            "expiry_days": expiry_days,
            "rule_name": eng.RULE_NAME,
            "rule_version": eng.RULE_VERSION,
        },
    )
