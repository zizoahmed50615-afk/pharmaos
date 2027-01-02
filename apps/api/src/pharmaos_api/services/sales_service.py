"""Walking-skeleton sale flow (Phase 0 / M12).

One ATOMIC transaction covers: barcode resolution -> unit conversion ->
FEFO batch picking -> batch decrement + stock_movements entries ->
invoice + invoice_items. A crash mid-sale persists NOTHING (offline
correctness: no partial invoices — CLAUDE.md crash-recovery requirement).

Inventory rules enforced here (CLAUDE.md):
- batches are the only quantity truth; every change writes a stock_movement
- quantities converted to the SMALLEST unit via medication_packaging - FEFO: nearest expiry first
- no sale from a batch with status != 'active' or an expired batch (E-STK-002)
- insufficient stock -> E-STK-001, nothing persisted

P2-M8 — prescriptions + controlled substances (same one transaction):
- a requires_prescription medication needs a linked, valid prescription_item
  with enough remaining quantity (E-RX-001/002/003); dispensing increments the
  item's running total and the prescription's status is recomputed
- a controlled_substance medication ALWAYS writes an append-only
  controlled_substance_log row per batch slice, regardless of Rx linkage
"""

import datetime as dt
import hashlib
import json
import uuid
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.config import get_settings as get_app_settings
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.gs1 import Gs1ParseError, parse_gs1
from pharmaos_api.models import (
    BelowCostAcknowledgement,
    Branch,
    Customer,
    CustomerBranch,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    OversellVariance,
    StockMovement,
    User,
)
from pharmaos_api.security import disk_encryption
from pharmaos_api.services import (
    audit_service,
    cashier_service,
    catalog_service,
    config_service,
    controlled_substance_service,
    customer_service,
    ddi_service,
    discount_service,
    financial_redaction,
    numbering,
    pack_serial_service,
    payment_service,
    pos_draft_service,
    prescription_service,
    receivables_service,
    store_credit_service,
    tax_service,
)
from pharmaos_api.services.compliance import ereceipt_service, tt_service
from pharmaos_api.timeutil import pharmacy_today

_QTY = Decimal("0.001")


@dataclass(frozen=True)
class ScanResult:
    medication_id: uuid.UUID
    trade_name: str
    trade_name_ar: str | None
    packaging_id: uuid.UUID
    packaging_name_ar: str
    level: int
    selling_price: Decimal
    requires_prescription: bool
    controlled_substance: bool
    # The till knows before the sale whether this medicine needs a serial, and the
    # third value travels with it: unknown is not "no".
    requires_serial: str
    is_medicine: bool


@dataclass(frozen=True)
class SaleLine:
    """One cart line (M8 POS).
    Identification — one of:
       - barcode only: the scanned/default packaging level (skeleton behavior);
       - barcode + packaging_id: POS unit switching — the cashier scanned the pack
         but sells a different level (box/strip/tablet) of the SAME medication;
       - medication_id + packaging_id: name-search line (no barcode on hand).

       prescription_item_id (P2-M8): required when the resolved medication has
       requires_prescription=True (else E-RX-001); validated against the item's
       remaining quantity (else E-RX-002) and its parent prescription's status
       (else E-RX-003 / PRESCRIPTION_INVALID).
    """

    quantity: Decimal  # at the sold packaging level
    barcode: str | None = None
    medication_id: uuid.UUID | None = None
    packaging_id: uuid.UUID | None = None
    prescription_item_id: uuid.UUID | None = None
    # A sale may dispense more than the shelf records, when a human says so. The flag is per
    # line and explicit: a client cannot oversell by omitting it, only by setting it, and the
    # server still decides the numbers from its own locked rows. quantity_on_hand is what the
    # till believed it saw, recorded for the audit beside the server's own figure.
    acknowledge_oversell: bool = False
    quantity_on_hand: Decimal | None = None
    # A line whose price is below what its stock cost, acknowledged by the person at the counter.
    # Same shape and same reason as acknowledge_oversell: the server decides the figures from its
    # own locked rows, and the flag is explicit so a client cannot trip the rule by omitting it -
    # only by saying so. See `_BelowCostLine` for what happens when it is absent.
    acknowledge_below_cost: bool = False


@dataclass(frozen=True)
class PaymentLine:
    """One tender of a (possibly split) sale: how much was paid by which method.

    `amount=None` means "the rest of the total" (at most one line per sale), so a
    client never has to reproduce the server's rounding/VAT/loyalty math to the cent."""

    method: str
    amount: Decimal | None = None


@dataclass(frozen=True)
class ResolvedPayment:
    """A tender line after validation: the amount is always known."""

    method: str
    amount: Decimal


# Methods a sale can be tendered with. "credit" (آجل, WAVE 2 / D-03) leaves the
# line on the customer's account — only valid in `payments` with a customer whose
# credit limit allows it. "store_credit" (رصيد متجر, WAVE 2 / D-04) spends the
# customer's issued store credit — also needs a customer (and enough balance).
# "wallet" is an EXTERNAL e-wallet (InstaPay, a telco wallet, a bank's app) and
# "bank_transfer" is money into the pharmacy's account. Neither is store_credit,
# which is the pharmacy's own balance being spent: one is money received, the
# other is a liability settled.
SALE_PAYMENT_METHODS = ("cash", "card", "wallet", "bank_transfer", "credit", "store_credit")
# WAVE 2 / B19: the trade-in value of an exchange. NOT in SALE_PAYMENT_METHODS on
# purpose — a client can never tender a sale with "exchange" (that would be free
# money); the line exists only when create_sale is called by exchange_service
# with `exchange_credit_available`, which is the value of a credit note this
# transaction is creating.
EXCHANGE_PAYMENT_METHOD = "exchange"
LEGACY_PAYMENT_METHODS = ("cash", "card", "wallet", "bank_transfer")  # one-tender field
MIXED_PAYMENT_METHOD = "mixed"
_MAX_PAYMENT_LINES = len(SALE_PAYMENT_METHODS)
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class _BelowCostLine:
    """One sale slice whose revenue was below the cost that slice carried.

    The comparison is made per SLICE and in money, not per unit: a line can be sold at a packaging
    level whose price and whose batch cost are stated in different units, and dividing one by the
    other to compare them introduces a rounding nobody can audit. `revenue` is what the customer
    paid for exactly the units `item.qty_smallest` covers, and `cost_amount` is those same units at
    the batch's cost - so the difference is the loss, with no conversion in between.
    """

    item: InvoiceItem
    trade_name: str
    unit_cost: Decimal
    revenue: Decimal
    acknowledged: bool

    @property
    def cost_amount(self) -> Decimal:
        return (self.item.qty_smallest * self.unit_cost).quantize(_CENT, rounding=ROUND_HALF_UP)

    @property
    def loss(self) -> Decimal:
        return (self.cost_amount - self.revenue).quantize(_CENT, rounding=ROUND_HALF_UP)


def _below_cost_details(lines: list[_BelowCostLine], *, can_see_cost: bool) -> list[dict[str, str]]:
    """What the till is told about each below-cost line.

    The price is always named - it is on the shelf and on the customer's receipt, and a cashier
    cannot fix a price they cannot see. The COST is not: `reports.financial` is the one rule that
    decides who may see cost (services/financial_redaction.py), and a warning that leaks the
    landed cost of every product to every cashier is a disclosure, not a warning. Deny by
    default: the figures are added only when the caller holds the permission.
    """
    out: list[dict[str, str]] = []
    for line in lines:
        entry = {
            "medication_id": str(line.item.medication_id),
            "trade_name": line.trade_name,
            "quantity_smallest": str(line.item.qty_smallest),
            "price": str(line.revenue),
            "acknowledged": "true" if line.acknowledged else "false",
        }
        if can_see_cost:
            entry["unit_cost"] = str(line.unit_cost)
            entry["cost"] = str(line.cost_amount)
            entry["loss"] = str(line.loss)
        out.append(entry)
    return out


def _refuse_below_cost(
    lines: list[_BelowCostLine], *, refuse_by_policy: bool, can_see_cost: bool
) -> None:
    """Stop the sale if the branch refuses below-cost sales, or a line is unacknowledged.

    Called AFTER every line has been priced and picked, and BEFORE the invoice exists: nothing
    has been written that a rollback would have to undo, and the caller gets every offending line
    in one answer rather than one per attempt. The policy refusal is checked first and cannot be
    cleared by an acknowledgement - that is what "the owner said no" means.
    """
    if not lines:
        return
    if refuse_by_policy:
        raise ApiError(
            ErrorCode.SALE_BELOW_COST_REFUSED,
            409,
            details=_below_cost_details(lines, can_see_cost=can_see_cost),
        )
    unacknowledged = [line for line in lines if not line.acknowledged]
    if unacknowledged:
        raise ApiError(
            ErrorCode.SALE_BELOW_COST_ACK_REQUIRED,
            409,
            details=_below_cost_details(unacknowledged, can_see_cost=can_see_cost),
        )


