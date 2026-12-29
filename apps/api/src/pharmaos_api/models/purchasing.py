"""Purchasing-domain table mirrors (suppliers + purchase orders)."""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class Supplier(MandatoryColumnsMixin, Base):
    """Supplier master (P2-M1).

    Global (no branch_id) — CLAUDE.md allows suppliers to be shared across
    branches. Extends the Phase-1 name-only table (migration 0900) with full
    management fields (migration 1100). medication_batches.supplier_id FKs here.
    """

    __tablename__ = "suppliers"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tax_registration_no: Mapped[str | None] = mapped_column(String(50), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(120), nullable=True)
    #: THE TERMS AS A NUMBER (20261229001200), beside the human label above. The label stays free
    #: text because that is how a supplier's terms arrive; a due date cannot be computed from it
    #: without parsing "30 يوم" and "net 30", so the number is what the due date is computed from.
    #: NULL means nobody has recorded the terms - not "due immediately".
    payment_terms_days: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class PurchaseOrder(MandatoryColumnsMixin, Base):
    """Purchase order (P2-M2): request -> approve -> receive.

    Amounts are cost-side snapshots; receiving a line creates a batch via the
    inventory receiving path. status drives the lifecycle (see purchase_service).
    """

    __tablename__ = "purchase_orders"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=False
    )
    po_number: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'draft'"))
    order_date: Mapped[dt.date] = mapped_column(
        Date, nullable=False, server_default=text("CURRENT_DATE")
    )
    expected_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default=text("0"))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PurchaseItem(MandatoryColumnsMixin, Base):
    """One purchase-order line. Quantities/cost are AT THE ORDERED PACKAGING
    LEVEL (the packaging_id level the line was written in, box/strip/tablet);
    receiving converts to the smallest unit for the batch ledger
    (see purchase_service.receive).

    WHAT WAS ACTUALLY SUPPLIED is recorded here too (20261225000100), because a
    distributor's invoice is rarely `quantity x unit_cost`: it carries free units, a
    discount and sometimes freight. `bonus_quantity`, `discount_amount` and
    `freight_amount` are the running actuals over the line's receipts, the same way
    `qty_received` is. services/purchase_cost_service.py turns them into the two
    figures the product needs: the payable (what is owed, which must equal the
    invoice) and the cost per sellable unit (what the stock cost, which is the batch
    price written at receipt and the number margin and the below-cost guard read)."""

    __tablename__ = "purchase_items"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    packaging_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=False
    )
    qty_ordered: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    qty_received: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # The line's place in the purchase order, from the order it was written. NULL on
    # rows written before the column existed.
    line_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Free units supplied with this line, at this line's packaging level, accumulated over
    # its receipts. Sellable stock that is not money owed: receiving writes them into the
    # batch quantity and leaves the payable alone.
    bonus_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    # Money taken off this line by the distributor, accumulated over its receipts. A percent
    # quoted on the invoice is converted to this figure at receipt; the percent itself is not
    # stored, because a line received twice at two percentages has no single true one.
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    # Money the distributor charged to deliver this line, accumulated over its receipts.
    # Goods that cost money to reach the shelf did not cost only their unit price.
    freight_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )


