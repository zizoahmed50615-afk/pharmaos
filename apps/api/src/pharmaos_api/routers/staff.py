"""One employee, everything about them: GET /api/v1/staff/{user_id}.

GATED ON `reports.sales`, NOT `settings.users`. The page is a person's sales history with a person's
header, so the permission that governs reading sales is the one that governs reading this; a branch
manager already holds reports.sales, and under settings.users (owner only) the page was unreachable
for every manager it exists for. A `staff.read` code would have to be seeded, granted and kept in
step with reports.sales forever - a second way to grant the same trust.

AND THE PAGE IS BRANCH-SCOPED, WHICH IS THE HALF THAT MAKES THE WIDENING SAFE. `user_id` cannot be
an entry in branch_access.ENTITY_PATH_PARAMS: a person's branch is not a column on `users` but
membership in `user_branches`, which that map's "table with a branch_id column" shape cannot
express. So this route carries its own predicate: a person who works in none of the caller's
branches is refused as NOT_FOUND (not PERMISSION_DENIED - another branch's staff id must not be
confirmed to exist), and `sales_history` reads only invoices in the caller's branches.

WHY ONE ROUTE AND NOT SIX. The page is one screen about one person. Six endpoints would mean six
loads, six spinners and six ways for the screen to be half-loaded - and the manager reading it does
not care which table a number came from. The response carries each section with its own window, so
a section that is empty is empty rather than missing.
"""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.branch_access import request_scope
from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.security.csrf import enforce_csrf
from pharmaos_api.services import (
    employment_service,
    staff_profile_service,
    staff_service,
    timeline_service,
)

router = APIRouter(prefix="/api/v1/staff", tags=["staff"])

_guard = Depends(require_permission("reports.sales"))


class StaffSummaryOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


@router.get("/{user_id}", response_model=StaffSummaryOut)
async def staff_summary(
    user_id: uuid.UUID,
    date_from: dt.date | None = Query(
        default=None, description="Inclusive first day of the window."
    ),
    date_to: dt.date | None = Query(default=None, description="Inclusive last day of the window."),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    allowed: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _guard,
) -> dict[str, object]:
    """Everything the employee page shows, in one read.

    `data.iam` says whether the permission section and `management.can_manage` could be answered at
    all: they come from the IAM backbone, and a build without it answers `false` rather than
    rendering "no permissions" for a person who may hold sixty.
    """
    return success_envelope(
        await staff_service.summary(
            session,
            actor=actor,
            user_id=user_id,
            date_from=date_from,
            date_to=date_to,
            allowed=allowed,
        )
    )


class EmploymentIn(BaseModel):
    """The job record a manager may change, and why.

    `reason` is required by the route even when nothing changes: an empty post is refused rather
    than silently doing nothing, because a screen that says "saved" for a request that changed
    nothing is how a manager comes to believe a correction landed.
    """

    hire_date: dt.date | None = None
    job_title: str | None = Field(default=None, max_length=100)
    employment_status: (
        Literal["active", "probation", "on_leave", "suspended", "terminated"] | None
    ) = None
    reason: str = Field(min_length=3, max_length=500)


class EmploymentOut(BaseModel):
    success: Literal[True]
    data: dict[str, object]


@router.get("/{user_id}/employment", response_model=EmploymentOut)
async def get_employment(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    allowed: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _guard,
) -> dict[str, object]:
    """The job record and its history, read from the ledger.

    Gated on `reports.sales` like the rest of the page, and branch-scoped like it: the person who
    may read a colleague's sales may read when they were hired, for a colleague they can reach.
    """
    user = await staff_service.person(session, user_id, allowed)
    return success_envelope(await employment_service.get(session, user.id))


@router.put("/{user_id}/employment", response_model=EmploymentOut)
async def put_employment(
    user_id: uuid.UUID,
    body: EmploymentIn,
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    allowed: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _guard,
) -> dict[str, object]:
    """Record a hire date, a job title, or a change of employment status.

    Terminating employment deactivates the account in the same transaction; setting the status
    back to active does NOT re-enable it (`employment_service` explains why the asymmetry is
    deliberate). Both facts are in the answer, so the screen does not have to infer either.
    """
    enforce_csrf(request)
    user = await staff_service.person(session, user_id, allowed)
    return success_envelope(
        await employment_service.update(
            session,
            actor=actor,
            user=user,
            hire_date=body.hire_date,
            job_title=body.job_title,
            employment_status=body.employment_status,
            reason=body.reason,
            commit=False,
        )
    )


@router.get("/{user_id}/timeline", response_model=StaffSummaryOut)
async def staff_timeline(
    user_id: uuid.UUID,
    date_from: dt.date | None = Query(default=None),
    date_to: dt.date | None = Query(default=None),
    limit: int = Query(default=timeline_service.DEFAULT_LIMIT, ge=1, le=timeline_service.MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    allowed: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _guard,
) -> dict[str, object]:
    """One person's whole chain: what they did, what they approved, and what was done to them.

    Its own endpoint rather than a section of the page read, because it is unbounded: a pharmacist
    with two years of history has tens of thousands of events, and a page that tried to carry them
    would be slow for everybody to make one screen complete. The entries carry `role` (actor,
    approver, subject), `reason`, `approver` and `amount_direction`, and are ordered by the source's
    sequence — never by the clock, because rows written in one transaction share it.

    BRANCH-SCOPED ON THE EVENT, and on the person like every other route here. A person who works in
    two branches has acts in both; a manager reads the ones in the branches they can reach, plus the
    rows that carry no branch at all, because an account-level act (a sign-in, a permission change)
    belongs to the person rather than to a branch.
    """
    user = await staff_service.person(session, user_id, allowed)
    return success_envelope(
        await timeline_service.for_employee(
            session,
            user.id,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
            allowed=allowed,
        )
    )


@router.get("/{user_id}/analytics", response_model=StaffSummaryOut)
async def staff_analytics(
    user_id: uuid.UUID,
    date_from: dt.date | None = Query(default=None),
    date_to: dt.date | None = Query(default=None),
    period: Literal["day", "week", "month"] = Query(default="day"),
    session: AsyncSession = Depends(get_session, scope="function"),
    actor: User = Depends(get_current_user),
    allowed: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _guard,
) -> dict[str, object]:
    """One person's figures, with the sentence that says what they are not.

    `comparison` carries the shifts, the days and the branches the numbers were earned in, and
    `comparison_note` says in one line that a total is not a fair ranking on its own (section 4.6).
    Both travel with the totals on purpose: a screen that has drawn the ranking will not add the
    caveat underneath it.

    THE SAME BOUNDARY AS THE PAGE, because this endpoint answers the same question. It carries its
    own predicate on the person (404 for a person outside the caller's branches) and passes the
    caller's branches into the figures: an endpoint that is reachable on its own and unscoped is
    worse than an unscoped page, because the page makes the boundary look present.
    """
    user = await staff_service.person(session, user_id, allowed)
    start, end = staff_service.window(date_from, date_to)
    return success_envelope(
        await staff_profile_service.analytics(
            session, user_id=user.id, start=start, end=end, period=period, allowed=allowed
        )
    )
