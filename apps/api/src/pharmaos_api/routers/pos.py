"""POS endpoints (P1-M8 full point of sale · P1-M9 receipt printing).

Every endpoint carries a permission dependency (CLAUDE.md mandatory rule).
- /scan resolves an exact barcode OR a 2D GS1 DataMatrix (Egyptian packs) and
  returns ALL sellable packaging levels so the UI can switch units locally.
- /sale accepts explicit medication_id + packaging_id per line (unit switching
  and name-search lines) in addition to the plain-barcode skeleton shape.
- /invoices/{id}/receipt + /invoices/{id}/print serve the SAME composed receipt
  (receipt_service) as JSON for browser printing and as raw ESC/POS to the
  thermal printer — with the drawer pulse for cash sales.
"""

import asyncio
import contextlib
import datetime as dt
import logging
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import request_scope
from pharmaos_api.config import get_settings as get_app_settings
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission, user_has_permission
from pharmaos_api.errors import ApiError, ErrorCode, success_envelope
from pharmaos_api.models import (
    Customer,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationPackaging,
    Payment,
    User,
)
from pharmaos_api.models.privacy import DataSubject
from pharmaos_api.printing.capabilities import resolve_printer
from pharmaos_api.printing.escpos import render_receipt, send_raw
from pharmaos_api.security.client_identity import client_address
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import (
    catalog_service,
    config_service,
    customer_service,
    ddi_service,
    discount_service,
    idempotency,
    inventory_service,
    receipt_service,
    receivables_service,
    sales_service,
    till_service,
)
from pharmaos_api.timeutil import receipt_datetime_display

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/pos", tags=["pos"])


def _level_smallest_unit_factor(packaging: list[MedicationPackaging], level: int) -> Decimal | None:
    """Compute how many smallest units one unit of ``level`` contains."""
    factor = Decimal(1)
    for deeper in packaging:
        if deeper.level > level:
            if deeper.qty_in_parent is None:
                return None
            factor *= Decimal(deeper.qty_in_parent)
    return factor


class PosSearchItemOut(BaseModel):
    """One POS name-search row, declared rather than implied.

    This model exists because the row could not draw a price for a week and
    nothing failed: the endpoint returned a plain dict, so there was no contract
    to be wrong against, and the render harness stubbed the route with four
    fields the API has never sent (price, scientific_name, on_hand, branch_id).
    The fixture was richer than the API and the screen looked correct.

    Declaring the shape here puts it in the OpenAPI document, which is what
    `apps/api/scripts/export-harness-contract.py` reads and what
    `apps/web/src/lib/fixture-contract.test.ts` holds the harness fixtures to.
    Add a field to the row and the chain fails until the fixture and the web type
    agree with it; invent one in the fixture and it fails the other way.

    price is the number the till would charge, resolved on the server by the same
    rule the inventory list uses (default-sale level, else a sellable one, else
    the shallowest). The client never computes a price of its own.
    """

    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    cached_quantity: str
    available_quantity: str
    shelf_location: str | None
    match: Literal["exact", "substring", "fuzzy"]
    # Nullable because the catalogue can genuinely not know: a pack with no
    # strength on file is a row that must say nothing rather than guess, and a
    # price is absent only when no packaging row exists at all.
    price: str | None
    strength: str | None
    scientific_name: str | None


class PosSearchOut(BaseModel):
    """The ApiResponse envelope for /pos/search, typed so OpenAPI describes it."""

    success: Literal[True]
    data: list[PosSearchItemOut]
    meta: dict[str, int]


class PosCustomerOut(BaseModel):
    """One person as the till may know them, and nothing beyond that.

    Four facts and an identity: who this is, the number to read back, the loyalty balance the
    sale may redeem, and what they already owe. The national ID, the insurance number, the
    address, the notes, the purchase history and the debt ledger are absent by construction -
    the counter decides one thing with a customer (who owes this sale), and every other field
    is the customer record's business. Declared as a model so the shape is in OpenAPI and a
    harness fixture cannot invent a field the API never sends.

    `balance` is the branch's debt and `owed_all_branches` is the customer's total: the figure the
    collection acts on leads, and the total sits under it, because a number the cashier cannot
    collect against is a trap and a number that hides the real debt is a lie.

    `balance` and `credit_limit` are strings because they are money: a float on the wire is a
    rounding decision made by whoever serialised it last. `credit_limit` is null when the
    customer has no credit terms, which is the till's signal that the on-account control must
    not appear at all.
    """

    id: str
    name: str
    phone: str | None
    loyalty_points: int
    balance: str
    owed_all_branches: str
    credit_limit: str | None


class PosCustomerListOut(BaseModel):
    """The ApiResponse envelope for /pos/customers."""

    success: Literal[True]
    data: list[PosCustomerOut]
    meta: dict[str, int]


class PosCustomerOutEnvelope(BaseModel):
    """The ApiResponse envelope for /pos/customers/{id}."""

    success: Literal[True]
    data: PosCustomerOut


class EreceiptReadinessData(BaseModel):
    """What the till is told: whether the branch is enrolled, whether it can issue, and what is
    missing when it cannot.

    `missing` is `config_service.eta_submission_gaps` verbatim - the same list the enrollment
    refusal puts in its 422 body - so a screen never re-derives it. Declared as a model because a
    plain dict kept this route out of OpenAPI and out of harness_contract.ROUTES, which is the
    shape that let a harness fixture drift from the API on /pos/search.
    """

    enrolled: bool
    ready: bool
    missing: list[str]


class EreceiptReadinessOut(BaseModel):
    """The ApiResponse envelope for /pos/ereceipt-readiness, typed so OpenAPI describes it."""

    success: Literal[True]
    data: EreceiptReadinessData


class PosStockUnusableData(BaseModel):
    """Why one medication's stock cannot be sold, and the batch to blame.

    One reason and one batch, because the till renders one sentence under the line:
    "no valid stock" was true and useless, and a list of every exclusion would be a
    report rather than an answer. `expiry_date` is ISO so the screen formats it in
    the branch's own terms.
    """

    reason: Literal["expired", "recalled", "quarantined", "held"]
    batch_number: str
    expiry_date: str


class PosStockLedgerRow(BaseModel):
    """One medication's stored count, as the ledger holds it.

    A record rather than a key in a map keyed by medication id. A JSON object keyed by an
    opaque id gives a client nothing it can validate (it cannot know which keys to expect),
    promises nothing about order, and makes every consumer write the same lookup it could
    have been handed. An array is something a client can iterate, type and check.
    """

    medication_id: str
    #: The stored count in smallest units, negatives included - a string because a quantity
    #: carries three decimals and a JSON number does not.
    on_hand: str


class PosStockLedgerOut(BaseModel):
    """The ledger answer for the POS, one row per requested medication.

    `data` is a list and the order is the order the caller asked for, so a client never has
    to sort or key anything to read it back.
    """

    success: Literal[True]
    data: list[PosStockLedgerRow]


class CountedStock(BaseModel):
    """A real count, possibly zero: the shelf was counted and this is what it holds."""

    #: No field outside the variant: a record that says one thing and carries another's
    #: fields is exactly the ambiguity this shape exists to remove.
    model_config = ConfigDict(extra="forbid")

    state: Literal["counted"]
    quantity: str
    #: When a physical stocktake counted this drug, or null when the figure is derived from
    #: receipts and sales - the ordinary case, and a different fact from "counted today".
    counted_at: str | None


class NeverCountedStock(BaseModel):
    """No record of this drug in this branch: nothing is known about it.

    There is no `quantity` here ON PURPOSE. A zero would be a claim the ledger cannot
    make, and a caller that wants a number has to handle the case where there is none.
    `extra="forbid"` is what makes that a refusal rather than a suggestion: a payload that
    tries to attach a quantity to "never counted" is rejected, not quietly accepted with
    the number dropped.
    """

    model_config = ConfigDict(extra="forbid")

    state: Literal["never_counted"]


class UnsellableStock(BaseModel):
    """Stock exists and none of it can be sold, with the batch that causes it.

    This is the expired/stale case of the three: there IS a record, the figure is "0",
    `unusable` names the batch and the date that makes it unsellable, and `counted_at`
    still says when a physical count was taken (null when the figure came from receipts
    and sales). A record that dropped `counted_at` here would make the screen compare
    dates to guess whether anyone had ever looked at the shelf.
    """

    model_config = ConfigDict(extra="forbid")

    state: Literal["unsellable"]
    quantity: str
    counted_at: str | None
    unusable: PosStockUnusableData


#: The three states, discriminated on `state` so a client's type checker and the schema
#: agree about which fields exist for which case.
PosStockEntry = Annotated[
    CountedStock | NeverCountedStock | UnsellableStock, Field(discriminator="state")
]


