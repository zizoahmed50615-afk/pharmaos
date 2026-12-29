"""Smart alerts (P3-M6, ratified D4/D6/D7).

GET  /alerts            — branch list, status filter (alerts.view)
GET  /alerts/summary    — live counts by severity (dashboard banner, alerts.view)
POST /alerts/evaluate   — idempotent rule evaluation (alerts.manage + CSRF) —
                          the same engine runs at boot and via the CLI
                          `alerts-evaluate` (ratified D6, expiry-sweep pattern)
POST /alerts/{id}/acknowledge — active -> acknowledged (alerts.manage + CSRF)
POST /alerts/{id}/resolve     — -> resolved          (alerts.manage + CSRF)

Acknowledging/resolving is deliberately NOT audited (ratified D7 — the closed
audit log gains no alert actions). Evaluation is idempotent and never blocks or
breaks a primary flow.
"""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import request_scope
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import alerts_service as svc

router = APIRouter(prefix="/api/v1", tags=["alerts"])

_alerts_view = Depends(require_permission("alerts.view"))
_alerts_manage = Depends(require_permission("alerts.manage"))

_STATUS_PATTERN = "^(active|acknowledged|resolved|all)$"


class AlertOut(BaseModel):
    """One live alert.

    `severity` (warning / danger / critical) and `status` (active / acknowledged / resolved) are
    written only by the rule table and the lifecycle in `alerts_service`, but they are stored as
    plain strings, so they stay strings here: an alert written by an older rule has to reach the
    screen, not fail the whole list.

    `entity_id` is null when the alert is about no single record, and both are null for a
    device-wide alert (a login attempt belongs to the device, not to a branch). `acknowledged_by`
    and `acknowledged_at` stay null until a person acknowledges it, which is the difference
    between nobody has looked and somebody has. `params` are the values `message_key` is
    interpolated with, so the wording stays in the translation files.
    """

    id: str
    rule_key: str
    severity: str
    entity_type: str | None
    entity_id: str | None
    message_key: str
    params: dict[str, object]
    status: str
    first_seen: dt.datetime
    last_seen: dt.datetime
    acknowledged_by: str | None
    acknowledged_at: dt.datetime | None


class AlertPaginationOut(BaseModel):
    """`total` counts the rows the status filter matches, not the page, so a pager knows how many
    pages exist without fetching them."""

    skip: int
    limit: int
    total: int


class AlertsData(BaseModel):
    branch_id: str
    alerts: list[AlertOut]
    pagination: AlertPaginationOut


class AlertsOut(BaseModel):
    success: Literal[True]
    data: AlertsData


class AlertsSummaryData(BaseModel):
    """The dashboard banner. `branch_id` null means the counts cover every branch the caller can
    see, so the banner can never hide a second branch's emergency behind a first-branch query."""

    branch_id: str | None
    warning: int
    danger: int
    critical: int
    total: int


class AlertsSummaryOut(BaseModel):
    success: Literal[True]
    data: AlertsSummaryData


class AlertEvaluationData(BaseModel):
    """One branch's evaluation run: what it did to the alert set.

    `findings` is keyed by rule_key and holds the number of live alerts that rule now has. A rule
    that found nothing appears as 0 rather than being absent, because "this rule ran and found
    nothing" is exactly the fact somebody checking the engine needs. `errors` names the rules that
    threw: a rule that failed is never silently missing from the run.
    """

    branch_id: str
    created: int
    refreshed: int
    resolved: int
    findings: dict[str, int]
    errors: list[str]
    live_alerts: int


class AlertSecurityEvaluationData(BaseModel):
    """The device-wide security rules. They have no branch, so they are reported beside the
    per-branch results rather than filed under a guessed one."""

    created: int
    refreshed: int
    resolved: int
    findings: dict[str, int]
    errors: list[str]


class AlertFleetEvaluationData(BaseModel):
    """Every active branch, plus the device-wide security rules that belong to no branch."""

    branches: int
    results: list[AlertEvaluationData]
    security: AlertSecurityEvaluationData


class AlertsEvaluationOut(BaseModel):
    """The answer depends on the question: with a `branch_id` the run reports that one branch, and
    without one it reports every branch plus the security rules. The two are a union rather than
    one bag of optional fields, so a caller reads the fields that exist for its own call and the
    contract says which call gets which.

    Known cost: a route with two answers leaves the caller to infer which one it got from which
    keys are present. The cleaner shape is two routes, or one route whose answer carries an
    explicit discriminator field, and that is the change to make when something else sends us into
    the client for another reason. Not a gap to fill quietly: it is a decision, and the web client
    still reads the answer as optional fields."""

    success: Literal[True]
    data: AlertEvaluationData | AlertFleetEvaluationData


class AlertTransitionData(BaseModel):
    """The alert's new state: `acknowledged` (a person has seen it) or `resolved` (it is
    handled). The value is the one this call moved it to, which is the whole point of the call."""

    id: str
    status: Literal["acknowledged", "resolved"]


class AlertTransitionOut(BaseModel):
    success: Literal[True]
    data: AlertTransitionData


@router.get("/alerts", response_model=AlertsOut)
async def list_alerts(
    branch_id: uuid.UUID = Query(),
    status: str = Query(default="active", pattern=_STATUS_PATTERN),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session, scope="function"),
    _: None = _alerts_view,
) -> dict[str, object]:
    data = await svc.list_alerts(
        session, branch_id=branch_id, status=status, skip=skip, limit=limit
    )
    return success_envelope(data)


@router.get("/alerts/summary", response_model=AlertsSummaryOut)
async def alert_summary(
    branch_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _alerts_view,
) -> dict[str, object]:
    """Live severity counts — one branch, or a rollup across ALL branches (the
    caller's member branches unless super_admin) when branch_id is omitted
    (P3-M8: the dashboard banner watches every branch)."""
    data = await svc.alert_summary(session, branch_id=branch_id, allowed_branch_ids=scope)
    return success_envelope(data)


@router.post("/alerts/evaluate", response_model=AlertsEvaluationOut)
async def evaluate_alerts(
    request: Request,
    branch_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _manage: None = _alerts_manage,
) -> dict[str, object]:
    """Run ALERT_RULES evaluation idempotently — one branch or all (D6)."""
    enforce_csrf(request)
    if branch_id is None:
        return success_envelope(await svc.evaluate_all(session, allowed_branch_ids=scope))
    return success_envelope(await svc.evaluate_branch(session, branch_id))


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertTransitionOut)
async def acknowledge_alert(
    alert_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _alerts_manage,
) -> dict[str, object]:
    enforce_csrf(request)
    data = await svc.acknowledge(session, alert_id=alert_id, actor=user)
    return success_envelope(data)


@router.post("/alerts/{alert_id}/resolve", response_model=AlertTransitionOut)
async def resolve_alert(
    alert_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _alerts_manage,
) -> dict[str, object]:
    enforce_csrf(request)
    data = await svc.resolve(session, alert_id=alert_id, actor=user)
    return success_envelope(data)
