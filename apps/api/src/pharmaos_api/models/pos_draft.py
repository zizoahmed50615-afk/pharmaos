"""pos_draft_invoices — the cart the counter was building (migration …0700).

Mirror of the SQL schema; the migrations remain the single source of truth.

A draft belongs to a TILL and a BRANCH. The cashier is a column, not part of the
key: two cashiers across a shift change on one till is the normal case, and a
cart that vanishes because someone else logged in is the defect this table
exists to fix.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class PosDraftInvoice(MandatoryColumnsMixin, Base):
    __tablename__ = "pos_draft_invoices"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    till_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tills.id"), nullable=False
    )
    cashier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    cashier_name: Mapped[str] = mapped_column(
        String(120), nullable=False, server_default=text("''")
    )
    cart: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    line_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    currency_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
    last_modified_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