class PosStockOut(BaseModel):
    """What the till knows about each medication in the cart, as one record per line.

    THE POINT OF THIS SHAPE: a quantity never travels without its provenance. An earlier
    version answered `{medication_id: "0"}` and the screen could not tell a counted zero
    from a drug nobody had ever counted - so it said the same sentence for three different
    facts, and three screen-side fixes moved the boundary without removing it. A separate
    `counted` flag beside the map did not fix it either: a caller could still read the
    number and never look at the flag.

    So the number lives INSIDE a record whose `state` says what it is, and a line with no
    count has no `quantity` field at all. A caller that reaches for `record.quantity`
    without matching on `state` fails on exactly the lines where guessing is wrong,
    instead of rendering a bare zero. The union is discriminated, so the client's type
    checker enforces the same thing the schema does.

    Three states, each distinguishable without inference:
      counted        - the ledger has this drug: `quantity`, and `counted_at` when a
                       physical stocktake counted it (null when the figure comes from
                       receipts and sales, which is the ordinary case).
      never_counted  - the branch has no record of this drug at all. No quantity.
      unsellable     - there IS stock and none of it can be sold: `quantity` is "0" and
                       `unusable` names the reason, the batch and its expiry date.
    """

    success: Literal[True]
    data: dict[str, "PosStockEntry"]


class ScanExpiryWarningOut(BaseModel):
    """The shelf life of the batch a sale would pick, for the cashier to say first."""

    expiry_date: str
    days_left: int
    level: str


class ScanLevelOut(BaseModel):
    """One sellable packaging level, so the cart can switch units without a round-trip.

    `price_kind` is not decoration and not optional: the pack is the only level the
    Egyptian Drug Authority prices (decision 480/2026 Art. 12), so a strip's or a
    tablet's figure is an allocation derived from the pack price, and Art. 14 makes
    selling at a price that is not in the notice a violation. A surface that shows
    `selling_price` for a `derived_allocation` level as if it were an authority price
    is contradicting the field beside it, which is the point of sending it.
    """

    id: str
    level: int
    name_ar: str | None
    selling_price: str
    # registered_pack = a price the authority set for the pack; derived_allocation =
    # arithmetic over that price, floored to the piastre and capped so a pack's worth
    # of unit sales never costs more than the pack.
    price_kind: str
    # The registered pack price this level's figure was divided out of, when derived.
    derived_from_pack_price: str | None
    is_default_sale: bool
    smallest_unit_factor: str | None


class ScanData(BaseModel):
    medication_id: str
    trade_name: str
    trade_name_ar: str | None
    packaging_id: str
    packaging_name_ar: str | None
    level: int
    selling_price: str
    requires_prescription: bool
    controlled_substance: bool
    shelf_location: str | None
    available_quantity: str | None
    # The same fact /pos/stock calls `counted`, for the one medication being scanned:
    # True when the branch's ledger holds a batch row for it, False when the figure is a
    # placeholder because nothing was ever received. Null when the scan was made without
    # a branch, where there is no shelf to have counted. The pharmacist reads this at the
    # shelf with the box in their hand, so the scan must not answer a count it does not
    # have - a guard that reads /pos/stock does not excuse this one saying "0".
    counted: bool | None
    expiry_warning: ScanExpiryWarningOut | None
    levels: list[ScanLevelOut]


class ScanOut(BaseModel):
    success: Literal[True]
    data: ScanData


class DdiAckOutData(BaseModel):
    """A single-use acknowledgment token, bound to the basket's check hash."""

    token: str
    expires_at: str
    review_id: str


class DdiAckOut(BaseModel):
    success: Literal[True]
    data: DdiAckOutData


class DiscountApprovalData(BaseModel):
    """A manager's authorisation for ONE discount: single-use, short-lived, bound."""

    token: str
    discount_percent: float
    approved_by_name: str
    expires_at: str


class DiscountApprovalOut(BaseModel):
    success: Literal[True]
    data: DiscountApprovalData


class SalePaymentOut(BaseModel):
    method: str
    amount: str


class SaleItemOut(BaseModel):
    """One posted invoice line, with the id a return has to name."""

    invoice_item_id: str
    medication_id: str
    batch_id: str
    quantity: str
    qty_smallest: str
    line_total: str


class SaleData(BaseModel):
    """The invoice a completed sale produced.

    Money is a string on purpose: it is what the invoice row holds at two decimals,
    and a JSON float would round it. `points_earned` is null for a sale with no
    customer, which is a different fact from zero points.
    """

    invoice_id: str
    invoice_number: str
    currency_code: str
    subtotal: str
    discount_amount: str
    tax_amount: str
    total: str
    points_redeemed: int
    payment_method: str
    payments: list[SalePaymentOut]
    tendered_amount: str | None
    change_amount: str | None
    cash_session_id: str | None
    #: The compliance sentence about this branch's e-receipt status, for the SCREEN.
    #: The customer's receipt does not print it (receipt_service.to_receipt_data).
    ereceipt_note: str | None = None
    cashier_id: str | None
    customer_id: str | None
    points_earned: int | None
    items: list[SaleItemOut]


class SaleOut(BaseModel):
    """The ApiResponse envelope for /pos/sale, typed so OpenAPI describes it."""

    success: Literal[True]
    data: SaleData


class InvoiceReceiptPaymentOut(BaseModel):
    method: str
    display: str
    amount: str


class InvoiceReceiptLineOut(BaseModel):
    name: str
    unit_name: str
    quantity: str
    unit_price: str
    line_total: str


class InvoiceReceiptData(BaseModel):
    """The composed receipt: what the paper says, as JSON.

    The JSON receipt and the printed one come from one function on purpose, so they
    cannot disagree about when the sale happened or what it cost. `thermal_ready`
    tells the till whether a direct ESC/POS print can succeed without attempting one.
    """

    invoice_id: str
    invoice_number: str
    created_at: str
    created_at_display: str
    payment_method: str
    payment_method_display: str
    #: Who served this customer (invoices.created_by). The browser-printed receipt
    #: reads this field, so a receipt printed from the screen names the seller
    #: exactly like the one the thermal printer produces.
    seller_name: str | None
    payments: list[InvoiceReceiptPaymentOut]
    currency_code: str
    currency_symbol: str
    subtotal: str
    discount: str
    tax: str
    total: str
    tendered_amount: str | None
    change_amount: str | None
    branch_name: str
    pharmacy_name: str
    address: str | None
    phone: str | None
    license_number: str | None
    tax_registration_no: str | None
    thank_you_message: str
    return_policy: str | None
    paper_size: str
    show_qr_code: bool
    show_pharmacist_signature: bool
    qr_content: str | None
    eta_uuid: str | None
    ereceipt_state: str | None
    thermal_ready: bool
    lines: list[InvoiceReceiptLineOut]


class InvoiceReceiptOut(BaseModel):
    success: Literal[True]
    data: InvoiceReceiptData


class PrintData(BaseModel):
    """What went down the wire to the thermal printer.

    `missing_glyphs` is not decoration: a drug name carrying a codepoint the glyph
    table lacks is drawn as a visible box, and the counter has to be told.
    """

    printed: bool
    drawer: bool
    bytes: int
    missing_glyphs: list[str]


class PrintOut(BaseModel):
    success: Literal[True]
    data: PrintData


@router.get("/ereceipt-readiness", response_model=EreceiptReadinessOut)
async def ereceipt_readiness(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """Can this branch issue an ETA e-receipt, and if not, what is missing - read-only.

    This exists because the till stopped refusing (patches 17 and 18: a tax-document problem never
    costs a sale or a print) and a silence is not the same as a fix. The cashier is told once per
    shift, on the screen, and the sale is never blocked.

    Guarded by sales.create rather than compliance.ereceipt on purpose: the person who needs the
    sentence is the one at the counter, and a manager-only permission would keep it from them.
    The checks are config_service.eta_submission_gaps - the same function the enrollment refusal
    uses - so there is one definition of "ready" in the product.

    A branch that has not enrolled is not ready. The route used to short-circuit that case and
    answer `ready: true` with an empty list, on the premise that an ordinary receipt is a legal
    receipt for the branch; the premise is wrong. The Egyptian Tax Authority requires an
    e-receipt for a pharmacy, so until enrollment succeeds there is no compliant receipt to issue
    and the gaps are exactly what stands in the way. `enrolled` still says whether the branch has
    enrolled, so a screen can word the invitation differently from the repair.
    """
    branch = await config_service.get_branch(session, branch_id)
    settings = await config_service.get_settings(session, branch_id)
    enrolled = settings is not None and settings.eta_enrolled
    missing = config_service.eta_submission_gaps(
        settings, country_code=branch.country_code, branch_name=branch.name
    )
    return success_envelope({"enrolled": enrolled, "ready": not missing, "missing": missing})


@router.get("/search", response_model=PosSearchOut)
async def search_catalog(
    branch_id: uuid.UUID = Query(),
    search: str = Query(min_length=2, max_length=120),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("inventory.view")),
) -> dict[str, object]:
    """Name search for POS: catalog results overlaid with branch stock, the price
    the till would charge, and the two identity fields that separate near-identical
    trade names."""
    rows = await inventory_service.search_pos_catalog(session, branch_id=branch_id, search=search)
    return success_envelope(rows, meta={"page": 1, "total": len(rows), "per_page": len(rows)})


