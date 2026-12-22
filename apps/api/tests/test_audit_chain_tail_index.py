"""The chain append's tail read must not scan the ledger.

`audit_chain_append()` reads the tail with
``ORDER BY chain_seq DESC NULLS LAST LIMIT 1``. The unique index on ``chain_seq``
is ASC NULLS LAST, and a backwards scan of it yields DESC NULLS FIRST, so it
cannot serve that ordering: the planner scans and sorts instead, on every write,
on the one table that only grows. Measured on 500,000 rows: 124 ms per audit
write before the dedicated index, 4.6 ms after.

These tests hold the two things that must stay true: the index matches the
statement's ordering exactly (so the plan can change without "the tail" changing
meaning), and the chain still verifies end to end with no gap and with one.

OWNER CONNECTION, DELIBERATELY. Forging a gap in the chain is an owner operation, so this
file runs on `owner_session`, which falls back to the test URL when the suite already runs as
the owner.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_TAIL_ORDER = "chain_seq DESC NULLS LAST"
_TAIL_PLAN_SQL = (
    "EXPLAIN SELECT row_hash FROM audit_logs ORDER BY chain_seq DESC NULLS LAST LIMIT 1"
)
_INDEX = "idx_audit_logs_chain_tail"


async def _append(session: AsyncSession) -> uuid.UUID:
    row = (
        await session.execute(
            text(
                "INSERT INTO audit_logs (action, entity_type, metadata) "
                "VALUES (:a, 'probe', '{}'::jsonb) RETURNING id"
            ).bindparams(a=f"probe.{uuid.uuid4().hex[:8]}")
        )
    ).one()
    await session.commit()
    return row.id


async def test_the_tail_index_matches_the_chain_ordering(owner_session: AsyncSession) -> None:
    definition = (
        await owner_session.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = :n"), {"n": _INDEX}
        )
    ).scalar_one_or_none()
    assert definition is not None, f"{_INDEX} is missing: the tail read will scan the ledger"
    assert _TAIL_ORDER in definition, definition


async def test_the_tail_index_can_serve_the_tail_read(owner_session: AsyncSession) -> None:
    """With sequential scans discouraged, the planner must reach for THIS index.

    The assertion is that the index is usable for the exact statement the trigger
    runs - not that a three-row table prefers it, which is the planner's business.
    """
    await owner_session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = " ".join(row[0] for row in (await owner_session.execute(text(_TAIL_PLAN_SQL))).all())
    assert _INDEX in plan, plan


async def test_the_chain_verifies_clean_without_a_gap(owner_session: AsyncSession) -> None:
    written = [await _append(owner_session) for _ in range(3)]
    problems = (
        await owner_session.execute(
            text(
                "SELECT chain_seq, id, problem FROM audit_chain_verify() " "WHERE id = ANY(:ids)"
            ).bindparams(ids=written)
        )
    ).all()
    assert [tuple(p) for p in problems] == []


async def test_the_chain_still_names_a_gap(owner_session: AsyncSession) -> None:
    """One row removed from the middle is one finding, named at the position after it."""
    first = await _append(owner_session)
    middle = await _append(owner_session)
    last = await _append(owner_session)
    # The immutability trigger refuses DELETE; the owner can disable it, which is
    # exactly the attacker this chain is built to catch.
    await owner_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
    try:
        await owner_session.execute(
            text("DELETE FROM audit_logs WHERE id = :i").bindparams(i=middle)
        )
        await owner_session.commit()
        problems = (
            await owner_session.execute(
                text(
                    "SELECT chain_seq, id, problem FROM audit_chain_verify() "
                    "WHERE id = ANY(:ids)"
                ).bindparams(ids=[first, last])
            )
        ).all()
    finally:
        await owner_session.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER USER"))
        await owner_session.commit()
    assert any("gap" in str(p[2]) for p in problems), [tuple(p) for p in problems]
