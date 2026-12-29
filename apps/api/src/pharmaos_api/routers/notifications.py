"""Notifications (P3-M7) — the delivery surface.

GET  /notifications                — the viewer's list (notifications.view)
GET  /notifications/unread-count   — the bell counter      (notifications.view)
POST /notifications/{id}/read      — mark one VISIBLE row read (view + CSRF)
POST /notifications/read-all       — mark all VISIBLE rows read (view + CSRF)

Rows are created by the alerts engine (created-from-alert) and via
notification_service.notify — no user-facing creation endpoint in Phase 3.
Marking read is self-service on VISIBLE rows only (own or broadcast); the
broader notifications.manage tier exists for M8+ admin surfaces and future
fan-out management, and is deliberately not required for reading your own.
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
from pharmaos_api.services import notification_service as svc

router = APIRouter(prefix="/api/v1", tags=["notifications"])

_notifications_view = Depends(require_permission("notifications.view"))


class NotificationOut(BaseModel):
    """One delivered notification.

    The API never sends rendered prose: `title_key`/`body_key` plus `params` are what the screen
    translates and interpolates, so the wording lives in one place per locale.

    The two timestamps carry different meanings and neither is a stand-in for the other.
    `read_at` null means unread. `sent_at` null means the provider has not taken the row yet — on
    an email row that is the queue state, which is what the e-receipt screen watches, and it is
    not a failure. `related_alert_id` is null for a notification no alert raised.
    """

    id: str
    channel: str
    priority: str
    title_key: str
    body_key: str
    params: dict[str, object]
    read_at: dt.datetime | None
    sent_at: dt.datetime | None
    related_alert_id: str | None
    created_at: dt.datetime


class NotificationPaginationOut(BaseModel):
    """`total` counts the rows the filters match, not the page."""

    skip: int
    limit: int
    total: int


class NotificationsData(BaseModel):
    branch_id: str
    notifications: list[NotificationOut]
    pagination: NotificationPaginationOut


class NotificationsOut(BaseModel):
    success: Literal[True]
    data: NotificationsData


class UnreadCountData(BaseModel):
    """The bell. `branch_id` null means the count covers every branch the caller can see, the same
    roll-up the alert banner uses."""

    branch_id: str | None
    unread: int


class UnreadCountOut(BaseModel):
    success: Literal[True]
    data: UnreadCountData


class MarkReadData(BaseModel):
    """`already_read` true means the row was read before this call: marking read twice is a no-op,
    and the caller can tell the two apart instead of guessing from a bare 200."""

    id: str
    already_read: bool


class MarkReadOut(BaseModel):
    success: Literal[True]
    data: MarkReadData


class MarkAllReadData(BaseModel):
    """`marked` is how many rows this call actually changed, not how many were already read."""

    branch_id: str
    marked: int


class MarkAllReadOut(BaseModel):
    success: Literal[True]
    data: MarkAllReadData


@router.get("/notifications", response_model=NotificationsOut)
async def list_notifications(
    branch_id: uuid.UUID = Query(),
    unread_only: bool = Query(default=False),
    channel: str | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _notifications_view,
) -> dict[str, object]:
    data = await svc.list_notifications(
        session,
        branch_id=branch_id,
        user_id=user.id,
        unread_only=unread_only,
        channel=channel,
        skip=skip,
        limit=limit,
    )
    return success_envelope(data)


@router.get("/notifications/unread-count", response_model=UnreadCountOut)
async def unread_count(
    branch_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    scope: frozenset[uuid.UUID] | None = Depends(request_scope),
    _: None = _notifications_view,
) -> dict[str, object]:
    """Unread in_app count — one branch, or an all-branch rollup when
    branch_id is omitted (the topbar bell watches every branch, mirroring the
    alert banner's M8 rollup)."""
    data = await svc.unread_count(
        session, branch_id=branch_id, user_id=user.id, allowed_branch_ids=scope
    )
    return success_envelope(data)


@router.post("/notifications/{notification_id}/read", response_model=MarkReadOut)
async def mark_read(
    notification_id: uuid.UUID,
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _notifications_view,
) -> dict[str, object]:
    enforce_csrf(request)
    data = await svc.mark_read(
        session, notification_id=notification_id, branch_id=branch_id, user_id=user.id
    )
    return success_envelope(data)


@router.post("/notifications/read-all", response_model=MarkAllReadOut)
async def mark_all_read(
    request: Request,
    branch_id: uuid.UUID = Query(),
    session: AsyncSession = Depends(get_session, scope="function"),
    user: User = Depends(get_current_user),
    _: None = _notifications_view,
) -> dict[str, object]:
    enforce_csrf(request)
    data = await svc.mark_all_read(session, branch_id=branch_id, user_id=user.id)
    return success_envelope(data)
