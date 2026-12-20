"""G-03 — `app_user` is a real least-privilege role, and its revokes bite.

The API connects as the database owner today. `app_user` existed, was NOLOGIN and
had no grants, so the REVOKE statements on the audit ledger, the licence tables
and the controlled-substance log protected nothing: nobody ever connected as that
role, and an owner ignores a REVOKE anyway.

These tests run every statement as `app_user` (SET ROLE), so they check the
privilege model itself rather than the trigger that sits on top of it. A role that
is not the owner cannot disable a trigger at all — that is the property the hash
chain needs to be worth anything.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession


async def _as_app_user(session: AsyncSession) -> None:
    """Become app_user for the current transaction only.

    SET LOCAL is transaction-scoped on purpose: a plain SET ROLE survives the
    commit and would leak back into the connection pool, making every later test
    in the run connect as app_user (which is exactly what happened the first time
    this file was written).
    """
    await session.execute(text("SET LOCAL ROLE app_user"))


async def test_app_user_can_do_ordinary_application_work(db_session: AsyncSession) -> None:
    await _as_app_user(db_session)
    try:
        name = f"فرع app_user {uuid.uuid4().hex[:6]}"
        await db_session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES (:n, 'EG', 'EGP')"
            ).bindparams(n=name)
        )
        await db_session.execute(
            text("UPDATE branches SET name = :n2 WHERE name = :n").bindparams(
                n=name, n2=name + " (edited)"
            )
        )
        count = (
            await db_session.execute(
                text("SELECT count(*) FROM branches WHERE name = :n").bindparams(
                    n=name + " (edited)"
                )
            )
        ).scalar_one()
        assert count == 1
        await db_session.commit()
    finally:
        await db_session.rollback()


async def _refusal_as_app_user(session: AsyncSession, statement: object) -> str:
    """Run one statement as app_user and return the refusal text.

    SET LOCAL is transaction-scoped, so each attempt sets the role again; a single
    rollback would otherwise hand the next statement back to the owner.
    """
    await _as_app_user(session)
    try:
        await session.execute(statement)  # type: ignore[arg-type]
        await session.commit()
    except DBAPIError as exc:
        await session.rollback()
        return str(exc).lower()
    await session.rollback()
    raise AssertionError("app_user was allowed to run a statement it must not run")


async def test_app_user_cannot_rewrite_the_audit_ledger(db_session: AsyncSession) -> None:
    """Refused by the GRANT, not by the trigger: the message says permission denied."""
    await db_session.execute(
        text(
            "INSERT INTO audit_logs (action, entity_type, metadata) "
            "VALUES ('probe.appuser', 'probe', '{}')"
        )
    )
    await db_session.commit()

    update_error = await _refusal_as_app_user(
        db_session, text("UPDATE audit_logs SET action = 'tampered'")
    )
    assert "permission denied" in update_error

    delete_error = await _refusal_as_app_user(db_session, text("DELETE FROM audit_logs"))
    assert "permission denied" in delete_error


async def test_app_user_cannot_disable_the_guards(db_session: AsyncSession) -> None:
    """The property the hash chain and the ledger invariant depend on."""
    error = await _refusal_as_app_user(
        db_session, text("ALTER TABLE audit_logs DISABLE TRIGGER USER")
    )
    assert "must be owner" in error


async def test_app_user_cannot_truncate_or_touch_the_licence_tables(
    db_session: AsyncSession,
) -> None:
    truncate_error = await _refusal_as_app_user(db_session, text("TRUNCATE audit_logs"))
    assert "permission denied" in truncate_error

    # license_state is the one licence table app_user MAY update: activation writes
    # the payload, its signature and the licence id there, and it runs as the serving
    # role. A column list would only break the next time a column is added, so the
    # grant is table-level on purpose - what protects the row is the append-only
    # clock chain and the vendor signature over the payload, not this GRANT.
    await _as_app_user(db_session)
    try:
        await db_session.execute(text("UPDATE license_state SET status = status"))
        await db_session.commit()
    finally:
        await db_session.rollback()

    # INSERT on license_state was already granted before this change; the boundary that
    # matters here is deletion and the chain the audit depends on.
    delete_error = await _refusal_as_app_user(db_session, text("DELETE FROM license_state"))
    assert "permission denied" in delete_error
    chain_error = await _refusal_as_app_user(
        db_session,
        text(
            "INSERT INTO license_clock_events (seq, event_type, origin, observed_at,"
            " high_water_utc)"
            " VALUES (99999, 'activation', 'test', now(), now())"
        ),
    )
    assert "permission denied" in chain_error


async def test_app_user_owns_nothing_in_the_public_schema(db_session: AsyncSession) -> None:
    owned = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
                "WHERE r.rolname = 'app_user' AND c.relnamespace = 'public'::regnamespace"
            )
        )
    ).scalar_one()
    assert owned == 0


async def test_app_user_is_a_login_role_without_extra_power(db_session: AsyncSession) -> None:
    row = (
        await db_session.execute(
            text(
                "SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                "FROM pg_roles WHERE rolname = 'app_user'"
            )
        )
    ).one()
    assert row.rolcanlogin is True
    assert row.rolsuper is False
    assert row.rolcreatedb is False
    assert row.rolcreaterole is False
    assert row.rolbypassrls is False
