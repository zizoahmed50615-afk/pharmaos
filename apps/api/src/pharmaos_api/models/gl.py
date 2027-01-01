"""The general ledger: the chart of accounts, journals, entries and their lines.

Plan rows FIN-A02/A03 and FIN-B01. This is the module that makes the product a financial ERP rather
than a pharmacy program with reports: until it existed, the tree had expenses, closable periods and
three subledgers (supplier, customer, stock) that nothing reconciled to, and no double-entry book at
all - `grep -rli "journal_entry|chart_of_accounts|general_ledger"` over apps/api/src,
supabase/migrations and apps/web/src returned no file.

THE RULES ARE NOT IN THESE CLASSES. They are in the database (migration 20270101040000): a posted
entry balances, a posted entry does not change, a line may not name a heading, and one document
posts once. A model is a mapping; a mapping that also held the rules would be bypassed by the first
raw INSERT, which is exactly what a ledger cannot afford.
"""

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
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class GlAccount(MandatoryColumnsMixin, Base):
    """One account in the chart.

    THE CODE IS THE IDENTITY. Renaming an account does not change its code and no report keys on the
    name (FIN-A02's acceptance). ``is_postable`` is false for a heading: money lands on leaves, and
    the database refuses a line that names anything else (FIN-A03).
    """

    __tablename__ = "gl_accounts"

    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name_ar: Mapped[str] = mapped_column(String(160), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(160), nullable=True)
    account_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # A CONTRA ACCOUNT CARRIES THE OTHER SIDE of its type - accumulated depreciation is an asset
    # with
    # a credit balance - so the side is stored rather than derived from the type.
    normal_balance: Mapped[str] = mapped_column(String(6), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("gl_accounts.id"), nullable=True
    )
    is_postable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)


class GlJournal(MandatoryColumnsMixin, Base):
    """The book an entry belongs to. Entry numbers are per journal - how one is quoted."""

    __tablename__ = "gl_journals"

    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name_ar: Mapped[str] = mapped_column(String(120), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))


class GlJournalEntry(MandatoryColumnsMixin, Base):
    """One journal entry: a document with a date, a branch and a status.

    ``(source_type, source_id)`` is unique, so a retried sale, a replayed webhook or a second call
    from a retrying client is refused rather than posted twice (FIN-B05) - the idempotency key is
    the
    document itself, not a string the caller invents.
    """

    __tablename__ = "gl_journal_entries"

    journal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("gl_journals.id"), nullable=False
    )
    entry_no: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default=text("'draft'"))
    source_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reversal_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("gl_journal_entries.id"), nullable=True
    )
    memo: Mapped[str | None] = mapped_column(String(500), nullable=True)
    posted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class GlJournalLine(MandatoryColumnsMixin, Base):
    """One side of one entry. Exactly one of debit and credit is non-zero; the database says so."""

    __tablename__ = "gl_journal_lines"

    entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("gl_journal_entries.id"), nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("gl_accounts.id"), nullable=False
    )
    debit: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, server_default=text("0"))
    credit: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, server_default=text("0")
    )
    # THE BRANCH DIMENSION (FIN-A04). Null means the entry's own branch, which is how a company-wide
    # posting carries a branch without repeating it on every line.
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=True
    )
    cost_center: Mapped[str | None] = mapped_column(String(40), nullable=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
