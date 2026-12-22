"""F-06 — the five conditions nobody would notice in time.

Each rule here is proved to FIRE from its real source, not from a stub: the ledger
integrity check the health endpoint uses, the licence runtime state the gate sets,
real `auth.totp_failed` rows, real role audit rows and a real `backup.restored`
row. The one exception is the chain-break rule, which stubs
`audit_service.integrity` — the verifier itself is proved in
tests/test_audit_chain_anchor.py, and duplicating that setup here would test the
verifier twice and the wiring never.
"""

import datetime as dt
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.licensing import runtime as licence_runtime
from pharmaos_api.models import User
from pharmaos_api.services import alerts_service, audit_service


@pytest.fixture(autouse=True)
async def _leave_no_rows_behind(db_session: AsyncSession) -> AsyncIterator[None]:
    """The alerts these rules raise are real rows, and the fan-out for the device-wide ones
    (chain broken, TOTP burst, permission matrix) writes notifications with
    `branch_id IS NULL` - visible in every branch's unread count and to every user.

    Left behind, they make a later file's count read 5 where 1 is true: on a database built
    by rebuild-qa-db.sh, test_notifications_m7 failed four tests in one process when this
    file ran before it, and passed alone.

    DELETED, NOT SOFT-DELETED (2026-12-22). Soft-deleting was the wrong cleanup, and it made
    this file un-rerunnable against a database it had already run against: the row stayed,
    and `uq_alerts_dedup_active` is partial on `status <> 'resolved'` and does not look at
    `is_deleted`, so the next run's upsert matched its own invisible row, counted it as a
    "refresh" and left it deleted - no live alert where the rule says one is true. That is
    how test_a_broken_ledger_raises_one_device_wide_alert read 0 alerts on a second pass and
    1 on the first, on the same database and the same code. The rows are removed outright,
    notifications before the alerts they point at (the FK), so a second run starts from the
    state the first one did.
    """
    alerts_before = {
        row[0] for row in (await db_session.execute(text("SELECT id FROM alerts"))).all()
    }
    notifications_before = {
        row[0] for row in (await db_session.execute(text("SELECT id FROM notifications"))).all()
    }
    try:
        yield
    finally:
        await db_session.execute(
            text(
                "DELETE FROM notifications WHERE NOT (id = ANY(CAST(:keep AS uuid[])))"
            ).bindparams(keep=list(notifications_before))
        )
        await db_session.execute(
            text("DELETE FROM alerts WHERE NOT (id = ANY(CAST(:keep AS uuid[])))").bindparams(
                keep=list(alerts_before)
            )
        )
        await db_session.commit()


async def _live(session: AsyncSession, rule_key: str) -> list[dict[str, object]]:
    """Live alerts for one rule.

    The QA database carries audit history from other tests, so callers narrow to the
    rows they made by their params or entity, never by count alone.
    """
    rows = (
        await session.execute(
            text(
                "SELECT id, entity_id, params FROM alerts "
                "WHERE rule_key = :r AND status <> 'resolved' AND NOT is_deleted "
                "ORDER BY first_seen"
            ).bindparams(r=rule_key)
        )
    ).all()
    return [{"id": row[0], "entity_id": row[1], "params": row[2]} for row in rows]


async def _new_ids(session: AsyncSession, rule_key: str, before: set[object]) -> set[object]:
    """Ids that appeared since `before` — the only reliable "new alert" test on a
    database that already carries this rule's alerts from earlier runs."""
    return {alert["id"] for alert in await _live(session, rule_key)} - before


def _mine(alerts: list[dict[str, object]], **params: object) -> list[dict[str, object]]:
    """The subset whose params match exactly — this test's own findings."""
    return [
        alert
        for alert in alerts
        if all((alert["params"] or {}).get(key) == value for key, value in params.items())
    ]


