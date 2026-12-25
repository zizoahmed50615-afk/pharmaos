"""license_state — the device-global licensing singleton (P4 §5, migration …2900).

Mirror of the SQL schema; the migrations remain the single source of truth.
The singleton is enforced by the DB (`singleton_key` BOOLEAN CHECK TRUE +
UNIQUE) — a second row is impossible, not just discouraged.

`license_clock_events` deliberately has NO model class: it is append-only and
is touched exclusively through the raw-SQL append/verify protocol in
pharmaos_api.licensing.chain (an ORM would invite updates the DB triggers
forbid).
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.licensing.status_words import STATUS_VOCABULARY
from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class LicenseState(Base, MandatoryColumnsMixin):
    __tablename__ = "license_state"
    __table_args__ = (
        CheckConstraint(
            "status IN (" + ",".join(f"'{value}'" for value in STATUS_VOCABULARY) + ")",
            name="chk_license_state_status",
        ),
    )

    singleton_key: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE"), unique=True
    )
    license_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    customer_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    hwid: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kid: Mapped[str | None] = mapped_column(String(16), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    signature: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'unlicensed'")
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    high_water_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    anomaly_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    tamper_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    # Tamper recovery (20261218000400): a person cleared the flag, with their
    # password and a written reason. The audit log holds every clearance; these
    # three columns answer "by whom, when, and why" on the row the screen reads.
    tamper_cleared_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    tamper_cleared_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    tamper_clear_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_from_seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_activation_issued_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_activation_license_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    external_sync_state: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    #: First boot on which the installed licence did not match this machine's
    #: hardware identity. NULL means it matches (or the identity could not be
    #: read). The self-service window runs from here; a file for THIS machine
    #: clears it. licensing/device_binding.py owns the rule.
    #: WHEN this device first saw its clock disagree with its own verified chain, on the
    #: device's clock at that moment (the corrected one, behind the marks - never the jumped
    #: mark, which is in the future). It is what the status surface reports and what support
    #: reads; the CURE does not compare against it (see licensing/activation.py).
    clock_ahead_observed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    device_mismatch_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
