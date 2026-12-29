"""The employment record: hire date, job title, employment status — and the history of it.

Three rules shape this module:

* THE RECORD AND THE ACCOUNT ARE TWO THINGS. Employment changes here; access changes in
  `users_admin_service`. The one place they meet is termination, and that meeting is explicit:
  ending employment switches the account off in the SAME transaction, because a pharmacy that
  terminates somebody and leaves their login alive has not terminated them.

* A STATUS CHANGE NEEDS A REASON. The ledger's own contract (section 10: why, who approved, what
  changed) is only as good as what the writer puts in it, so the reason is required rather than
  optional-with-a-default.

* HISTORY IS NOT A SECOND TABLE. Every change is an `employee.*` event linked to the person
  (`services/event_log.py`), so the employment history and the activity timeline are the same
  rows read two ways. A `employee_status_history` table beside the ledger would be a second place
  where "when did this person's status change" is recorded, and the two would drift.

RE-ACTIVATION IS NOT SYMMETRIC, on purpose. Terminating employment deactivates the account;
setting the status back to `active` does not re-enable it. A login that came back to life because
somebody corrected an HR field is a security decision nobody made.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import EmployeeEmployment, User
from pharmaos_api.services import event_log, timeline_service, users_admin_service
from pharmaos_api.timeutil import pharmacy_today

EMPLOYMENT_STATUSES: tuple[str, ...] = (
    "active",
    "probation",
    "on_leave",
    "suspended",
    "terminated",
)

#: The actions that make up the employment history. Read back from the ledger, never from a
#: second table.
HISTORY_ACTIONS: tuple[str, ...] = (
    AuditAction.EMPLOYEE_HIRED,
    AuditAction.EMPLOYEE_STATUS_CHANGED,
    AuditAction.EMPLOYMENT_UPDATED,
)

_STATUS_LABELS_AR = {
    "active": "على رأس العمل",
    "probation": "فترة تجربة",
    "on_leave": "في إجازة",
    "suspended": "موقوف",
    "terminated": "انتهى العمل",
}


async def record_for(session: AsyncSession, user_id: uuid.UUID) -> EmployeeEmployment:
    """The employment row for a person, created on first read when it does not exist.

    An account created by any path (the installer, the users screen, a test) gets its employment
    row the first time somebody asks for it, with `record_source = 'recorded'` and no hire date:
    the account exists, the job record is empty, and the page says so instead of printing a date
    nobody entered.
    """
    row = (
        await session.execute(
            select(EmployeeEmployment).where(
                EmployeeEmployment.user_id == user_id,
                EmployeeEmployment.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        return row
    row = EmployeeEmployment(user_id=user_id, employment_status="active", record_source="recorded")
    session.add(row)
    await session.flush()
    return row


def _as_dict(row: EmployeeEmployment) -> dict[str, Any]:
    return {
        "hire_date": row.hire_date.isoformat() if row.hire_date else None,
        "job_title": row.job_title,
        "employment_status": row.employment_status,
        "employment_status_label_ar": _STATUS_LABELS_AR.get(row.employment_status),
        "status_effective_from": (
            row.status_effective_from.isoformat() if row.status_effective_from else None
        ),
        "record_source": row.record_source,
        # The page must be able to say "nobody recorded a hire date" without a second field.
        "hire_date_recorded": row.hire_date is not None,
    }


async def get(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """The record plus its history, oldest first (a history reads forwards)."""
    row = await record_for(session, user_id)
    timeline = await timeline_service.for_employee(
        session, user_id, actions=HISTORY_ACTIONS, limit=500
    )
    history = [
        {
            "at": entry["at"],
            "action": entry["action"],
            "changes": (entry["metadata"] or {}).get("changes") or {},
            "reason": entry["reason"],
            "actor": entry["actor"],
        }
        for entry in reversed(timeline["entries"])
    ]
    return {**_as_dict(row), "history": history}


async def update(
    session: AsyncSession,
    *,
    actor: User,
    user: User,
    hire_date: dt.date | None = None,
    job_title: str | None = None,
    employment_status: str | None = None,
    reason: str | None = None,
    today: dt.date | None = None,
    commit: bool = True,
) -> dict[str, Any]:
    """Change the job record, write the event, and keep the account consistent.

    Every change needs a reason. A field that is not passed is not touched; passing the value a
    field already has is not a change and writes nothing, so a screen that posts the whole form
    does not manufacture a history of identical entries.
    """
    row = await record_for(session, user.id)
    today = today or pharmacy_today()

    if reason is None or not reason.strip():
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A reason is required to change an employment record.",
        )

    changes: dict[str, dict[str, Any]] = {}

    if hire_date is not None and hire_date != row.hire_date:
        if hire_date > today:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="A hire date cannot be in the future."
            )
        if hire_date < dt.date(1900, 1, 1):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="A hire date before 1900 is not a date."
            )
        changes["hire_date"] = {
            "from": row.hire_date.isoformat() if row.hire_date else None,
            "to": hire_date.isoformat(),
        }
        row.hire_date = hire_date

    if job_title is not None:
        cleaned = job_title.strip()
        if len(cleaned) > 100:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Job title is longer than 100 characters."
            )
        if cleaned != (row.job_title or ""):
            changes["job_title"] = {"from": row.job_title, "to": cleaned}
            row.job_title = cleaned or None

    status_changed = False
    if employment_status is not None and employment_status != row.employment_status:
        if employment_status not in EMPLOYMENT_STATUSES:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=f"Unknown employment status. One of: {', '.join(EMPLOYMENT_STATUSES)}.",
            )
        changes["employment_status"] = {
            "from": row.employment_status,
            "to": employment_status,
        }
        row.employment_status = employment_status
        row.status_effective_from = today
        status_changed = True

    if not changes:
        return {**_as_dict(row), "changed": False, "account_reactivation_required": False}

    row.record_source = "recorded"
    row.updated_by = actor.id
    await session.flush()

    # The account follows a termination, in this transaction: the person stops working and the
    # login stops working at the same moment. `set_user_active` owns that write - it bumps the
    # token version, refuses self-deactivation and runs the escalation guard - so this module
    # calls it rather than repeating any of it.
    deactivated = False
    if status_changed and row.employment_status == "terminated" and user.is_active:
        await users_admin_service.set_user_active(session, actor=actor, user=user, active=False)
        deactivated = True

    if status_changed:
        action = AuditAction.EMPLOYEE_STATUS_CHANGED
    elif "hire_date" in changes and changes["hire_date"]["from"] is None:
        action = AuditAction.EMPLOYEE_HIRED
    else:
        action = AuditAction.EMPLOYMENT_UPDATED

    await event_log.record(
        session,
        action,
        actor=actor,
        entity=("employee", user.id),
        reason=reason,
        metadata={
            "username": user.username,
            "full_name": user.full_name,
            "changes": changes,
            "account_deactivated": deactivated,
        },
    )
    # Read the account's state BEFORE the commit: after it, touching a mapped attribute that the
    # commit expired would be a lazy load outside the greenlet the async session runs in.
    account_active = bool(user.is_active)
    record = _as_dict(row)
    if commit:
        await session.commit()
    else:
        # Inside a request the boundary owns the transaction (db.py refuses a commit here): flush
        # so a constraint violation surfaces at this call and not at the end of the route.
        await session.flush()

    return {
        **record,
        "changed": True,
        "account_deactivated": deactivated,
        # Said out loud, because the asymmetry is a decision and not an oversight.
        "account_reactivation_required": bool(
            status_changed and row.employment_status == "active" and not account_active
        ),
    }
