"""Customer + loyalty models (P2-M5).

A `Customer` is the pharmacy's ACCOUNT for a person: loyalty balance, credit limit, branch
scope. The person's identifiers - name, phone, address, national ID, insurance number,
free-text notes - live on `data_subjects` (models/privacy.py) and this row points at them
through `subject_id`. Erasure scrubs the subject; the account, and every invoice that points
at it, survives.

loyalty_points is the derived balance; the append-only loyalty_transactions ledger is the truth.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from pharmaos_api.models.base import Base, IdempotentMovementMixin, MandatoryColumnsMixin
from pharmaos_api.models.privacy import DataSubject


class Customer(MandatoryColumnsMixin, Base):
    __tablename__ = "customers"

    # The person this account belongs to. Joined eagerly: every read of a customer is a read of
    # their name and phone, and a lazy load inside an async request is a MissingGreenlet waiting
    # to happen.
    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_subjects.id"), nullable=False, unique=True
    )
    subject: Mapped[DataSubject] = relationship(lazy="joined", innerjoin=True)

    loyalty_points: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    # WAVE 2 / D-03: NULL = credit sales not allowed for this customer.
    credit_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # THE RECORD IS KEPT WHEN IT IS CONSOLIDATED (20261223000600). A duplicate account is
    # merged into a survivor rather than deleted: every invoice, return and ledger row it owns
    # still resolves, a search can say where the person went, and the fact that a merge
    # happened survives. The money moves by transfer entries, never by rewriting the ledgers.
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=True
    )
    merged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    merge_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)


class CustomerBranch(MandatoryColumnsMixin, Base):
    """Branch scope for customer PII and loyalty operations.

    Customers may be shared deliberately, but only among branches that have an
    explicit membership row.  This keeps the customer master usable without
    making every customer globally readable by every branch user.
    """

    __tablename__ = "customer_branches"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )


class LoyaltyTransaction(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    __tablename__ = "loyalty_transactions"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False
    )
    points_delta: Mapped[int] = mapped_column(BigInteger, nullable=False)
    txn_type: Mapped[str] = mapped_column(String(20), nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String, nullable=True)


class CustomerLedgerEntry(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    """Append-only receivables sub-ledger (WAVE 2 / D-03). Signed amount:
    + credit_sale (debt), - collection / return_relief. The DB trigger forbids
    UPDATE/DELETE; a mistake is fixed by a compensating entry."""

    __tablename__ = "customer_ledger_entries"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False
    )
    entry_type: Mapped[str] = mapped_column(String(20), nullable=False)
    #: The day this row belongs to, recorded when it is written. A ledger entry has no
    #: document to inherit a day from when it settles nothing (a collection on account, an
    #: opening balance), so it records its own - never recomputed from a later clock.
    business_day: Mapped[dt.date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True
    )
    return_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("returns.id"), nullable=True
    )
    cash_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id"), nullable=True
    )
    method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: THE ORDER THIS ROW WAS WRITTEN IN (20261223001100). Dense, from one sequence, and the only
    #: ordering the allocation rule may use: `created_at` is the transaction's start time, so rows
    #: written by one request share it and cannot be told apart by it. Unique, so two writers can
    #: never agree on a number.
    seq: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("nextval('customer_ledger_entries_seq')")
    )
    #: On a `collection_reversal`, the collection it undoes (20261222000500). NULL on
    #: every ordinary row. A unique partial index allows one reversal per collection,
    #: so the pair can never be applied twice.
    reverses_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customer_ledger_entries.id"), nullable=True
    )
    #: WHY a `collection_reversal` undid its collection (20261230007000), in the reviewer's
    #: words and on the row rather than in a note nobody can query. A CHECK makes it mandatory on a
    #: reversal and forbidden on every other type, so the column has exactly one meaning. Rows
    #: written before it existed were backfilled from their note; a row that had no note keeps NULL,
    #: is reported by the migration, and is not given an invented reason.
    reversal_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)


class CustomerPaymentAllocation(MandatoryColumnsMixin, Base):
    """Which invoices one collection settled, and how much on each (20261222000400).

    A collection is recorded against the CUSTOMER; this table says which of their
    documents the money went to, written at the moment the money is taken. The
    ledger stays the truth about the balance - these rows only explain it, so a
    per-invoice figure is a fact rather than a rule re-derived at read time.
    Append-only, like every other money table: a wrong allocation is corrected by
    reversing the collection, which reverses its allocations with it.
    """

    __tablename__ = "customer_payment_allocations"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    collection_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customer_ledger_entries.id"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)


class CustomerStoreCreditEntry(MandatoryColumnsMixin, Base):
    """Append-only store-credit sub-ledger (WAVE 2 / D-04). + issue (a return
    refunded as store credit), - spend (a sale tendered with it)."""

    __tablename__ = "customer_store_credit_entries"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False
    )
    entry_type: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True
    )
    return_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("returns.id"), nullable=True
    )


class CustomerClinicalFlag(MandatoryColumnsMixin, Base):
    """One allergy or chronic condition recorded against a customer account.

    THE FLAG IS ABOUT A PERSON, SO IT DIES WITH THE PERSON. Everything else on this page -
    invoices, returns, the loyalty ledger - survives an erasure because a tax or dispensing
    record is kept on a legal basis of its own. A free-text "penicillin, severe" does not:
    the pharmacy keeps no obligation to it once the subject is gone, and leaving it behind
    would be exactly the identifying health history the erasure was asked to remove. The
    privacy service deletes these rows in the same transaction as the scrub.

    `severity` belongs to allergies only. A chronic condition has a name and a note; giving
    it a "severe" is a field that means nothing and that a screen would then have to render.
    """

    __tablename__ = "customer_clinical_flags"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    severity: Mapped[str | None] = mapped_column(String(12), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