def _validate_payment_lines(payments: list[PaymentLine], total: Decimal) -> list[ResolvedPayment]:
    """Authoritative check of split-tender lines against the server total.

    One line per method (a sale has at most one cash and one card tender),
    every amount strictly positive, and the lines must add up to the total to
    the cent — never more (no silent overpayment) and never less (an unpaid
    remainder must be an explicit `credit` line). One line may omit its amount to take
    whatever is left of the total."""
    if not payments or len(payments) > _MAX_PAYMENT_LINES:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid payment lines.")
    methods = [line.method for line in payments]
    if len(set(methods)) != len(methods) or any(m not in SALE_PAYMENT_METHODS for m in methods):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid payment method.")
    open_lines = [line for line in payments if line.amount is None]
    if len(open_lines) > 1:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Only one line may take the rest.")

    fixed: dict[str, Decimal] = {}
    for line in payments:
        if line.amount is None:
            continue
        amount = line.amount.quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= 0:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Payment amount must be positive."
            )
        fixed[line.method] = amount
    fixed_sum = sum(fixed.values(), Decimal("0.00"))
    resolved: list[ResolvedPayment] = []
    for line in payments:
        if line.amount is None:
            rest = (total - fixed_sum).quantize(_CENT, rounding=ROUND_HALF_UP)
            if rest <= 0:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED, 422, message="Nothing is left for the open line."
                )
            resolved.append(ResolvedPayment(method=line.method, amount=rest))
        else:
            resolved.append(ResolvedPayment(method=line.method, amount=fixed[line.method]))
    paid = sum((line.amount for line in resolved), Decimal("0.00"))
    if paid != total:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Payment lines must equal the sale total."
        )
    return resolved


# The owner's legal decision, isolated to one switch point: is a loyalty
# redemption a DISCOUNT (it reduces the consideration, so VAT is due on 90 of a
# 100 sale) or a MEANS OF PAYMENT (the consideration stays 100, so VAT is due on
# 100 and the points are simply how part of it was paid)? Default: discount,
# because the customer hands over less and the receipt shows the reduction.
# Flipping this changes the VAT base and nothing else: the money the customer
# pays and the points consumed are identical either way. A full means-of-payment
# representation would also have to split the payment across cash and points,
# which the invoice model does not carry yet.
LOYALTY_REDEMPTION_IS_A_DISCOUNT = True


