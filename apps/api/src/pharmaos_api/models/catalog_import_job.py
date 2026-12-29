"""catalog_import_jobs — one workbook import attempt, durable (migration …1400).

Mirror of the SQL schema; the migrations remain the single source of truth.

The import runs in the background because a pharmacy workbook takes minutes, so
the row is what survives the browser tab: status, the counts the importer
reported, the batch it released, and the stored file a retry reads again.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class CatalogImportJob(MandatoryColumnsMixin, Base):
    __tablename__ = "catalog_import_jobs"

    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'queued'"))
    stage: Mapped[str | None] = mapped_column(String(40), nullable=True)
    counts: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    batch_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Reversal (20261227000200): an import whose stock went back out, with who and why. Null for
    # every import that has not been reversed - which is nearly all of them.
    reversed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    reversed_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Switch-day sign-off (20261216000300): the totals object as it stood, the
    # pharmacy's own figures, and who said the two agreed. Stored as JSON rather
    # than a summary because the summary is what makes the record useless later.
    import_totals: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    their_figures: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    signed_off_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    signed_off_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 20261222130000 — the checkpoint. `staging_batch_id` is the batch this job is filling, so a
    # resume continues it instead of staging the same file twice; `staged_rows` is the figure the
    # job last wrote down, for the screen and as a cross-check (the resume itself continues from
    # MAX(catalog_batch_rows.row_number), which the rows prove).
    staging_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalog_batches.id"), nullable=True
    )
    staged_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