@router.get("/customers", response_model=PosCustomerListOut)
async def search_pos_customers(
    request: Request,
    search: str = Query(min_length=2, max_length=120),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """Who is at the counter: the till's own customer lookup.

    `sales.create` and not `customers.view`: this is a selling surface, and it answers with the
    four facts a sale needs rather than the customer record. The search is the customers list's
    own two-arm search - phone digit run first, then the folded name - through the same function,
    so the two screens cannot disagree about who a number belongs to.

    Branch scope comes from the caller, exactly as the customers list takes it: a user who may
    see one branch does not find another branch's customer by typing their phone number here.
    """
    # THE TILL'S BRANCH, NOT THE USER'S AMBIENT SCOPE: the balance the counter acts on is the
    # debt of the branch whose drawer will take the money, and that is the branch the till at this
    # address belongs to. A user who may see three branches still collects at one.
    till = await till_service.get_by_address(session, client_address(request))
    rows = await customer_service.pos_lookup(
        session,
        search=search,
        allowed_branch_ids=scope,
        branch_id=till.branch_id if till is not None else None,
    )
    return success_envelope(rows, meta={"page": 1, "total": len(rows), "per_page": len(rows)})


@router.get("/customers/{customer_id}", response_model=PosCustomerOutEnvelope)
async def pos_customer_by_id(
    request: Request,
    customer_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """One customer by id, for the cart that remembered a customer and not their balance.

    A parked sale stores the customer id. Resuming it must show what is owed NOW, because the
    balance may have moved while the cart sat parked - which is why this read exists rather
    than the cart carrying the figures it saw an hour ago.
    """
    till = await till_service.get_by_address(session, client_address(request))
    return success_envelope(
        await customer_service.pos_customer(
            session,
            customer_id=customer_id,
            allowed_branch_ids=scope,
            branch_id=till.branch_id if till is not None else None,
        )
    )


@router.get("/stock", response_model=PosStockOut)
async def pos_stock(
    branch_id: uuid.UUID = Query(),
    medication_ids: list[uuid.UUID] = Query(default_factory=list),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("inventory.view")),
) -> dict[str, object]:
    """Sellable stock (in smallest unit) for the given branch and medications, and
    the reason plus the batch for any medication whose stock cannot be sold.

    The screen's blocked line has to name a batch and say why it is excluded; a zero
    on its own let it say "no valid stock" over twelve expired packs and nothing
    Each line is a record whose `state` says what is known, so a number never arrives
    without its provenance - see PosStockOut for why that is the shape and not a flag
    beside the map. /pos/scan answers for a single medication and carries its flag inside
    the row; this route answers for many, which is where a bare map lets a caller read a
    quantity and never ask what it means.

    The reasons are only asked for the medications that came back at zero, so a cart of
    sellable lines costs the one query it always did.
    """
    stock = await inventory_service.get_sellable_stock_map(
        session, branch_id=branch_id, medication_ids=medication_ids
    )
    nothing_sellable = [uuid.UUID(med_id) for med_id, qty in stock.items() if qty <= 0]
    unusable = await inventory_service.get_unusable_stock(
        session, branch_id=branch_id, medication_ids=nothing_sellable
    )
    counted = await inventory_service.get_counted_medications(
        session, branch_id=branch_id, medication_ids=medication_ids
    )
    counted_ids = [uuid.UUID(med_id) for med_id in stock if med_id in counted]
    last_counted = await inventory_service.get_last_counted_at(
        session, branch_id=branch_id, medication_ids=counted_ids
    )
    lines: dict[str, object] = {}
    for med_id, qty in stock.items():
        if med_id not in counted:
            lines[med_id] = {"state": "never_counted"}
        elif med_id in unusable:
            batch = unusable[med_id]
            counted_at = last_counted.get(med_id)
            lines[med_id] = {
                "state": "unsellable",
                "quantity": str(qty),
                "counted_at": counted_at.isoformat() if counted_at is not None else None,
                "unusable": {
                    "reason": batch.reason,
                    "batch_number": batch.batch_number,
                    "expiry_date": batch.expiry_date.isoformat(),
                },
            }
        else:
            counted_at = last_counted.get(med_id)
            lines[med_id] = {
                "state": "counted",
                "quantity": str(qty),
                "counted_at": counted_at.isoformat() if counted_at is not None else None,
            }
    return success_envelope(lines)


@router.get("/stock-ledger", response_model=PosStockLedgerOut)
async def pos_stock_ledger(
    branch_id: uuid.UUID = Query(),
    medication_ids: list[uuid.UUID] = Query(default_factory=list),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("inventory.view")),
) -> dict[str, object]:
    """The stored count per medication, negatives included (20261218000100).

    `/pos/stock` answers what can be SOLD and clamps at zero; this answers what the
    LEDGER holds, which is negative after a sale went out over the count. The counter
    needs both to avoid implying the count is zero when it is not: the sale is
    allowed, and the screen says what the record now says. Separate endpoint on
    purpose - the hot path (`/pos/stock`, every cart line) keeps its shape and its
    cost, and this is read only when a line is short.
    """
    ledger = await inventory_service.get_ledger_quantity_map(
        session, branch_id=branch_id, medication_ids=medication_ids
    )
    return success_envelope(
        [{"medication_id": med_id, "on_hand": str(qty)} for med_id, qty in ledger.items()]
    )


@router.get("/scan", response_model=ScanOut)
async def scan(
    barcode: str = Query(min_length=1, max_length=120),
    branch_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("inventory.view")),
) -> dict[str, object]:
    """Barcode / GS1 lookup — the fastest POS path (target < 50ms).

    `levels` carries every sellable packaging level (box/strip/tablet) with its
    price and smallest-unit factor so the cart can switch units and check stock
    without another round-trip.
    `shelf_location` and `available_quantity` are branch-scoped extras (None
    when no branch is given) — the catalog stays the source of truth for the
    medication itself.

    `counted` rides inside this row rather than beside the envelope, and that is a
    decision, not an oversight: this route answers for exactly one medication, so there
    is no id-keyed namespace for a fixed word to collide with. /pos/stock answers for
    many and puts the same flag at the envelope for that reason.
    """
    result = await sales_service.resolve_scan_code(session, barcode)
    packaging = await catalog_service.get_packaging(session, result.medication_id)
    shelf: str | None = None
    available_quantity: str | None = None
    counted: bool | None = None
    expiry_warning: dict[str, object] | None = None
    if branch_id is not None:
        shelf = await inventory_service.get_shelf(
            session, branch_id=branch_id, medication_id=result.medication_id
        )
        stock_map = await inventory_service.get_sellable_stock_map(
            session, branch_id=branch_id, medication_ids=[result.medication_id]
        )
        available_quantity = str(stock_map[str(result.medication_id)])
        # Zero means two different things here and the cashier is standing at the shelf
        # when they read it: a lot was received and is gone, or nothing was ever received.
        counted = bool(
            await inventory_service.get_counted_medications(
                session, branch_id=branch_id, medication_ids=[result.medication_id]
            )
        )
        # F-09: the shelf life of the batch this sale would actually pick, so the
        # cashier can say it before the money is taken. Same buckets as the expiry
        # alerts (0-30 critical, 31-90 warning); a warning, never a block.
        nearest = await inventory_service.nearest_expiry(
            session, branch_id=branch_id, medication_id=result.medication_id
        )
        if nearest is not None:
            expiry_date, days_left = nearest
            level = inventory_service.near_expiry_level(days_left)
            if level is not None:
                expiry_warning = {
                    "expiry_date": expiry_date.isoformat(),
                    "days_left": days_left,
                    "level": level,
                }
    return success_envelope(
        {
            "medication_id": str(result.medication_id),
            "trade_name": result.trade_name,
            "trade_name_ar": result.trade_name_ar,
            "packaging_id": str(result.packaging_id),
            "packaging_name_ar": result.packaging_name_ar,
            "level": result.level,
            "selling_price": str(result.selling_price),
            "requires_prescription": result.requires_prescription,
            "controlled_substance": result.controlled_substance,
            "shelf_location": shelf,
            "available_quantity": available_quantity,
            "counted": counted,
            "expiry_warning": expiry_warning,
            "levels": [
                {
                    "id": str(p.id),
                    "level": p.level,
                    "name_ar": p.name_ar,
                    "selling_price": str(p.selling_price),
                    "price_kind": p.price_kind,
                    "derived_from_pack_price": next(
                        (
                            str(parent.selling_price)
                            for parent in packaging
                            if parent.id == p.derived_from_packaging_id
                        ),
                        None,
                    ),
                    "is_default_sale": p.is_default_sale,
                    "smallest_unit_factor": (
                        str(factor)
                        if (factor := _level_smallest_unit_factor(packaging, p.level)) is not None
                        else None
                    ),
                }
                for p in packaging
                if p.is_sellable
            ],
        }
    )


