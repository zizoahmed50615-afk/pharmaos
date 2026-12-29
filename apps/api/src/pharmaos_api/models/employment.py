"""employee_employment table mirror (20261223000400).

The job record for one person. Separate from `users`, which owns access: see the migration header
for why the two are not the same row.
"""

import datetime as dt
import uuid

from sqlalchemy import Date, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class EmployeeEmployment(MandatoryColumnsMixin, Base):
    __tablename__ = "employee_employment"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, unique=True
    )
    hire_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(100), nullable=True)
    employment_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'active'")
    )
    status_effective_from: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    record_source: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'recorded'")
    )
