"""Returns / credit notes (P2-M7; stock disposition per plan D3 / review C6).

CLAUDE.md rule 14: a completed invoice is NEVER modified. A return is a separate
credit note that references the original invoice, credits the customer at
the ORIGINAL price and VAT rate, reverses the loyalty points earned on the sale
and restores redeemed points proportionally (both clamped), and records a
NEGATIVE payment (refund) in the money ledger.

Stock disposition (F-14, 20261217001000; condition 20261218000100): the returned
units go back to the LOT THEY WERE SOLD FROM, identified by
invoice_items.batch_id - a foreign key, not a lot-number string. Whether they
become sellable is the LINE'S CONDITION, and nothing else: the owner's rule (app
chat 2026-12-15 18:11) is that a return refunds the money and the quantity goes
back to stock only if the item came back in the same sound condition.

  sound   -> the units return to sellable stock: the batch's quantity goes up and
             nothing holds them.
  damaged -> the refund still happens, but the units are held on the batch for
             ever: they stay inside the lot's count and inside held_quantity, and
             medication_batches.damaged_quantity floors them so release_hold can
             never put them on the shelf.

One physical lot stays one row. The branch switch that used to decide this
(settings.returned_stock_to_active) is inert since 20261218000100.
Everything happens in ONE transaction.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import cast as t_cast

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Customer,
    EReceiptQueue,
    Exchange,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationBatch,
    MedicationPackaging,
    OversellVariance,
    Payment,
    Return,
    ReturnItem,
    StockMovement,
    User,
)
from pharmaos_api.models.privacy import DataSubject
from pharmaos_api.services import (
    audit_service,
    cashier_service,
    customer_service,
    event_log,
    idempotency,
    inventory_service,
    numbering,
    payment_service,
    receivables_service,
    store_credit_service,
    tax_service,
)
from pharmaos_api.services.compliance import ereceipt_service, tt_service
from pharmaos_api.timeutil import pharmacy_today

#: The replacement sale of an exchange, aliased because `Invoice` is already joined for the credit
#: note's own original invoice. Two invoices in one statement, told apart by name. Declared after
#: the imports rather than between them: an assignment in the middle of an import block makes every
#: later import an E402, which is how this file failed the lint step an hour after it landed.
NewInvoice = aliased(Invoice)

_CENTS = Decimal("0.01")
_QTY = Decimal("0.001")


def _qty_text(value: Decimal) -> str:
    """A quantity as a person reads it: 2, not 2.000; 2.5, not 2.500."""
    text = format(Decimal(value).normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


_REFUND_METHODS = {"cash", "card", "wallet", "bank_transfer", "store_credit"}
# The owner's rule (app chat 2026-12-15 18:11): a return refunds the money, and the
# quantity returns to stock only if the item came back in the same sound condition.
#   sound      restocks sellable.
#   damaged    never sellable, held for ever.
#   unrecorded nobody said (a caller whose screen does not ask yet): held for
#              inspection, which is the safe reading of "we do not know".
# There is no server-side default, because a default is how a damaged box ends up
# back on the shelf.
_RETURN_CONDITIONS = {"sound", "damaged", "unrecorded"}
MAX_PAGE_SIZE = 100


@dataclass(frozen=True)
class ReturnLine:
    invoice_item_id: uuid.UUID
    quantity: Decimal  # at the sold packaging level (<= sold - already returned)
    condition: str  # "sound" | "damaged" | "unrecorded" - required, never defaulted


@dataclass
class _Computed:
    """A validated return line with its credit amounts (pre-stock)."""

    item: InvoiceItem
    qty: Decimal
    qty_smallest: Decimal
    line_total: Decimal
    tax: Decimal
    tax_rate: Decimal
    condition: str
    # What the over-return cap saw for this invoice line when the return was validated: the
    # display-unit quantity already returned before it. Carried onto the row so the record and the
    # refusal are one reading of one sum (20261223002300), not two computations.
    qty_previous: Decimal


def _merge_lines(lines: list[ReturnLine]) -> list[ReturnLine]:
    """Validate quantities and collapse repeated sale lines into one (first-seen order).

    Two guarantees the per-line checks below cannot give on their own:
    * the sold-quantity cap is applied to the SUM requested for a sale line — a request
      naming the same line twice (2 + 2 of a 3-unit line) must not slip past a check
      that compares each entry to the already-RETURNED quantity only. The same line may
      legitimately come back in two conditions (2 sound and 1 damaged), so the merge key
      is (line, condition) and the cap is checked against the SUM across conditions;
    * return_items.quantity is NUMERIC(10,3): a quantity with more than 3 decimals would
      be stored rounded (0.0004 -> 0.000) while the credit is computed from the raw
      value, so the 'already returned' counter would never move. Refuse it outright.
    """
    merged: dict[tuple[uuid.UUID, str], Decimal] = {}
    for line in lines:
        if line.condition not in _RETURN_CONDITIONS:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="Condition must be 'sound' or 'damaged'.",
            )
        if line.quantity <= 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
        if line.quantity != line.quantity.quantize(_QTY, rounding=ROUND_HALF_UP):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="Quantity supports at most 3 decimal places.",
            )
        key = (line.invoice_item_id, line.condition)
        merged[key] = merged.get(key, Decimal(0)) + line.quantity
    return [ReturnLine(invoice_item_id=i, quantity=q, condition=c) for (i, c), q in merged.items()]


async def _paid_ratio(session: AsyncSession, invoice: Invoice) -> Decimal:
    """Fraction of the recorded line prices the customer actually paid.

    The line rows carry ``subtotal + tax_amount`` (that is how the sale writes
    them: every line's total is net of the concession the invoice took off the
    VAT-reducing base), and the customer paid ``total``. The ratio is therefore
    ``total / (subtotal + tax_amount)`` in EVERY era and under both readings of
    the loyalty switch, with nothing inferred from a comparison that can be true
    for the wrong reason:

    * before the discount rework, the lines kept the pre-discount prices and the
      invoice kept the pre-discount subtotal, so the same fraction applies;
    * a manual discount and a loyalty redemption on the SAME invoice (the case
      the old ``subtotal + tax == total`` probe got wrong once the switch was
      off) needs no special case: the lines are what they are.

    A 100%-discounted invoice (total 0) refunds 0, which the old "ratio is 1"
    reading would have refunded in full.
    """
    # The LINE rows are the truth, not the header: migration 000300 lists (and
    # deliberately does not repair) invoices whose stored subtotal disagrees with
    # their items, and on such a row the header formula refunds short. The items
    # are what the customer was charged, so the ratio is measured against them.
    lines_total = (
        await session.execute(
            select(func.coalesce(func.sum(InvoiceItem.line_total), 0)).where(
                InvoiceItem.invoice_id == invoice.id, InvoiceItem.is_deleted.is_(False)
            )
        )
    ).scalar_one()
    if lines_total <= 0:
        lines_total = invoice.subtotal + invoice.tax_amount
    if lines_total <= 0:
        return Decimal(1)
    ratio = invoice.total / lines_total
    # Defensive: a return never refunds more than was paid.
    return ratio if ratio < 1 else Decimal(1)


async def _next_return_number(session: AsyncSession, branch_id: uuid.UUID) -> str:
    """RET-YYYYMMDD-NNNN, allocated from the same branch-day counter as a sale.

    One numbering rule for every document (services/numbering.py): the credit note
    does not get its own count, its own lock key or its own idea of what "next"
    means.
    """
    return await numbering.next_number(session, branch_id=branch_id, doc_type=numbering.RETURN)


async def _returned_qty(session: AsyncSession, invoice_item_id: uuid.UUID) -> Decimal:
    """Display-unit quantity already returned against an invoice line."""
    total = (
        await session.execute(
            select(func.coalesce(func.sum(ReturnItem.quantity), 0)).where(
                ReturnItem.invoice_item_id == invoice_item_id, ReturnItem.is_deleted.is_(False)
            )
        )
    ).scalar_one()
    return Decimal(total)


def _allocate_cents(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split `total` (already an exact number of cents) across `weights` by largest
    remainder, so the parts sum to `total` exactly and no part drifts a piaster."""
    if not weights:
        return []
    cents = int((total * 100).to_integral_value())
    weight_sum = sum(weights, Decimal("0"))
    if cents <= 0 or weight_sum <= 0:
        return [Decimal("0.00") for _ in weights]
    raw = [Decimal(cents) * weight / weight_sum for weight in weights]
    floors = [int(value) for value in raw]
    leftover = cents - sum(floors)
    order = sorted(range(len(raw)), key=lambda i: raw[i] - floors[i], reverse=True)
    for index in order[:leftover]:
        floors[index] += 1
    return [Decimal(value) / Decimal(100) for value in floors]