async def test_a_broken_ledger_raises_one_device_wide_alert(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _broken(_session: AsyncSession) -> dict[str, object]:
        return {
            "chain": [{"chain_seq": 7, "id": "x", "problem": "row hash does not match"}],
            "anchors": [],
            "anchor_log": [],
            "gap": 12,
            "intact": False,
        }

    monkeypatch.setattr(audit_service, "integrity", _broken)
    result = await alerts_service.evaluate_security(db_session)

    alerts = await _live(db_session, "audit_chain_broken")
    assert len(alerts) == 1, result
    assert alerts[0]["params"]["broken_links"] == 1
    assert alerts[0]["params"]["unsealed_rows"] == 12
    assert alerts[0]["params"]["first_problem"] == "row hash does not match"
    row = (
        await db_session.execute(
            text("SELECT branch_id, severity FROM alerts WHERE rule_key = 'audit_chain_broken'")
        )
    ).first()
    assert row is not None and row[0] is None and row[1] == "critical"


async def test_a_tampered_licence_raises_an_alert_and_an_honest_one_does_not(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate's own state is the source: no state is not tampering, tampering is.

    get_state is stubbed here the same way the conftest stubs it for the rest of the
    suite; what is under test is that the rule reads it and says so.
    """
    healthy = licence_runtime.build_runtime_state(
        status="active",
        payload=None,
        now_utc=dt.datetime.now(dt.UTC),
        high_water_utc=None,
    )
    tampered = licence_runtime.build_runtime_state(
        status="tampered",
        payload=None,
        now_utc=dt.datetime.now(dt.UTC),
        high_water_utc=None,
        tamper_flag=True,
    )

    monkeypatch.setattr(licence_runtime, "get_state", lambda: healthy)
    await alerts_service.evaluate_security(db_session)
    assert await _live(db_session, "licence_tampered") == []

    monkeypatch.setattr(licence_runtime, "get_state", lambda: tampered)
    await alerts_service.evaluate_security(db_session)
    alerts = await _live(db_session, "licence_tampered")
    assert len(alerts) == 1
    assert alerts[0]["params"]["status"] == "tampered"

    # Healthy again resolves it: the alert tracks the device, it is not a
    # reminder of a past incident.
    monkeypatch.setattr(licence_runtime, "get_state", lambda: healthy)
    await alerts_service.evaluate_security(db_session)
    assert await _live(db_session, "licence_tampered") == []

    # No state at all is the gate not having run yet, not a tampered licence.
    monkeypatch.setattr(licence_runtime, "get_state", lambda: None)
    await alerts_service.evaluate_security(db_session)
    assert await _live(db_session, "licence_tampered") == []


async def _totp_failure(session: AsyncSession, user: User, *, minutes_ago: int) -> None:
    # Written with its own timestamp: audit_logs refuses UPDATE (append-only), so a
    # backdated row is an INSERT, which is what a row recorded ten minutes ago is.
    await session.execute(
        text(
            "INSERT INTO audit_logs (action, actor_user_id, actor_username, metadata, created_at) "
            "VALUES ('auth.totp_failed', :u, :name, CAST('{\"result\": \"wrong\"}' AS jsonb), "
            "NOW() - make_interval(mins => :m))"
        ).bindparams(u=user.id, name=user.username, m=minutes_ago)
    )
    await session.commit()


async def _enrol_totp(session: AsyncSession, user: User, *, last_success_minutes_ago: int) -> None:
    await session.execute(
        text(
            "INSERT INTO user_totp (user_id, secret_encrypted, confirmed_at, last_used_step, "
            "created_at, updated_at) VALUES (:u, '\\x00'::bytea, NOW(), 1, NOW(), "
            "NOW() - make_interval(mins => :m))"
        ).bindparams(u=user.id, m=last_success_minutes_ago)
    )
    await session.commit()


async def test_three_wrong_codes_raise_an_alert_and_a_success_resets_the_count(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    user = (
        await db_session.execute(
            text("SELECT id FROM users WHERE username = :u").bindparams(u=seeded_user["username"])
        )
    ).scalar_one()
    user_row = await db_session.get(User, user)
    await _enrol_totp(db_session, user_row, last_success_minutes_ago=60)
    before = {alert["id"] for alert in await _live(db_session, "auth_totp_failed_burst")}

    # Two typos inside the window are not an alert.
    await _totp_failure(db_session, user_row, minutes_ago=5)
    await _totp_failure(db_session, user_row, minutes_ago=4)
    await alerts_service.evaluate_security(db_session)
    assert await _new_ids(db_session, "auth_totp_failed_burst", before) == set()

    # The third one is.
    await _totp_failure(db_session, user_row, minutes_ago=3)
    await alerts_service.evaluate_security(db_session)
    created = await _new_ids(db_session, "auth_totp_failed_burst", before)
    assert len(created) == 1
    alert = next(a for a in await _live(db_session, "auth_totp_failed_burst") if a["id"] in created)
    assert alert["params"]["failures"] == 3

    # A successful code moves user_totp.updated_at; the old failures are behind it
    # and the alert resolves instead of haunting the account.
    await db_session.execute(
        text("UPDATE user_totp SET updated_at = NOW() WHERE user_id = :u").bindparams(u=user)
    )
    await db_session.commit()
    await alerts_service.evaluate_security(db_session)
    assert await _new_ids(db_session, "auth_totp_failed_burst", before) == set()


async def test_a_permission_matrix_change_is_reported(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    role_id = uuid.uuid4()
    before = {alert["id"] for alert in await _live(db_session, "role_permissions_changed")}
    await db_session.execute(
        text(
            "INSERT INTO audit_logs (action, actor_username, entity_type, entity_id, metadata) "
            "VALUES ('role.permissions_changed', :who, 'role', :r, "
            "CAST(:m AS jsonb))"
        ).bindparams(
            who=seeded_user["username"],
            r=role_id,
            m='{"role_name": "cashier", "added": ["settings.roles"]}',
        ),
    )
    await db_session.commit()

    await alerts_service.evaluate_security(db_session)
    created = await _new_ids(db_session, "role_permissions_changed", before)
    # SCOPED TO THIS ROLE, NOT COUNTED GLOBALLY (2026-12-22). The ledger only grows, so a
    # `role.permissions_changed` row an earlier run wrote is still inside the 24-hour window
    # and raises its own alert on this process's first evaluation. `len(created) == 1` was true
    # only on a database that had never run this test; what the rule promises is one alert for
    # one role change, so the alert for THIS role is what is asserted - and that it is new,
    # not a refresh of a row that was already there. The interim fix settled the history with
    # an evaluate_security call before taking the baseline, which works but depends on nothing
    # else being in flight; narrowing to the subject does not.
    mine = [
        alert
        for alert in await _live(db_session, "role_permissions_changed")
        if alert["entity_id"] == role_id
    ]
    assert len(mine) == 1, created
    assert mine[0]["id"] in created, "the alert for this role must be the one this run created"
    assert mine[0]["params"]["role_name"] == "cashier"
    assert mine[0]["params"]["action"] == "role.permissions_changed"


async def test_a_restore_raises_one_alert_per_restore(
    db_session: AsyncSession, seeded_user: dict[str, str]
) -> None:
    backup_name = f"nightly-{uuid.uuid4().hex[:8]}.pharmaos-backup"
    # SCOPED TO THIS RESTORE, NOT COUNTED GLOBALLY (2026-12-22), for the same reason as the
    # permission-matrix test above: the restores an earlier run made are still inside the
    # 24-hour window and each raises its own alert on this process's first evaluation, so a
    # global count of new alerts measures the database's history as much as this rule. The
    # backup name is fresh every run, so it is the handle that says "this is mine".
    # The interim fix settled the history first and then took the baseline; narrowing to the
    # subject is what the docstring of `_live` above asks for, and it does not care what else
    # is in flight.
    before = {alert["id"] for alert in await _live(db_session, "backup_restored")}
    assert _mine(await _live(db_session, "backup_restored"), backup_name=backup_name) == []

    for _ in range(2):
        await db_session.execute(
            text(
                "INSERT INTO audit_logs (action, actor_username, metadata) "
                "VALUES ('backup.restored', :who, CAST(:m AS jsonb))"
            ).bindparams(who=seeded_user["username"], m=f'{{"backup_name": "{backup_name}"}}'),
        )
    await db_session.commit()

    await alerts_service.evaluate_security(db_session)
    mine = _mine(await _live(db_session, "backup_restored"), backup_name=backup_name)
    assert len(mine) == 2, "one alert per restore, not one per evaluation"
    created = await _new_ids(db_session, "backup_restored", before)
    assert all(alert["id"] in created for alert in mine), "both are this run's, not a refresh"
