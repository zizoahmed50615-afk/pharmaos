"""One employee, everything about them: GET /api/v1/staff/{user_id}.

Gated on `settings.users`, the permission that already governs accounts. A new code for "read a
person" would be a second way to say "administer people", and the pharmacy would have to grant it
twice.

WHY ONE ROUTE AND NOT SIX. The page is one screen about one person. Six endpoints would mean six
loads, six spinners and six ways for the screen to be half-loaded - and the manager reading it does
not care which table a number came from. The response carries each section with its own window, so
a section that is empty is empty rather than missing.
"""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user, require_permission
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User
from pharmaos_api.services import staff_service

router = APIRouter(prefix="/api/v1/staff", tags=["staff"])

_guard = Depends(require_permission("settings.users"))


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
    _: None = _guard,
) -> dict[str, object]:
    """Everything the employee page shows, in one read.

    `data.iam` says whether the permission section and `management.can_manage` could be answered at
    all: they come from the IAM backbone, and a build without it answers `false` rather than
    rendering "no permissions" for a person who may hold sixty.
    """
    return success_envelope(
        await staff_service.summary(
            session, actor=actor, user_id=user_id, date_from=date_from, date_to=date_to
        )
    )
