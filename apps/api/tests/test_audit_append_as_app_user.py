"""The serving role can append to the audit chain and COMMIT.

WHY THIS FILE EXISTS. tests/test_app_user_privilege.py inserts its audit row as the
owner and only does SET LOCAL ROLE app_user for the statements it expects to be
refused, so nothing in the suite ever committed an audit append as the role the API
actually serves as. On 2026-12-21 that gap let a device built by the documented install
path answer HTTP 200 to every audited write and store none of them: the chain append is
a DEFERRED trigger that runs an UPDATE on audit_logs, and app_user is forbidden to
UPDATE it (20261212000300). The fix is 20261221000400, which makes the append run as
the table's owner.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def _as_app_user(session: AsyncSession) -> None:
    """SET LOCAL: transaction-scoped, so the role cannot leak into the pool."""
    await session.execute(text("SET LOCAL ROLE app_user"))


async def test_app_user_can_append_an_audit_row_and_commit(db_session: AsyncSession) -> None:
    marker = uuid.uuid4()
    await _as_app_user(db_session)
    await db_session.execute(
        text(
            "INSERT INTO audit_logs (action, entity_type, entity_id, metadata) "
            "VALUES ('probe.appuser.append', 'probe', :id, '{}')"
        ).bindparams(id=marker)
    )
    # The append is a DEFERRED trigger: without this commit the statement proves nothing,
    # which is exactly how the defect survived a green suite.
    await db_session.commit()

    row = (
        await db_session.execute(
            text(
                "SELECT chain_seq, prev_hash, row_hash FROM audit_logs WHERE entity_id = :id"
            ).bindparams(id=marker)
        )
    ).one()
    assert row.chain_seq is not None, "the chain position was never assigned"
    assert row.prev_hash and len(row.prev_hash) == 64
    assert row.row_hash and len(row.row_hash) == 64


async def test_two_app_user_appends_take_consecutive_positions(db_session: AsyncSession) -> None:
    ids = [uuid.uuid4(), uuid.uuid4()]
    await _as_app_user(db_session)
    for marker in ids:
        await db_session.execute(
            text(
                "INSERT INTO audit_logs (action, entity_type, entity_id, metadata) "
                "VALUES ('probe.appuser.append', 'probe', :id, '{}')"
            ).bindparams(id=marker)
        )
    await db_session.commit()

    rows = (
        await db_session.execute(
            text(
                "SELECT chain_seq FROM audit_logs WHERE entity_id = ANY(:ids) ORDER BY chain_seq"
            ).bindparams(ids=ids)
        )
    ).all()
    assert len(rows) == 2
    assert rows[1].chain_seq == rows[0].chain_seq + 1
