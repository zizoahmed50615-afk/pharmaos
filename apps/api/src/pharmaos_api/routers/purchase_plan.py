"""The buying plan: what the purchasing engine recommends, and what a person decided about it.

THE PERMISSION DECISION, STATED HERE BECAUSE IT IS NOT A SCREEN DECISION. Reading the plan is
reading purchase data, so it is `purchases.view` - the same tier that reads orders and suppliers
today (owner, branch manager, pharmacist). DECIDING a line is the act of committing the pharmacy to
buy, so it is `purchases.create`, the same tier that authors a purchase order today (owner, branch
manager). Neither permission is widened by this module and no new code is introduced: a code no
role holds by default is a locked door, and in a single pharmacy whoever may author an order is the
person who should be accepting a recommendation about one. If separation of duties ever becomes
real - a chain with a buyer and a controller - that is a change to the whole permission model, not
a code one screen adds quietly.

MONEY IS NOT PART OF EITHER ANSWER. A line's unit cost and value are blanked for a caller without
`reports.financial`, through the one rule that decides that everywhere
(services/financial_redaction.py): a pharmacist holding purchases.view sees WHAT to buy and not
what it costs, which is exactly what the purchase router already does to an order's money fields
(decision D53). The figures are blanked, never omitted, so a screen can tell "not shown to you"
from "no value".
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import purchase_plan_service as svc
from pharmaos_api.services.financial_redaction import can_see_financial, redact_fields

router = APIRouter(prefix="/api/v1", tags=["purchases"])

_view = Depends(require_permission("purchases.view"))
_decide = Depends(require_permission("purchases.create"))

#: The two money figures a plan line carries, blanked for a caller without reports.financial.
_PLAN_COST_FIELDS = ("unit_cost", "value")


class PlanRunData(BaseModel):
    """Which run of the rule this is, so a line can always be traced to the computation."""

    run_id: str
    as_of: str
    rule_name: str
    rule_version: str


class PlanDecisionData(BaseModel):
    """What a person decided, and the quantity they set when they changed the rule's number."""

    action: str
    suggested_qty: str
    accepted_qty: str | None
    reason: str | None
    decided_by_name: str | None
    decided_at: str


class PlanOutcomeData(BaseModel):
    """Recommended against bought, and bought against sold, in the line's own packaging units.

    `state` is `open` while the line's review window is still running: a comparison drawn before
    the window closes measures a plan that has not finished happening. `purchased_qty` is null when
    a bought packaging level has no recorded pack size, because a converted figure there would be a
    number built from a factor of one.
    """

    window_start: str
    window_end: str
    state: str
    recommended_qty: str | None
    purchased_qty: str | None
    sold_qty: str | None


class PlanLineData(BaseModel):
    """One recommendation, with everything a person needs to judge it without another call.

    `decision` is null while the line is still proposed - there is no status field, because a line
    with no decision row IS proposed and a second source of truth could disagree with the first.
    `days_of_cover` and `avg_daily_demand` are null when the branch has no sales history for the
    item: null means "unknown", never zero.
    """

    id: str
    branch_id: str
    medication_id: str
    medication_name_ar: str | None
    medication_name: str | None
    packaging_id: str
    packaging_name_ar: str | None
    packaging_level: int | None
    supplier_id: str | None
    supplier_name: str | None
    run_id: str
    as_of: str
    rule_name: str
    rule_version: str
    on_hand_qty: str | None
    on_order_qty: str | None
    sold_qty_window: str | None
    demand_window_days: int
    avg_daily_demand: str | None
    days_of_cover: str | None
    target_days_cover: int | None
    reorder_point: str | None
    min_stock_level: str | None
    lead_time_days: int | None
    units_per_pack: str | None
    suggested_qty: str | None
    unit_cost: str | None
    value: str | None
    reason_code: str
    review_horizon_days: int
    decision: PlanDecisionData | None
    outcome: PlanOutcomeData


class PlanData(BaseModel):
    """The newest run and its lines. `run` is null when the branch has never had a plan."""

    run: PlanRunData | None
    lines: list[PlanLineData]
    count: int


class PlanRecordedData(BaseModel):
    """What was written when a run of the rule was recorded."""

    run_id: str
    as_of: str
    rule_name: str
    rule_version: str
    lines: int


class PlanOut(BaseModel):
    success: Literal[True]
    data: PlanData


class PlanRecordedOut(BaseModel):
    success: Literal[True]
    data: PlanRecordedData


class PlanDecisionOut(BaseModel):
    success: Literal[True]
    data: PlanDecisionData


