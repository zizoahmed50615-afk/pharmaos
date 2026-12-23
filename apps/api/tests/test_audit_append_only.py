"""The audit ledger is append-only, including TRUNCATE.

trg_audit_immutable refuses UPDATE and DELETE for every role. It is a row
trigger, and a row trigger does not fire for TRUNCATE, so before this migration
one statement emptied the ledger silently. These tests hold both halves: INSERT
still works, UPDATE and DELETE are refused, and TRUNCATE is refused too.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession


async def _insert(session: AsyncSession) -> None:
    await session.execute(
        text(
            "INSERT INTO audit_logs (action, entity_type, metadata) " "VALUES (:a, 'probe', '{}')"
        ).bindparams(a=f"probe.{uuid.uuid4().hex[:8]}")
    )
    await session.commit()


async def _count(session: AsyncSession) -> int:
    return (await session.execute(text("SELECT count(*) FROM audit_logs"))).scalar_one()


async def test_insert_still_works(db_session: AsyncSession) -> None:
    before = await _count(db_session)
    await _insert(db_session)
    assert await _count(db_session) == before + 1


async def test_truncate_is_refused_and_the_rows_survive(
    db_session: AsyncSession, owner_session: AsyncSession
) -> None:
    # The forge comes from the owner's connection: TRUNCATE on audit_logs is exactly what the
    # serving role is forbidden to do, so a test that proves the trigger refuses it has to be
    # able to attempt it. When the suite runs as the owner, both sessions are the owner.
    await _insert(db_session)
    before = await _count(db_session)
    # TRUNCATE needs an ACCESS EXCLUSIVE lock, and the count above left db_session holding a
    # share lock on the table: without this the other connection waits for a transaction that
    # will not end until the test does. Measured - it hung for 100 seconds.
    await db_session.rollback()

    with pytest.raises(DBAPIError) as exc:
        await owner_session.execute(text("TRUNCATE audit_logs"))
        await owner_session.commit()
    await owner_session.rollback()
    # THE REFUSAL MOVED ONE TABLE UP ON 23 DEC, and the claim did not change: the rows survive.
    # audit_event_links references audit_logs (20261223000300), so PostgreSQL refuses to truncate a
    # table a foreign key depends on before any trigger runs, and the message names the constraint
    # instead of the trigger. The trigger is still there behind it. Asserted as a set so the test
    # states which guard is in front today without going green on an unrelated error.
    assert "foreign key constraint" in str(exc.value) or "append-only" in str(exc.value), str(
        exc.value
    )

    assert await _count(db_session) == before


async def test_update_is_refused(db_session: AsyncSession, owner_session: AsyncSession) -> None:
    await _insert(db_session)
    with pytest.raises(DBAPIError) as exc:
        await owner_session.execute(text("UPDATE audit_logs SET action = 'tampered'"))
        await owner_session.commit()
    await owner_session.rollback()
    assert "append-only" in str(exc.value)


async def test_delete_is_refused(db_session: AsyncSession, owner_session: AsyncSession) -> None:
    await _insert(db_session)
    with pytest.raises(DBAPIError) as exc:
        await owner_session.execute(text("DELETE FROM audit_logs"))
        await owner_session.commit()
    await owner_session.rollback()
    # Same move as TRUNCATE: the inserted row has a link row (20261223000700 links every audit
    # INSERT by trigger), so the foreign key refuses the delete before the immutable trigger does.
    assert "foreign key constraint" in str(exc.value) or "append-only" in str(exc.value), str(
        exc.value
    )
