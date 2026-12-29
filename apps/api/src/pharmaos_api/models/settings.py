"""settings table mirror (per-branch invoice template + POS options)."""

import uuid
from decimal import Decimal

from sqlalchemy import Boolean, ForeignKey, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class Settings(MandatoryColumnsMixin, Base):
    __tablename__ = "settings"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    pharmacy_name: Mapped[str] = mapped_column(String(255), nullable=False)
    pharmacy_logo: Mapped[str | None] = mapped_column(String(500), nullable=True)
    license_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tax_registration_no: Mapped[str | None] = mapped_column(String(50), nullable=True)
    eta_enrolled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    return_policy: Mapped[str | None] = mapped_column(Text, nullable=True)
    thank_you_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    paper_size: Mapped[str] = mapped_column(
        String(8), nullable=False, server_default=text("'80mm'")
    )
    show_pharmacist_signature: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    show_qr_code: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    max_discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default=text("0")
    )
    # 20261222120000: the owner's answer to "may we sell below cost?". FALSE (the default) warns
    # the till and records the acknowledgement; TRUE refuses the sale outright, whatever the
    # cashier says. Read by sales_service.create_sale, set from the settings screen.
    refuse_sales_below_cost: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    # P2 review C6 / plan D3: returned stock is quarantined by default (safe);
    # a branch may opt in to sending returned stock straight back to sellable.
    returned_stock_to_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )

    # ETA e-receipt seller block: the pharmacy's own registration data, filled in at enrolment.
    # Nullable because "not filled in yet" is a real state; a receipt built with a NULL here is
    # refused by name (compliance/eta_adapter.py: seller_block_missing) rather than sent with a
    # guess. See 20261217000100_eta_seller_block.sql for what each column feeds.
    eta_branch_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    eta_activity_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    eta_address_country: Mapped[str | None] = mapped_column(Text, nullable=True)
    eta_address_governate: Mapped[str | None] = mapped_column(Text, nullable=True)
    eta_address_region_city: Mapped[str | None] = mapped_column(Text, nullable=True)
    eta_address_street: Mapped[str | None] = mapped_column(Text, nullable=True)
    eta_address_building_number: Mapped[str | None] = mapped_column(Text, nullable=True)

    # EDA track & trace: the branch's EPTTS location code — the GLN of this site, obtained for the
    # site and registered with EDA (20261224000200_eptts_location_code.sql). Nullable for the same
    # reason as the seller block: a site that is not registered yet has no code, and the drain
    # refuses to report a dispense by name (compliance/tt_service.py: _LOCATION_CODE_SENTENCE)
    # rather than sending it with the location missing. Read at REPORT time and never frozen onto
    # the event, so a code entered after a dispense still makes that dispense reportable.
    eda_location_code: Mapped[str | None] = mapped_column(Text, nullable=True)