class PlanRecommendationIn(BaseModel):
    """One line the engine produced, at the packaging level it recommends ordering at.

    Quantities are in smallest units except `suggested_qty`, which is in units of `packaging_id` -
    the same split purchase_items uses. The optional figures are optional because a rule that works
    without sales history has nothing to put in them, and a zero there would read as a measurement.
    """

    medication_id: uuid.UUID
    packaging_id: uuid.UUID
    supplier_id: uuid.UUID | None = None
    on_hand_qty: Decimal = Field(ge=0, decimal_places=3)
    on_order_qty: Decimal = Field(ge=0, decimal_places=3)
    sold_qty_window: Decimal = Field(ge=0, decimal_places=3)
    demand_window_days: int = Field(gt=0, le=3650)
    suggested_qty: Decimal = Field(gt=0, decimal_places=3)
    reason_code: str = Field(min_length=1, max_length=40)
    avg_daily_demand: Decimal | None = Field(default=None, ge=0, decimal_places=4)
    days_of_cover: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    target_days_cover: int | None = Field(default=None, gt=0, le=3650)
    reorder_point: Decimal | None = Field(default=None, ge=0, decimal_places=3)
    min_stock_level: Decimal | None = Field(default=None, ge=0, decimal_places=3)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    unit_cost: Decimal | None = Field(default=None, ge=0, decimal_places=4)
    review_horizon_days: int = Field(default=30, gt=0, le=3650)
    inputs: dict[str, object] = Field(default_factory=dict)


class PlanRunIn(BaseModel):
    """One run of the rule: its name, its version, and every line it produced."""

    branch_id: uuid.UUID
    rule_name: str = Field(min_length=1, max_length=80)
    rule_version: str = Field(min_length=1, max_length=40)
    as_of: dt.date | None = None
    run_id: uuid.UUID | None = None
    lines: list[PlanRecommendationIn] = Field(min_length=1, max_length=500)


class PlanDecisionIn(BaseModel):
    """A person's decision about one line.

    `accepted_qty` is the quantity they set, required when `action` is `change` and refused
    otherwise: an acceptance that carries a different number is a change recorded as an
    acceptance, and the count of how often a person overrode the rule is exactly what this record
    exists to make possible.
    """

    action: Literal["accept", "change", "reject"]
    accepted_qty: Decimal | None = Field(default=None, gt=0, decimal_places=3)
    reason: str | None = Field(default=None, max_length=500)


@router.get("/purchases/plan", response_model=PlanOut)
async def get_plan(
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _view,
) -> dict[str, object]:
    """The newest plan for a branch: each line explaining itself, editable, approvable."""
    plan = await svc.list_plan(session, branch_id=branch_id)
    can_fin = await can_see_financial(session, actor)
    lines = [
        redact_fields(line, fields=_PLAN_COST_FIELDS, can_see_financial=can_fin) or line
        for line in plan["lines"]
    ]
    return success_envelope({"run": plan["run"], "lines": lines, "count": plan["count"]})


@router.post("/purchases/plan/runs", response_model=PlanRecordedOut)
async def record_plan_run(
    body: PlanRunIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _decide,
) -> dict[str, object]:
    """Record a run of the buying rule. The engine writes here; nothing here buys anything."""
    enforce_csrf(request)
    recorded = await svc.record_run(
        session,
        actor=actor,
        branch_id=body.branch_id,
        rule_name=body.rule_name,
        rule_version=body.rule_version,
        as_of=body.as_of,
        run_id=body.run_id,
        recommendations=[
            svc.RecommendationIn(
                medication_id=line.medication_id,
                packaging_id=line.packaging_id,
                supplier_id=line.supplier_id,
                on_hand_qty=line.on_hand_qty,
                on_order_qty=line.on_order_qty,
                sold_qty_window=line.sold_qty_window,
                demand_window_days=line.demand_window_days,
                suggested_qty=line.suggested_qty,
                reason_code=line.reason_code,
                avg_daily_demand=line.avg_daily_demand,
                days_of_cover=line.days_of_cover,
                target_days_cover=line.target_days_cover,
                reorder_point=line.reorder_point,
                min_stock_level=line.min_stock_level,
                lead_time_days=line.lead_time_days,
                unit_cost=line.unit_cost,
                review_horizon_days=line.review_horizon_days,
                inputs=line.inputs,
            )
            for line in body.lines
        ],
    )
    return success_envelope(
        {
            "run_id": recorded["run_id"],
            "as_of": recorded["as_of"],
            "rule_name": recorded["rule_name"],
            "rule_version": recorded["rule_version"],
            "lines": recorded["lines"],
        }
    )


@router.post("/purchases/plan/lines/{line_id}/decision", response_model=PlanDecisionOut)
async def decide_plan_line(
    line_id: uuid.UUID,
    body: PlanDecisionIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    _: None = _decide,
) -> dict[str, object]:
    """Accept, change or reject one line. One decision per line, ever."""
    enforce_csrf(request)
    decided = await svc.decide(
        session,
        actor=actor,
        line_id=line_id,
        action=body.action,
        accepted_qty=body.accepted_qty,
        reason=body.reason,
    )
    return success_envelope(
        {
            "action": decided["action"],
            "suggested_qty": decided["suggested_qty"],
            "accepted_qty": decided["accepted_qty"],
            "reason": decided["reason"],
            "decided_by_name": decided["decided_by_name"],
            "decided_at": decided["decided_at"],
        }
    )