class PurchaseReceipt(MandatoryColumnsMixin, Base):
    """One goods-in: the delivery itself, as a document (20261226000100).

    WHY THIS TABLE EXISTS. A goods-in used to write N batches, update N purchase lines and post
    one payable, and the only row keyed to the request was `purchase_receipt_keys`. So a delivery
    had no number, no delivery-note reference, no rejected quantity and nowhere to record what the
    driver refused - and the supply terms accumulated on the purchase line, which is exact within
    one delivery and a blend across several.

    A pharmacy argues with a distributor about a delivery. This row is what the argument is about:
    its `receipt_number` is what a pharmacist writes on the driver's paper, `received_on` is the
    pharmacy's own day the goods arrived, and `received_by` is who signed for them.

    IMMUTABLE ONCE WRITTEN. `trg_purchase_receipts_no_update` runs the tree's append-only guard
    (forbid_financial_update), so a correction is a new document rather than an edit - the same
    rule every other money row follows.
    """

    __tablename__ = "purchase_receipts"
    __table_args__ = (
        UniqueConstraint("branch_id", "receipt_number", name="uq_purchase_receipt_number"),
    )

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=False
    )
    #: Copied from the order so the document stands alone: a receipt printed for a distributor
    #: carries the supplier, and reading it must not need the order to still exist.
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=True
    )
    #: RCP-YYYYMMDD-NNNN, allocated per branch and per `received_on` day by services/numbering.py.
    receipt_number: Mapped[str] = mapped_column(String(30), nullable=False)
    #: The reference on the driver's own paper. NULL = nobody wrote it down, never ''.
    delivery_note_ref: Mapped[str | None] = mapped_column(String(60), nullable=True)
    #: The pharmacy's day the goods arrived (timeutil.pharmacy_today), not the host's date.
    received_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    #: Who signed for the goods. NULL only on a reconstructed receipt (is_backfilled).
    received_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: TRUE on the one receipt 20261226000100 reconstructed per already-received order, so a
    #: reader can tell a document that was recorded from one rebuilt out of a sum.
    is_backfilled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )


class PurchaseReceiptLine(MandatoryColumnsMixin, Base):
    """One purchase line as one delivery delivered it (20261226000100).

    `accepted_quantity` is what went on the shelf and what the pharmacy owes for;
    `refused_quantity` is what the driver took back, with `refusal_reason` saying why. A refusal is
    a fact about the DELIVERY, not a correction to the order: `qty_ordered` is untouched, because
    the pharmacy still wants those units and closing the order short stays the pharmacist's
    decision.

    THE IDENTITY THIS TABLE CARRIES. The purchase line's totals ARE the sum of these rows -
    qty_received, bonus_quantity, discount_amount and freight_amount - and the database holds it
    with `trg_purchase_receipt_line_totals` (deferred to commit, because the line and its receipt
    are written in one transaction and in either order). If the identity does not hold, the
    document is decoration.

    THE MONEY IS THIS DELIVERY'S OWN. gross, discount, freight, payable and
    `cost_per_smallest_unit` are the output of services/purchase_cost_service.py for this one
    delivery, so the cost of a delivery can be read without re-deriving it from a blend of several.
    """

    __tablename__ = "purchase_receipt_lines"

    receipt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_receipts.id"), nullable=False
    )
    purchase_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_items.id"), nullable=False
    )
    #: Units that went on the shelf, at the order line's packaging level.
    accepted_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    #: Free units supplied with them, at the same level: sellable stock, not money owed.
    bonus_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    #: Units the driver took back: not stock, not owed, not a correction to qty_ordered.
    refused_quantity: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    refusal_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: The line's price at this delivery, snapshotted: a receipt must not change meaning when the
    #: order line behind it is edited.
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    #: Smallest units inside one unit of the order's packaging level, as this delivery converted
    #: them. NULL when nothing was accepted, and on a reconstructed line whose movements were not
    #: found (see the migration header: content_in_base_units is not maintained for packaging rows
    #: created after 20261223001400, so the figure is read out of the stock ledger instead).
    pack_factor: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    gross_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    freight_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    #: gross - discount + freight: what the supplier will invoice for this delivery.
    payable_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )
    #: payable / ((accepted + bonus) x pack_factor): the batch price this delivery wrote. NULL on a
    #: reconstructed line, where the price the old path wrote lives in medication_batches.
    cost_per_smallest_unit: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    #: The lot this delivery created, when it created one.
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_batches.id"), nullable=True
    )
    #: TRUE on the lines of a reconstructed receipt. It is on the line because the two figures it
    #: may leave out are per line and a CHECK cannot read the parent row; the trigger refuses a
    #: line whose flag disagrees with its receipt.
    is_backfilled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )


class PurchaseReceiptKey(MandatoryColumnsMixin, Base):
    """One applied goods-in request, keyed by the client's idempotency key.

    A double-click on Receive, or a retried request after a lost response, must
    not receive the same goods twice: the key is written in the SAME transaction
    as the receipt, and UNIQUE(purchase_order_id, key) turns the second attempt
    into a no-op answer instead of a second batch and a second stock movement.

    WHY THIS IS A TABLE AND NOT A COLUMN LIKE EVERY OTHER MOVEMENT. Every other
    keyed movement produces one document row and the key lives on it (invoice,
    parked sale, return, exchange, cash movement, expense, ledger entry). A goods-in
    receipt produces NO document of its own: one request writes N batches, updates
    N purchase items and posts one payable. There is no row that IS the receipt, so
    the key needs a table of its own. That is a real reason, not an oversight, and
    it is written down here so the next person does not "tidy" it into a column
    that has nothing to hang on.

    WHAT THIS TABLE CARRIES, AND WHY IT IS NOT JUST A KEY: a fingerprint of the payload.
    The other movements store the digest of the request and answer 409 when the same key
    arrives with a different payload. A goods-in did not (20261223001300), so a replay that
    was meant to add or correct goods was answered as a plain no-op and reported as
    success - the receipt was swallowed and the stock never recorded. `payload_hash` closes
    that: same key and same payload is the retry the key exists for, same key and a
    different payload is a 409 E-SYN-001. NULL means the receipt was written before that
    migration and carries no evidence, which the service refuses rather than guesses at.
    """

    __tablename__ = "purchase_receipt_keys"
    __table_args__ = (UniqueConstraint("purchase_order_id", "key", name="uq_purchase_receipt_key"),)

    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    #: sha256 of the canonical receipt payload (services/idempotency.fingerprint). A key may
    #: only be reused with the same payload; a different one is a 409. NULL only on receipts
    #: written before 20261223001300.
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: The delivery this request wrote (20261226000100). NULL on a key written before a goods-in
    #: produced a document: the retry then answers with the order, as it always did.
    purchase_receipt_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_receipts.id"), nullable=True
    )


class SupplierCheque(Base):
    """A cheque received from a distributor, and whether it has cleared (20261229001500).

    Part 5, row 5.10. The state lives here and the money lives in supplier_ledger_entries, which is
    why this table is NOT a ledger mirror: `ledger_entry_id` is written when the cheque clears and
    `bounce_entry_id` when a cleared cheque comes back. Neither is ever cleared to NULL - the
    database's own trigger refuses it - because a correction here is a second row, never an erasure.

    No is_deleted column, on purpose: a cheque is a record. `status` moves forward only
    (under_collection -> cleared | bounced, cleared -> bounced) and the row is never deleted.
    """

    __tablename__ = "supplier_cheques"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=False
    )
    cheque_number: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # The date on the paper, when it was recorded. NULL is "nobody wrote it down", not "due today".
    due_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'under_collection'")
    )
    # The payment row the clearing wrote, and the reversal row a bounce after clearing wrote.
    #
    # NO ForeignKey() HERE, DELIBERATELY - the same rule models/operations.py:158 records for
    # cash_movements.supplier_ledger_entry_id. supplier_ledger_entries has no mapped class (the
    # ledger is written in raw SQL by supplier_service and pilot_import), so a ForeignKey() naming
    # it cannot be resolved when SQLAlchemy builds its metadata and the whole mapper fails:
    # NoReferencedTableError on 'supplier_cheques.ledger_entry_id'. The database still holds the
    # reference - 20261229001500 declares both columns REFERENCES supplier_ledger_entries(id) - so
    # the integrity is enforced where it belongs; only the ORM's copy of the relationship is absent.
    ledger_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    bounce_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    cleared_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cleared_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    bounced_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bounced_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    bounce_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    idempotency_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    sync_version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
