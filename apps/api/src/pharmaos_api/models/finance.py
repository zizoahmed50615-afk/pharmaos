"""Expenses + categories (P2-M9).

ExpenseCategory is a GLOBAL/catalog-style lookup (no branch_id) — see the
migration's module comment for the rationale (one shared chart of expense
categories across all branches, same shape as `categories` for medications).
Expense is operational (branch_id NOT NULL).
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, IdempotentMovementMixin, MandatoryColumnsMixin


class ExpenseCategory(MandatoryColumnsMixin, Base):
    __tablename__ = "expense_categories"

    name_ar: Mapped[str] = mapped_column(String(120), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))


class Expense(MandatoryColumnsMixin, IdempotentMovementMixin, Base):
    __tablename__ = "expenses"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    expense_category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("expense_categories.id"), nullable=False
    )
    # THE DOCUMENT NUMBER (20261229000800): EXP-YYYYMMDD-NNNN, allocated from the same branch-day
    # counter as a sale, a credit note and a purchase order. NULL on a row written before the
    # column existed - those are named by their date and amount, which is what they always were.
    expense_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency_code: Mapped[str] = mapped_column(
        String(3), ForeignKey("currencies.code"), nullable=False
    )
    expense_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payment_method: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'cash'")
    )
    # P2 review C5: a cash expense taken from the drawer links to the open
    # cashier session so it reduces that session's expected cash.
    cash_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id"), nullable=True
    )
    # AN EXPENSE LEAVES THE LEDGER BY BEING REVERSED, never by being edited or deleted.
    # A reversal is the same expense with the opposite sign, pointing at the row it
    # reverses. The pairing - exact negation, same branch/category/day/method/drawer,
    # one reversal - is enforced in the database by expenses_reversal_paired() and a
    # unique partial index, so a write path that never loads this model still cannot
    # break the pair.
    reverses_expense_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("expenses.id"), nullable=True
    )
    reversal_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)


class AccountingPeriod(Base):
    """One branch's calendar month, and whether somebody signed it (20261230000300).

    Part 5, row 5.3. A drawer closes every night; a month closes when a figure is read and
    reported. This table is the second kind, and it is a record rather than a setting: the span
    never moves, the row is never deleted, and a closed month is reopened only with a reason and
    a name - the database's own trigger refuses the other three.

    No `is_deleted`, on purpose, and no `status` value beyond open and closed: a period with three
    states would need a third sentence in every report that asks "was this month signed?".
    """

    __tablename__ = "accounting_periods"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    period_start: Mapped[dt.date] = mapped_column(Date, nullable=False)
    period_end: Mapped[dt.date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'open'")
    )
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    reopened_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reopened_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    reopen_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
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
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