class SaleLineIn(BaseModel):
    """barcode alone, barcode + packaging_id (unit switch), or
    medication_id + packaging_id (name-search line) — validated in the service."""

    barcode: str | None = Field(default=None, min_length=1, max_length=120)
    medication_id: uuid.UUID | None = None
    packaging_id: uuid.UUID | None = None
    quantity: Decimal = Field(gt=0, le=Decimal("100000"), decimal_places=3)
    # P2-M8: required when the resolved medication has requires_prescription=True.
    prescription_item_id: uuid.UUID | None = None
    # A sale above the recorded stock, acknowledged by the cashier who is holding the box. The
    # flag is per line and explicit: a client cannot oversell by omitting it, only by setting
    # it, and the server still decides the numbers from its own locked rows.
    # quantity_on_hand is what the till believed it saw, recorded beside the server's figure.
    acknowledge_oversell: bool = False
    quantity_on_hand: Decimal | None = Field(default=None, ge=0)
    # The line is priced below what its stock cost and the cashier chose to sell it anyway. The
    # server compares its own figures; the flag only says a person decided. Without it the sale
    # is refused once with the lines named (E-POS-002) unless the branch refuses outright
    # (E-POS-003), and the acknowledgement is recorded in below_cost_acknowledgements.
    acknowledge_below_cost: bool = False


class PaymentLineIn(BaseModel):
    # The same six the service accepts (sales_service.SALE_PAYMENT_METHODS). This
    # pattern is the HTTP boundary, and it is where a new method is easiest to forget:
    # widening the service alone leaves the route refusing a tender the ledger can
    # already hold, which is a 422 at the counter and nothing in the service tests.
    method: str = Field(pattern="^(cash|card|wallet|bank_transfer|credit|store_credit)$")
    # Omit on (at most) one line to take the rest of the server-computed total.
    amount: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000"))


class SaleIn(BaseModel):
    branch_id: uuid.UUID
    lines: list[SaleLineIn] = Field(min_length=1, max_length=200)
    # Single-method sale (legacy shape). Omit when sending `payments`.
    payment_method: str | None = Field(default=None, pattern="^(cash|card|wallet|bank_transfer)$")
    # WAVE 2: split tender — one line per method; must add up to the sale total.
    payments: list[PaymentLineIn] | None = Field(default=None, min_length=1, max_length=4)
    # M10 — cash received from the customer (change persists on the invoice).
    tendered: Decimal | None = Field(default=None, ge=0, le=Decimal("10000000"))
    # P2-M3: 2D-scanned pack serials dispensed in this sale (EDA track & trace).
    serials: list[str] = Field(default_factory=list, max_length=1000)
    # P2-M5: optional customer for loyalty accrual + purchase history.
    customer_id: uuid.UUID | None = None
    # P2-M5 (review C3): loyalty points to redeem as a discount (needs customer_id).
    redeem_points: int = Field(default=0, ge=0, le=10_000_000)
    # Feature 2: a cashier-granted discount on this sale, in currency. The branch
    # setting max_discount_percent caps it; 0 (the schema default) allows none.
    manual_discount: Decimal | None = Field(default=None, ge=0, le=Decimal("10000000"))
    # DDI-M5: single-use acknowledgment token bound to check_hash.
    ddi_ack_token: str | None = Field(default=None, max_length=128)
    # F-004: client-generated retry key; a repeat returns the original invoice.
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)
    # The total the screen showed when the cashier took the money. The sale
    # carries no prices (the server prices at submit), so without this a price
    # that moved under a full cart posts silently and the difference only shows
    # up at the drawer count. Optional: a client that does not send it is
    # unaffected, and tendered-only cash sales still compare against `tendered`.
    expected_total: Decimal | None = Field(default=None, ge=0, le=Decimal("10000000"))
    # WAVE 2 / D-05: manual percentage discount off the gross total. Above the
    # caller's own authority it needs `discount_approval_token` from
    # POST /pos/discount-approval (never a password in the sale payload).
    discount_percent: Decimal | None = Field(default=None, gt=0, le=Decimal("100"))
    discount_approval_token: str | None = Field(default=None, max_length=128)


class DiscountApprovalIn(BaseModel):
    branch_id: uuid.UUID
    discount_percent: Decimal = Field(gt=0, le=Decimal("100"))
    approver_username: str = Field(min_length=1, max_length=100)
    approver_password: str = Field(min_length=1, max_length=256)


class DdiBasketItemIn(BaseModel):
    medication_id: str
    packaging_id: str
    quantity: Decimal = Field(gt=0, le=Decimal("100000"), decimal_places=3)


class DdiCheckIn(BaseModel):
    """Basket identifiers for the local offline DDI pre-check."""

    # REQUIRED, because the check_hash carries it and the sale always has one. When it was
    # optional a till that omitted it minted a token hashing `"branch_id": null`, which could
    # never be consumed: the sale recomputes the hash with a real branch and refuses the
    # mismatch. That fails closed, so this is not a security fix - it is so the failure names
    # the missing field at the check instead of arriving as "acknowledgement does not match
    # this basket" at the sale, where it costs someone an hour to diagnose.
    branch_id: uuid.UUID
    basket_items: list[DdiBasketItemIn] = Field(default_factory=list, max_length=200)
    medication_ids: list[str] = Field(default_factory=list, max_length=200)
    ingredient_ids: list[str] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def require_basket(self) -> "DdiCheckIn":
        if not self.medication_ids and not self.ingredient_ids and not self.basket_items:
            raise ValueError(
                "At least one medication_id, ingredient_id, or basket_item is required."
            )
        return self


class DdiAckIn(BaseModel):
    branch_id: uuid.UUID
    fingerprint_kind: str = Field(pattern="^(full_check|basket_only)$")
    fingerprint: str = Field(min_length=64, max_length=64)
    kind: str = Field(pattern="^(alerts_ack|check_skipped)$")
    highest_severity: str | None = None
    decisions: list[dict[str, object]] = Field(default_factory=list, max_length=200)
    dataset_version: str | None = None


class DdiInteractionOut(BaseModel):
    """One interaction the dataset knows about, with the evidence behind it.

    Everything but the pair and the id is nullable because a dataset row may carry no mechanism,
    no management text or no evidence excerpt, and a null there means the dataset did not say -
    which is different from an empty string the screen would render as a blank line.

    `runtime_action` is what the release says to do about the pair; `clinical_review_status` is how
    far that row got through review. They are separate fields because "reviewed and actionable" and
    "never reviewed but actionable" are different facts to put in front of a pharmacist.
    """

    interaction_id: str | None
    ingredient_a: str
    ingredient_b: str
    ingredient_a_name: str | None
    ingredient_b_name: str | None
    severity: str | None
    clinical_effect: str | None
    mechanism: str | None
    management: str | None
    evidence_type: str | None
    source_document_id: str | None
    source_section: str | None
    clinical_review_status: str | None
    runtime_action: str | None
    evidence_count: int | None
    source_document_ids: list[str]
    source_urls: list[str]
    evidence_excerpt: str | None


class DdiUnidentifiedOut(BaseModel):
    """Something the check could not place: a medicine with no ingredient mapping, an ingredient the
    catalog does not hold, or the dataset itself being absent. `kind` says which, `id` is the thing
    that could not be placed, and `reason` is the stable code. A medicine listed here is not
    "checked and clear" - it is not checkable, and the panel has to be able to say that."""

    kind: str
    id: str
    reason: str | None = None
    name: str | None = None


class DdiAttestationOut(BaseModel):
    """Who signed the release this check ran against.

    `attested` false with a `reason` is the fail-closed case: the empty answer stops being an
    answer. The reviewer fields are null on an unattested release because there was nobody to
    name.
    """

    attested: bool
    reason: str | None = None
    attestation_id: str | None = None
    reviewer_name: str | None = None
    reviewer_licence: str | None = None
    reviewer_role_code: str | None = None
    signed_at: str | None = None
    dataset_version: str | None = None


class DdiIdentityEntryOut(BaseModel):
    """How one medicine's ingredient identity was established: signed off by a person, auto-matched,
    or missing."""

    medication_id: str
    basis: str


class DdiIdentityBasisOut(BaseModel):
    """`basket` is the weakest link across the medicines checked. It is the one the panel shows,
    because a basket is only as trustworthy as its least established member."""

    basket: str
    medications: list[DdiIdentityEntryOut]


class DdiCheckData(BaseModel):
    """The answer to "does anything in this basket interact?".

    `status` is the verdict and it is not a boolean: completed_no_approved_interactions,
    interaction_warning, review_required, dataset_unattested, check_failed_or_incomplete,
    dataset_not_bundled, or dataset_unavailable. Only the first may be shown as a clean result, and
    a check that did not complete never reads as one. `dataset_not_bundled` and
    `dataset_unavailable` are deliberately separate: the first is how this build is provisioned,
    the second is a path someone can fix.

    `alerts` are approved interactions and the only thing that may become a clinical warning.
    `review_required` is candidate evidence kept deliberately separate: it is not a warning and must
    not be shown as one. `test_warnings` and `source_warnings` exist only when the release allows
    them, which is why they are lists rather than a single field.

    `identified_no_pairs_in_dataset` is true only when every ingredient was identified and the
    dataset held no pair for them - the difference between "nothing found" and "could not look".
    """

    check_completed: bool
    status: str
    has_interactions: bool
    has_warnings: bool
    all_ingredients_identified: bool
    medication_ids: list[str]
    ingredient_ids: list[str]
    unidentified: list[DdiUnidentifiedOut]
    identified_no_pairs_in_dataset: bool
    alerts: list[DdiInteractionOut]
    test_warnings: list[DdiInteractionOut]
    source_warnings: list[DdiInteractionOut]
    review_required: list[DdiInteractionOut]
    dataset_id: str | None
    dataset_version: str | None
    dataset_state: str | None
    dataset_note: str | None
    review_basis: str | None
    review_verified: bool
    content_sha256: str | None
    dataset_attested: bool | None
    attestation: DdiAttestationOut | None
    message_ar: str | None
    dataset_scope: str
    check_hash: str | None
    mapped_medication_ids: list[str]
    test_resolved_medication_ids: list[str]
    identity_basis: DdiIdentityBasisOut


