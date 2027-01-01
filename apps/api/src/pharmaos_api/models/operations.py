"""Operational table mirrors (batches / movements / invoices / items)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, IdempotentMovementMixin, MandatoryColumnsMixin
from pharmaos_api.timeutil import pharmacy_today


class MedicationBatch(MandatoryColumnsMixin, Base):
    __tablename__ = "medication_batches"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    # THE RECEIPT'S RETRY KEY (20261227000500). A goods-in that arrives twice receives twice; the
    # key and its fingerprint live on the row they protect, so a retry is answered from the batch
    # it already created. NULL for rows written before this and for callers that pass none.
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    idempotency_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    batch_number: Mapped[str] = mapped_column(String(50), nullable=False)
    expiry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    # Units physically inside this batch that nobody may sell yet: a customer
    # return waits here until a pharmacist inspects it (20261217001000).
    # sellable = quantity - held_quantity, and both the derived cache and FEFO
    # read the difference, never the raw quantity.
    held_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    # Units of this lot that came back from a customer damaged (20261218000150). Inside quantity
    # and inside
    # held_quantity, so never sellable; release_hold refuses to release them. A permanent floor,
    # not a counter.
    damaged_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    #: WHERE THE PRICE CAME FROM (20270101030000). purchase_price cannot say whether a 0.00 lot
    #: cost nothing or was never priced, and every reader that multiplies by it was reading the
    #: second as the first. invoice = a supplier invoice or purchase order line; manual = a person
    #: entered it; unknown = nobody recorded it. Rows that predate the column are all unknown.
    cost_source: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'unknown'"), default="unknown"
    )
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    received_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class StockMovement(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    """One movement of stock.

    THE RETRY KEY LIVES HERE (20261227000600) rather than on the batch: a batch receives many
    movements, so a key on the batch would refuse the second legitimate adjustment forever. The
    movement IS the effect, and this table is append-only, so a key written here cannot be rewritten
    afterwards - which is exactly what a retry needs to find the row it already made.
    """

    __tablename__ = "stock_movements"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=False
    )
    #: THE DAY THIS MOVEMENT BELONGS TO (20261229001300), recorded at issue from the same rule a
    #: sale and a cash session use, instead of being derived from created_at at read time. A value
    #: derived at read time moves when the thing it derives from moves: created_at::date resolves
    #: against whatever zone the connection carries, so correcting a pharmacy's zone would re-file
    #: last month's write-offs and change a closed month's P&L.
    business_day: Mapped[dt.date] = mapped_column(
        Date, nullable=False, default=pharmacy_today, server_default=text("(now())::date")
    )
    movement_type: Mapped[str] = mapped_column(String(30), nullable=False)
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    # expired | damaged, on expiry_writeoff movements only (20261218000600). The report
    # groups by this; `reason` stays the sentence a person wrote and is never parsed.
    writeoff_cause: Mapped[str | None] = mapped_column(String(20), nullable=True)
    #: COST AT THE MOMENT VALUE MOVED (20270101010000), in the movement's own currency.
    #: Written once and never revised, because this table is append-only. NULL means no
    #: priced source was available for this movement - an expiry writeoff, a stocktake
    #: adjustment, an opening balance with no invoice - and that NULL is reported by reason
    #: rather than defaulted, zeroed or averaged: a number that was guessed is a lie that
    #: survives every future reconciliation.
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)


class CashSession(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    """Cashier drawer session (P1-M10). expected/counted/discrepancy freeze at
    close — a shift's Z numbers never drift when later data changes."""

    __tablename__ = "cash_sessions"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    cashier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    # F-06: the counter this drawer sits on. Nullable: sessions opened before the
    # till registry, or by a client the gateway cannot place.
    till_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tills.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'open'"))
    opening_float: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    opened_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    #: The day this drawer belongs to, recorded when it opened. NOT derivable from its
    #: documents: a drawer open across midnight holds two calendar days' sales, and the Z
    #: is about the session - the day it opened is the day it reports.
    business_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    expected_cash: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    counted_cash: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    discrepancy: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    closing_notes: Mapped[str | None] = mapped_column(String, nullable=True)
    #: THE SHEET AS IT WAS PRINTED AT CLOSE (20261229001400). The session's summary, stored when the
    #: drawer closed, so a Z reprinted a month later is the document that was signed rather than a
    #: live recomputation of the same shift. NULL while the drawer is open, and on sessions closed
    #: before the column existed - those keep the frozen expected_cash they always had.
    z_document: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class CashMovement(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    """Cash paid into (+) or out of (-) the drawer outside a sale (WAVE 2 / B-16).
    Append-only (DB trigger); corrections are compensating movements."""

    __tablename__ = "cash_movements"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    cash_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id"), nullable=False
    )
    # THE DOCUMENT NUMBER (20261229000900): CM-YYYYMMDD-NNNN from the one numbering rule. NULL on a
    # movement written before the column existed - those are named by their day and their amount.
    movement_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(30), nullable=False)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    #: The supplier_ledger_entries row this movement settles (20261225000400). Set on
    #: `supplier_payment` movements and on nothing else: the payment and the cash leaving the
    #: drawer are one fact, and the constraint in the migration makes them inseparable.
    #:
    #: NO ForeignKey() HERE, DELIBERATELY. supplier_ledger_entries has no mapped class - the
    #: ledger is written through raw SQL in supplier_service - and a ForeignKey() to a table with
    #: no model cannot be resolved when SQLAlchemy configures its mappers: it raises
    #: NoReferencedTableError for every process that touches CashMovement, which is the whole API.
    #: The reference is enforced where it belongs: the migration's FK and the
    #: chk_cash_movement_supplier_link constraint apply to every writer, including this one.
    supplier_ledger_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )


