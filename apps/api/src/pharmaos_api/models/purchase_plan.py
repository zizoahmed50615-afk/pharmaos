"""Purchase plan: a recommendation, and the decision about it (20261225000300).

The two tables are two authors. A line is written once by a rule and never edited - if the
engine's figures could be changed after the fact, "what the engine said" would be whatever the
last person left behind, and the comparison with what was actually bought would measure an edited
memory. A decision is written once by a person and is the record of authority. There is no status
column on the line: a line with no decision row IS "proposed", so the state has one source and
cannot disagree with itself.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pharmaos_api.models.base import Base, MandatoryColumnsMixin


class PurchasePlanLine(MandatoryColumnsMixin, Base):
    """One recommendation from the buying engine.

    Quantities are in SMALLEST units except `suggested_qty`, which is in the units of
    `packaging_id` - the level the pharmacy orders at, the same convention purchase_items uses
    for qty_ordered and unit_cost. `units_per_pack` is the frozen factor between the two.
    """

    __tablename__ = "purchase_plan_lines"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    packaging_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medication_packaging.id"), nullable=False
    )
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=True
    )
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    as_of: Mapped[dt.date] = mapped_column(Date, nullable=False)
    rule_name: Mapped[str] = mapped_column(Text, nullable=False)
    rule_version: Mapped[str] = mapped_column(Text, nullable=False)
    on_hand_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    on_order_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    sold_qty_window: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    demand_window_days: Mapped[int] = mapped_column(Integer, nullable=False)
    #: NULL means the branch has no sales history for this item - a fact, not a zero.
    avg_daily_demand: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    #: NULL means "unknown", for the same reason: a number built from no history reads as knowledge.
    days_of_cover: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    target_days_cover: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reorder_point: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    min_stock_level: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    units_per_pack: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    suggested_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    #: Cost of one unit of packaging_id, from the branch's own purchase history. NULL = unknown.
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    reason_code: Mapped[str] = mapped_column(Text, nullable=False)
    #: The rest of what the rule was given, verbatim, for re-derivation. The typed columns beside
    #: it are the figures the product reads; this is the audit trail for the ones it does not.
    inputs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    review_horizon_days: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("30")
    )


class PurchasePlanDecision(MandatoryColumnsMixin, Base):
    """What a person decided about one line: accept, change or reject.

    Append-only and one per line (uq_purchase_plan_decision_line): a plan that can be re-decided
    silently is a plan nobody can audit.
    """

    __tablename__ = "purchase_plan_decisions"

    branch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id"), nullable=False
    )
    line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_plan_lines.id"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    #: Copied at decision time so the pair (suggested, accepted) is self-contained evidence of
    #: what changed, and still says it if the line is ever deleted.
    suggested_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    accepted_qty: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    decided_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