async def _prior_gross_returned(session: AsyncSession, invoice: Invoice) -> Decimal:
    """Gross value (before any invoice-level discount) of everything already returned
    against this invoice, derived from the sold slices themselves so it stays exact
    even for returns recorded before the cumulative-rounding fix."""
    items = (
        (
            await session.execute(
                select(InvoiceItem).where(
                    InvoiceItem.invoice_id == invoice.id, InvoiceItem.is_deleted.is_(False)
                )
            )
        )
        .scalars()
        .all()
    )
    gross = Decimal("0")
    for item in items:
        returned = await _returned_qty(session, item.id)
        if returned:
            gross += item.line_total * returned / item.quantity
    return gross


async def get_returnable_by_number(
    session: AsyncSession, *, branch_id: uuid.UUID, invoice_number: str
) -> dict[str, object]:
    """Resolve a human-facing invoice number (as printed on the receipt) within a
    branch, then return the same shape as get_returnable — the entry point for
    the returns UI, which never sees invoice UUIDs."""
    invoice = (
        await session.execute(
            select(Invoice).where(
                Invoice.branch_id == branch_id,
                Invoice.invoice_number == invoice_number.strip(),
                Invoice.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Invoice not found.")
    return await get_returnable(session, invoice.id)


async def get_returnable(session: AsyncSession, invoice_id: uuid.UUID) -> dict[str, object]:
    """Per original line: sold / already-returned / still-returnable quantities.
    Drives the return UI. Lines are aggregated by invoice_item (a FEFO-sliced sale
    keeps one return line per batch, so stock returns to the exact batch)."""
    invoice = (
        await session.execute(
            select(Invoice).where(Invoice.id == invoice_id, Invoice.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Invoice not found.")

    rows = (
        await session.execute(
            select(InvoiceItem, Medication, MedicationPackaging)
            .join(Medication, Medication.id == InvoiceItem.medication_id)
            .join(MedicationPackaging, MedicationPackaging.id == InvoiceItem.packaging_id)
            .where(InvoiceItem.invoice_id == invoice_id, InvoiceItem.is_deleted.is_(False))
            .order_by(InvoiceItem.line_no, InvoiceItem.created_at, InvoiceItem.id)
        )
    ).all()

    lines: list[dict[str, object]] = []
    for item, medication, packaging in rows:
        returned = await _returned_qty(session, item.id)
        returnable = item.quantity - returned
        lines.append(
            {
                "invoice_item_id": str(item.id),
                "medication_id": str(item.medication_id),
                "trade_name": medication.trade_name,
                "trade_name_ar": medication.trade_name_ar,
                "packaging_name_ar": packaging.name_ar,
                "unit_price": str(item.unit_price),
                "tax_rate": float(item.tax_rate),
                "sold_qty": str(item.quantity),
                "returned_qty": str(returned),
                "returnable_qty": str(returnable if returnable > 0 else Decimal("0.000")),
            }
        )
    return {
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "invoice_type": invoice.invoice_type,
        "status": invoice.status,
        "currency_code": invoice.currency_code,
        # Fraction of each line's price actually paid after a loyalty redemption
        # discount (1 when none) — lets the UI preview the refund.
        "paid_ratio": float(
            (await _paid_ratio(session, invoice)).quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP
            )
        ),
        "lines": lines,
    }


#: The trigger's own words (20261222160000). A disposition with no condition is a statement
#: about stock nobody made, and the database refuses it with a sentence naming the line and the
#: disposition - which is what a person needs to find the pack. The service cannot produce that
#: state (every line carries a condition), so this translation is for the code path that
#: eventually can: without it the sentence arrives as an ORM error and the person at the counter
#: reads "Could not refresh instance", which is worse than no message at all.
_DISPOSITION_WITHOUT_CONDITION = "records a stock disposition"


def _refusal_sentence(exc: IntegrityError) -> str | None:
    """The database's sentence for a disposition written with no condition, or None."""
    text_ = str(exc.orig)
    if _DISPOSITION_WITHOUT_CONDITION not in text_:
        return None
    # asyncpg puts the server's MESSAGE on its own line; keep the sentence, drop the driver's.
    for line in text_.splitlines():
        if _DISPOSITION_WITHOUT_CONDITION in line:
            return line.strip()
    return text_.strip()


async def _resolve_approver(
    session: AsyncSession, *, actor: User, approved_by_username: str | None
) -> User | None:
    """The second person who authorized this return, or None when the performer's own grant was it.

    A separate approval is not a formality: the person named here is who a dispute is taken to, so
    the name has to be a live account that could have authorized the return on its own.
    """
    if not approved_by_username:
        return None
    from pharmaos_api.services.iam import authorization_service

    candidate = (
        await session.execute(
            select(User).where(
                User.username == approved_by_username.strip(),
                User.is_deleted.is_(False),
                User.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if candidate is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="Approver not found.")
    if candidate.id == actor.id:
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message="A return cannot approve itself: name somebody else, or none at all.",
        )
    if not await authorization_service.has_permission(session, candidate, "sales.return"):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message=f"{candidate.username} does not hold sales.return, so cannot approve this.",
        )
    return candidate


async def create_return(
    session: AsyncSession,
    *,
    actor: User,
    original_invoice_id: uuid.UUID,
    lines: list[ReturnLine],
    reason: str | None = None,
    refund_method: str = "cash",
    defer_settlement: bool = False,
    serials: list[str] | None = None,
    commit: bool = True,
    idempotency_key: str | None = None,
    tender_override_reason: str | None = None,
    approved_by_username: str | None = None,
) -> Return:
    """Create a credit note for part or all of a completed sale (one atomic tx).

    F-05: with `idempotency_key`, a retried request returns the credit note it
    already created instead of refunding the customer twice. The key and the
    request fingerprint are written on the row (20261212000700), so the answer
    comes from the document itself. Internal callers (the exchange path, which
    keys its own row) pass none.

    `approved_by_username` (20261223000600) names a SECOND person who authorized this return. It is
    optional because a pharmacist taking back a pack under their own `sales.return` is the normal
    case; when it is given, the approver must hold `sales.return`, must be active, and must not be
    the performer — the database refuses `approved_by = created_by` as well.

    `defer_settlement` (WAVE 2 / B19) builds the credit note — stock back, lines,
    loyalty reversal, debt relief, audit — but leaves the money booking to the
    caller, which is what an exchange needs: the credit note's value is only known
    to be a trade-in once the replacement invoice exists. `commit=False` keeps the
    whole exchange (return + replacement) in the caller's transaction.
    """
    if not lines:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Empty return.")
    if refund_method not in _REFUND_METHODS:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid refund method.")
    lines = _merge_lines(lines)

    idem_fingerprint: str | None = None
    if idempotency_key is not None:
        idem_fingerprint = idempotency.fingerprint(
            {
                "original_invoice_id": str(original_invoice_id),
                "lines": sorted(
                    [
                        [str(line.invoice_item_id), str(line.quantity), line.condition]
                        for line in lines
                    ]
                ),
                "reason": (reason or "").strip() or None,
                "refund_method": refund_method,
            }
        )

    invoice = (
        await session.execute(
            select(Invoice).where(Invoice.id == original_invoice_id, Invoice.is_deleted.is_(False))
            # Serialize concurrent returns of the SAME invoice: the already-returned
            # quantities and the cumulative refund cap below are read after this lock,
            # so a double-submit waits and then sees the first return's rows.
            # Lock order: invoice row first, stock rows after. The sale path locks
            # batches and then inserts a NEW invoice, never an existing one, so the
            # two paths cannot wait on each other.
            .with_for_update()
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Invoice not found.")
    if idempotency_key is not None and idem_fingerprint is not None:
        # Before the returnable-quantity check on purpose: a retry after a timeout
        # must get its own credit note back, not "nothing left to return".
        await idempotency.lock(
            session, branch_id=invoice.branch_id, actor_id=actor.id, key=idempotency_key
        )
        existing = await idempotency.replay(
            session,
            Return,
            branch_id=invoice.branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=idem_fingerprint,
            conflict_message="Idempotency key was already used for a different return.",
        )
        if existing is not None:
            return t_cast(Return, existing)
    if invoice.status != "completed":
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invoice is not completed.")
    if invoice.invoice_type == "return":
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Cannot return a credit note.")
    if refund_method == "store_credit" and invoice.customer_id is None:
        # Reject before touching stock: store credit needs an owner.
        raise ApiError(ErrorCode.STORE_CREDIT_CUSTOMER_REQUIRED, 422)

    # Pass 1: validate every line and compute credits BEFORE touching stock, so a
    # bad line rejects the whole return cleanly (no partial state).
    #
    # Money rule: the credit is derived from the CUMULATIVE gross returned and
    # rounded ONCE, then split across the lines by largest remainder. Rounding each
    # line on its own drifts a piaster against what the customer paid: three 4.45
    # slices of a 13.35 line with a 0.20 loyalty discount refund 13.14 instead of
    # 13.15, and the same shape refunds a piaster too much in other directions.
    computed: list[_Computed] = []
    gross_request = Decimal("0")
    # A loyalty redemption discount is spread pro rata over the invoice's lines, so a
    # return refunds what was actually PAID (never more than the customer paid).
    paid_ratio = await _paid_ratio(session, invoice)
    # Everything this request asks to return, per sale line, summed across conditions.
    requested_by_item: dict[uuid.UUID, Decimal] = {}
    for line in lines:
        requested_by_item[line.invoice_item_id] = (
            requested_by_item.get(line.invoice_item_id, Decimal(0)) + line.quantity
        )
    for line in lines:
        if line.quantity <= 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
        item = (
            await session.execute(
                select(InvoiceItem).where(
                    InvoiceItem.id == line.invoice_item_id,
                    InvoiceItem.invoice_id == original_invoice_id,
                    InvoiceItem.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if item is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Invoice line not found.")
        already = await _returned_qty(session, item.id)
        # THE NUMBER THIS RETURN IS RECORDED AS HAVING SEEN (20261223002300). `already` is exactly
        # what the cap below subtracts, and it travels onto every line this return writes as
        # quantity_previous, next to the quantity the line returns. That way the row can answer
        # "what did the pharmacy know when it accepted these goods" without re-deriving it from a
        # set that grows afterwards. The cap keeps reading the sum: one implementation of "how
        # much is left", and this is its witness.
        # The cap is checked against everything this request asks for on that sale
        # line, summed across conditions: 2 sound plus 1 damaged on a 3-unit line is
        # the whole line, and 2 + 2 must not slip past a per-entry comparison.
        if requested_by_item[item.id] > item.quantity - already:
            # THE THREE NUMBERS, BECAUSE THE CASHIER IS STANDING IN FRONT OF THE CUSTOMER. "Return
            # exceeds the sold quantity" left them working out which number to change, and all three
            # are known right here: what the line sold, what has already come back, and what this
            # attempt asks for. The quantities are printed without trailing zeros (2, not 2.000) so
            # the sentence reads as a person wrote it.
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    f"This line sold {_qty_text(item.quantity)}, "
                    f"{_qty_text(already)} already returned, and this return asks for "
                    f"{_qty_text(requested_by_item[item.id])}."
                ),
                details={
                    "sold": _qty_text(item.quantity),
                    "already_returned": _qty_text(already),
                    "requested": _qty_text(requested_by_item[item.id]),
                },
            )
        # Multiply before dividing so whole-unit splits stay exact (70 x 1 / 7 = 10).
        qty_smallest = (item.qty_smallest * line.quantity / item.quantity).quantize(
            _QTY, rounding=ROUND_HALF_UP
        )
        # This slice's own recorded total is the amount it was charged before the
        # invoice-level discount; a FULL slice takes it verbatim, a partial slice
        # takes its share of it.
        gross = item.line_total * line.quantity / item.quantity
        gross_request += gross
        computed.append(
            _Computed(
                item=item,
                qty=line.quantity,
                qty_smallest=qty_smallest,
                line_total=gross,
                tax=Decimal("0.00"),
                tax_rate=item.tax_rate,
                condition=line.condition,
                qty_previous=already,
            )
        )

    prior_gross_returned = await _prior_gross_returned(session, invoice)
    paid_before = (prior_gross_returned * paid_ratio).quantize(_CENTS, rounding=ROUND_HALF_UP)
    paid_after = ((prior_gross_returned + gross_request) * paid_ratio).quantize(
        _CENTS, rounding=ROUND_HALF_UP
    )
    total = paid_after - paid_before
    if total < 0:  # a pre-existing return already refunded more than was paid
        total = Decimal("0.00")
    for c, share in zip(
        computed, _allocate_cents(total, [c.line_total for c in computed]), strict=True
    ):
        c.line_total = share
        _, c.tax = tax_service.split_inclusive(share, c.tax_rate)
    tax_total = sum((c.tax for c in computed), Decimal("0.00"))
    prior_refunded = Decimal("0.00")
    prior_gross = Decimal("0.00")
    if invoice.discount_amount > 0 or invoice.customer_id is not None:
        prior_refunded = Decimal(
            (
                await session.execute(
                    select(func.coalesce(func.sum(Return.total), 0)).where(
                        Return.original_invoice_id == invoice.id, Return.is_deleted.is_(False)
                    )
                )
            ).scalar_one()
        )
        if invoice.total == Decimal("0.00") and invoice.discount_amount > 0:
            prior_gross = Decimal(
                (
                    await session.execute(
                        select(
                            func.coalesce(func.sum(ReturnItem.unit_price * ReturnItem.quantity), 0)
                        )
                        .join(Return, Return.id == ReturnItem.return_id)
                        .where(
                            Return.original_invoice_id == invoice.id,
                            Return.is_deleted.is_(False),
                            ReturnItem.is_deleted.is_(False),
                        )
                    )
                ).scalar_one()
            )
    if invoice.discount_amount > 0:
        # Pro-rata rounding can leave the cumulative refund a cent or two above what
        # was paid; trim the last line so refunds never exceed the invoice total.
        excess = total + prior_refunded - invoice.total
        if excess > 0:
            last = computed[-1]
            last.line_total = max(last.line_total - excess, Decimal("0.00"))
            _, last.tax = tax_service.split_inclusive(last.line_total, last.tax_rate)
            total = sum((c.line_total for c in computed), Decimal("0.00"))
            tax_total = sum((c.tax for c in computed), Decimal("0.00"))
    subtotal = (total - tax_total).quantize(_CENTS, rounding=ROUND_HALF_UP)

    # A REFUND LEAVES THE WAY THE MONEY CAME IN (owner's ruling, 19 Dec). The default is to
    # refuse a tender the sale never took: a card sale refunded in cash empties a drawer that
    # sale never filled. It is not absolute - a cancelled card or a dead terminal is a real
    # counter situation - so a manager may override, and the override is recorded with both
    # tenders, the amount and the reason rather than leaving a difference for someone to
    # explain later.
    sale_tenders = set(
        (
            await session.execute(
                select(Payment.method).where(
                    Payment.invoice_id == invoice.id, Payment.is_deleted.is_(False)
                )
            )
        )
        .scalars()
        .all()
    )
    # TWO EXCEPTIONS TO THE TENDER RULE, both decided rather than discovered:
    #
    # A STORE-CREDIT refund is NOT exempt from this rule, and an earlier version of
    # this change wrongly exempted it. Paying a cash sale into a balance leaves the
    # drawer holding money the customer never took and creates a credit that nothing
    # paid for - the transaction a supervisor should be looking at. The refusal is
    # the control and the override is the path; both stay, and
    # test_cashier_m10::test_store_credit_refund_does_not_touch_cash_or_card is what
    # fails if anyone relaxes this again.
    # * a CREDIT sale that has since been PAID OFF carries money the pharmacy took
    #   after the invoice; refusing the refund because the invoice's own tender was
    #   "credit" forces an override on every ordinary case. When the customer owes
    #   nothing, the refund may leave by the requested tender.
    paid_off = False
    if invoice.customer_id is not None:
        paid_off = await receivables_service.balance(session, invoice.customer_id) <= Decimal(
            "0.00"
        )
    tender_needs_override = (
        total > 0
        and sale_tenders
        and refund_method not in sale_tenders
        and not (sale_tenders == {"credit"} and paid_off)
    )
    if tender_needs_override:
        if not tender_override_reason:
            raise ApiError(
                ErrorCode.RETURN_TENDER_MISMATCH,
                422,
                message=(
                    "This sale was paid by "
                    + ", ".join(sorted(sale_tenders))
                    + "; a refund cannot leave as "
                    + refund_method
                    + " without a manager's override."
                ),
            )
        # Imported here, not at module scope: deps imports a service, and a service importing
        # deps at the top is a cycle waiting for the next import to close it.
        from pharmaos_api.deps import user_has_permission

        if not await user_has_permission(session, actor, "sales.override_price"):
            raise ApiError(
                ErrorCode.PERMISSION_DENIED,
                403,
                message="Only a manager may refund in a tender the sale did not take.",
            )

    # WHAT THIS REFUND WAS ACTUALLY PAID WITH. Store credit the sale spent is not
    # money the pharmacy took: it is a balance it issued earlier. That part of a
    # refund goes back as credit, and only the rest leaves the drawer. The split is
    # proportional to what the sale took in each tender, rounded to the piastre,
    # and the residue always goes to the money tender - the customer gets the odd
    # piastre in cash rather than the pharmacy quietly keeping it.
    store_credit_share = Decimal("0.00")
    if total > 0 and refund_method in {"cash", "card", "wallet", "bank_transfer"}:
        tenders = (
            await session.execute(
                select(Payment.method, func.sum(Payment.amount))
                .where(
                    Payment.invoice_id == invoice.id,
                    Payment.is_deleted.is_(False),
                    Payment.amount > 0,
                )
                .group_by(Payment.method)
            )
        ).all()
        paid_total = sum((Decimal(str(v)) for _, v in tenders), Decimal("0.00"))
        credit_spent = next(
            (Decimal(str(v)) for m, v in tenders if m == "store_credit"), Decimal("0.00")
        )
        if credit_spent > 0 and paid_total > 0:
            share = (total * credit_spent / paid_total).quantize(_CENTS, rounding=ROUND_HALF_UP)
            store_credit_share = min(share, total, credit_spent)
            if store_credit_share > 0 and invoice.customer_id is None:
                # A balance cannot be re-issued to nobody, and paying it in cash is
                # the defect this split exists to stop.
                raise ApiError(
                    ErrorCode.STORE_CREDIT_CUSTOMER_REQUIRED,
                    422,
                    message=(
                        f"{store_credit_share} of this refund was store credit, and the "
                        "sale carries no customer to re-issue it to. Refund it to the "
                        "customer's account, or have a manager settle it."
                    ),
                    details={"store_credit_share": str(store_credit_share)},
                )

    open_session = await cashier_service.get_open_session(
        session, branch_id=invoice.branch_id, cashier_id=actor.id
    )
    # Which drawer does a cash refund come out of? The refunding user's own, when
    # they have one open. When they do not — the pharmacist refunding at a till
    # whose cashier opened the drawer is the ordinary case — the money still
    # leaves the drawer that took it, so the refund is booked against the SALE's
    # session while that session is open. Without this the payment row carries no
    # session, the drawer's expected cash never learns the money left, and a day
    # where nothing went missing closes short by exactly the refund (30.00 on the
    # journey's day: counted 230, expected 260).
    #
    # A CASH REFUND AFTER THE DRAWER CLOSED IS ATTRIBUTED, NOT DROPPED. It used to be left
    # unattributed on purpose, because attaching an outflow to a session whose expected/counted
    # figures are frozen would move a number that has already been reported. The owner decided
    # otherwise (19 Dec): the refund belongs to the drawer it came out of, the frozen figures are
    # NOT recomputed, and the session's Z prints the movement afterwards as an adjustment with the
    # timestamp of the report. Cash leaving the building with no session, no drawer and no Z line
    # was the alternative, and a customer returning medicine after closing is real - refusing it
    # would mean the pharmacy cannot refund until morning.
    if refund_method == "cash" and open_session is None and invoice.cash_session_id is not None:
        sale_session = await cashier_service.get_session(session, invoice.cash_session_id)
        open_session = sale_session
    credit_note: Return = await numbering.insert_numbered(
        session,
        branch_id=invoice.branch_id,
        doc_type=numbering.RETURN,
        constraint="uq_returns_number",
        allocate=lambda: _next_return_number(session, invoice.branch_id),
        build=lambda number: Return(
            branch_id=invoice.branch_id,
            original_invoice_id=invoice.id,
            return_number=number,
            # The credit note records its own day at issue (one clock, see sales_service).
            business_day=pharmacy_today(),
            reason=(reason.strip() or None) if reason else None,
            currency_code=invoice.currency_code,
            subtotal=subtotal,
            tax_amount=tax_total,
            total=total,
            refund_method=refund_method,
            customer_id=invoice.customer_id,
            cash_session_id=open_session.id if open_session is not None else None,
            created_by=actor.id,
            idempotency_key=idempotency_key,
            idempotency_fingerprint=idem_fingerprint,
        ),
        conflict_message="Credit-note number collision — retry the return.",
    )

    # Returned stock goes back to the LOT IT WAS SOLD FROM. The invoice line names
    # that batch (invoice_items.batch_id), so the identity is a foreign key rather
    # than a lot-number string to match on: a pharmacy that takes returns all day
    # must not accumulate one batch row per returned unit, because the lot number
    # is the only thread back to the supplier, the expiry and the cost.
    #
    # What happens to the units is the LINE'S CONDITION and nothing else (the
    # owner's rule, app chat 2026-12-15 18:11). A sound line returns to sellable
    # stock: quantity goes up and nothing holds it. A damaged line is held on the lot
    # for ever: inside quantity (the box is physically in the shop), inside
    # held_quantity (so sellable = quantity - held excludes it), and counted in
    # damaged_quantity, which release_hold cannot go below.

    # Pass 2: credit the sold-from batch + write the credit lines.
    for line_no, c in enumerate(computed, start=1):
        item = c.item
        if item.batch_id is None:
            # THE UNBATCHED PART OF AN OVERSOLD LINE (20261218000100). Those units never came
            # off a batch - the shelf held less than the sale - so returning them must not put
            # anything back on a shelf: the pharmacy would end up claiming units that never
            # existed, which is the same defect as the negative this feature exists to avoid,
            # in the other direction. The return decrements the variance instead, and the stock
            # row does not move.
            variance = (
                await session.execute(
                    select(OversellVariance)
                    .where(
                        OversellVariance.invoice_item_id == item.id,
                        OversellVariance.is_deleted.is_(False),
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if variance is None:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED,
                    409,
                    message="This line has no batch and no oversell record to credit.",
                )
            outstanding = variance.shortfall - variance.shortfall_returned
            # UNREACHABLE TODAY, AND KEPT ON PURPOSE. The sold cap at :518 allows at most
            # (item.quantity - already) packs, and `already` is the same figure that has accumulated
            # into shortfall_returned - so the largest return that cap permits is exactly the
            # outstanding here, and `qty_smallest > outstanding` cannot be true through
            # create_return. It is kept because that equality is a coupling rather than a law: it
            # holds while shortfall equals item.quantity x pack for an oversold line. The day
            # someone relaxes the cap, adds a path where the two diverge, or lets shortfall_returned
            # move on its own, this becomes the only thing standing between the compliance view and
            # a negative outstanding - and a defence that was deleted cannot fire. The test that
            # names this is test_a_return_larger_than_the_unbatched_line_is_refused_by_the_sold_cap,
            # which asserts the 422 from :518 and says in its own docstring that it never reaches
            # this line.
            if c.qty_smallest > outstanding:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED,
                    409,
                    message="More units returned than this line recorded as unbatched.",
                )
            # The sale's own figure stays frozen: this row is evidence of what happened that day,
            # and a return is a later event, not an edit. What accumulates is how much has come
            # back; the value stays as recorded, because the cost was the cost at the sale.
            variance.shortfall_returned = variance.shortfall_returned + c.qty_smallest
            variance.updated_by = actor.id
            # NO StockMovement and NO cache recompute: nothing came back onto a shelf. The
            # credit note still carries the line, so the customer's money and the record of
            # what came back are unchanged.
            session.add(
                ReturnItem(
                    branch_id=invoice.branch_id,
                    return_id=credit_note.id,
                    invoice_item_id=item.id,
                    medication_id=item.medication_id,
                    packaging_id=item.packaging_id,
                    # The name the SALE rang it up under, carried onto the credit note
                    # (20261229000500): the note is built later, and the catalogue can change in
                    # between.
                    sold_name=item.sold_name,
                    # No batch, because there was none: that is the whole point of the row.
                    batch_id=None,
                    quantity=c.qty,
                    qty_smallest=c.qty_smallest,
                    unit_price=item.unit_price,
                    line_total=c.line_total,
                    unit_cost=item.unit_cost,
                    tax_rate=c.tax_rate,
                    tax_amount=c.tax,
                    # The pair the cap saw, on the row itself (20261223002300): what had come back
                    # before this return, and what this line takes back now.
                    quantity_previous=c.qty_previous,
                    quantity_now=c.qty,
                    # WHAT THE PHARMACIST SAID, ON THE LINE WHERE THEY SAID IT. This row used
                    # to be built without either column, so a caller who answered "damaged"
                    # got a row that said nobody had answered: the return report grouped the
                    # line under "(not recorded)" and the answer was gone (2026-12-22). The
                    # condition is the pharmacist's statement and is recorded whatever
                    # happened to the stock.
                    condition=c.condition,
                    # The disposition is the stock fact, and here it is that no shelf moved:
                    # there was no batch to credit, so the variance was decremented instead.
                    # "restocked" would claim units went back onto a shelf that never held
                    # them - the same defect as the negative this feature exists to avoid,
                    # in the record rather than in the count.
                    stock_disposition="not_restocked_unbatched",
                    created_by=actor.id,
                )
            )
            continue
        origin = (
            await session.execute(
                select(MedicationBatch)
                # THE ONLY BATCH READ IN THE PRODUCT THAT DID NOT FILTER DELETED ROWS. Every
                # other one does (inventory_service.py:1553, 1588, 1643, 1676), so a batch
                # removed from the shelf would have received returned units that no screen
                # shows: the stock would exist and be invisible. The 409 below is the right
                # answer for a batch that is no longer there, deleted or absent.
                .where(
                    MedicationBatch.id == item.batch_id,
                    MedicationBatch.is_deleted.is_(False),
                ).with_for_update()
            )
        ).scalar_one_or_none()
        if origin is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message="The batch this line was sold from no longer exists.",
            )
        origin.quantity = origin.quantity + c.qty_smallest
        if origin.status == "depleted" and origin.quantity > 0:
            origin.status = "active"
        if c.condition == "damaged":
            # Held, and floored: a damaged unit never becomes sellable again.
            origin.held_quantity = origin.held_quantity + c.qty_smallest
            origin.damaged_quantity = origin.damaged_quantity + c.qty_smallest
            stock_disposition = "damaged_not_sellable"
        elif c.condition == "unrecorded":
            # Nobody said which. Held for inspection: not sellable, not written off,
            # and a pharmacist's release can still make it sellable.
            origin.held_quantity = origin.held_quantity + c.qty_smallest
            stock_disposition = "held_for_inspection"
        else:
            stock_disposition = "restocked"
        origin.updated_by = actor.id
        # The row is the truth the cache copies, so let it land before the recompute.
        await session.flush()
        session.add(
            StockMovement(
                branch_id=invoice.branch_id,
                batch_id=origin.id,
                movement_type="return_in",
                # The unit returns at the cost it left at, which is the batch's own cost.
                unit_cost=inventory_service.movement_unit_cost(origin),
                quantity_delta=c.qty_smallest,
                reference_type="return",
                reference_id=credit_note.id,
                reason="customer_return",
                created_by=actor.id,
            )
        )
        if c.condition != "sound":
            # The hold is a movement on the SAME batch: sellable stock changed, the
            # shelf did not. Same shape the quarantine status change uses, and the
            # delta stays 0 so sum(quantity_delta) still equals the stored count.
            session.add(
                StockMovement(
                    branch_id=invoice.branch_id,
                    batch_id=origin.id,
                    movement_type="quarantine",
                    # A hold moves no value: the box is on the shelf, only its sellability changed.
                    unit_cost=None,
                    quantity_delta=Decimal(0),
                    reference_type="return",
                    reference_id=credit_note.id,
                    reason=(
                        "customer_return_damaged_not_sellable"
                        if c.condition == "damaged"
                        else "customer_return_pending_inspection"
                    ),
                    created_by=actor.id,
                )
            )
        await inventory_service.recompute_cached_quantity(
            session, invoice.branch_id, item.medication_id
        )
        session.add(
            ReturnItem(
                line_no=line_no,
                branch_id=invoice.branch_id,
                return_id=credit_note.id,
                invoice_item_id=item.id,
                medication_id=item.medication_id,
                packaging_id=item.packaging_id,
                sold_name=item.sold_name,
                batch_id=origin.id,
                quantity=c.qty,
                qty_smallest=c.qty_smallest,
                unit_price=item.unit_price,
                line_total=c.line_total,
                unit_cost=item.unit_cost,
                tax_rate=c.tax_rate,
                tax_amount=c.tax,
                # The pair the cap saw, on the row itself (20261223002300): what had come back
                # before this return, and what this line takes back now.
                quantity_previous=c.qty_previous,
                quantity_now=c.qty,
                condition=c.condition,
                stock_disposition=stock_disposition,
                created_by=actor.id,
            )
        )

    # THE RULE ENFORCED BY THE DATABASE, SAID IN THE DATABASE'S WORDS. The flush is the moment a
    # refused row becomes an error; translating it here means the sentence the trigger wrote
    # reaches the caller instead of an ORM message about a refresh. Nothing is refreshed after a
    # failed flush - the transaction is over, and the caller's rollback is the router's.
    try:
        await session.flush()
    except IntegrityError as exc:
        sentence = _refusal_sentence(exc)
        if sentence is None:
            raise
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=sentence) from exc

    # Reverse loyalty points earned on the original sale (clamped, never negative)
    # — atomic with the credit note. No-op for a walk-in sale (no customer).
    if invoice.customer_id is not None:
        await customer_service.reverse_for_return(
            session,
            actor=actor,
            customer_id=invoice.customer_id,
            refunded_total=total,
            return_id=credit_note.id,
            already_refunded=prior_refunded,
        )
        redeem_refunded = min(invoice.total, prior_refunded + total)
        redeem_original = invoice.total
        if invoice.total == Decimal("0.00") and invoice.discount_amount > 0:
            original_gross = invoice.total + invoice.discount_amount
            current_gross = sum(
                (
                    (c.item.unit_price * c.qty).quantize(_CENTS, rounding=ROUND_HALF_UP)
                    for c in computed
                ),
                Decimal("0.00"),
            )
            redeem_refunded = min(original_gross, prior_gross + current_gross)
            redeem_original = original_gross
        await customer_service.reverse_redeemed_for_return(
            session,
            actor=actor,
            customer_id=invoice.customer_id,
            invoice_id=invoice.id,
            refunded_total=redeem_refunded,
            original_total=redeem_original,
            return_id=credit_note.id,
        )

    # WAVE 2 / D-03: a return of (part of) a credit sale first cancels the debt
    # still owed on that invoice; only the remainder is paid back in cash/card —
    # never refund money that was not received.
    relief = await receivables_service.relief_for_return(
        session,
        actor=actor,
        invoice=invoice,
        return_id=credit_note.id,
        branch_id=invoice.branch_id,
        refund_total=total,
        cash_session_id=credit_note.cash_session_id,
    )

    # A store-credit refund becomes a spendable balance for the customer, and the
    # rest of the credit leaves through the money ledger (negative), atomic with
    # the credit note. WAVE 2 / B19: an exchange settles the same credit note
    # against a replacement sale instead (settle_refund, called by
    # exchange_service after the replacement invoice exists), so it defers this.
    if not defer_settlement:
        await settle_refund(
            session,
            actor=actor,
            credit_note=credit_note,
            invoice=invoice,
            refund_method=refund_method,
            relief=relief,
            store_credit_amount=store_credit_share,
        )

    # Slice A of the legal-receipt wave: a return is its own ETA document (a
    # credit note against the original receipt). Same rule as the sale: a local
    # insert inside this transaction, never a network call, so a counter with no
    # internet still takes goods back. The original receipt's ETA UUID is copied
    # when it has one; when it has not been accepted yet the credit note carries
    # no reference and its payload says so instead of inventing one.
    tax_profile = await tax_service.resolve_for_branch(session, invoice.branch_id)
    original_receipt = await ereceipt_service.get_for_invoice(session, invoice.id)
    original_eta_uuid = original_receipt.get("eta_uuid") if original_receipt else None
    # EDA dispense reversal: a returned pack must undo the dispense event that
    # says it went out to a patient, or the return records plainly that it could
    # not (no serial named). Inside this transaction, like the credit note.
    await tt_service.record_return_reversal(
        session,
        actor=actor,
        invoice=invoice,
        lines=[(c.item, c.qty) for c in computed],
        serials=serials,
    )

    await ereceipt_service.enqueue_for_return(
        session,
        credit_note=credit_note,
        # THE SALE'S OWN RECORD, NOT TODAY'S PROFILE (20261229000700). `tax_profile` is still
        # resolved here because the unknown case needs to know whether the branch is on ETA now;
        # it is passed as a second fact rather than as the answer.
        einvoice_system=invoice.einvoice_system,
        branch_einvoice_system=tax_profile.einvoice_system if tax_profile else None,
        original_eta_uuid=str(original_eta_uuid) if original_eta_uuid else None,
    )

    # THE KEY IS ABSENT WHEN IT DID NOT HAPPEN, NOT NULL. A literal that evaluates to None still
    # writes the key, and `metadata or {}` downstream keeps it, so an ordinary refund carried
    # `tender_override: null` and the audit trail could no longer tell an override from a normal
    # return - which is the one thing this field exists to do. Built first, added only if it
    # happened, and a test asserts the absence.
    approver = await _resolve_approver(
        session, actor=actor, approved_by_username=approved_by_username
    )
    if approver is not None:
        credit_note.approved_by = approver.id
        credit_note.approved_at = func.now()
    audit_metadata: dict[str, object] = {
        "return_number": credit_note.return_number,
        "original_invoice": invoice.invoice_number,
        "total": str(total),
        "debt_relief": str(relief),
        "line_count": len(computed),
    }
    if tender_override_reason and total > 0 and sale_tenders and refund_method not in sale_tenders:
        audit_metadata["tender_override"] = {
            "sale_tenders": sorted(sale_tenders),
            "requested": refund_method,
            "amount": str(total),
            "reason": tender_override_reason,
        }
    if approver is not None:
        # The approval travels with the event: who authorized it, in the metadata the chain hashes
        # and as an `approver` link, so the approver's own timeline shows what they authorized.
        audit_metadata["approved_by"] = str(approver.id)
        audit_metadata["approved_by_username"] = approver.username
    audit_id = await audit_service.record(
        session,
        AuditAction.RETURN_CREATED,
        actor=actor,
        branch_id=invoice.branch_id,
        entity_type="return",
        entity_id=credit_note.id,
        metadata=audit_metadata,
    )
    links = [event_log.EventLink("employee", actor.id, "actor")]
    if invoice.customer_id is not None:
        links.append(event_log.EventLink("customer", invoice.customer_id, "counterparty"))
    links.append(event_log.EventLink("invoice", invoice.id, "source"))
    if approver is not None:
        links.append(event_log.EventLink("employee", approver.id, "approver"))
    await event_log.link(session, audit_id, links)
    if commit:
        await session.flush()
        await session.refresh(credit_note)
    else:
        await session.flush()
    return credit_note


async def settle_refund(
    session: AsyncSession,
    *,
    actor: User,
    credit_note: Return,
    invoice: Invoice,
    refund_method: str,
    relief: Decimal = Decimal("0.00"),
    exchange_credit: Decimal = Decimal("0.00"),
    store_credit_amount: Decimal = Decimal("0.00"),
) -> Decimal:
    """Book how a credit note's value leaves the pharmacy (NO commit).

    `exchange_credit` is the part applied to a replacement sale: it is booked as
    an `exchange` line on the credit note (negative, mirrored by the positive
    `exchange` tender on the replacement invoice) and recorded on the row, so the
    report can tell a trade-in from money paid out. Whatever is left leaves by
    `refund_method` (store credit is issued as a balance instead of cash).
    """
    net_refund = (credit_note.total - relief).quantize(_CENTS, rounding=ROUND_HALF_UP)
    applied = Decimal(exchange_credit).quantize(_CENTS, rounding=ROUND_HALF_UP)
    if applied < 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative exchange credit.")
    if applied > net_refund:
        raise ApiError(
            ErrorCode.EXCHANGE_DIFFERENCE_UNSETTLED,
            422,
            message="The exchange credit is larger than the credit note.",
        )
    remainder = (net_refund - applied).quantize(_CENTS, rounding=ROUND_HALF_UP)
    credit_note.exchange_credit = applied

    if applied > 0:
        await payment_service.record(
            session,
            actor=actor,
            branch_id=credit_note.branch_id,
            amount=-applied,
            method="exchange",
            return_id=credit_note.id,
            cash_session_id=credit_note.cash_session_id,
        )
    if remainder > 0:
        # HOW MUCH OF THIS REFUND WAS NEVER CASH. A sale can be paid partly with
        # store credit - a balance the pharmacy issued on an earlier return - and
        # that part must go back as credit, never out of the drawer. Paying it in
        # cash hands over money the pharmacy never received, and the cashier has no
        # reason to look at how the sale was paid. The split is decided in
        # create_return (proportional to what the sale took in each tender) and
        # arrives here as store_credit_amount.
        credit_back = Decimal("0.00")
        if refund_method == "store_credit":
            credit_back = remainder
        elif store_credit_amount and store_credit_amount > 0:
            credit_back = min(
                Decimal(store_credit_amount).quantize(_CENTS, rounding=ROUND_HALF_UP), remainder
            )
        cash_back = (remainder - credit_back).quantize(_CENTS, rounding=ROUND_HALF_UP)
        if credit_back > 0:
            await store_credit_service.issue_for_return(
                session,
                actor=actor,
                invoice=invoice,
                return_id=credit_note.id,
                branch_id=credit_note.branch_id,
                amount=credit_back,
            )
            # Its own ledger line, so the credit note's payments still sum to the
            # refund and the day report can tell a balance from a payout.
            await payment_service.record(
                session,
                actor=actor,
                branch_id=credit_note.branch_id,
                amount=-credit_back,
                method="store_credit",
                return_id=credit_note.id,
                cash_session_id=credit_note.cash_session_id,
            )
        if cash_back <= 0:
            return applied
        if refund_method == "cash" and credit_note.cash_session_id is not None:
            # Cash leaving the drawer goes through the SAME choke point as a
            # pay-out: lock the session row, then check the live balance under
            # it. Without this a refund booked its payment row without ever
            # touching cash_sessions, so a pay-out racing it read the drawer as
            # full, both committed, and expected_cash went negative.
            drawer = await cashier_service.lock_session(session, credit_note.cash_session_id)
            if drawer is not None and drawer.status == "open":
                await cashier_service.require_drawer_covers(
                    session, drawer=drawer, amount=cash_back, outflow="refund"
                )
        await payment_service.record(
            session,
            actor=actor,
            branch_id=credit_note.branch_id,
            amount=-cash_back,
            method=refund_method,
            return_id=credit_note.id,
            cash_session_id=credit_note.cash_session_id,
        )
    return applied


# --------------------------- read models ---------------------------


async def get_return(session: AsyncSession, return_id: uuid.UUID) -> dict[str, object]:
    row = (
        await session.execute(
            select(
                Return,
                Invoice.invoice_number,
                DataSubject.full_name,
                EReceiptQueue.eta_uuid,
                EReceiptQueue.original_eta_uuid,
                Exchange,
                NewInvoice.invoice_number,
            )
            .join(Invoice, Invoice.id == Return.original_invoice_id)
            .outerjoin(Customer, Customer.id == Return.customer_id)
            .outerjoin(DataSubject, DataSubject.id == Customer.subject_id)
            .outerjoin(
                EReceiptQueue,
                (EReceiptQueue.return_id == Return.id)
                & (EReceiptQueue.document_type == "credit_note"),
            )
            .outerjoin(Exchange, Exchange.return_id == Return.id)
            .outerjoin(NewInvoice, NewInvoice.id == Exchange.new_invoice_id)
            .where(Return.id == return_id, Return.is_deleted.is_(False))
        )
    ).first()
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Return not found.")
    (
        credit_note,
        invoice_number,
        customer_name,
        eta_uuid,
        original_eta_uuid,
        exchange,
        new_number,
    ) = row
    rows = (
        await session.execute(
            select(ReturnItem, Medication, MedicationPackaging, MedicationBatch)
            .join(Medication, Medication.id == ReturnItem.medication_id)
            .join(MedicationPackaging, MedicationPackaging.id == ReturnItem.packaging_id)
            # LEFT, because batch_id is nullable by design: a returned slice from an oversold line
            # came from no batch at all (20261219000300). An inner join would drop that line from
            # the record.
            .outerjoin(MedicationBatch, MedicationBatch.id == ReturnItem.batch_id)
            .where(ReturnItem.return_id == return_id, ReturnItem.is_deleted.is_(False))
            .order_by(ReturnItem.line_no, ReturnItem.created_at, ReturnItem.id)
        )
    ).all()
    # WHAT WENT BACK WHERE. A refund can leave by more than one route - cash and a
    # re-issued store-credit balance - and the counter has to be able to say which
    # is which: a cashier handing over less cash than the customer expected needs
    # the receipt to explain it.
    parts = (
        await session.execute(
            select(Payment.method, func.sum(Payment.amount))
            .where(Payment.return_id == return_id, Payment.is_deleted.is_(False))
            .group_by(Payment.method)
        )
    ).all()
    return {
        **_summary(
            credit_note,
            invoice_number,
            customer_name=customer_name,
            eta_uuid=eta_uuid,
            original_eta_uuid=original_eta_uuid,
            exchange=exchange,
            new_invoice_number=new_number,
        ),
        "items": [_item(i, m, p, b) for i, m, p, b in rows],
        "refund_parts": {
            method: str((-Decimal(str(amount))).quantize(_CENTS, rounding=ROUND_HALF_UP))
            for method, amount in parts
        },
    }


async def list_returns(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    search: str | None = None,
    refund_method: str | None = None,
    kind: str | None = None,
) -> tuple[list[dict[str, object]], int]:
    """The branch's credit notes, and the questions a manager asks of them.

    THE HISTORY IS A QUESTION, NOT A LIST. Until these filters existed the endpoint answered
    "everything, newest first" and nothing else: a manager could not ask for one day, one customer,
    one invoice number, or the cash refunds alone. Each filter is a column the row already carries,
    so none of them costs a join beyond the exchange the kind needs.

    `kind` is "exchange" or "return_only", and it filters on the SAME two facts that decide the
    field in the row - the linked exchange and the credit note's own `exchange_credit` - so a
    filtered list and an unfiltered one cannot disagree about what an exchange is.
    """
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions = [Return.branch_id == branch_id, Return.is_deleted.is_(False)]
    if date_from is not None:
        conditions.append(Return.business_day >= date_from)
    if date_to is not None:
        conditions.append(Return.business_day <= date_to)
    if refund_method:
        conditions.append(Return.refund_method == refund_method)
    if search and search.strip():
        needle = f"%{search.strip()}%"
        conditions.append(
            or_(
                Return.return_number.ilike(needle),
                Invoice.invoice_number.ilike(needle),
                DataSubject.full_name.ilike(needle),
            )
        )
    if kind == "exchange":
        conditions.append(or_(Exchange.id.is_not(None), Return.exchange_credit > 0))
    elif kind == "return_only":
        conditions.append(Exchange.id.is_(None))
        conditions.append(Return.exchange_credit <= 0)
    elif kind is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message='kind must be "exchange" or "return_only".',
        )

    # One statement shape for the count and the page, so the total can never describe a different
    # population than the rows do.
    base = (
        select(Return)
        .join(Invoice, Invoice.id == Return.original_invoice_id)
        .outerjoin(Customer, Customer.id == Return.customer_id)
        .outerjoin(DataSubject, DataSubject.id == Customer.subject_id)
        .outerjoin(Exchange, Exchange.return_id == Return.id)
        .where(*conditions)
    )
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await session.execute(
            select(
                Return,
                Invoice.invoice_number,
                DataSubject.full_name,
                EReceiptQueue.eta_uuid,
                EReceiptQueue.original_eta_uuid,
                Exchange,
                NewInvoice.invoice_number,
            )
            .join(Invoice, Invoice.id == Return.original_invoice_id)
            .outerjoin(Customer, Customer.id == Return.customer_id)
            .outerjoin(DataSubject, DataSubject.id == Customer.subject_id)
            # One queue row per document: the credit note's own, keyed by the return it settles.
            .outerjoin(
                EReceiptQueue,
                (EReceiptQueue.return_id == Return.id)
                & (EReceiptQueue.document_type == "credit_note"),
            )
            .outerjoin(Exchange, Exchange.return_id == Return.id)
            .outerjoin(NewInvoice, NewInvoice.id == Exchange.new_invoice_id)
            .where(*conditions)
            .order_by(Return.created_at.desc(), Return.id)
            .offset(max(skip, 0))
            .limit(capped)
        )
    ).all()
    return [
        _summary(
            r,
            invoice_number,
            customer_name=customer_name,
            eta_uuid=eta_uuid,
            original_eta_uuid=original_eta_uuid,
            exchange=exchange,
            new_invoice_number=new_number,
        )
        for (
            r,
            invoice_number,
            customer_name,
            eta_uuid,
            original_eta_uuid,
            exchange,
            new_number,
        ) in rows
    ], int(total)


def _summary(
    r: Return,
    invoice_number: str,
    *,
    customer_name: str | None = None,
    eta_uuid: str | None = None,
    original_eta_uuid: str | None = None,
    exchange: Exchange | None = None,
    new_invoice_number: str | None = None,
) -> dict[str, object]:
    """One credit note as a person needs it, not as the row stores it.

    THE RECORD ALREADY HOLDS ALL OF THIS AND THE RESPONSE USED TO DROP IT. A refund dispute starts
    with
    "which pharmacist took it back", a customer cannot be read a UUID, a cash refund leaves a drawer
    that
    is counted at shift close, and a credit note is a fiscal document in Egypt whose authority
    reference
    is the first thing an inspection asks for. Every one of those facts was in the database and none
    of
    them was in this dictionary, so the product recorded them and then threw them away at the
    boundary.

    `created_by` and `cash_session_id` come from the row itself (created_by is on
    MandatoryAuditMixin, so
    every table has it); the customer name and the two ETA references come from joins the caller
    supplies.
    """
    return {
        "id": str(r.id),
        "return_number": r.return_number,
        "original_invoice_id": str(r.original_invoice_id),
        "original_invoice_number": invoice_number,
        "currency_code": r.currency_code,
        "subtotal": str(r.subtotal),
        "tax_amount": str(r.tax_amount),
        "total": str(r.total),
        "refund_method": r.refund_method,
        "reason": r.reason,
        "customer_id": str(r.customer_id) if r.customer_id else None,
        "customer_name": customer_name,
        "cash_session_id": str(r.cash_session_id) if r.cash_session_id else None,
        "created_by": str(r.created_by) if r.created_by else None,
        # A CREDIT NOTE'S OWN AUTHORITY REFERENCE, AND THE ONE IT WAS ISSUED AGAINST. Null means the
        # submission has not been made or has not been answered - not that the return is unrecorded.
        "eta_uuid": eta_uuid,
        "original_eta_uuid": original_eta_uuid,
        "created_at": r.created_at.isoformat(),
        # EXCHANGE OR RETURN ONLY, SAID RATHER THAN IMPLIED.
        #
        # The owner's sentence asks whether what came back was an exchange or a return only, and
        # until now no read path could answer it: `exchanges.return_id` and `new_invoice_id` were
        # written by exchange_service and read by nothing, so an exchange and a plain refund were
        # indistinguishable in the history - a record the product keeps and then ignores.
        #
        # `kind` is derived from TWO independent facts, not from the join alone: the exchange row
        # and the credit note's own `exchange_credit` (the part not paid out but applied to the
        # replacement sale). A broken join therefore cannot quietly turn an exchange into a return
        # only - it shows `kind: "exchange"` with `exchange: null`, and the mismatch is visible
        # rather than resolved in the wrong direction.
        "kind": _kind(r, exchange),
        "exchange_credit": str(r.exchange_credit),
        "exchange": (
            {
                "id": str(exchange.id),
                "new_invoice_id": str(exchange.new_invoice_id),
                "new_invoice_number": new_invoice_number,
                "return_total": str(exchange.return_total),
                "new_total": str(exchange.new_total),
                "difference": str(exchange.difference),
                "settlement_method": exchange.settlement_method,
            }
            if exchange is not None
            else None
        ),
    }


def _kind(r: Return, exchange: Exchange | None) -> str:
    """`exchange` or `return_only`, from the row's own credit and the linked exchange."""
    if exchange is not None or Decimal(str(r.exchange_credit or 0)) > 0:
        return "exchange"
    return "return_only"


def _item(
    item: ReturnItem,
    medication: Medication,
    packaging: MedicationPackaging,
    batch: MedicationBatch | None = None,
) -> dict[str, object]:
    """One returned line, with the lot it went back into when there was one.

    A NULL BATCH MEANS "NO BATCH EXISTED", NOT "WE DID NOT LOOK". `ReturnItem.batch_id` is nullable
    since
    20261219000300 because a returned slice from an oversold line came from no batch; `restocked`
    without a
    lot cannot be defended in a FEFO audit, and an expired pack restored to sellable stock would be
    invisible in the record. So the three cases stay distinguishable: a batch with a lot and an
    expiry, a
    line that had no batch at all, and - once a batch is joined but the line was not restocked - a
    line
    whose lot is irrelevant because nothing went back on the shelf.
    """
    return {
        "id": str(item.id),
        "medication_id": str(item.medication_id),
        # The batch is named whether or not it was restocked: a damaged line still came out of
        # a lot.
        "batch_id": str(item.batch_id) if item.batch_id else None,
        "lot": batch.batch_number if batch else None,
        "expiry": batch.expiry_date.isoformat() if batch else None,
        "trade_name": medication.trade_name,
        "trade_name_ar": medication.trade_name_ar,
        "packaging_name_ar": packaging.name_ar,
        "quantity": str(item.quantity),
        "unit_price": str(item.unit_price),
        "line_total": str(item.line_total),
        "tax_amount": str(item.tax_amount),
        "condition": item.condition,
        "stock_disposition": item.stock_disposition,
    }