class Invoice(MandatoryColumnsMixin, Base):
    __tablename__ = "invoices"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    invoice_number: Mapped[str] = mapped_column(String(30), nullable=False)
    #: The day this document belongs to, recorded when it was issued from the device
    #: timezone in force at that moment. The number's day and every report's day come
    #: from here, so a clock that moves later cannot put the document in a second day.
    business_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    invoice_type: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'retail'")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'completed'")
    )
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    # Sale-time lookup result: TRUE = profile resolved, FALSE = none, NULL = not recorded.
    tax_profile_resolved: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_method: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'cash'")
    )
    # P1-M10 — session linkage + customer cash carry-through
    cash_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id"), nullable=True
    )
    tendered_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    change_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # P2-M5 — optional customer link (loyalty accrual + purchase history).
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=True
    )
    # WAVE 2 / D-05: manual discount requested (%), and the manager who approved it
    # when it exceeded the requester's own authority. discount_amount stays the total.
    manual_discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    discount_approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    # THE IDENTITY THIS SALE WAS ISSUED UNDER (20261229000600): the branch's name, address, phone,
    # licence number, tax registration number, return policy and thank-you line, frozen when the
    # invoice was written. The printed receipt reads THIS, so a reprint months later is the same
    # document the customer was handed rather than today's settings. NULL on a sale that predates
    # the column, which falls back to the live settings row.
    issuer_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # WHICH TAX SYSTEM THIS SALE WAS ISSUED UNDER (20261229000700): the einvoice_system the sale
    # resolved, recorded on the document. The return path reads THIS rather than today's branch
    # profile, so a profile changed between a sale and its return cannot skip the credit note that
    # the sale's own receipt obliges. NULL is "not recorded" - a sale written before the column -
    # and is treated as UNKNOWN by the return path, never as "not on ETA".
    einvoice_system: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # F-004 — client retry key (unique per branch+cashier when set).
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    idempotency_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)


class InvoiceItem(MandatoryColumnsMixin, Base):
    __tablename__ = "invoice_items"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    packaging_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=False
    )
    # Nullable by design (20261218000100_oversell_variance): a slice that came from no batch
    # because the shelf held less than the sale. Exactly one of batch_id / unbatched_quantity
    # is set, and the database enforces it with chk_invoice_items_allocation.
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=True
    )
    # Smallest units on this row that came from no batch. Zero on every normally allocated
    # slice. An explicit column rather than "batch_id is null": a null cannot distinguish
    # "none allocated" from "not yet allocated" from "the batch was deleted".
    unbatched_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    qty_smallest: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # NAME SNAPSHOT (20261223000800): the name this line was rung up under, frozen when
    # the sale was written. The receipt and every per-line read print THIS, never the
    # catalogue's current name, so renaming a medicine cannot rewrite a sale already made.
    # Nullable only for a row written before the column existed that the backfill could
    # not name (its medication row is gone); no write path here produces one.
    sold_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The line's place in the sale, written from the cart order (cart lines in the order
    # they were added, and within one line the FEFO slices in the order they were picked).
    # Nullable because rows written before the column existed carry no recorded order:
    # the printed receipt falls back to (created_at, id) for those, which is stable and
    # is not the cart order. A position is 1 or more; NULL is "not recorded".
    line_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # COGS snapshot: the unit cost (per SMALLEST unit) this slice was costed at
    # when the sale was written. Reports read THIS, never the batch's current
    # purchase_price, so correcting a batch price cannot rewrite sold history.
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    # P2-M6 — per-line VAT snapshot (prices are inclusive; tax_amount is the VAT
    # extracted from line_total at tax_rate).
    tax_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default=text("0")
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )


class OversellVariance(MandatoryColumnsMixin, Base):
    """One oversold sale line (20261218000100_oversell_variance).

    A sale may dispense more than the shelf records when a cashier acknowledges it: the stock
    map was wrong and the shelf was right. The difference is a VARIANCE - not a debt, not a
    backorder - valued at the last known batch cost, so the margin report does not quietly gain
    354 units of free stock.

    Returns against the unbatched part decrement `shortfall` here and never a stock row: a
    customer returning 480 of a sale where 126 came off the shelf must not leave the pharmacy
    claiming units that never existed.
    """

    __tablename__ = "oversell_variances"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False
    )
    invoice_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoice_items.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    # All three at the invoice item's qty_smallest unit, so the report can subtract one from
    # another without a conversion nobody wrote down.
    quantity_sold: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    quantity_allocated: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    # Frozen at the sale: what the shelf could not cover that day. A return does not rewrite it.
    shortfall: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    # What has come back since (20261219000200). Outstanding = shortfall - shortfall_returned.
    # These units never came off a shelf, so this never moves a stock row.
    shortfall_returned: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    # Frozen at the sale: the last known batch cost per smallest unit, and its value.
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    shortfall_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    # WHERE that cost came from (20261219000100): branch_last_batch, other_branch_last_batch or
    # none, plus the batch it came from. An audited number without its provenance cannot be
    # defended two years later, which is the same failure as a refusal code that does not name
    # the permission.
    unit_cost_source: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'branch_last_batch'")
    )
    unit_cost_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=True
    )
    acknowledged_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    acknowledged_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class BelowCostAcknowledgement(MandatoryColumnsMixin, Base):
    """One sale slice sold below the cost that slice carried (20261222120000).

    The sale prices from the catalogue and costs from the batch, so the two can disagree without
    anybody noticing: a stale shelf price, a promotion, an expiring line. The product refuses the
    sale once and completes it when the till acknowledges the line; this row is that decision,
    with its numbers frozen at the sale so a later cost correction cannot rewrite the loss.

    Written inside the sale's own transaction and never in a second one: an acknowledgement about
    a sale that never happened is worse than no record, and one that can be lost while the sale
    stands leaves the loss unrecorded. One row per invoice item (the unique index says so),
    because the slices of one line can carry different costs.
    """

    __tablename__ = "below_cost_acknowledgements"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False
    )
    invoice_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoice_items.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    # NULL on the unbatched slice of an acknowledged oversell: the cost is the last known one,
    # the same figure the invoice item carries.
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=True
    )
    quantity_smallest: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    # The batch's cost per smallest unit at the sale, and the three money figures derived from it.
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    cost_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    revenue_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    loss_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    acknowledged_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    acknowledged_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class PriceBelowCostAcknowledgement(MandatoryColumnsMixin, Base):
    """A price SET below the recorded cost.

    The sale-side twin is :class:`BelowCostAcknowledgement`: a cashier accepting a loss on a
    sale. This one is the manager setting the price that makes every sale a loss — the same
    loss, recorded at the end where it was decided. The figures are frozen here for the same
    reason they are frozen there: a later cost correction must not rewrite the decision.

    Read both through the `below_cost_ledger` view, never one alone.
    """

    __tablename__ = "price_below_cost_acknowledgements"

    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=True
    )
    packaging_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=True
    )
    price_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalog_price_versions.id"), nullable=True
    )
    selling_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    difference: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    price_source: Mapped[str] = mapped_column(String(20), nullable=False)
    approved_kind: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'user'")
    )
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    acknowledged_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class PackSerial(MandatoryColumnsMixin, Base):
    """Per-pack GS1 serial (P2-M3, EDA track & trace). Captured on receive
    (in_stock), linked to an invoice on dispense. UNIQUE(gtin, serial_number)."""

    __tablename__ = "pack_serials"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=False
    )
    serial_number: Mapped[str] = mapped_column(String(64), nullable=False)
    gtin: Mapped[str] = mapped_column(String(14), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'in_stock'")
    )
    dispensed_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True
    )
    tt_report_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'pending'")
    )


