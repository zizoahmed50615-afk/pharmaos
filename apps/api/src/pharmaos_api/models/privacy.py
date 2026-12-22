"""PDPL subject rights (20261220000400): the person, their consent, their erasure.

`data_subjects` is the person. Every direct identifier lives here - name, phone, address,
national ID, insurance number, free-text notes - and the transactions point at
`customers.id`, which points here through `customers.subject_id`. That split is the whole
point: erasure scrubs this row and the sale never notices.

`subject_erasure_events` deliberately does NOT use MandatoryColumnsMixin. Like
`audit_logs` and `controlled_substance_log` it is an INSERT-only register: no
updated_at/updated_by/is_deleted/sync_version, and a database trigger refuses UPDATE and
DELETE for every role. An erasure that can be edited afterwards is not proof of anything.
"""

import datetime as dt
import uuid

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin

# The two answers a lawyer still owes. Copied onto an erasure event so the event says what
# the pharmacy believed on the day it ran, not what the code believed when it was written.
OPEN_LEGAL_QUESTION = (
    "Is a dispensing record sensitive personal data, and does tax or dispensing-record law "
    "give a basis independent of consent?"
)


class DataSubject(MandatoryColumnsMixin, Base):
    """The person. Identifiers here, transactions elsewhere."""

    __tablename__ = "data_subjects"

    subject_token: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        unique=True,
        server_default=text("replace(gen_random_uuid()::text, '-', '')"),
    )
    full_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    address_line: Mapped[str | None] = mapped_column(Text, nullable=True)
    national_id_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    #: Keyed digest of the national ID, written beside the ciphertext. The ciphertext cannot be
    #: searched (a random nonce per row means the same number encrypts differently every time),
    #: and decrypting every row on every keystroke is not a search. The digest answers equality
    #: only: "is this the same person", never "who is this". Cleared with the ciphertext on
    #: erasure, so a forgotten person leaves nothing to match against.
    national_id_lookup_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    insurance_number_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default=text("'active'"))
    anonymised_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    @property
    def is_anonymised(self) -> bool:
        return self.status == "anonymised"


class PrivacyNotice(Base):
    """A version of a notice, with its words. Consent points at (code, version)."""

    __tablename__ = "privacy_notices"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    code: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    body_ar: Mapped[str] = mapped_column(Text, nullable=False)
    body_en: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class SubjectConsent(MandatoryColumnsMixin, Base):
    """One acceptance of one notice version, for one purpose.

    Withdrawal is a pair of columns rather than a delete: the consent that was taken back is
    part of the record, and a withdrawal without a reason is refused by the database.
    """

    __tablename__ = "subject_consents"

    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_subjects.id"), nullable=False
    )
    notice_code: Mapped[str] = mapped_column(Text, nullable=False)
    notice_version: Mapped[int] = mapped_column(Integer, nullable=False)
    purpose: Mapped[str] = mapped_column(String(20), nullable=False)
    granted_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    granted_via: Mapped[str] = mapped_column(String(12), nullable=False)
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    evidence_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    withdrawn_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawn_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    withdrawal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class SubjectErasureRequest(MandatoryColumnsMixin, Base):
    """The request as it arrived: when, through which channel, with what reference."""

    __tablename__ = "subject_erasure_requests"

    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_subjects.id"), nullable=False
    )
    received_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    channel: Mapped[str] = mapped_column(String(12), nullable=False)
    reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, server_default=text("'pending'")
    )
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SubjectErasureEvent(Base):
    """Append-only proof. See the module docstring for why it carries no mandatory columns."""

    __tablename__ = "subject_erasure_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subject_erasure_requests.id"), nullable=False, unique=True
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_subjects.id"), nullable=False
    )
    # Copied in on purpose: the proof survives even if the subject row is ever removed.
    subject_token: Mapped[str] = mapped_column(String(32), nullable=False)
    performed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    performed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    identifiers_scrubbed: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    retained: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    legal_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    legal_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    retention_until: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class PrivacyRetentionRule(MandatoryColumnsMixin, Base):
    """A period per data class, or the question that stands where a period would be."""

    __tablename__ = "privacy_retention_rules"

    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    data_class: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    legal_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    enforced: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    enforced_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class PrivacyRetentionRun(Base):
    """One sweep of one rule, including the sweeps that found nothing to purge."""

    __tablename__ = "privacy_retention_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    rule_code: Mapped[str] = mapped_column(Text, nullable=False)
    ran_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    trigger: Mapped[str] = mapped_column(String(10), nullable=False)
    rows_purged: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    detail: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class SubjectAccessExport(Base):
    """Proof that a copy left the device, not the copy itself."""

    __tablename__ = "subject_access_exports"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_subjects.id"), nullable=False
    )
    format: Mapped[str] = mapped_column(String(4), nullable=False)
    produced_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    produced_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    row_counts: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
