"""Maintenance job runs: one row per invocation, with what started it.

Not a ledger of effects - that is stock_movements - and not an audit event about a
person. It answers one question the screens ask: when did this job last run, and was it
the product or a person that started it.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base


class MaintenanceRun(Base):
    __tablename__ = "maintenance_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    job: Mapped[str] = mapped_column(String, nullable=False)
    # auto | boot | cli | manual - enforced by maintenance_runs_trigger.
    trigger: Mapped[str] = mapped_column(String, nullable=False)
    ran_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    outcome: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
