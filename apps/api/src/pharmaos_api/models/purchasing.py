"""Purchasing-domain table mirrors (suppliers + purchase orders)."""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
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