class DdiCheckOut(BaseModel):
    success: Literal[True]
    data: DdiCheckData


@router.post("/ddi-check", response_model=DdiCheckOut)
async def check_drug_interactions(
    body: DdiCheckIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    current_user: User = Depends(get_current_user),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """Run the local offline DDI check before completing a basket.

    Only approved interactions can populate ``alerts``. Candidate evidence is
    returned separately as ``review_required`` and never becomes a clinical
    warning. Unknown mappings are incomplete, not a negative result.
    """
    enforce_csrf(request)
    settings = get_app_settings()
    raw_med_ids = body.medication_ids or [item.medication_id for item in body.basket_items]
    database_medication_ids: list[uuid.UUID] = []
    fixture_medication_ids: list[str] = []
    for medication_id_text in raw_med_ids:
        try:
            database_medication_ids.append(uuid.UUID(medication_id_text))
        except ValueError:
            fixture_medication_ids.append(medication_id_text)
    reviewed_mappings = await ddi_service.load_effective_medication_ingredients(
        session, database_medication_ids
    )
    mapped_medication_ids = set(reviewed_mappings)
    ingredient_ids = list(body.ingredient_ids)
    unresolved_database_mappings: list[str] = []
    for medication_uuid in database_medication_ids:
        mapped = reviewed_mappings.get(medication_uuid)
        if mapped:
            ingredient_ids.extend(mapped)
        else:
            unresolved_database_mappings.append(str(medication_uuid))

    # Acceptance mode can bridge a POS medication to an ingredient using only
    # an exact local catalog name. This is deliberately not a production
    # clinical mapping: it never creates a DB approval row, never uses fuzzy
    # matching, and the sale endpoint remains independent/non-blocking.
    test_resolved_medication_ids: list[str] = []
    if settings.ddi_test_mode and database_medication_ids:
        unresolved_ids = [
            medication_uuid
            for medication_uuid in database_medication_ids
            if medication_uuid not in mapped_medication_ids
        ]
        if unresolved_ids:
            medications = list(
                (
                    await session.execute(
                        select(Medication).where(
                            Medication.id.in_(unresolved_ids),
                            Medication.is_deleted.is_(False),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for medication in medications:
                names = [
                    value
                    for value in (
                        medication.scientific_name,
                        medication.trade_name,
                        medication.trade_name_ar,
                    )
                    if isinstance(value, str) and value.strip()
                ]
                resolved = ddi_service.resolve_ingredient_names(
                    settings.ddi_dataset_dir or None, names
                )
                if resolved:
                    ingredient_ids.extend(resolved)
                    medication_id_text = str(medication.id)
                    test_resolved_medication_ids.append(medication_id_text)
                    unresolved_database_mappings = [
                        value
                        for value in unresolved_database_mappings
                        if value != medication_id_text
                    ]
    # Whether this release is signed is a database fact; whether it found a pair
    # is a file fact. Ask both, so an unsigned release can never be reported as
    # "no interactions found" (see DATASET_UNATTESTED_MESSAGE_AR).
    dataset_version, content_sha256 = ddi_service.dataset_identity(settings.ddi_dataset_dir or None)
    dataset_attestation = await ddi_service.dataset_attestation_state(
        session, dataset_version, content_sha256
    )
    result = ddi_service.check_basket(
        settings.ddi_dataset_dir or None,
        medication_ids=[*fixture_medication_ids, *unresolved_database_mappings],
        ingredient_ids=ingredient_ids,
        source_medication_ids=raw_med_ids,
        allow_test_warnings=settings.ddi_test_mode,
        branch_id=body.branch_id,
        basket_items=[
            (item.medication_id, item.packaging_id, item.quantity) for item in body.basket_items
        ],
        attestation=dataset_attestation,
    )
    result["mapped_medication_ids"] = [
        str(medication_id) for medication_id in sorted(mapped_medication_ids)
    ]
    result["test_resolved_medication_ids"] = test_resolved_medication_ids
    unidentified = result.get("unidentified")
    if isinstance(unidentified, list) and unidentified:
        med_uuids: list[uuid.UUID] = []
        for entry in unidentified:
            if isinstance(entry, dict) and entry.get("kind") == "medication":
                with contextlib.suppress(ValueError):
                    med_uuids.append(uuid.UUID(str(entry.get("id", ""))))
        if med_uuids:
            med_rows = (
                await session.execute(
                    select(Medication.id, Medication.trade_name_ar, Medication.trade_name).where(
                        Medication.id.in_(med_uuids),
                        Medication.is_deleted.is_(False),
                    )
                )
            ).all()
            names_by_id = {str(mid): (ar or en) for mid, ar, en in med_rows}
            for entry in unidentified:
                if isinstance(entry, dict) and entry.get("kind") == "medication":
                    med_name = names_by_id.get(str(entry.get("id", "")))
                    if med_name:
                        entry["name"] = med_name
    # How the identity behind this check was established, per medicine and for the
    # basket as its weakest link. The panel shows the basis because a pharmacist
    # deciding whether to dispense is entitled to know whether the ingredient
    # list was signed off or auto-matched - and a medicine with no mapping is
    # "not checkable", which must never read as "checked and clear".
    basis_by_medication = await ddi_service.load_identity_basis(session, database_medication_ids)
    identity_entries = [
        {
            "medication_id": str(medication_uuid),
            "basis": basis_by_medication.get(medication_uuid, ddi_service.IDENTITY_MISSING),
        }
        for medication_uuid in database_medication_ids
    ]
    result["identity_basis"] = {
        "basket": ddi_service.weakest_identity_basis(entry["basis"] for entry in identity_entries),
        "medications": identity_entries,
    }

    if result.get("alerts"):
        await ddi_service.record_ddi_audit(
            session,
            event_type="DDI_ALERTS_SHOWN",
            branch_id=body.branch_id,
            actor_id=current_user.id,
            fingerprint=result.get("check_hash"),
            dataset_version=result.get("dataset_version"),
            payload={
                "alerts_count": len(result["alerts"]),
                "highest_severity": ddi_service.highest_severity(result["alerts"]),
            },
        )
        await session.flush()
    return success_envelope(result)


class DdiOverrideReasonData(BaseModel):
    """A coded reason a pharmacist may give for overriding a DDI warning.

    `applies_to` narrows which warnings the reason is acceptable for, so the modal offers the
    right list rather than every reason ever written.
    """

    code: str
    label_ar: str
    label_en: str | None
    applies_to: str


class DdiOverrideReasonsData(BaseModel):
    reasons: list[DdiOverrideReasonData]


class DdiOverrideReasonsOut(BaseModel):
    success: Literal[True]
    data: DdiOverrideReasonsData


@router.get("/ddi-override-reasons", response_model=DdiOverrideReasonsOut)
async def get_ddi_override_reasons(
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """List active coded override reasons for the POS DDI confirmation modal."""
    reasons = await ddi_service.list_override_reasons(session)
    return success_envelope({"reasons": reasons})


@router.post("/ddi-ack", response_model=DdiAckOut)
async def acknowledge_ddi_fast(
    body: DdiAckIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    current_user: User = Depends(get_current_user),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """Fast acknowledgment path for moderate/minor alerts or check_skipped (§ 4.5)."""
    enforce_csrf(request)
    has_ack = await user_has_permission(session, current_user, "ddi.acknowledge")
    if body.kind == "alerts_ack" and ddi_service.requires_reauth(
        body.highest_severity, has_ack_permission=has_ack
    ):
        raise ApiError(ErrorCode.DDI_PERMISSION_DENIED, 403)
    if body.kind == "alerts_ack" and not has_ack:
        raise ApiError(ErrorCode.DDI_PERMISSION_DENIED, 403)
    ack = await ddi_service.issue_ack_token(
        session,
        branch_id=body.branch_id,
        session_user_id=current_user.id,
        issued_by=current_user.id,
        fingerprint_kind=body.fingerprint_kind,
        fingerprint=body.fingerprint,
        kind=body.kind,
        decisions=body.decisions,
        dataset_version=body.dataset_version,
    )
    await session.flush()
    return success_envelope(ack)


class DdiOverrideIn(BaseModel):
    """A manager opens the sale a failed interaction check blocked."""

    branch_id: uuid.UUID
    basket_items: list[DdiBasketItemIn] = Field(min_length=1, max_length=200)
    # WHAT FAILED, IN THE WORDS THE TILL SAW. Required: «override» on its own is not a fact, and the
    # audit row is the only place anyone will ever read what was granted over.
    failure: str = Field(min_length=1, max_length=500)
    approver_username: str = Field(min_length=1, max_length=100)
    approver_password: str = Field(min_length=1, max_length=256)


class DdiOverrideData(BaseModel):
    """The one-sale grant a manager issued past a failed interaction check.

    `token` is single-use and short-lived, and it is the thing the sale consumes - the audit
    record is written before the token exists, so the record cannot be missing for a sale that
    was authorised. `failure` is what the manager was shown when they approved.
    """

    token: str
    expires_at: str
    review_id: str
    approved_by_name: str
    failure: str


class DdiOverrideOut(BaseModel):
    success: Literal[True]
    data: DdiOverrideData


@router.post("/ddi-override", response_model=DdiOverrideOut)
async def issue_ddi_override(
    body: DdiOverrideIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    current_user: User = Depends(get_current_user),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """A manager authorises ONE sale past a failed interaction check.

    The manager's credentials are verified here and never stored or logged; the grant is written to
    the DDI audit log before the token is returned, and the token is what the sale consumes - so the
    record exists before the sale does. A cashier cannot grant their own override."""
    enforce_csrf(request)
    result = await ddi_service.issue_override_ack(
        session,
        requester=current_user,
        branch_id=body.branch_id,
        basket_items=[
            (item.medication_id, item.packaging_id, item.quantity) for item in body.basket_items
        ],
        failure=body.failure,
        approver_username=body.approver_username,
        approver_password=body.approver_password,
    )
    return success_envelope(result)


@router.post("/discount-approval", response_model=DiscountApprovalOut)
async def issue_discount_approval(
    body: DiscountApprovalIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    current_user: User = Depends(get_current_user),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """A manager authorises ONE discount for the requesting cashier (single-use,
    10 minutes, bound to branch + requester + exact percent). The manager's password
    is verified here and never stored or logged."""
    enforce_csrf(request)
    result = await discount_service.issue_approval(
        session,
        requester=current_user,
        branch_id=body.branch_id,
        percent=body.discount_percent,
        approver_username=body.approver_username,
        approver_password=body.approver_password,
    )
    return success_envelope(result)


@router.post("/sale", response_model=SaleOut)
async def create_sale(
    body: SaleIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    current_user: User = Depends(get_current_user),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """Complete a sale: FEFO batch deduction + movements + invoice, atomically."""
    enforce_csrf(request)
    # F-004/F-05: the retry key comes from the body field or the Idempotency-Key
    # header, and that rule lives ONCE, in services/idempotency.py. This route used to
    # repeat it inline; a rule copied into a second place is a rule that will differ
    # from the first one eventually, and a key the header accepts but the body path
    # rejects (or the reverse) is exactly the kind of difference nobody notices until
    # a retry creates a second invoice. The sale REFUSES a request without a key: it
    # posts money and stock, so a retry after a timeout must land on the invoice it
    # already created rather than be guessed at.
    idem_key = idempotency.normalize_key(
        body_key=body.idempotency_key, header_key=request.headers.get("idempotency-key")
    )
    if body.payments is not None and body.payment_method is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Send either payment_method or payments, not both.",
        )
    # WHO MAY OPEN A DEBT IS ITS OWN GRANT (sales.credit). The customer's credit limit is the
    # money rule and the service enforces it under a row lock; this is the policy rule beside it.
    # A till that hides the control is a suggestion, so the refusal lives here, before the sale
    # touches stock or money: a cashier without the grant cannot post a credit tender by hand,
    # by replaying a request, or through an older build of the screen.
    tendered_methods = (
        [line.method for line in body.payments]
        if body.payments is not None
        else [body.payment_method or "cash"]
    )
    if "credit" in tendered_methods and not await user_has_permission(
        session, current_user, "sales.credit"
    ):
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
    # Which counter is this client standing at? The gateway vouches for the
    # address, never the body. It decides where the cash goes (a till handed
    # over mid-shift must take the sale into its own drawer), and it is None when
    # no till is registered for this address - which the drawer resolver then
    # treats as "cannot place this client", not as "no drawer".
    till = await till_service.get_by_address(session, client_address(request))
    try:
        invoice = await sales_service.create_sale(
            session,
            branch_id=body.branch_id,
            lines=[
                sales_service.SaleLine(
                    quantity=x.quantity,
                    barcode=x.barcode,
                    medication_id=x.medication_id,
                    packaging_id=x.packaging_id,
                    prescription_item_id=x.prescription_item_id,
                    acknowledge_oversell=x.acknowledge_oversell,
                    quantity_on_hand=x.quantity_on_hand,
                    acknowledge_below_cost=x.acknowledge_below_cost,
                )
                for x in body.lines
            ],
            cashier=current_user,
            payment_method=body.payment_method or "cash",
            payments=(
                [sales_service.PaymentLine(method=p.method, amount=p.amount) for p in body.payments]
                if body.payments is not None
                else None
            ),
            tendered=body.tendered,
            expected_total=body.expected_total,
            serials=body.serials,
            customer_id=body.customer_id,
            redeem_points=body.redeem_points,
            manual_discount=body.manual_discount,
            ddi_ack_token=body.ddi_ack_token,
            idempotency_key=idem_key,
            discount_percent=body.discount_percent,
            discount_approval_token=body.discount_approval_token,
            till_id=till.id if till is not None else None,
        )
    except DBAPIError as exc:
        # Wave 1 §1: PostgreSQL dying mid-sale (terminated backend, cluster
        # restart, disk error) discards the open transaction with the
        # connection, so nothing partial is ever recorded. The cashier must see
        # a clean, retryable failure — never a 200 for a sale that was not
        # committed, and never a raw stack trace.
        raise ApiError(ErrorCode.DB_UNAVAILABLE, 503) from exc
    items = (
        (await session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .all()
    )
    return success_envelope(
        {
            "invoice_id": str(invoice.id),
            "invoice_number": invoice.invoice_number,
            "currency_code": invoice.currency_code,
            "subtotal": str(invoice.subtotal),
            "discount_amount": str(invoice.discount_amount),
            "tax_amount": str(invoice.tax_amount),
            "total": str(invoice.total),
            "points_redeemed": body.redeem_points if invoice.customer_id is not None else 0,
            "payment_method": invoice.payment_method,
            "payments": [
                {"method": line.method, "amount": str(line.amount)}
                for line in await receipt_service.load_payment_lines(session, invoice.id)
            ],
            "tendered_amount": (
                str(invoice.tendered_amount) if invoice.tendered_amount is not None else None
            ),
            "change_amount": (
                str(invoice.change_amount) if invoice.change_amount is not None else None
            ),
            "cash_session_id": (
                str(invoice.cash_session_id) if invoice.cash_session_id is not None else None
            ),
            # The compliance sentence the customer's receipt no longer prints: it is
            # the pharmacy's registration status, so it belongs on the screen of the
            # person who can act on it, not on the paper the customer takes home.
            # THE STATE, NOT THE WHOLE RECEIPT. This asked load_invoice_receipt for one
            # string, which built the invoice, the branch, the settings, every line and the
            # payments a second time on the hottest path in the product - 27 statements
            # became 34. The state rule still lives in receipt_service, once.
            "ereceipt_note": receipt_service.ereceipt_note(
                await receipt_service.ereceipt_state_for(
                    session, invoice_id=invoice.id, branch_id=invoice.branch_id
                )
            ),
            # Who rang it up. The session names the drawer; this names the person
            # the drawer is counted against, so a receipt can be traced to both
            # without reading the session row.
            "cashier_id": str(invoice.created_by) if invoice.created_by is not None else None,
            "customer_id": str(invoice.customer_id) if invoice.customer_id is not None else None,
            "points_earned": (
                customer_service.points_for_amount(invoice.total)
                if invoice.customer_id is not None
                else None
            ),
            "items": [
                {
                    # The line id, because a return names the line it refunds
                    # (returns.ReturnIn.invoice_item_id) and nothing else in the
                    # response could tell a till which line that was. Without it a
                    # sale could be made and never returned: run 49319780057 step 6
                    # sent an empty invoice_item_id and got a 422.
                    "invoice_item_id": str(item.id),
                    "medication_id": str(item.medication_id),
                    "batch_id": str(item.batch_id),
                    "quantity": str(item.quantity),
                    "qty_smallest": str(item.qty_smallest),
                    "line_total": str(item.line_total),
                }
                for item in items
            ],
        }
    )


# ------------------------- receipt printing (P1-M9) -------------------------


def _receipt_json(r: receipt_service.InvoiceReceipt, *, thermal_ready: bool) -> dict[str, object]:
    return {
        "invoice_id": str(r.invoice_id),
        "invoice_number": r.invoice_number,
        "created_at": r.created_at.isoformat(),
        # Same string the printer shows, from the same function: the JSON receipt and
        # the paper receipt must not be able to disagree about when the sale happened.
        "created_at_display": receipt_datetime_display(r.created_at),
        "payment_method": r.payment_method,
        "payment_method_display": r.payment_method_display,
        "seller_name": r.seller_name,
        "payments": [
            {"method": line.method, "display": line.display, "amount": str(line.amount)}
            for line in r.payment_lines
        ],
        "currency_code": r.currency_code,
        "currency_symbol": r.currency_symbol,
        "subtotal": str(r.subtotal),
        "discount": str(r.discount),
        "tax": str(r.tax),
        "total": str(r.total),
        "tendered_amount": str(r.tendered) if r.tendered is not None else None,
        "change_amount": str(r.change_due) if r.change_due is not None else None,
        "branch_name": r.branch_name,
        "pharmacy_name": r.pharmacy_name,
        "address": r.address,
        "phone": r.phone,
        "license_number": r.license_number,
        "tax_registration_no": r.tax_registration_no,
        "thank_you_message": r.thank_you_message,
        "return_policy": r.return_policy,
        "paper_size": r.paper_size,
        "show_qr_code": r.show_qr_code,
        "show_pharmacist_signature": r.show_pharmacist_signature,
        "qr_content": r.qr_content,
        "eta_uuid": r.eta_uuid,
        "ereceipt_state": r.ereceipt_state,
        "thermal_ready": thermal_ready,
        "lines": [
            {
                "name": line.name,
                "unit_name": line.unit_name,
                # THE SAME NUMBER THE PAPER CARRIES. The ESC/POS renderer prints
                # f"{quantity.normalize()} × {unit_name}" - "2 × علبة" - while this field
                # carried str(quantity), which is "2.000" for the same sale. A screen
                # composing quantity and unit_name from this payload therefore showed a
                # different figure from the receipt in the customer's hand, and the two
                # notations read as two different quantities.
                "quantity": str(line.quantity.normalize()),
                "unit_price": str(line.unit_price),
                "line_total": str(line.line_total),
            }
            for line in r.lines
        ],
    }


class TenderLineOut(BaseModel):
    """One way part of a sale was paid: the row in the money ledger."""

    method: str
    amount: str


class InvoiceSummaryOut(BaseModel):
    """One past sale: enough to recognise it, reprint it, and say who sold it.

    `payment_method` is the invoice's one-word summary, and for a sale paid in
    more than one way it reads "mixed" - which is why `payments` carries the
    tenders themselves. A reader that shows only `payment_method` cannot say how
    much of a split sale was cash, and one that shows `payments` can.
    """

    id: str
    invoice_number: str
    #: The day the document belongs to (recorded at issue), which is the day every
    #: report counts it in. `created_at` is the wall clock the row was written at.
    business_day: str
    created_at: str
    total: str
    currency_code: str
    status: str
    customer_id: str | None
    customer_name: str | None
    #: The person who rang the sale up (invoices.created_by). Null only on rows written
    #: before an actor was recorded, which no current write path produces.
    seller_id: str | None
    seller_name: str | None
    payment_method: str
    payments: list[TenderLineOut]
    #: WHAT IS SETTLED AND WHAT IS STILL OWED ON THIS SALE.
    #:
    #: `remaining` is the debt still attributable to this invoice: the `credit` tender
    #: less any relief a return cancelled on it, less the collections allocated to it
    #: (receivables_service.outstanding_by_invoice, the same walk the receivables page
    #: uses, so the two screens cannot disagree). Zero on every sale paid at the till.
    #:
    #: `paid` is total - remaining: what the sale is settled for, whether the money came
    #: in at the counter or the debt was cancelled by a return. It is NOT the sum of the
    #: tender rows, because a credit tender is a promise and not money.
    #:
    #: `payment_status` is the one word a list column can show: "paid" (nothing owed),
    #: "partial" (some owed, some settled), "unpaid" (nothing settled at all).
    paid: str
    remaining: str
    payment_status: str


# ---------------------------------------------------------------------------
# WHAT HAPPENED TO THAT ATTEMPT? (the sale's own retry key, read back)
#
# The till's key for a sale now outlives the tab that minted it, which creates the case this route
# exists for: the server committed the invoice, the response never reached the browser, the cashier
# reloaded - and the till is holding a key it cannot resolve. Without a read, its only options are
# to send again (correct: the same key returns the same invoice) or to tell the cashier nothing and
# let them start a second sale (a second invoice). A till that can ask is the difference between a
# reconciliation and a guess.
#
# Read-only, and scoped exactly as the unique index is: (branch, cashier, key). A key is not a
# secret, but it is not a handle onto another cashier's sale either - `created_by` is the caller,
# so this answers "did MY attempt land", never "what did this branch sell".
# ---------------------------------------------------------------------------


class SaleAttemptData(BaseModel):
    """The invoice an attempt produced, or the fact that it produced none."""

    found: bool
    invoice_id: str | None
    invoice_number: str | None
    total: str | None
    currency_code: str | None
    payment_method: str | None
    created_at: str | None


class SaleAttemptOut(BaseModel):
    success: Literal[True]
    data: SaleAttemptData


@router.get("/sale/attempt", response_model=SaleAttemptOut)
async def sale_attempt(
    branch_id: uuid.UUID = Query(),
    idempotency_key: str = Query(min_length=8, max_length=80),
    session: AsyncSession = Depends(get_session, scope="function"),
    current_user: User = Depends(get_current_user),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """Did the sale attempt carrying this key commit, and if so, as which invoice?

    `found: false` is an ANSWER, not a missing one: the server has the invoice in the same
    transaction as the stock and the money, so an invoice absent for this (branch, cashier, key)
    is a sale that never posted. The till may then charge again - with the same key, which is the
    safe form, because if it is wrong the second attempt still lands on the first invoice.
    """
    row = (
        await session.execute(
            select(
                Invoice.id,
                Invoice.invoice_number,
                Invoice.total,
                Invoice.currency_code,
                Invoice.payment_method,
                Invoice.created_at,
            )
            .where(
                Invoice.branch_id == branch_id,
                Invoice.created_by == current_user.id,
                Invoice.idempotency_key == idempotency_key,
                Invoice.is_deleted.is_(False),
            )
            .limit(1)
        )
    ).first()
    if row is None:
        return success_envelope(
            {
                "found": False,
                "invoice_id": None,
                "invoice_number": None,
                "total": None,
                "currency_code": None,
                "payment_method": None,
                "created_at": None,
            }
        )
    return success_envelope(
        {
            "found": True,
            "invoice_id": str(row[0]),
            "invoice_number": row[1],
            "total": str(row[2]),
            "currency_code": row[3],
            "payment_method": row[4],
            "created_at": row[5].isoformat() if row[5] is not None else None,
        }
    )


class InvoicePageMetaData(BaseModel):
    page: int
    total: int
    per_page: int


class InvoiceListOut(BaseModel):
    success: Literal[True]
    data: list[InvoiceSummaryOut]
    meta: InvoicePageMetaData


@router.get("/invoices", response_model=InvoiceListOut)
async def list_invoices(
    branch_id: uuid.UUID = Query(),
    number: str | None = Query(default=None, max_length=30),
    date_from: dt.date | None = Query(default=None),
    date_to: dt.date | None = Query(default=None),
    seller_id: uuid.UUID | None = Query(default=None),
    customer_id: uuid.UUID | None = Query(default=None),
    payment_method: str | None = Query(
        default=None,
        pattern="^(cash|card|wallet|bank_transfer|credit|store_credit|mixed|exchange)$",
    ),
    status: str | None = Query(default=None, pattern="^(completed|cancelled)$"),
    #: One product, by id: every sale that carried a line for it. This is the filter that
    #: answers "what did we sell of this medicine", and it reads the LINE, not a summary.
    medication_id: uuid.UUID | None = Query(default=None),
    #: A fragment of the name a line was SOLD under (invoice_items.sold_name), which is what
    #: the receipt printed. Searching the catalogue's current name instead would find a
    #: renamed medicine under a name no sale of it was ever made under.
    product: str | None = Query(default=None, max_length=120),
    offset: int = Query(default=0, ge=0, le=1_000_000),
    limit: int = Query(default=20, ge=1, le=50),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("sales.view")),
) -> dict[str, object]:
    """The branch's past sales: who sold what, to whom, and how it was paid.

    It began as the lookup behind «reprint a receipt» (a receipt could only be
    printed from the screen that had just made the sale). It is now also the read
    behind a sales page, because a second list of the same rows would drift from
    this one: the same filters, the same order, the same money.

    WHAT IT ANSWERS, per row: the seller (invoices.created_by), the customer (null
    on a walk-in, which is a fact about the sale and not a missing value), the day
    the document belongs to, the total, the one-word payment summary, and the
    tender lines themselves - so a split sale can be read as cash 25 + card 35
    instead of the word "mixed".

    FILTERS are all optional and all on the document's own facts: a fragment of the
    printed number (the paper is in a customer's hand and the last four digits are
    usually all anyone has), the business day range, the seller, the customer, and
    the payment summary. A voided sale is listed rather than hidden: "it exists and
    it is void" is the answer to a question about it, not silence.

    PAGING is offset/limit with the matching count in `meta.total`, because a sales
    screen that cannot say how many rows exist cannot say whether it is showing the
    day or the first twenty of it.
    """
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="The start of the range is after its end.",
        )

    filters = [
        Invoice.branch_id == branch_id,
        Invoice.invoice_type == "retail",
        Invoice.is_deleted.is_(False),
    ]
    if number and number.strip():
        filters.append(Invoice.invoice_number.ilike(f"%{number.strip()}%"))
    if date_from is not None:
        filters.append(Invoice.business_day >= date_from)
    if date_to is not None:
        filters.append(Invoice.business_day <= date_to)
    if seller_id is not None:
        filters.append(Invoice.created_by == seller_id)
    if customer_id is not None:
        filters.append(Invoice.customer_id == customer_id)
    if payment_method is not None:
        filters.append(Invoice.payment_method == payment_method)
    if status is not None:
        # A voided sale is listed rather than hidden when no status is asked for: "it
        # exists and it is void" is the answer to a question about it, not silence. When
        # the reader DOES ask for one status, that is the whole answer.
        filters.append(Invoice.status == status)
    if medication_id is not None:
        filters.append(
            Invoice.id.in_(
                select(InvoiceItem.invoice_id).where(
                    InvoiceItem.medication_id == medication_id,
                    InvoiceItem.is_deleted.is_(False),
                )
            )
        )
    if product and product.strip():
        filters.append(
            Invoice.id.in_(
                select(InvoiceItem.invoice_id).where(
                    InvoiceItem.sold_name.ilike(f"%{product.strip()}%"),
                    InvoiceItem.is_deleted.is_(False),
                )
            )
        )

    total = int(
        (
            await session.execute(select(func.count()).select_from(Invoice).where(*filters))
        ).scalar_one()
    )
    rows = list(
        (
            await session.execute(
                select(Invoice)
                .where(*filters)
                # created_at is not a total order: two sales rung in the same transaction
                # share a timestamp to the microsecond, and a list that can swap two rows
                # between renders moves the button under the cashier's finger - or repeats
                # a row across two pages. The invoice number is sequential per branch, so
                # it breaks the tie the way a reader expects: the later number first.
                .order_by(
                    Invoice.created_at.desc(), Invoice.invoice_number.desc(), Invoice.id.desc()
                )
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

    names: dict[uuid.UUID, str] = {}
    customer_ids = [r.customer_id for r in rows if r.customer_id is not None]
    if customer_ids:
        found = await session.execute(
            select(Customer.id, DataSubject.full_name)
            .join(DataSubject, DataSubject.id == Customer.subject_id)
            .where(Customer.id.in_(customer_ids))
        )
        names = dict(found.all())

    # The seller and the tenders are fetched for the PAGE, not per row: a sales list of
    # fifty rows must not be fifty-one queries.
    seller_names: dict[uuid.UUID, str] = {}
    seller_ids = [r.created_by for r in rows if r.created_by is not None]
    if seller_ids:
        found = await session.execute(
            select(User.id, User.full_name).where(User.id.in_(seller_ids))
        )
        seller_names = dict(found.all())

    tenders: dict[uuid.UUID, list[dict[str, str]]] = {}
    if rows:
        found = await session.execute(
            select(Payment.invoice_id, Payment.method, Payment.amount).where(
                Payment.invoice_id.in_([r.id for r in rows]),
                Payment.is_deleted.is_(False),
            )
            # The ledger records no tender SEQUENCE (a payment row carries no line
            # number), so the list is ordered by method and then id: stable between
            # renders, and honest about being an ordering rather than the order the
            # money was taken in.
            .order_by(Payment.invoice_id, Payment.method, Payment.id)
        )
        for invoice_id, method, amount in found.all():
            tenders.setdefault(invoice_id, []).append(
                {"method": str(method), "amount": f"{Decimal(amount):.2f}"}
            )

    # What each of these sales still owes. One read for the page, and none at all when
    # every row is a walk-in sale (an invoice with no customer cannot carry a debt).
    owed = await receivables_service.outstanding_by_invoice(session, [r.id for r in rows])

    def _settlement(row: Invoice) -> dict[str, str]:
        remaining = owed.get(row.id, Decimal("0.00"))
        if remaining < 0:  # a credit balance on one invoice is not a debt
            remaining = Decimal("0.00")
        settled = row.total - remaining
        if settled < 0:
            settled = Decimal("0.00")
        if remaining <= 0:
            word = "paid"
        elif settled <= 0:
            word = "unpaid"
        else:
            word = "partial"
        return {
            "paid": f"{settled:.2f}",
            "remaining": f"{remaining:.2f}",
            "payment_status": word,
        }

    return success_envelope(
        [
            {
                "id": str(r.id),
                "invoice_number": r.invoice_number,
                "business_day": r.business_day.isoformat(),
                "created_at": r.created_at.isoformat(),
                "total": f"{r.total:.2f}",
                "currency_code": r.currency_code,
                "status": r.status,
                "customer_id": str(r.customer_id) if r.customer_id else None,
                "customer_name": names.get(r.customer_id) if r.customer_id else None,
                "seller_id": str(r.created_by) if r.created_by else None,
                "seller_name": seller_names.get(r.created_by) if r.created_by else None,
                "payment_method": r.payment_method,
                "payments": tenders.get(r.id, []),
                **_settlement(r),
            }
            for r in rows
        ],
        meta={"page": offset // limit + 1, "total": total, "per_page": limit},
    )


@router.get("/invoices/{invoice_id}/receipt", response_model=InvoiceReceiptOut)
async def invoice_receipt(
    invoice_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("sales.view")),
) -> dict[str, object]:
    """Composed receipt as JSON — feeds the browser-print fallback and previews.

    `thermal_ready` tells the POS whether a direct ESC/POS print can succeed
    (80mm paper + a configured printer) without attempting one.
    """
    receipt = await receipt_service.load_invoice_receipt(session, invoice_id)
    cfg = get_app_settings()
    thermal_ready = receipt.paper_size == receipt_service.THERMAL_PAPER and bool(cfg.printer_host)
    return success_envelope(_receipt_json(receipt, thermal_ready=thermal_ready))


class PrintIn(BaseModel):
    """Optional overrides. printer_host/port default to the device .env config;
    open_drawer defaults to "the sale has a cash line" (the drawer opens only
    when cash actually changes hands — not for card-only sales or reprints)."""

    printer_host: str | None = Field(default=None, min_length=1, max_length=255)
    printer_port: int | None = Field(default=None, ge=1, le=65535)
    open_drawer: bool | None = None


@router.post("/invoices/{invoice_id}/print", response_model=PrintOut)
async def print_invoice(
    invoice_id: uuid.UUID,
    body: PrintIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = Depends(require_permission("sales.create")),
) -> dict[str, object]:
    """Print the invoice receipt to the ESC/POS printer (+ drawer pulse for cash).

    Thermal printing requires the branch paper size to be 80mm (E-PRN-003
    otherwise — the UI falls back to browser printing for A4/A5). The network
    send runs in a worker thread so the event loop never blocks on the socket.
    """
    enforce_csrf(request)
    receipt = await receipt_service.load_invoice_receipt(session, invoice_id)
    if receipt.paper_size != receipt_service.THERMAL_PAPER:
        raise ApiError(ErrorCode.PAPER_NOT_THERMAL, 409)

    cfg = get_app_settings()
    host = body.printer_host or cfg.printer_host
    if not host:
        raise ApiError(ErrorCode.PRINTER_NOT_CONFIGURED, 409)
    # Hardening (M11): a configured PRODUCTION device prints only to ITS printer —
    # a request-supplied host would otherwise be a LAN port-probe oracle
    # (E-PRN-002 vs. success reveals open ports to any sales.create holder).
    # Unconfigured devices keep the override for first-time setup/diagnostics.
    if (
        cfg.is_production
        and cfg.printer_host
        and body.printer_host
        and body.printer_host != cfg.printer_host
    ):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Printer host is fixed on this device."
        )
    port = body.printer_port or cfg.printer_port

    open_drawer = body.open_drawer if body.open_drawer is not None else receipt.has_cash_payment
    # Render through render_receipt, not build_receipt: the rendered object is
    # the only place the missing-glyph report survives. A drug name carrying a
    # codepoint the glyph table lacks is drawn as a visible box, so the sale and
    # the print both still succeed, but the counter has to be told, or the box
    # reaches the customer with nobody noticing.
    rendered = render_receipt(
        receipt_service.to_receipt_data(receipt),
        open_drawer=open_drawer,
        printer=resolve_printer(cfg.printer_model),
    )
    payload = rendered.payload
    missing_glyphs = [hex(codepoint) for codepoint in sorted(rendered.unsupported)]
    if missing_glyphs:
        logger.warning(
            "receipt for invoice %s printed with %d unsupported glyph(s): %s",
            invoice_id,
            len(missing_glyphs),
            ", ".join(missing_glyphs),
        )
    try:
        await asyncio.to_thread(
            send_raw, payload, host=host, port=port, timeout=cfg.printer_timeout_seconds
        )
    except OSError as exc:
        raise ApiError(ErrorCode.PRINTER_UNREACHABLE, 503) from exc
    return success_envelope(
        {
            "printed": True,
            "drawer": open_drawer,
            "bytes": len(payload),
            "missing_glyphs": missing_glyphs,
        }
    )