class BranchTransfer(MandatoryColumnsMixin, Base):
    """Stock moved between two branches of the same pharmacy (20261222140000).

    The state is the design: `draft` (nothing moved), `sent` (out of the sending branch, in
    transit), `received` (arrived at the receiving branch), `cancelled` (draft only). The
    in-transit figure is derived from `sent`, never stored.
    """

    __tablename__ = "branch_transfers"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    to_branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    transfer_number: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default=text("'draft'"))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    business_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    received_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class BranchTransferLine(MandatoryColumnsMixin, Base):
    """One batch of one medicine moving between branches (20261222140000).

    `receiving_batch_id` is NULL until the transfer is received - while the goods are in transit
    there is no batch at the destination to point at. `unit_cost` is frozen at send, so the
    receiving branch's new batch is valued at what the stock cost rather than at zero.
    """

    __tablename__ = "branch_transfer_lines"

    transfer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branch_transfers.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    source_batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=False
    )
    receiving_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)


class Return(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    """Credit note (P2-M7) — references the original invoice; the invoice itself
    is never modified (CLAUDE.md rule 14). Amounts are magnitudes (the credit)."""

    __tablename__ = "returns"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    original_invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False
    )
    return_number: Mapped[str] = mapped_column(String(30), nullable=False)
    #: The day the credit note belongs to, recorded at issue (see Invoice.business_day).
    business_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    refund_method: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'cash'")
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=True
    )
    cash_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id"), nullable=True
    )
    # WAVE 2 / B19: the part of this credit note applied to a replacement sale
    # instead of being paid out. `total` stays the full credit.
    exchange_credit: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    # 20261223000600 — a SEPARATE approval, when one was used. NULL means the performer acted
    # under their own sales.return, which is the normal case and not a missing approval.
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReturnItem(MandatoryColumnsMixin, Base):
    __tablename__ = "return_items"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    return_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("returns.id"), nullable=False
    )
    invoice_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoice_items.id"), nullable=True
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    packaging_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=False
    )
    # Nullable (20261219000300): a returned slice from an oversold line came from no batch.
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    qty_smallest: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # The line's place in the credit note, from the order the return was rung up. NULL on
    # rows written before the column existed: not recorded, so not guessed.
    line_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # sound | damaged | unrecorded, stated per returned line (20261218000150). The returns screen
    # asks sound or
    # damaged; unrecorded is a caller that cannot ask yet, and it holds the units for inspection
    # rather than
    # restocking them. NULL only on returns recorded before the column existed.
    condition: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # restocked for a sound line, damaged_not_sellable for a damaged one, held_for_inspection for
    # an unrecorded
    # one; constrained to agree with condition.
    stock_disposition: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # NAME SNAPSHOT (20261229000500): the name this line was CREDITED under, copied from the
    # sale line it returns. The credit note is built at promotion, which can be days after the
    # return when the original receipt is still waiting for the authority, so reading the
    # catalogue at build time let a rename put a product the customer never bought onto the note -
    # and change its eta_uuid, which is the hash of its bytes. NULL only on a row whose sale line
    # predates invoice_items.sold_name and whose medication could not name it; the payload then
    # falls back to the live name rather than inventing one.
    sold_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Copied from the ORIGINAL sale line's unit_cost: returned units cost exactly
    # what the sale was costed at (symmetric P&L), whatever the batch price is now.
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default=text("0")
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    # WHAT THE LINE KNEW WHEN IT WAS WRITTEN (20261223002300): the display-unit quantity already
    # returned against this invoice line before this return, and the quantity this line returns.
    # Written from the SAME sum the over-return cap subtracts, in the same transaction, so the
    # pair is what the cap saw rather than a second computation that could drift from it. The cap
    # still computes from the sum; these columns record, they do not decide. NULL on both means
    # the return predates the record, never "nothing had been returned".
    quantity_previous: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    quantity_now: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)


class Payment(MandatoryColumnsMixin, Base):
    """Signed money ledger (P2-M7): +amount for a sale receipt, -amount for a
    refund. Belongs to EITHER an invoice or a return."""

    __tablename__ = "payments"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True
    )
    return_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("returns.id"), nullable=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    cash_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id"), nullable=True
    )
    reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # WAVE 2 / D-03: a customer collection (debt payment) belongs to its ledger entry.
    ledger_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customer_ledger_entries.id"), nullable=True
    )
    # 20261223000200: a row that reverses carries the id of what it reverses, and a unique index
    # makes a second reversal of the same payment impossible. NULL on an ordinary tender. The model
    # had no field for it, so the tenders check counted a correction against the invoice total - the
    # constraint was refusing the correction rather than the sale.
    reverses_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payments.id"), nullable=True
    )


