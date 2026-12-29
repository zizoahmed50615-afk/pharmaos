"""user_preferences table mirror.

One row per person, keyed by user_id rather than a surrogate id: a second row for one user is the
bug this shape makes impossible.
"""

from sqlalchemy import String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryAuditMixin


class UserPreferences(MandatoryAuditMixin, Base):
    __tablename__ = "user_preferences"

    user_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        nullable=False,
    )
    theme: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'system'"))
    font_size: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'normal'")
    )
    locale: Mapped[str] = mapped_column(String(5), nullable=False, server_default=text("'ar'"))
    accent: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'blue'"))
