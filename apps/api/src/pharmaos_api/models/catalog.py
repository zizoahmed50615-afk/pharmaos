"""Catalog table mirrors (medications / packaging / barcodes) — used by the POS
scan & sale paths. The SQL migrations remain the schema source."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, SmallInteger, String, event, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.medication_names import medication_name_key
from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class Medication(MandatoryColumnsMixin, Base):
    __tablename__ = "medications"

    trade_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Duplicate-name key: casefold with every whitespace run collapsed to one
    # space and the ends stripped, written through
    # medication_names.medication_name_key by every create and rename
    # path. A partial unique index on (name_key) WHERE is_deleted = false is the
    # database half of the guard; the app raises E-CAT-002 before it can fire.
    name_key: Mapped[str] = mapped_column(String(255), nullable=False)
    trade_name_ar: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Where the Arabic name came from, or that there is none: pharmacy_file,
    # absent, not_applicable. Never inferred from the Latin name.
    arabic_name_basis: Mapped[str | None] = mapped_column(String(20), nullable=True)
    scientific_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # WAVE 1 (R-02): pack-printed identity used to decide substitute equivalence.
    # NULL = unknown (never treated as "same strength/form").
    strength: Mapped[str | None] = mapped_column(String(50), nullable=True)
    dosage_form: Mapped[str | None] = mapped_column(String(50), nullable=True)
    category_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    drug_class: Mapped[str | None] = mapped_column(String(100), nullable=True)
    route: Mapped[str | None] = mapped_column(String(50), nullable=True)
    storage_conditions: Mapped[str | None] = mapped_column(String(100), nullable=True)
    requires_prescription: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    controlled_substance: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    # THREE VALUES, AND UNKNOWN IS ONE OF THEM. See 20261219000600: a boolean would
    # have to answer "may this be sold without a serial", and "nobody has said" is not
    # "no". unknown must never be read as not_required on the sale path.
    requires_serial: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'unknown'")
    )
    # Cold-chain flag (stocktake round): backfilled from storage_conditions
    # keywords; drives the daily-quick stocktake scope. Reviewed via the
    # catalog cold-chain-review CLI — keyword backfill can miss edge cases.
    is_cold_chain: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    eda_registration_no: Mapped[str | None] = mapped_column(String(50), nullable=True)
    gtin: Mapped[str | None] = mapped_column(String(14), nullable=True)
    # P2-M6 — VAT classification: medicines follow the tax_profile's
    # medicine_vat_rate (NULL = exempt); non-medicine SKUs use the standard rate.
    is_medicine: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    # Provenance (20261216000200): which pilot import created this item, and the
    # file's own row number for it. Both NULL means "not from an import" - there
    # is no separate source column on purpose.
    import_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalog_import_jobs.id"), nullable=True
    )
    source_row: Mapped[int | None] = mapped_column(nullable=True)
    # search_vector is a DB-generated column — intentionally not mapped.


class MedicationPackaging(MandatoryColumnsMixin, Base):
    __tablename__ = "medication_packaging"

    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    level: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1=box 2=strip 3=tablet
    unit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    name_ar: Mapped[str] = mapped_column(String(50), nullable=False)
    qty_in_parent: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    is_sellable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    selling_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    is_default_sale: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    price_source: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'manual'")
    )
    price_updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    # WHAT THE FIGURE ABOVE IS. `registered_pack` is a price the authority set for the
    # pack (EDA 480/2026 Art. 12); `derived_allocation` is arithmetic over that price
    # (see medication_unit_allocations) and is never a price of its own, which Art. 14
    # makes a violation to sell at. The database guards enforce the distinction.
    price_kind: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'registered_pack'")
    )
    derived_from_packaging_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=True
    )
    # THE FACTOR IS NOT STORED HERE. content_in_base_units was backfilled once (20261223001400) and
    # silently carried 1.000 on every packaging row created afterwards, so anything that read it
    # multiplied a quantity by one and looked plausible. It is derived instead, at the point of use,
    # by catalog_service.pack_factor over this medication's own levels - the same derivation the
    # engine and the batch ledger use. The column is dropped by 20261226000500.
    # hint_from_name = read out of a product name (a suggestion a pharmacist confirms);
    # pharmacist_confirmed = a person stated it.
    content_source: Mapped[str | None] = mapped_column(String(24), nullable=True)
    single_level_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)


class MedicationBarcode(MandatoryColumnsMixin, Base):
    __tablename__ = "medication_barcodes"

    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    packaging_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=True
    )
    barcode: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    barcode_type: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'EAN13'")
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))


class MedicationPriceHistory(MandatoryColumnsMixin, Base):
    __tablename__ = "medication_price_history"

    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    packaging_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=False
    )
    old_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    new_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    price_source: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'manual'")
    )


@event.listens_for(Medication, "before_insert")
@event.listens_for(Medication, "before_update")
def _set_medication_name_key(mapper: Any, connection: Any, target: Medication) -> None:
    """Keep name_key in step with trade_name on every ORM write.

    The bulk Core inserts (catalog import, CLI seed) set it explicitly because
    mapper events do not fire for them; this listener is what stops a plain
    `Medication(trade_name=...)` — a test, a fixture, a new caller — from writing
    a row the unique index cannot see.
    """
    target.name_key = medication_name_key(target.trade_name)