class Alert(MandatoryColumnsMixin, Base):
    """Smart alert state (P3-M6, CLAUDE.md ALERT_RULES / ratified D4).

    alerts = WHAT is wrong (lifecycle: active -> acknowledged -> resolved);
    notifications (P3-M7) = HOW it is delivered. One live alert per
    (branch_id, dedup_key) — the partial unique index uq_alerts_dedup_active —
    so idempotent rule evaluation never duplicates rows. System-generated rows
    carry created_by NULL."""

    __tablename__ = "alerts"

    # NULL = device-wide. Inventory conditions belong to a branch; a login
    # attempt or a permission refusal does not, and filing one against a guessed
    # branch would send the person investigating to the wrong place (F-12b).
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=True
    )
    rule_key: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    message_key: Mapped[str] = mapped_column(String(60), nullable=False)
    params: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(15), nullable=False, server_default=text("'active'"))
    dedup_key: Mapped[str] = mapped_column(String(160), nullable=False)
    first_seen: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    last_seen: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    acknowledged_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Notification(MandatoryColumnsMixin, Base):
    """Notification DELIVERY row (P3-M7, ratified D4/D5).

    Separate from alerts (STATE): an alert is "what is wrong", a notification
    is "how a human is told". in_app/desktop rows are delivered on creation
    (sent_at set); email rows queue behind a provider gateway (sent_at NULL
    until a configured provider actually sends). user_id NULL = branch
    broadcast (no user-branch membership exists to fan out per individual)."""

    __tablename__ = "notifications"

    # NULL = device-wide, matching the alert it delivers (F-12b).
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    channel: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'in_app'")
    )
    priority: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'medium'")
    )
    title_key: Mapped[str] = mapped_column(String(60), nullable=False)
    body_key: Mapped[str] = mapped_column(String(60), nullable=False)
    params: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    read_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    related_alert_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("alerts.id"), nullable=True
    )


class StocktakeSession(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    """One stocktake run (الجرد) — daily quick / weekly cycle / custom.

    Count is per BATCH: stocktake_lines snapshot the batch quantity under a
    row lock when a count is recorded, so concurrent sales never corrupt the
    diff. Approval re-locks and applies the diffs in ONE transaction via the
    shared adjustment primitive (movement_type='adjustment',
    reference_type='stocktake'); controlled diffs additionally hit
    controlled_substance_log(source='stocktake')."""

    __tablename__ = "stocktake_sessions"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    session_type: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'custom'")
    )
    scope: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(15), nullable=False, server_default=text("'draft'"))
    blind: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # THE APPROVAL'S OWN ANSWER, KEPT ON THE DOCUMENT (20261229000400). A retried approval is
    # answered from the row rather than recomputed: how many diffs moved stock, how many counted
    # lines matched and moved nothing, and how many controlled-substance rows it wrote exist only at
    # the moment of approval, so a replay that recalculated them would answer a different question.
    applied_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    zero_diff_skipped_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    controlled_rows_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    lines_expected: Mapped[int] = mapped_column(nullable=False, server_default=text("0"))
    lines_counted: Mapped[int] = mapped_column(nullable=False, server_default=text("0"))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class StocktakeLine(MandatoryColumnsMixin, Base):
    """One counted batch. system_qty_at_count is snapshotted UNDER LOCK at
    count-record time; diff = counted_qty - system_qty_at_count. flag
    'needs_recount' marks lines whose live quantity moved against the diff at
    approval — they are skipped (no movement) instead of failing the session."""

    __tablename__ = "stocktake_lines"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("stocktake_sessions.id"), nullable=False
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    system_qty_at_count: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    counted_qty: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    diff: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(30), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    counted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    counted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    adjustment_movement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("stock_movements.id"), nullable=True
    )
    flag: Mapped[str | None] = mapped_column(String(20), nullable=True)


class StocktakeSettings(MandatoryColumnsMixin, Base):
    """One row per branch: stocktake cadence knobs (overdue alert window,
    blind-by-default for new sessions)."""

    __tablename__ = "stocktake_settings"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), primary_key=True
    )
    daily_overdue_days: Mapped[int] = mapped_column(nullable=False, server_default=text("7"))
    blind_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE")
    )


