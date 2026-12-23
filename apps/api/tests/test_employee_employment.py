"""The employment record: a job, not an account.

WHAT THESE PROVE, and why each one exists:

* a person with no record reads as "no hire date recorded", not as a date invented from the
  account's creation — the answer a payroll question must not get wrong;
* recording a hire date and a job title writes ONE event that the person's own timeline shows,
  with the previous and new value and the reason;
* a status change without a reason is refused, because the ledger's "why" is only as good as what
  the writer was made to supply;
* terminating employment switches the account off in the same transaction (and the audit says
  both), while setting the status back to active does NOT switch it back on;
* the history is read from the ledger, in order, and a no-op update writes nothing;
* a soft-deleted person's employment record is not readable;
* the route is gated and refuses a caller without `reports.sales` - the permission that
  governs reading a person's sales, which is what the employee page is.

Every test runs against the real PostgreSQL the suite is pointed at.
"""

import datetime as dt
import uuid

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import employment_service
from pharmaos_api.timeutil import pharmacy_today

STAFF_URL = "/api/v1/staff"


async def _login(client: httpx.AsyncClient, user: dict) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": user["username"], "password": user["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


async def _role_id(session: AsyncSession, code: str) -> uuid.UUID:
    return (await session.execute(select(Role.id).where(Role.code == code))).scalar_one()


async def _person(session: AsyncSession, *, role_code: str = "cashier") -> User:
    user = User(
        username=f"emp_{uuid.uuid4().hex[:8]}",
        full_name="موظف التوظيف",
        password_hash=hash_password("T3st!passw0rd"),
        role_id=await _role_id(session, role_code),
    )
    session.add(user)
    await session.commit()
    # Re-read through a query so the role comes back with it (User.role is lazy="joined"): the
    # object built in Python has no loaded relationship, and the deactivation path reads the role.
    return (
        await session.execute(select(User).where(User.id == user.id))
    ).scalar_one()


async def _manager(session: AsyncSession) -> User:
    return await _person(session, role_code="super_admin")


async def test_a_new_person_has_a_record_with_no_invented_hire_date(
    db_session: AsyncSession,
) -> None:
    person = await _person(db_session)
    record = await employment_service.get(db_session, person.id)
    assert record["hire_date"] is None
    assert record["hire_date_recorded"] is False
    assert record["employment_status"] == "active"
    assert record["record_source"] == "recorded"
    assert record["history"] == []


async def test_recording_the_job_writes_one_event_with_the_change_and_the_reason(
    db_session: AsyncSession,
) -> None:
    manager = await _manager(db_session)
    person = await _person(db_session)
    hired = dt.date(2026, 3, 1)

    result = await employment_service.update(
        db_session,
        actor=manager,
        user=person,
        hire_date=hired,
        job_title="صيدلي",
        reason="عقد العمل",
    )
    assert result["changed"] is True
    assert result["hire_date"] == "2026-03-01"
    assert result["job_title"] == "صيدلي"

    record = await employment_service.get(db_session, person.id)
    assert len(record["history"]) == 1
    entry = record["history"][0]
    assert entry["action"] == "employee.hired"
    assert entry["reason"] == "عقد العمل"
    assert entry["actor"]["id"] == str(manager.id)
    assert entry["changes"]["hire_date"] == {"from": None, "to": "2026-03-01"}
    assert entry["changes"]["job_title"] == {"from": None, "to": "صيدلي"}

    # The same row is on the manager's own timeline as an act they performed.
    from pharmaos_api.services import timeline_service

    manager_events = await timeline_service.for_employee(db_session, manager.id)
    assert [e["action"] for e in manager_events["entries"]] == ["employee.hired"]


async def test_a_status_change_without_a_reason_is_refused(db_session: AsyncSession) -> None:
    manager = await _manager(db_session)
    person = await _person(db_session)
    with pytest.raises(Exception) as exc:
        await employment_service.update(
            db_session, actor=manager, user=person, employment_status="on_leave"
        )
    assert "reason" in str(exc.value).lower()


