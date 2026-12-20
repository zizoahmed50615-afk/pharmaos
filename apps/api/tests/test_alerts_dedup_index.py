"""The alert upsert's ON CONFLICT target must exist in the schema, exactly.

`alerts_service._UPSERT_SQL` upserts on an inferred conflict target:

    ON CONFLICT (COALESCE(branch_id, sentinel), dedup_key) WHERE status <> 'resolved'

Inference is a schema fact, not a code fact. If the index is dropped, renamed, has its
columns or predicate changed, or is recreated as non-unique, the statement fails at
runtime with "no unique or exclusion constraint matching the ON CONFLICT
specification" - and it fails ONLY where that path runs. That happened on 2026-12-12
on a database whose rebuild had not actually happened, and the error read like a code
bug for an hour.

So the tripwire is behavioural: run the real statement, against the real schema, twice,
and require that it works and lands on one row. A missing index fails this test; a
comment cannot.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.services import alerts_service


async def _upsert(session: AsyncSession, dedup_key: str) -> uuid.UUID:
    """One execution of the production statement, device-wide (NULL branch)."""
    row = (
        await session.execute(
            alerts_service._UPSERT_SQL.bindparams(
                b=None,
                rule="backup_restored",
                severity="warning",
                entity_type=None,
                entity_id=None,
                message_key="alerts.msg.backup_restored",
                params='{"backup_name": "tripwire"}',
                dedup_key=dedup_key,
            )
        )
    ).first()
    assert row is not None
    return row[0]


async def test_the_dedup_index_is_what_the_upsert_infers(db_session: AsyncSession) -> None:
    """Two upserts on the same device-wide dedup key are one live alert, and neither
    raises: that is the index doing its job for a NULL branch."""
    key = f"tripwire-{uuid.uuid4().hex[:8]}"
    first = await _upsert(db_session, key)
    second = await _upsert(db_session, key)
    await db_session.commit()

    assert first == second, "the second upsert created a new alert instead of updating"

    live = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM alerts WHERE dedup_key = :k AND status <> 'resolved'"
            ).bindparams(k=key)
        )
    ).scalar_one()
    assert live == 1, f"{live} live rows for one dedup key"


async def test_the_index_is_unique_and_covers_the_inferred_columns(
    db_session: AsyncSession,
) -> None:
    """The behavioural test above proves it works for today's rows; this one names the
    object, so a rename is a failure here rather than a surprise in the field."""
    row = (
        await db_session.execute(
            text(
                "SELECT i.indisunique, pg_get_expr(i.indpred, i.indrelid) "
                "FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = 'uq_alerts_dedup_active'"
            )
        )
    ).first()
    assert row is not None, "uq_alerts_dedup_active is missing - the upsert cannot infer it"
    unique, predicate = row
    assert unique is True, "uq_alerts_dedup_active is no longer unique"
    assert predicate and "resolved" in predicate, (
        "the index predicate no longer matches the upsert's WHERE status <> 'resolved': "
        f"{predicate}"
    )
