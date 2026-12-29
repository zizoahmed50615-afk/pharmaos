"""audit_event_links table mirror (20261223000300).

A projection of `audit_logs`: one row per (event, entity, relation). Append-only and immutable at
the database level, like the ledger it points at — no updated_at/updated_by/is_deleted/sync_version,
for the same reason the ledger has none.
"""

import datetime as dt
import uuid

from sqlalchemy import DateTime, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base


class AuditEventLink(Base):
    __tablename__ = "audit_event_links"

    audit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audit_logs.id"), primary_key=True
    )
    entity_type: Mapped[str] = mapped_column(String(50), primary_key=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    relation: Mapped[str] = mapped_column(String(20), primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