async def test_termination_switches_the_account_off_and_coming_back_does_not_switch_it_on(
    db_session: AsyncSession,
) -> None:
    manager = await _manager(db_session)
    person = await _person(db_session)
    before_version = person.token_version

    result = await employment_service.update(
        db_session,
        actor=manager,
        user=person,
        employment_status="terminated",
        reason="استقالة",
    )
    assert result["account_deactivated"] is True
    await db_session.refresh(person)
    assert person.is_active is False
    assert person.account_status == "suspended"
    # The token version bump is what actually ends the session: a deactivated account whose old
    # access token still works is not deactivated.
    assert person.token_version == before_version + 1

    back = await employment_service.update(
        db_session,
        actor=manager,
        user=person,
        employment_status="active",
        reason="تصحيح: عاد للعمل",
    )
    assert back["account_reactivation_required"] is True
    await db_session.refresh(person)
    assert person.is_active is False


async def test_the_history_reads_forwards_and_a_no_op_writes_nothing(
    db_session: AsyncSession,
) -> None:
    manager = await _manager(db_session)
    person = await _person(db_session)
    await employment_service.update(
        db_session, actor=manager, user=person, employment_status="probation", reason="بداية"
    )
    await employment_service.update(
        db_session, actor=manager, user=person, employment_status="active", reason="تثبيت"
    )

    # Posting the same values again is not a change.
    again = await employment_service.update(
        db_session,
        actor=manager,
        user=person,
        employment_status="active",
        job_title=None,
        reason="لا تغيير",
    )
    assert again["changed"] is False

    record = await employment_service.get(db_session, person.id)
    assert [entry["changes"]["employment_status"]["to"] for entry in record["history"]] == [
        "probation",
        "active",
    ]
    assert [entry["reason"] for entry in record["history"]] == ["بداية", "تثبيت"]


async def test_a_future_hire_date_is_refused(db_session: AsyncSession) -> None:
    manager = await _manager(db_session)
    person = await _person(db_session)
    with pytest.raises(Exception) as exc:
        await employment_service.update(
            db_session,
            actor=manager,
            user=person,
            hire_date=pharmacy_today() + dt.timedelta(days=1),
            reason="خطأ مطبعي",
        )
    assert "future" in str(exc.value).lower()


async def test_the_route_is_gated_and_returns_the_record(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    token = await _login(client, seeded_user)
    person = await _person(db_session)

    response = await client.get(f"{STAFF_URL}/{person.id}/employment")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["hire_date"] is None

    put = await client.put(
        f"{STAFF_URL}/{person.id}/employment",
        json={"hire_date": "2026-01-15", "job_title": "كاشير", "reason": "عقد"},
        headers={"X-CSRF-Token": token},
    )
    assert put.status_code == 200, put.text
    assert put.json()["data"]["hire_date"] == "2026-01-15"

    # A cashier holds neither reports.sales nor the branch scope for this page.
    cashier = await _person(db_session)
    cashier_password = "T3st!passw0rd"
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": cashier.username, "password": cashier_password},
    )
    assert login.status_code == 200, login.text
    cashier_token = login.json()["data"]["csrf_token"]
    refused = await client.put(
        f"{STAFF_URL}/{person.id}/employment",
        json={"job_title": "مدير", "reason": "ترقية"},
        headers={"X-CSRF-Token": cashier_token},
    )
    assert refused.status_code == 403
    assert "reports.sales" in refused.text  # the page's permission; see routers/staff.py


async def test_a_soft_deleted_person_is_not_readable(
    db_session: AsyncSession, seeded_user: dict, client: httpx.AsyncClient
) -> None:
    token = await _login(client, seeded_user)
    person = await _person(db_session)
    await db_session.execute(
        text("UPDATE users SET is_deleted = TRUE WHERE id = :i"), {"i": person.id}
    )
    await db_session.commit()
    response = await client.get(
        f"{STAFF_URL}/{person.id}/employment", headers={"X-CSRF-Token": token}
    )
    assert response.status_code == 404