def _sale_fingerprint(
    *,
    branch_id: uuid.UUID,
    lines: list[SaleLine],
    payment_method: str,
    tendered: Decimal | None,
    serials: list[str] | None,
    customer_id: uuid.UUID | None,
    redeem_points: int,
    ddi_ack_token: str | None,
    payments: list[PaymentLine] | None = None,
    discount_percent: Decimal | None = None,
    manual_discount: Decimal | None = None,
) -> str:
    """Canonical request identity used to make idempotency keys safe to reuse.

    The fingerprint intentionally covers every client-controlled sale input. A
    retry with the same key but a different basket/payment/customer is a conflict,
    not an invitation to return an unrelated invoice.
    """
    payload: dict[str, object] = {
        "branch_id": str(branch_id),
        "lines": [
            {
                "quantity": str(line.quantity),
                "barcode": line.barcode,
                "medication_id": str(line.medication_id) if line.medication_id else None,
                "packaging_id": str(line.packaging_id) if line.packaging_id else None,
                "prescription_item_id": (
                    str(line.prescription_item_id) if line.prescription_item_id else None
                ),
            }
            for line in lines
        ],
        "payment_method": payment_method,
        "tendered": str(tendered) if tendered is not None else None,
        "serials": serials,
        "customer_id": str(customer_id) if customer_id else None,
        "redeem_points": redeem_points,
        "ddi_ack_token": ddi_ack_token,
        # The discount is part of the request identity: the same key resent with a
        # different concession is a different sale and must conflict, not return
        # the first invoice. Normalised to cents so "5" and "5.00" are one value.
        "manual_discount": (
            str(manual_discount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if manual_discount is not None
            else None
        ),
    }
    if payments is not None:
        # Added only for split-tender payments so single-method fingerprints (and
        # any retry that straddles an upgrade) stay byte-identical to before.
        payload["payments"] = [
            [p.method, str(p.amount) if p.amount is not None else "rest"] for p in payments
        ]
    if discount_percent is not None:
        # Same rule as `payments`: only present when a manual discount is requested.
        # The approval TOKEN is deliberately excluded (a single-use secret, and the
        # retry that returns the original invoice must not depend on it).
        payload["discount_percent"] = str(discount_percent)
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _scan_result(medication: Medication, packaging: MedicationPackaging) -> ScanResult:
    return ScanResult(
        medication_id=medication.id,
        trade_name=medication.trade_name,
        trade_name_ar=medication.trade_name_ar,
        packaging_id=packaging.id,
        packaging_name_ar=packaging.name_ar,
        level=packaging.level,
        selling_price=packaging.selling_price,
        requires_prescription=medication.requires_prescription,
        controlled_substance=medication.controlled_substance,
        requires_serial=medication.requires_serial,
        is_medicine=medication.is_medicine,
    )


async def resolve_barcode(session: AsyncSession, barcode: str) -> ScanResult:
    """Exact barcode match — the fastest POS path (indexed; scan->display < 50ms)."""
    stmt = (
        select(MedicationBarcode, Medication)
        .join(Medication, Medication.id == MedicationBarcode.medication_id)
        .where(
            MedicationBarcode.barcode == barcode,
            MedicationBarcode.is_deleted.is_(False),
            Medication.is_deleted.is_(False),
            Medication.is_active.is_(True),
        )
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Unknown barcode.")
    barcode_row, medication = row

    packaging = await _resolve_sale_packaging(session, medication.id, barcode_row.packaging_id)
    return _scan_result(medication, packaging)


async def resolve_scan_code(session: AsyncSession, code: str) -> ScanResult:
    """POS scan entry point: exact barcode first (fast path), then a GS1
    DataMatrix fallback — Egyptian packs carry 2D codes (EDA track & trace),
    so a POS scanner may hand us a full GS1 element string instead of an EAN13.
    The embedded GTIN resolves via medications.gtin or a stored barcode."""
    try:
        return await resolve_barcode(session, code)
    except ApiError as unknown_barcode:
        try:
            pack = parse_gs1(code)
        except Gs1ParseError:
            raise unknown_barcode from None
        if pack.gtin is None:
            raise unknown_barcode from None
        medication = await catalog_service.find_by_gtin(session, pack.gtin)
        if medication is None or not medication.is_active:
            raise unknown_barcode from None
        packaging = await _resolve_sale_packaging(session, medication.id, None)
        return _scan_result(medication, packaging)


async def _get_sellable_packaging_of(
    session: AsyncSession, medication_id: uuid.UUID, packaging_id: uuid.UUID
) -> MedicationPackaging:
    """A packaging override is only valid for the SAME medication and must be
    sellable — a foreign or retired level would silently sell the wrong item."""
    packaging = await session.get(MedicationPackaging, packaging_id)
    if (
        packaging is None
        or packaging.is_deleted
        or packaging.medication_id != medication_id
        or not packaging.is_sellable
    ):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Packaging level does not belong to this medication or is not sellable.",
        )
    return packaging


async def _resolve_line(session: AsyncSession, line: SaleLine) -> ScanResult:
    """Resolve a SaleLine to its medication + sold packaging level (see SaleLine)."""
    if line.barcode:
        scan = await resolve_barcode(session, line.barcode)
        if line.packaging_id is None or line.packaging_id == scan.packaging_id:
            return scan
        packaging = await _get_sellable_packaging_of(session, scan.medication_id, line.packaging_id)
        return replace(
            scan,
            packaging_id=packaging.id,
            packaging_name_ar=packaging.name_ar,
            level=packaging.level,
            selling_price=packaging.selling_price,
        )

    if line.medication_id is None or line.packaging_id is None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Sale line needs a barcode or medication_id + packaging_id.",
        )
    medication = (
        await session.execute(
            select(Medication).where(
                Medication.id == line.medication_id,
                Medication.is_deleted.is_(False),
                Medication.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if medication is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Unknown medication.")
    packaging = await _get_sellable_packaging_of(session, medication.id, line.packaging_id)
    return _scan_result(medication, packaging)


async def _resolve_sale_packaging(
    session: AsyncSession, medication_id: uuid.UUID, packaging_id: uuid.UUID | None
) -> MedicationPackaging:
    """Barcode-linked level wins; otherwise the medication's default sale level."""
    if packaging_id is not None:
        packaging = await session.get(MedicationPackaging, packaging_id)
        if packaging is not None and not packaging.is_deleted and packaging.is_sellable:
            return packaging
    stmt = (
        select(MedicationPackaging)
        .where(
            MedicationPackaging.medication_id == medication_id,
            MedicationPackaging.is_deleted.is_(False),
            MedicationPackaging.is_sellable.is_(True),
        )
        .order_by(MedicationPackaging.is_default_sale.desc(), MedicationPackaging.level)
        .limit(1)
    )
    packaging = (await session.execute(stmt)).scalar_one_or_none()
    if packaging is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="No sellable packaging level.")
    return packaging


async def _next_invoice_number(session: AsyncSession, branch_id: uuid.UUID, day: dt.date) -> str:
    """INV-YYYYMMDD-NNNN, allocated from the branch-day counter.

    LOCAL device date — the pharmacy's daily sequence resets at local midnight
    (cash sessions and Z-reports are local-day concepts). The allocation itself
    lives in `services/numbering.py`, once for invoices, credit notes and
    purchase orders; this wrapper is the sale's name for it.
    """
    return await numbering.next_number(
        session, branch_id=branch_id, doc_type=numbering.INVOICE, day=day
    )


async def _insert_invoice(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    tax_profile_resolved: bool,
    fields: dict[str, object],
) -> Invoice:
    """Insert the invoice under a freshly allocated number.

    The recovery (one retry after moving the counter past the rows) is
    `numbering.insert_numbered`, shared with credit notes and purchase orders so
    there is one answer to a collision, not three.
    """
    # ONE CLOCK: the day is computed once, here, at issue - and the number's day
    # component comes from that same value. A device whose timezone changes later
    # cannot move the document to a second day, because the day is recorded on it.
    business_day = pharmacy_today()
    invoice: Invoice = await numbering.insert_numbered(
        session,
        branch_id=branch_id,
        doc_type=numbering.INVOICE,
        constraint="uq_invoices_number",
        allocate=lambda: _next_invoice_number(session, branch_id, business_day),
        build=lambda number: Invoice(
            branch_id=branch_id,
            invoice_number=number,
            business_day=business_day,
            tax_profile_resolved=tax_profile_resolved,
            **fields,
        ),
        conflict_message="Invoice number collision — retry the sale.",
    )
    return invoice


async def _last_known_unit_cost(
    session: AsyncSession, branch_id: uuid.UUID, medication_id: uuid.UUID
) -> tuple[Decimal, str, uuid.UUID | None]:
    """The unit cost of the most recently received batch of this medicine.

    Used to value an oversell variance. It must be a real number rather than zero: a zero cost
    on 354 units silently inflates the margin report, and the margin report is the figure the
    owner will believe. This branch first, then anywhere, because a medicine that has never
    been received here still has a cost somewhere and zero is the worse answer.
    """
    for scope, source in ((branch_id, "branch_last_batch"), (None, "other_branch_last_batch")):
        stmt = select(MedicationBatch.id, MedicationBatch.purchase_price).where(
            MedicationBatch.medication_id == medication_id,
            MedicationBatch.is_deleted.is_(False),
            MedicationBatch.purchase_price > 0,
        )
        if scope is not None:
            stmt = stmt.where(MedicationBatch.branch_id == scope)
        stmt = stmt.order_by(MedicationBatch.received_at.desc(), MedicationBatch.id.desc()).limit(1)
        row = (await session.execute(stmt)).first()
        if row is not None:
            return Decimal(row.purchase_price), source, row.id
    # No batch of this medicine anywhere carries a cost, and the catalog has no medicine-level
    # default to fall back to. Stated as 'none' rather than valued at zero and left looking like
    # a free unit - the CHECK constraint keeps a zero from claiming a batch as its source.
    return Decimal("0"), "none", None


def allocate_line_slices(
    *,
    line_quantity: Decimal,
    line_total: Decimal,
    line_vat: Decimal,
    slice_quantities: list[Decimal],
) -> list[tuple[Decimal, Decimal, Decimal]]:
    """Split ONE sale line across FEFO batch slices -> (display_qty, total, vat).

    The line's total and VAT are authoritative: every slice is rounded to the
    cent (display qty to 3 dp) proportionally, and the LAST slice takes the
    exact remainder, so the slices always sum to the line total, the line VAT
    and the line quantity - independent per-slice rounding can never drift a
    piaster (e.g. 24.99 x 3 = 74.97 over 15/15 units, or VAT 0.01 off).
    """
    needed = sum(slice_quantities, Decimal(0))
    out: list[tuple[Decimal, Decimal, Decimal]] = []
    alloc_q = Decimal("0.000")
    alloc_t = Decimal("0.00")
    alloc_v = Decimal("0.00")
    last = len(slice_quantities) - 1
    for i, q in enumerate(slice_quantities):
        if i == last:
            # Explicit 3 dp: the DB column rounds anyway, so make the rounding visible.
            disp = (line_quantity - alloc_q).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            tot, vat = line_total - alloc_t, line_vat - alloc_v
        else:
            disp = (line_quantity * q / needed).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            tot = (line_total * q / needed).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            vat = (line_vat * q / needed).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            # A slice's VAT can never exceed its own total.
            vat = min(vat, tot)
        alloc_q += disp
        alloc_t += tot
        alloc_v += vat
        out.append((disp, tot, vat))
    return out


def _apply_discount_to_items(items: list[InvoiceItem], discount: Decimal) -> None:
    """Push an invoice-level discount down onto the lines, VAT included.

    Each slice's total drops by its pro-rata share (last one absorbs the rounding
    so the shares add to exactly `discount`), then its VAT is re-extracted from
    the smaller total at the same rate. `unit_price` deliberately keeps the shelf
    price: the discount is an invoice-level concession, not a repricing of the
    catalogue, and the receipt shows both.
    """
    gross = sum((item.line_total for item in items), Decimal("0.00"))
    if gross <= 0 or not items:
        return
    allocated = Decimal("0.00")
    last = len(items) - 1
    for idx, item in enumerate(items):
        if idx == last:
            share = discount - allocated
        else:
            share = (discount * item.line_total / gross).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            allocated += share
        if share > item.line_total:
            share = item.line_total
        item.line_total = (item.line_total - share).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        _, item.tax_amount = tax_service.split_inclusive(item.line_total, item.tax_rate)


async def _refuse_serialised_sale_without_serials(
    session: AsyncSession, *, lines: list[SaleLine], serials: list[str] | None
) -> None:
    """Refuse a sale that dispenses a serial-required medicine with no serial captured.

    THE FLAG IS THREE-VALUED AND THE THIRD VALUE IS THE POINT. `required` refuses here.
    `not_required` passes. `unknown` passes, because every medicine that existed before
    the column did is unknown and blocking them all would stop the counter for a fact
    nobody has recorded - but it passes AS unknown, and the dispense payload carries
    that, so the EDA report can name the dispenses whose serial status nobody stated
    instead of counting them as unserialised. Unknown is never read as not_required.

    Coarse on purpose for now: `serials` is a sale-level list, so this refuses a sale
    that carries NO serial at all when one of its medicines requires one. Tying each
    serial to the line that dispensed it is the next step, and it is why this check
    lives at the top of the sale rather than inside it.
    """
    if serials:
        return
    med_ids = {line.medication_id for line in lines if line.medication_id is not None}
    barcodes = {line.barcode for line in lines if line.barcode}
    if not med_ids and not barcodes:
        return
    conditions = []
    if med_ids:
        conditions.append(Medication.id.in_(med_ids))
    if barcodes:
        conditions.append(
            Medication.id.in_(
                select(MedicationBarcode.medication_id).where(
                    MedicationBarcode.barcode.in_(barcodes)
                )
            )
        )
    rows = (
        await session.execute(
            select(Medication.id, Medication.trade_name, Medication.requires_serial).where(
                Medication.is_deleted.is_(False), or_(*conditions)
            )
        )
    ).all()
    required = [row for row in rows if row.requires_serial == "required"]
    if required:
        named = "، ".join(row.trade_name for row in required[:3])
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Serial required: {named}. Capture the serial before the sale.",
        )


async def create_sale(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    lines: list[SaleLine],
    cashier: User,
    payment_method: str = "cash",
    tendered: Decimal | None = None,
    expected_total: Decimal | None = None,
    serials: list[str] | None = None,
    customer_id: uuid.UUID | None = None,
    redeem_points: int = 0,
    manual_discount: Decimal | None = None,
    ddi_ack_token: str | None = None,
    idempotency_key: str | None = None,
    payments: list[PaymentLine] | None = None,
    discount_percent: Decimal | None = None,
    discount_approval_token: str | None = None,
    exchange_credit_available: Decimal | None = None,
    till_id: uuid.UUID | None = None,
    commit: bool = True,
) -> Invoice:
    """Create a completed sale invoice in ONE transaction (see module docstring).

    WAVE 2: `payments` (split tender, e.g. cash + card) replaces the single
    `payment_method`; the lines must sum to the server total. The invoice's
    `payment_method` is the method for one line and "mixed" for several; the money
    ledger (`payments` table) always carries the exact per-method lines.

    M10: the invoice links to the open cash session it lands in, which this call
    REQUIRES (17 Dec): a sale with no drawer is refused with E-CSH-005 before any
    stock or money moves, because a sale that belongs to no session cannot be
    reconciled at the end of a shift. The drawer is chosen till first, then the
    seller, then the branch's single open session (cashier_service.
    resolve_sale_drawer), so a till handed over mid-shift still puts the cash in
    the drawer it physically went into. The POS clears the refusal itself by
    opening the session from the sale screen. `tendered` persists the
    customer cash math (cash only; change = tendered − total).

    WAVE 2 / B19: `exchange_credit_available` is the value of the credit note the
    exchange flow is creating in THIS transaction. The trade-in is applied first
    (at most the sale total) and `payments` only has to cover the difference, so
    a 60.00 trade-in against a 100.00 sale is 60.00 exchange + 40.00 cash. It is
    never accepted from a client: the value comes from a return this transaction
    just booked. `commit=False` is for that flow: it leaves the refresh to the
    caller, which commits the return, the sale and the exchange row as one unit.

    THE CALLER OWNS THE TRANSACTION (626d922). `commit` no longer commits: the
    flag flushes and refreshes, and the boundary commits - the request for an
    HTTP route, `unit_of_work()` for a CLI or boot path, the caller for a test,
    which commits the session itself. The name is older than the rule; a caller
    outside a boundary that trusts it loses the sale when the session closes.
    """
    # A DISK THAT IS NOT ENCRYPTED DOES NOT TAKE A SALE (plan 4.11/4.12, decided 30 Dec 2026).
    # First, before stock, before the drawer, before anything is read: the decision is about this
    # device, and a sale refused after half a transaction is a worse answer than one refused at the
    # door. Reading, exporting and backup are untouched - they are other routes, and the licence's
    # read-only state already established that a device can lose the till and keep the records.
    disk_encryption.refuse_sale_if_unencrypted()
    if not lines:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Empty sale.")
    manual_percent = (
        discount_service.normalize_percent(discount_percent)
        if discount_percent is not None
        else None
    )

    branch = await session.get(Branch, branch_id)
    if branch is None or branch.is_deleted or not branch.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")

    # A MEDICINE THAT REQUIRES A SERIAL DOES NOT LEAVE THE SHELF WITHOUT ONE. Before
    # this check the product could show a serial once one was captured and could not
    # tell a line that needed one from a line that never did.
    await _refuse_serialised_sale_without_serials(session, lines=lines, serials=serials)

    # Enforce customer scope inside the service too. The desktop/CLI callers do
    # not pass through the HTTP branch guard, so transport-level authorization
    # cannot be the only protection for loyalty and customer history.
    if customer_id is not None and (cashier.role is None or cashier.role.code != "super_admin"):
        customer_exists = (
            await session.execute(
                select(Customer.id).where(
                    Customer.id == customer_id,
                    Customer.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if customer_exists is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown customer.")
        customer_branch = (
            await session.execute(
                select(CustomerBranch.id).where(
                    CustomerBranch.customer_id == customer_id,
                    CustomerBranch.branch_id == branch_id,
                    CustomerBranch.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if customer_branch is None:
            # A CUSTOMER WITH NO BRANCH BELONGS TO THE OWNER UNTIL THIS SALE (plan 4.5/4.6,
            # decided 30 Dec 2026). Until now the person exists only because the owner created
            # them - a new account, a transfer from the old system, a patient who asked at the
            # desk - and no cashier's branch has a claim on them yet. The first sale that names
            # them is what makes them a customer OF THIS BRANCH, so the membership is written
            # here, in the sale's own transaction: the same commit that takes the money records
            # who may see the account from now on, and a rolled-back sale assigns nothing.
            #
            # A CUSTOMER WHO BELONGS TO OTHER BRANCHES IS STILL REFUSED. That is not a missing
            # membership, it is a person another branch is serving, and a till in this branch
            # attaching a debt to them is exactly the cross-branch leak the check exists for.
            any_membership = (
                await session.execute(
                    select(CustomerBranch.id)
                    .where(
                        CustomerBranch.customer_id == customer_id,
                        CustomerBranch.is_deleted.is_(False),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if any_membership is not None:
                raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
            session.add(
                CustomerBranch(customer_id=customer_id, branch_id=branch_id, created_by=cashier.id)
            )
            await session.flush()
            await audit_service.record(
                session,
                AuditAction.CUSTOMER_BRANCHES_CHANGED,
                actor=cashier,
                branch_id=branch_id,
                entity_type="customer",
                entity_id=customer_id,
                metadata={"assigned_by": "first_sale", "branches": [str(branch_id)]},
            )

    fingerprint = _sale_fingerprint(
        branch_id=branch_id,
        lines=lines,
        payment_method=payment_method,
        tendered=tendered,
        serials=serials,
        customer_id=customer_id,
        redeem_points=redeem_points,
        ddi_ack_token=ddi_ack_token,
        payments=payments,
        discount_percent=manual_percent,
        manual_discount=manual_discount,
    )
    if idempotency_key is not None:
        # F-004: a retried request returns the original invoice (no second sale, no
        # second stock deduction). The advisory lock serialises two concurrent retries.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"idem:{branch_id}:{cashier.id}:{idempotency_key}"},
        )
        existing_rows = (
            (
                await session.execute(
                    select(Invoice)
                    .where(
                        Invoice.branch_id == branch_id,
                        Invoice.created_by == cashier.id,
                        Invoice.idempotency_key == idempotency_key,
                    )
                    .order_by(Invoice.created_at, Invoice.id)
                )
            )
            .scalars()
            .all()
        )
        if len(existing_rows) > 1:
            raise ApiError(
                ErrorCode.SYNC_CONFLICT,
                409,
                message="Idempotency key is ambiguous; contact support before retrying.",
            )
        if existing_rows:
            existing = existing_rows[0]
            if existing.idempotency_fingerprint != fingerprint:
                raise ApiError(
                    ErrorCode.SYNC_CONFLICT,
                    409,
                    message="Idempotency key was already used for a different sale.",
                )
            return existing

    # A sale belongs to a drawer and to a person (decided 17 Dec). Placed AFTER
    # the idempotency replay on purpose: a retry of a sale that already exists
    # must still answer with that invoice, even if the drawer was closed in the
    # meantime — refusing the retry would tell the cashier the sale failed while
    # the money and the stock had already moved.
    drawer = await cashier_service.resolve_sale_drawer(
        session, branch_id=branch_id, cashier_id=cashier.id, till_id=till_id
    )

    # Expiry is a LOCAL-date concept: a batch expired "yesterday" on the
    # pharmacy's clock must not sell, even while UTC is still on that date
    # (Egypt is UTC+2/+3 — a UTC date check would allow post-expiry sales
    # for a few hours after midnight).
    today = pharmacy_today()
    # P2-M6 — the branch's VAT profile (via its country); None => 0% VAT.
    tax_profile = await tax_service.resolve_for_branch(session, branch_id)
    branch_settings = await config_service.get_settings(session, branch_id)
    eta_enrolled = branch_settings is not None and branch_settings.eta_enrolled
    # NOTHING ABOUT THE TAX DOCUMENT MAY REFUSE A SALE (patches 17 and 18, and patch 10's rule).
    # The till used to consult three things here - the branch's nine-digit RIN and QR preference,
    # whether its tax profile is on the ETA e-receipt system, and whether its provisioning and
    # seller block are complete - and raised ApiError for each. All three are gone from this path
    # on purpose. A patient standing at the counter without their medicine is a harm you can see;
    # a receipt that reaches ETA a day late is a compliance problem the pharmacy can be told about,
    # and a pharmacy in its first week of enrolment is the normal state of an install, so refusing
    # here made the product unusable exactly when it was being installed.
    # Nothing is lost: the conditions are recorded where they belong. enqueue_for_invoice
    # (compliance/ereceipt_service.py:288) re-runs the provisioning and seller-block check inside
    # its own guard and writes the reason onto the queue row - including a missing RIN, which the
    # seller block names as tax_registration_no (seller.rin). The print path
    # (receipt_service.load_invoice_receipt) puts the same conditions on the paper as a sentence
    # naming what to fix. Do not put a raise back here: the tests that hold this rule are
    # test_an_enrolled_branch_with_an_empty_seller_block_can_still_sell_and_print and
    # test_a_legacy_enrolled_row_with_a_broken_field_still_sells_and_says_why.
    gross_total = Decimal("0.00")
    tax_total = Decimal("0.00")
    pending_items: list[InvoiceItem] = []
    # (item, quantity_sold, quantity_allocated, shortfall, unit_cost) per oversold line.
    pending_variances: list[
        tuple[InvoiceItem, Decimal, Decimal, Decimal, Decimal, str, uuid.UUID | None]
    ] = []
    pending_movements: list[StockMovement] = []
    # Slices sold below the cost they carried (20261222120000). Collected as the lines are
    # priced, refused after the last line, recorded with the invoice once its items have ids.
    pending_below_cost: list[_BelowCostLine] = []
    # The price each cart line was priced at, in the order the request carried them. Collected
    # for one reason: when `expected_total` disagrees with the total this function computed, the
    # refusal has to say WHICH line moved and by how much. Without it the till can only tell the
    # cashier that the total is different, and a cashier holding a customer's cash cannot act on
    # that - they need the line to re-quote. Built from the same `scan.selling_price` the invoice
    # is written from, so it cannot disagree with the figure that refused the sale.
    priced_lines: list[dict[str, str]] = []
    # P2-M8 — controlled-substance log entries (one per batch slice, written
    # after invoice_item ids resolve) and the set of prescriptions touched this
    # sale (status is recomputed once per prescription, after all lines).
    pending_controlled: list[tuple[InvoiceItem, uuid.UUID | None]] = []
    touched_prescriptions: set[uuid.UUID] = set()
    resolved_basket_items: list[tuple[str, str, Decimal]] = []
    # THE POSITION OF EACH LINE ON THE DOCUMENT, in the order the cashier rang it up. The
    # column existed and nothing in the sale path wrote it, so the printed receipt's line order
    # came from (created_at, id) - every line of one transaction shares NOW() to the
    # microsecond, so that order was the id's, which repeats and is not the cart's. One counter
    # over the ROWS, not over the cart lines: within a cart line the FEFO slices keep the order
    # the till picked them (20991231000000_line_no_pending_receiver_number), and the next cart
    # line starts after its last slice. A resumed held sale re-enters here and numbers its lines
    # from 1 again in the order it re-inserts them, which is the order the resume produced.
    next_line_no = 1

    for line in lines:
        if line.quantity <= 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
        # invoice_items.quantity / qty_smallest are NUMERIC(…,3): a quantity the
        # column cannot hold would be stored rounded while the money was computed
        # from the raw value, and a quantity that rounds to 0.000 smallest units
        # would charge the customer for a line that never moves stock.
        if line.quantity != line.quantity.quantize(_QTY, rounding=ROUND_HALF_UP):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="Quantity supports at most 3 decimal places.",
            )
        scan = await _resolve_line(session, line)
        resolved_basket_items.append(
            (str(scan.medication_id), str(scan.packaging_id), line.quantity)
        )
        factor = await catalog_service.smallest_unit_factor(session, scan.medication_id, scan.level)
        needed = (line.quantity * factor).quantize(_QTY, rounding=ROUND_HALF_UP)
        if needed <= 0:
            # The pack factor can shrink the line below the stored precision even
            # when the quantity itself was valid (a 0.0002 box of 5). Refuse it
            # instead of writing an invoice with no line and no stock movement.
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="Quantity is too small to sell at this packaging level.",
            )

        # P2-M8 — a prescription-required medication must link a prescription
        # item with enough remaining quantity; the item's dispensed total is
        # incremented now (rolls back with the whole sale on any later failure,
        # since nothing commits until the end).
        line_prescription_id: uuid.UUID | None = None
        if line.prescription_item_id is not None:
            rx_item = await prescription_service.get_item_for_update(
                session, line.prescription_item_id
            )
            if rx_item.branch_id != branch_id:  # F-001: no cross-branch prescriptions
                raise ApiError(ErrorCode.PRESCRIPTION_INVALID, 422)
            if rx_item.medication_id != scan.medication_id:
                raise ApiError(
                    ErrorCode.PRESCRIPTION_INVALID,
                    422,
                    message="Prescription item does not match this medication.",
                )
            rx_remaining = rx_item.prescribed_qty_smallest - rx_item.dispensed_qty_smallest
            if needed > rx_remaining:
                raise ApiError(ErrorCode.PRESCRIPTION_EXCEEDED, 409)
            rx_item.dispensed_qty_smallest = rx_item.dispensed_qty_smallest + needed
            rx_item.updated_by = cashier.id
            line_prescription_id = rx_item.prescription_id
            touched_prescriptions.add(rx_item.prescription_id)
        elif scan.requires_prescription:
            raise ApiError(ErrorCode.PRESCRIPTION_REQUIRED, 422)

        # FEFO: nearest expiry first; lock candidate rows for this transaction.
        # Held units are inside the lot but not sellable (a customer return waiting
        # for inspection, 20261217001000), so they are neither a candidate row nor
        # part of the available figure the sufficiency check reads.
        stmt = (
            select(MedicationBatch)
            .where(
                MedicationBatch.branch_id == branch_id,
                MedicationBatch.medication_id == scan.medication_id,
                MedicationBatch.is_deleted.is_(False),
                MedicationBatch.status == "active",
                MedicationBatch.expiry_date >= today,
                MedicationBatch.quantity > MedicationBatch.held_quantity,
            )
            .order_by(MedicationBatch.expiry_date, MedicationBatch.received_at, MedicationBatch.id)
            # Row lock held to the end of this transaction. C7's race test does not isolate it:
            # see its docstring.
            .with_for_update()
        )
        batches = list((await session.execute(stmt)).scalars())
        available = sum((b.quantity - b.held_quantity for b in batches), Decimal(0))
        oversell_shortfall = Decimal("0.000")

        if available < needed:
            # WAS THIS PRODUCT EVER RECEIVED HERE? A product the pharmacy added to its catalogue
            # and has never received has no batch rows and no cache row. Nothing is short - nothing
            # was ever stocked - and the remedy is to receive the delivery, not to order more, so
            # it answers with its own code instead of E-STK-001. Asked first because neither of the
            # questions below can be true on a product with no batches at all. An acknowledged
            # oversell still goes through: a cashier holding the box outranks the map here too.
            if not line.acknowledge_oversell:
                ever_received = (
                    await session.execute(
                        select(func.count())
                        .select_from(MedicationBatch)
                        .where(
                            MedicationBatch.branch_id == branch_id,
                            MedicationBatch.medication_id == scan.medication_id,
                            MedicationBatch.is_deleted.is_(False),
                        )
                    )
                ).scalar_one()
                # NO STOCK AND NO RECEIPT, not "no receipt". Stock legitimately exists without a
                # receipt row - opening stock on a switch, a migrated balance from the old system,
                # an import - and the first morning after a pharmacy switches, every imported shelf
                # would otherwise read as never received. So the guard asks the cache too: a shelf
                # the cache claims stock for is not a shelf nobody received, and where the cache and
                # batch truth disagree the disagreement code is the diagnostic a pharmacist can act
                # on, so it stays the answer when anything at all says there is stock here.
                from pharmaos_api.services import inventory_service as _inv

                claimed_stock = await _inv.get_cached_quantity(
                    session, branch_id=branch_id, medication_id=scan.medication_id
                )
                if ever_received == 0 and (claimed_stock is None or claimed_stock <= 0):
                    raise ApiError(
                        ErrorCode.STOCK_NOT_RECEIVED,
                        409,
                        details={"medication_id": str(scan.medication_id)},
                    )
            # WHICH shortage is this? E-STK-002 (expired/quarantined) is a different problem
            # from E-STK-001 (not enough) and sends the pharmacist to a different screen, so
            # the question is not "does a blocked batch exist somewhere" - it is "would the
            # blocked stock have COVERED this sale". Counting rows answered the first
            # question and reported a plain shortfall of 480 against 126 as an expiry problem
            # whenever the medicine happened to have one expired batch in the branch.
            blocked_qty_stmt = select(
                func.coalesce(
                    func.sum(MedicationBatch.quantity - MedicationBatch.held_quantity),
                    Decimal(0),
                )
            ).where(
                MedicationBatch.branch_id == branch_id,
                MedicationBatch.medication_id == scan.medication_id,
                MedicationBatch.is_deleted.is_(False),
                MedicationBatch.quantity > MedicationBatch.held_quantity,
                (MedicationBatch.status != "active") | (MedicationBatch.expiry_date < today),
            )
            blocked_qty = (await session.execute(blocked_qty_stmt)).scalar_one()
            # Precedence, decided rather than incidental: when the blocked stock WOULD have
            # covered the sale, releasing or replacing it is the fix, so that is the answer
            # even if the quantity is short as well. When it would not have covered it, no
            # amount of valid stock exists and the answer is the quantity.
            details: dict[str, str] | None = None
            if available + blocked_qty >= needed:
                code = ErrorCode.BATCH_EXPIRED
            else:
                # THE THIRD ANSWER, and it is a different problem from both: the shelf's own
                # screens read branch_inventory.cached_quantity, and this gate reads the batch
                # rows. They are supposed to be the same number - the cache is derived from
                # these rows and rebuilt at boot and on a cadence - but a support fix in SQL, a
                # partial restore or a hand-run script can leave the cache claiming stock no
                # batch holds. Answering E-STK-001 there tells the pharmacist to buy stock the
                # screen already shows, so the refusal names the disagreement instead, with
                # both figures, and the fix is to reconcile the two records rather than to
                # order more.
                from pharmaos_api.services import inventory_service

                cached = await inventory_service.get_cached_quantity(
                    session, branch_id=branch_id, medication_id=scan.medication_id
                )
                claimed = cached if cached is not None else Decimal(0)
                if claimed > available + blocked_qty:
                    code = ErrorCode.STOCK_RECORDS_DISAGREE
                    details = {
                        "medication_id": str(scan.medication_id),
                        "cached_quantity": str(claimed),
                        "sellable_quantity": str(available),
                        "blocked_quantity": str(blocked_qty),
                    }
                else:
                    code = ErrorCode.STOCK_INSUFFICIENT
            if not line.acknowledge_oversell:
                raise ApiError(code, 409, details=details)
            # Acknowledged: the shelf holds less than the sale and a human decided the sale
            # goes ahead, because the map was wrong and the shelf was right. The difference is
            # a VARIANCE - not a debt, not a backorder - and it is written below as its own
            # invoice slice with no batch plus a row in oversell_variances.
            oversell_shortfall = needed - available

        line_total = (line.quantity * scan.selling_price).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        gross_total += line_total
        priced_lines.append(
            {
                "medication_id": str(scan.medication_id),
                "packaging_id": str(scan.packaging_id),
                "quantity": str(line.quantity),
                "unit_price": str(scan.selling_price),
                "line_total": str(line_total),
            }
        )
        line_rate = tax_service.rate_for(tax_profile, is_medicine=scan.is_medicine)
        _, line_vat = tax_service.split_inclusive(line_total, line_rate)
        # FEFO pass: decide each batch slice first so the money can be allocated
        # across ALL slices at once (line total and line VAT are authoritative).
        remaining = needed
        picked: list[tuple[MedicationBatch, Decimal]] = []
        for batch in batches:
            if remaining <= 0:
                break
            slice_qty = min(batch.quantity - batch.held_quantity, remaining)
            batch.quantity = batch.quantity - slice_qty
            if batch.quantity == 0:
                batch.status = "depleted"
            remaining -= slice_qty
            picked.append((batch, slice_qty))
        # The unbatched shortfall is the LAST slice of the same allocation, so the slices still
        # sum to the line total, the line VAT and the line quantity to the piaster - the
        # property allocate_line_slices exists for. Allocating it separately would be a second
        # rounding of the same money.
        slice_quantities = [q for _, q in picked]
        if oversell_shortfall > 0:
            slice_quantities = [*slice_quantities, oversell_shortfall]
        allocations = allocate_line_slices(
            line_quantity=line.quantity,
            line_total=line_total,
            line_vat=line_vat,
            slice_quantities=slice_quantities,
        )
        tax_total += line_vat
        for (batch, slice_qty), (slice_display, slice_total, slice_vat) in zip(
            picked, allocations[: len(picked)], strict=True
        ):
            pending_items.append(
                InvoiceItem(
                    branch_id=branch_id,
                    medication_id=scan.medication_id,
                    packaging_id=scan.packaging_id,
                    batch_id=batch.id,
                    line_no=next_line_no,
                    # NAME SNAPSHOT: the name the customer is being sold under, frozen on the
                    # line. A later rename in the catalogue must not rewrite this sale.
                    sold_name=scan.trade_name_ar or scan.trade_name,
                    quantity=slice_display,
                    qty_smallest=slice_qty,
                    unit_price=scan.selling_price,
                    line_total=slice_total,
                    # COGS snapshot: freeze this batch's CURRENT unit cost into the
                    # slice — later price corrections must not rewrite this sale.
                    unit_cost=batch.purchase_price,
                    tax_rate=line_rate,
                    tax_amount=slice_vat,
                    created_by=cashier.id,
                )
            )
            next_line_no += 1
            # BELOW COST, per slice: this slice's revenue against these same units at the
            # batch's own cost. Both figures are money for exactly qty_smallest units, so the
            # comparison needs no unit conversion and the difference is the loss.
            slice_cost = (slice_qty * batch.purchase_price).quantize(_CENT, rounding=ROUND_HALF_UP)
            if slice_total < slice_cost:
                pending_below_cost.append(
                    _BelowCostLine(
                        item=pending_items[-1],
                        trade_name=scan.trade_name,
                        unit_cost=batch.purchase_price,
                        revenue=slice_total,
                        acknowledged=line.acknowledge_below_cost,
                    )
                )
            # P2-M8 — one controlled-substance register row per batch slice
            # (mirrors the existing per-slice stock_movements granularity);
            # written after invoice_item ids resolve, below.
            if scan.controlled_substance:
                pending_controlled.append((pending_items[-1], line_prescription_id))
            from pharmaos_api.services.inventory_service import (
                movement_unit_cost as _movement_cost,
            )

            pending_movements.append(
                StockMovement(
                    branch_id=branch_id,
                    batch_id=batch.id,
                    movement_type="sale_out",
                    # THE COST THE UNITS CARRIED AS THEY LEFT, frozen here because the movement is
                    # append-only. None when the batch's cost has no recorded provenance. The import
                    # is local because this module does not import inventory_service at module
                    # level - it takes it inside the functions that need it, and a name imported in
                    # one branch of a function is local to the whole of it.
                    unit_cost=_movement_cost(batch),
                    quantity_delta=-slice_qty,
                    reference_type="invoice",
                    created_by=cashier.id,
                )
            )
            # Derived cache maintained in the SAME transaction (CLAUDE.md). Recomputed from
            # the batch rows rather than nudged by the slice: a running total can drift, and
            # this is the same upsert the receive and adjust paths use.
            from pharmaos_api.services.inventory_service import recompute_cached_quantity

            await recompute_cached_quantity(session, branch_id, scan.medication_id)

        if oversell_shortfall > 0:
            # THE UNBATCHED SLICE. It carries the rest of the money, no batch, and no stock
            # movement: nothing came off a batch, and the derived cache must read zero rather
            # than negative - a negative on-hand is not a quantity, it is a complaint.
            unbatched_display, unbatched_total, unbatched_vat = allocations[-1]
            last_cost, cost_source, cost_batch_id = await _last_known_unit_cost(
                session, branch_id, scan.medication_id
            )
            unbatched_item = InvoiceItem(
                branch_id=branch_id,
                medication_id=scan.medication_id,
                packaging_id=scan.packaging_id,
                batch_id=None,
                line_no=next_line_no,
                unbatched_quantity=oversell_shortfall,
                # The oversell slice carries the same name as the slices around it: it is the
                # same cart line, and the receipt merges them back into one printed line.
                sold_name=scan.trade_name_ar or scan.trade_name,
                quantity=unbatched_display,
                qty_smallest=oversell_shortfall,
                unit_price=scan.selling_price,
                line_total=unbatched_total,
                # THE SAME COST AS THE VARIANCE ROW, because the P&L and the margin report read
                # THIS column, not the variance table. Two figures for one fact drift, and the
                # one the owner believes is the margin report.
                unit_cost=last_cost,
                tax_rate=line_rate,
                tax_amount=unbatched_vat,
                created_by=cashier.id,
            )
            pending_items.append(unbatched_item)
            next_line_no += 1
            # The unbatched slice carries the last known cost, the same figure the item does, so
            # it is judged by the same rule as a real slice.
            unbatched_cost = (oversell_shortfall * last_cost).quantize(
                _CENT, rounding=ROUND_HALF_UP
            )
            if unbatched_total < unbatched_cost:
                pending_below_cost.append(
                    _BelowCostLine(
                        item=unbatched_item,
                        trade_name=scan.trade_name,
                        unit_cost=last_cost,
                        revenue=unbatched_total,
                        acknowledged=line.acknowledge_below_cost,
                    )
                )
            if scan.controlled_substance:
                pending_controlled.append((unbatched_item, line_prescription_id))
            pending_variances.append(
                (
                    unbatched_item,
                    needed,
                    sum((q for _, q in picked), Decimal("0.000")),
                    oversell_shortfall,
                    last_cost,
                    cost_source,
                    cost_batch_id,
                )
            )

    # BELOW COST — decided once, with every offending line in the answer. Placed here, after the
    # last line is priced and before the invoice exists: the till gets one refusal it can act on
    # rather than a different one per attempt, and a refusal leaves nothing behind to undo.
    _refuse_below_cost(
        pending_below_cost,
        refuse_by_policy=(
            branch_settings is not None and bool(branch_settings.refuse_sales_below_cost)
        ),
        can_see_cost=await financial_redaction.can_see_financial(session, cashier),
    )

    # P2-M8 — re-derive each touched prescription's status now that every
    # line's dispensed_qty_smallest increment is applied (still no commit).
    for prescription_id in touched_prescriptions:
        await prescription_service.recompute_status(session, prescription_id)

    # P2-M6 — prices are VAT-INCLUSIVE: the customer total stays the sum of gross
    # line prices; VAT is extracted into tax_amount and subtotal is the net.
    # P2-M5 (review C3) — loyalty redemption applied as a flat discount off the
    # VAT-inclusive gross (10 pts = 1 currency unit). Requires a customer; cannot
    # exceed the sale. The points are consumed after the invoice flushes (below),
    # atomically with the sale.
    loyalty_discount = Decimal("0.00")
    if redeem_points > 0:
        if customer_id is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Redemption requires a customer."
            )
        loyalty_discount = customer_service.discount_for_points(redeem_points)
        if loyalty_discount > gross_total:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Redemption exceeds the sale total."
            )
    # Two ways to concede a manual discount, kept from the two lineages:
    #
    # * discount_percent (WAVE 2 / D-05) — the caller's own authority (a manager,
    #   or a pharmacist within the branch ceiling) or a single-use manager
    #   approval bound to this exact percent.
    # * manual_discount (Wave 1) — an exact amount, allowed only to an account
    #   holding the sales.discount grant and only inside the branch's
    #   max_discount_percent cap.
    #
    # They are alternatives, never both: each is a complete statement of the same
    # concession, and accepting two would let a caller stack two different limits.
    if manual_percent is not None and manual_discount is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Send either discount_percent or manual_discount, not both.",
        )
    # `discount_amount` stays the TOTAL discount (loyalty + manual) so returns'
    # paid-ratio and the high_discount alert keep working.
    manual_amount = Decimal("0.00")
    discount_approver_id: uuid.UUID | None = None
    approval_row = None
    cap_percent = Decimal("0.00")
    allowed: Decimal | None = None
    if manual_percent is not None:
        manual_amount = discount_service.amount_for(gross_total, manual_percent)
        if await discount_service.has_own_authority(session, cashier, branch_id, manual_percent):
            discount_approver_id = cashier.id
        else:
            approval_row = await discount_service.lock_valid_approval(
                session,
                raw_token=discount_approval_token,
                requester=cashier,
                branch_id=branch_id,
                percent=manual_percent,
            )
            discount_approver_id = approval_row.approved_by
        if loyalty_discount + manual_amount > gross_total:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Discounts exceed the sale total."
            )
    elif manual_discount is not None:
        # A cashier-granted discount, capped by the branch's policy. The cap is a
        # percentage of the pre-discount gross; a branch with no settings row (or
        # the schema default of 0) allows none, which is the safe default rather
        # than an open door.
        from pharmaos_api.services.config_service import get_settings as get_branch_settings

        manual_amount = manual_discount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if manual_amount > 0:
            # Two independent gates, both required: WHO may concede (the
            # sales.discount grant, from the permission matrix seeded out of
            # packages/shared/permissions.ts) and HOW MUCH this branch allows (the
            # cap below). A cashier holds neither by default, and a custom role
            # that is granted the permission still cannot exceed the branch cap.
            #
            # The permission is checked FIRST, before any amount validation: with
            # the total check ahead of it, an unprivileged caller could
            # binary-search a sale's gross from which error came back (422 above
            # the total, 403 below it). The refusal an unprivileged caller gets
            # must not depend on the amount at all.
            from pharmaos_api.deps import user_has_permission

            if not await user_has_permission(session, cashier, "sales.discount"):
                raise ApiError(
                    ErrorCode.PERMISSION_DENIED,
                    403,
                    message="This account may not grant a manual discount.",
                )
            if manual_amount > gross_total:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED, 422, message="Discount exceeds the sale total."
                )
            # Two concessions, one ceiling. A loyalty redemption and an exact
            # amount are each checked against the gross on their own, so without
            # this line a 60.00 sale could take 500 points (50.00) AND a 50.00
            # discount and compute a total of -40.00. The database refuses that
            # row (chk_invoice_amounts), and the refusal used to reach the till as
            # "invoice number collision - retry the sale". The percent path above
            # already had the check; this path did not.
            if loyalty_discount + manual_amount > gross_total:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED, 422, message="Discounts exceed the sale total."
                )
            branch_settings = await get_branch_settings(session, branch_id)
            cap_percent = (
                Decimal(branch_settings.max_discount_percent)
                if branch_settings is not None
                else Decimal("0.00")
            )
            allowed = (gross_total * cap_percent / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if manual_amount > allowed:
                raise ApiError(
                    ErrorCode.DISCOUNT_LIMIT_EXCEEDED,
                    422,
                    message=(
                        f"Discount {manual_amount} exceeds the branch limit of "
                        f"{cap_percent}% ({allowed} on this sale)."
                    ),
                    details=[
                        {
                            "max_discount_percent": str(cap_percent),
                            "max_discount_amount": str(allowed),
                        }
                    ],
                )
            # An amount concession is authorised by the account that granted it,
            # so the invoice records that account the same way the percent path
            # records its approver.
            discount_approver_id = cashier.id

    # What the customer gets off, and what the tax is due on. VAT is charged on
    # the consideration actually received, so a discount granted at the moment of
    # sale shrinks the taxable base; the switch above decides whether the loyalty
    # redemption does too.
    discount_amount = loyalty_discount + manual_amount
    vat_reducing_discount = manual_amount + (
        loyalty_discount if LOYALTY_REDEMPTION_IS_A_DISCOUNT else Decimal("0.00")
    )
    total = (gross_total - discount_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # Allocate the discount across the lines and recompute each line's VAT from
    # its own rate, so the per-line snapshots (what the VAT return and the
    # e-receipt report) sum to the invoice and subtotal + tax == total.
    if vat_reducing_discount > 0:
        _apply_discount_to_items(pending_items, vat_reducing_discount)
        tax_amount = sum((item.tax_amount for item in pending_items), Decimal("0.00"))
        net_subtotal = (gross_total - vat_reducing_discount - tax_amount).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        tax_amount = tax_total
        net_subtotal = (gross_total - tax_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # The price that was on the screen when the cashier took the money. Without
    # this a price that moved under a full cart posts silently (the request
    # carries no prices, the server prices at submit) and the gap only surfaces
    # at the drawer count. Refusing is better than warning: the cashier has
    # already taken the cash, so the sale must not post at a different total than
    # the customer was told. 409 lets the client re-price and re-confirm.
    #
    # E-PRC-001, not E-SYN-001: the till reads E-SYN-001 as "invoice number conflict - retry the
    # sale", and a retry with the new total is exactly what this guard exists to prevent. The
    # details carry the lines at the price this refusal used, so the till re-prices from the same
    # computation that refused it instead of asking the catalogue a second time and hoping the two
    # agree - two pricing sources is how a cart ends up re-quoted at a third figure.
    if expected_total is not None:
        shown_total = expected_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if shown_total != total:
            raise ApiError(
                ErrorCode.PRICE_CHANGED,
                409,
                message="The total changed since the cart was priced - re-check it.",
                details=[
                    {
                        "expected_total": str(shown_total),
                        "server_total": str(total),
                        "currency_code": branch.currency_code,
                        "lines": priced_lines,
                    }
                ],
            )

    # M10 — customer cash carry-through (validated against the AUTHORITATIVE total).
    # WAVE 2: normalise to payment lines. A legacy single-method sale is one line
    # for the whole total; split tender is validated against the same total.
    if exchange_credit_available is not None:
        # WAVE 2 / B19 — the exchange tender comes first and is capped at the
        # sale total; the caller's lines only have to cover what is left.
        available = Decimal(exchange_credit_available).quantize(_CENT, rounding=ROUND_HALF_UP)
        if available <= 0:
            raise ApiError(ErrorCode.EXCHANGE_EMPTY, 422)
        applied = min(available, total).quantize(_CENT, rounding=ROUND_HALF_UP)
        remainder = (total - applied).quantize(_CENT, rounding=ROUND_HALF_UP)
        if remainder > 0:
            if not payments:
                raise ApiError(ErrorCode.EXCHANGE_DIFFERENCE_UNSETTLED, 422)
            payment_lines = _validate_payment_lines(payments, remainder)
        else:
            if payments:
                raise ApiError(
                    ErrorCode.EXCHANGE_DIFFERENCE_UNSETTLED,
                    422,
                    message="The trade-in covers the whole sale; nothing is left to pay.",
                )
            payment_lines = []
        payment_lines = [
            ResolvedPayment(method=EXCHANGE_PAYMENT_METHOD, amount=applied)
        ] + payment_lines
        stored_method = payment_lines[0].method if len(payment_lines) == 1 else MIXED_PAYMENT_METHOD
    elif payments is not None:
        payment_lines = _validate_payment_lines(payments, total)
        stored_method = payment_lines[0].method if len(payment_lines) == 1 else MIXED_PAYMENT_METHOD
    else:
        if payment_method not in LEGACY_PAYMENT_METHODS:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid payment method.")
        payment_lines = [ResolvedPayment(method=payment_method, amount=total)]
        stored_method = payment_method
    cash_due = sum((p.amount for p in payment_lines if p.method == "cash"), Decimal("0.00"))

    tendered_amount: Decimal | None = None
    change_amount: Decimal | None = None
    if tendered is not None:
        if cash_due <= 0:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Tendered applies to cash sales only."
            )
        tendered_amount = tendered.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        # Change is owed on the CASH portion only (a card tender is exact).
        if tendered_amount < cash_due:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Tendered is below the total.")
        change_amount = (tendered_amount - cash_due).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    # M10 — the drawer this sale belongs to, taken by the gate above: a sale
    # outside a session is now impossible, not merely uncounted.
    invoice = await _insert_invoice(
        session,
        branch_id=branch_id,
        tax_profile_resolved=tax_profile is not None,
        fields={
            "invoice_type": "retail",
            "status": "completed",
            "currency_code": branch.currency_code,
            "subtotal": net_subtotal,
            "discount_amount": discount_amount,
            "manual_discount_percent": manual_percent,
            "discount_approved_by": discount_approver_id,
            "tax_amount": tax_amount,
            "total": total,
            "payment_method": stored_method,
            "cash_session_id": drawer.id,
            "tendered_amount": tendered_amount,
            "change_amount": change_amount,
            "created_by": cashier.id,
            "idempotency_key": idempotency_key,
            "idempotency_fingerprint": fingerprint if idempotency_key is not None else None,
            # THE PAPER'S IDENTITY, FROZEN HERE (20261229000600). The settings row is read a few
            # lines above for the e-receipt decision; this is the same row, recorded on the sale so
            # a reprint does not print whatever the branch is called by then.
            "issuer_snapshot": config_service.issuer_identity(branch_settings),
            # THE TAX SYSTEM THIS SALE IS ISSUED UNDER, ON THE DOCUMENT (20261229000700). The
            # return path used to re-resolve the branch profile at return time, so a profile
            # changed in between skipped the credit note with no row and no reason.
            "einvoice_system": tax_profile.einvoice_system if tax_profile is not None else None,
        },
    )

    if approval_row is not None:
        discount_service.mark_consumed(approval_row, invoice.id)
    for item in pending_items:
        item.invoice_id = invoice.id
    for movement in pending_movements:
        movement.reference_id = invoice.id
    session.add_all(pending_items)
    session.add_all(pending_movements)
    if pending_variances:
        # The variance row references the invoice item that carries the shortfall, so it needs
        # that row's id: flush inside the same transaction, never a second one.
        await session.flush()
        for (
            item,
            sold,
            allocated,
            shortfall,
            unit_cost,
            cost_source,
            cost_batch_id,
        ) in pending_variances:
            session.add(
                OversellVariance(
                    branch_id=branch_id,
                    invoice_id=invoice.id,
                    invoice_item_id=item.id,
                    medication_id=item.medication_id,
                    quantity_sold=sold,
                    quantity_allocated=allocated,
                    shortfall=shortfall,
                    unit_cost=unit_cost,
                    shortfall_value=(shortfall * unit_cost).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    ),
                    # The provenance travels with the cost: a figure without it is unanswerable
                    # two years later, which is the same failure as a refusal code that does not
                    # name the permission it refused on.
                    unit_cost_source=cost_source,
                    unit_cost_batch_id=cost_batch_id,
                    acknowledged_by=cashier.id,
                )
            )

    if pending_below_cost:
        # The row needs the invoice item's id, so flush first (the variance branch above may
        # already have done it). Same transaction as the sale, always: an acknowledgement that
        # outlives a failed sale records a decision about something that never happened, and one
        # written afterwards can be lost while the sale stands.
        await session.flush()
        for fact in pending_below_cost:
            session.add(
                BelowCostAcknowledgement(
                    branch_id=branch_id,
                    invoice_id=invoice.id,
                    invoice_item_id=fact.item.id,
                    medication_id=fact.item.medication_id,
                    batch_id=fact.item.batch_id,
                    quantity_smallest=fact.item.qty_smallest,
                    unit_cost=fact.unit_cost,
                    cost_amount=fact.cost_amount,
                    revenue_amount=fact.revenue,
                    loss_amount=fact.loss,
                    acknowledged_by=cashier.id,
                    created_by=cashier.id,
                    updated_by=cashier.id,
                )
            )

    # DDI-M5: recompute authoritative check_hash inside create_sale transaction and
    # atomically consume the single-use ack token when alerts exist or token is supplied.
    ddi_med_ids = list(dict.fromkeys(uuid.UUID(m) for m, _, _ in resolved_basket_items))
    reviewed_mappings = await ddi_service.load_effective_medication_ingredients(
        session, ddi_med_ids
    )
    ddi_ingredients: list[str] = []
    unmapped_meds: list[str] = []
    for med_uuid in ddi_med_ids:
        mapped = reviewed_mappings.get(med_uuid)
        if mapped:
            ddi_ingredients.extend(mapped)
        else:
            unmapped_meds.append(str(med_uuid))
    ddi_settings = get_app_settings()
    ddi_result = ddi_service.check_basket(
        ddi_settings.ddi_dataset_dir or None,
        medication_ids=unmapped_meds,
        ingredient_ids=ddi_ingredients,
        source_medication_ids=[str(m) for m in ddi_med_ids],
        allow_test_warnings=False,
        branch_id=branch_id,
        basket_items=resolved_basket_items,
    )
    await ddi_service.verify_and_consume_ack_in_sale(
        session,
        raw_token=ddi_ack_token,
        invoice_id=invoice.id,
        branch_id=branch_id,
        cashier_id=cashier.id,
        computed_check_hash=ddi_result.get("check_hash") or "",
        alerts=ddi_result.get("alerts") or [],
        dataset_version=ddi_result.get("dataset_version"),
    )

    # P2-M8 — the controlled-substance register needs the FLUSHED invoice_item
    # ids (server-generated UUIDs), so flush now before writing log rows.
    if pending_controlled:
        await session.flush()
        for item, rx_id in pending_controlled:
            await controlled_substance_service.record_dispense(
                session,
                actor=cashier,
                branch_id=branch_id,
                medication_id=item.medication_id,
                batch_id=item.batch_id,
                invoice_id=invoice.id,
                invoice_item_id=item.id,
                quantity_dispensed=item.qty_smallest,
                prescription_id=rx_id,
            )

    # P2-M3: link scanned 2D pack serials to this invoice (dispensed) — atomic
    # with the sale, so an unknown/already-dispensed serial rolls it ALL back.
    # C1: each serial must belong to a batch this sale actually decremented.
    if serials:
        # None is the unbatched oversell slice: it has no batch for a serial to belong to.
        dispensed_batch_ids = {item.batch_id for item in pending_items if item.batch_id is not None}
        await pack_serial_service.link_dispensed(
            session,
            actor=cashier,
            branch_id=branch_id,
            invoice_id=invoice.id,
            serials=serials,
            dispensed_batch_ids=dispensed_batch_ids,
        )

    # EDA dispense reporting: one dispense-log row per line, INSIDE this
    # transaction. This is the record that makes a dispense which cannot be
    # reported VISIBLE (partial / unscanned) instead of absent — before it, a
    # sale with no scanned pack serial left no trace anywhere, so nothing was
    # pending, nothing failed, and nothing could be reconciled. Written whether
    # or not reporting is switched on, so a pharmacy that registers with EDA
    # later still has its own history rather than a hole.
    await tt_service.record_dispense_lines(
        session,
        actor=cashier,
        branch_id=branch_id,
        invoice_id=invoice.id,
        items=pending_items,
    )

    # P2-M5: attach the customer, redeem points (if any) as the discount, then
    # accrue on the amount actually paid — all atomic with the sale (an unknown/
    # inactive customer or insufficient balance rolls the whole sale back).
    # Redeem BEFORE accrue so the balance moves down then up on the one row.
    if customer_id is not None:
        if redeem_points > 0:
            await customer_service.redeem_for_sale(
                session,
                cashier=cashier,
                customer_id=customer_id,
                points=redeem_points,
                invoice_id=invoice.id,
            )
        await customer_service.accrue_for_sale(
            session,
            cashier=cashier,
            customer_id=customer_id,
            invoice_id=invoice.id,
            total=total,
        )
        invoice.customer_id = customer_id

    # P2-M7: record the receipt in the money ledger (+total), atomic with the sale.
    for tender in payment_lines:
        if tender.method == "credit":
            # Debt on the customer's account: validates customer + limit under a
            # row lock, appends the ledger entry and audits — atomic with the sale.
            await receivables_service.book_credit_sale(
                session,
                actor=cashier,
                customer_id=customer_id,
                branch_id=branch_id,
                invoice=invoice,
                amount=tender.amount,
            )
        if tender.method == "store_credit":
            await store_credit_service.spend_on_sale(
                session,
                actor=cashier,
                customer_id=customer_id,
                branch_id=branch_id,
                invoice=invoice,
                amount=tender.amount,
            )
        await payment_service.record(
            session,
            actor=cashier,
            branch_id=branch_id,
            amount=tender.amount,
            method=tender.method,
            invoice_id=invoice.id,
            cash_session_id=invoice.cash_session_id,
        )

    # P2-M10: outbox-enqueue an ETA e-receipt (only for an ETA-e-receipt branch),
    # atomic with the sale — a local insert, never a network call, so the sale
    # never blocks on connectivity. The worker submits it later (drain).
    await ereceipt_service.enqueue_for_invoice(
        session,
        invoice=invoice,
        einvoice_system=(
            tax_profile.einvoice_system if eta_enrolled and tax_profile is not None else None
        ),
    )

    # Audit the sale IN THE SAME transaction (CLAUDE.md: audit from the first
    # write). If the commit fails, the audit entry rolls back with the sale.
    await audit_service.record(
        session,
        AuditAction.INVOICE_CREATED,
        actor=cashier,
        branch_id=branch_id,
        entity_type="invoice",
        entity_id=invoice.id,
        metadata={
            "invoice_number": invoice.invoice_number,
            "total": str(invoice.total),
            "currency_code": invoice.currency_code,
            "line_count": len(pending_items),
        },
    )
    # Any concession is an audited operation (CLAUDE.md AUDITED_OPERATIONS:
    # invoice.discount_applied), and the entry must say WHICH concession it was:
    # a cashier's manual discount is not loyalty points, and a reviewer reading
    # the trail has to be able to tell them apart without re-deriving the invoice.
    if discount_amount > 0:
        # One string per path, and it is the contract the shipping lineage
        # already writes: any manual concession (a percent with its approval, or
        # an exact amount inside the branch cap) is "manual_discount"; loyalty
        # alone is "loyalty"; both together is "loyalty_and_manual".
        if manual_amount > 0 and loyalty_discount > 0:
            discount_source = "loyalty_and_manual"
        elif manual_amount > 0:
            discount_source = "manual_discount"
        else:
            discount_source = "loyalty"
        discount_meta: dict[str, object] = {
            "invoice_number": invoice.invoice_number,
            "discount_amount": str(discount_amount),
            "source": discount_source,
            "manual_discount": str(manual_amount),
            "loyalty_discount": str(loyalty_discount),
            "points_redeemed": redeem_points,
        }
        if manual_percent is not None:
            # WAVE 2 / D-05: the exact percent, who authorised it, and whether it
            # stood on the caller's own authority or on a manager's single-use
            # approval (both are what a reviewer needs to judge the concession).
            discount_meta["manual_percent"] = str(manual_percent)
            discount_meta["manual_amount"] = str(manual_amount)
            discount_meta["approved_by"] = str(discount_approver_id)
            discount_meta["self_authorised"] = approval_row is None
        elif manual_amount > 0:
            # The exact-amount path writes the same audit fields the percent
            # path writes (how much, who, on whose authority) plus the policy it
            # was measured against at the moment it was granted, since the cap
            # can change later and the entry must not move. An amount concession
            # stands on the caller's own authority once it clears the
            # sales.discount grant and the branch cap.
            discount_meta["manual_amount"] = str(manual_amount)
            discount_meta["approved_by"] = str(discount_approver_id)
            discount_meta["self_authorised"] = True
            discount_meta["max_discount_percent"] = str(cap_percent)
            discount_meta["max_discount_amount"] = str(allowed)
        await audit_service.record(
            session,
            AuditAction.INVOICE_DISCOUNT_APPLIED,
            actor=cashier,
            branch_id=branch_id,
            entity_type="invoice",
            entity_id=invoice.id,
            metadata=discount_meta,
        )

    # THE SALE AND THE DRAFT DIE IN THE SAME TRANSACTION. A completed sale that
    # leaves its draft behind is a cart that can be sold twice, and the second
    # sale is the one nobody notices until the stock is short. Cleared here, before
    # the commit below, so a failure after this point takes the draft's deletion
    # with it - the cart is still there, exactly as it was, and the cashier retries
    # into the invoice they can see rather than into an empty counter.
    await pos_draft_service.clear_for_till(session, till_id=till_id, actor=cashier)

    if commit:
        # Flush, never commit: batches + movements + invoice + items + audit become one
        # atomic unit when the boundary commits them. Committing here would end the
        # request's transaction early, and RequestSession refuses it outright.
        await session.flush()
        await session.refresh(invoice)
    else:
        # The exchange flow owns the transaction: flush so every id exists, let it
        # write its own rows, and it commits (or rolls the whole thing back).
        await session.flush()
    return invoice