class ShortageItem(MandatoryColumnsMixin, Base):
    """النواقص — pharmacy (own stockouts, auto-fed from the alert engine) and
    market (customer requests the branch cannot fill). Auto-sync never
    resurrects a staff-closed item: closed rows carry suppress_auto_resync
    until stock actually arrives (recovered → cleared)."""

    __tablename__ = "shortage_items"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    medication_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=True
    )
    name_text: Mapped[str] = mapped_column(String(255), nullable=False)
    qty_needed: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("1")
    )
    status: Mapped[str] = mapped_column(String(15), nullable=False, server_default=text("'open'"))
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=True
    )
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=True
    )
    customer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    ask_count: Mapped[int] = mapped_column(nullable=False, server_default=text("1"))
    last_asked_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ordered_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_checked_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    suppress_auto_resync: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class DiscountApproval(MandatoryColumnsMixin, Base):
    """Single-use manager approval for a manual discount (WAVE 2 / D-05). Only the
    SHA-256 of the token is stored; bound to branch + requester + exact percent."""

    __tablename__ = "discount_approvals"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    approved_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    discount_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True, unique=True
    )
    consumed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Exchange(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    """A return and its replacement in one movement (WAVE 2 / B19).

    `exchange_credit` is what the credit note contributed to the replacement
    (min of the two totals); `difference` is signed (positive = the customer paid
    the difference, negative = the customer was refunded it)."""

    __tablename__ = "exchanges"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    original_invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False
    )
    return_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("returns.id"), nullable=False, unique=True
    )
    new_invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False, unique=True
    )
    return_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    new_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    exchange_credit: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    difference: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    settlement_method: Mapped[str] = mapped_column(String(20), nullable=False)
    cash_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id"), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)


class ParkedSale(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    """A held cart (WAVE 2 / B18). Books nothing: no stock, no money, no invoice.

    `cart` is the POS payload verbatim; the lifecycle moves parked -> resumed,
    resumed -> parked (requeue, a claim nobody finished) or parked -> cancelled,
    and every transition is audited."""

    __tablename__ = "parked_sales"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    cash_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id"), nullable=True
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=True
    )
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cart: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    line_count: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_total: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'parked'"))
    parked_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    resumed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Who CLAIMED the cart at resume time (20261210000500). `updated_by` cannot
    # answer that: the completion link rewrites it.
    resumed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resumed_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True
    )


class ReceiptPriceCheck(MandatoryColumnsMixin, Base):
    """What one goods receipt saw, frozen (20261213000100).

    Written once per batch inside the receiving transaction: the unit cost, the
    sale unit it converts to, the selling price in force, the margin those imply,
    and the comparison with the approved public price. The database refuses an
    update to any of it (receipt_price_check_guard), so this row is evidence of
    what the operator was shown, not a working copy of a price.
    """

    __tablename__ = "receipt_price_checks"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    packaging_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=False
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=False
    )
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    pack_factor: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    cost_per_sale_unit: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    selling_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    margin_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 3), nullable=True)

    public_price_on_file: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    public_price_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    previous_public_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    move_ratio: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    public_price_observed: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    gap_egp: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)

    exact_match: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    corroborated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )

    verdict: Mapped[str] = mapped_column(String(20), nullable=False)
    verdict_basis: Mapped[str] = mapped_column(String(10), nullable=False)
    corroboration: Mapped[str] = mapped_column(String(20), nullable=False)


class InvoiceCancellation(MandatoryColumnsMixin, Base):
    """A sale that was undone (20261223000500).

    The invoice row itself only moves to `status = 'cancelled'`; everything that happened — who,
    when, why, who approved — is here, and this row is append-only. `total` and `currency_code` are
    frozen snapshots of what the cancellation reversed, because the invoice's amounts are immutable
    and a report reading this table later must still say what was undone.
    """

    __tablename__ = "invoice_cancellations"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False, unique=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    cancelled_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    cancelled_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    approved_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    # THE SETTLEMENT (20261230000200, plan ٣.٤/٣.٥). A cancellation performed after its day's
    # drawer was counted also settles that day's announced total, and this is the document that
    # names the difference: its number, the business day it moves, and the amounts it moved,
    # frozen here for the same reason `total` is. NULL on a cancellation performed while the day
    # was still open — nothing had been announced, so nothing needed a document.
    settlement_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    business_day: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    tax_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True, server_default=text("0")
    )
    cost_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2), nullable=True, server_default=text("0")
    )
