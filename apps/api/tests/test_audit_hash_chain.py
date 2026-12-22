"""G-02 — the audit ledger is a hash chain, so silent history edits are detectable.

Append-only is enforced by triggers, and a trigger is only as strong as the role
that can disable it. The owner role on the device can drop the trigger, edit a
row and put the trigger back; what it cannot do is edit a row and leave a
consistent chain. These tests hold both halves: rows written through the trigger
verify clean, and a tampered one is named by position.

OWNER CONNECTION, DELIBERATELY. These tests forge rows - ALTER TABLE ... DISABLE TRIGGER,
UPDATE, DELETE - to prove the chain notices. The serving role cannot make any of those
statements, which is the point of the grant, so the attack comes from the owner's connection.
`owner_session` is that connection, and it falls back to the test URL when the suite already
runs as the owner.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_MIGRATION = "20261212000200_audit_hash_chain"


async def _append(session: AsyncSession, action: str | None = None, **metadata: str) -> uuid.UUID:
    row = (
        await session.execute(
            text(
                "INSERT INTO audit_logs (action, entity_type, metadata) "
                "VALUES (:a, 'probe', CAST(:m AS jsonb)) RETURNING id"
            ).bindparams(
                a=action or f"probe.{uuid.uuid4().hex[:8]}",
                m=str(metadata or {}).replace("'", '"'),
            )
        )
    ).one()
    await session.commit()
    return row.id


async def _verify(session: AsyncSession) -> list[tuple]:
    rows = (
        await session.execute(text("SELECT chain_seq, id, problem FROM audit_chain_verify()"))
    ).all()
    return [tuple(r) for r in rows]


async def _problems_for(session: AsyncSession, ids: list[uuid.UUID]) -> list[tuple]:
    """The verifier's findings about the rows this case wrote, and nothing else.

    `audit_chain_verify()` walks the WHOLE ledger, and this database is shared
    with the rest of the suite: earlier runs' rows are already in it, and a
    rolled-back case leaves the sequence numbers it burned behind as a hole.
    Judging the ledger from its beginning therefore reports the environment's
    history rather than this case's work. Rows are judged by identity instead: a
    gap or a bad hash on a row this case wrote is a real finding, and a hole
    left by somebody else's rollback is not.
    """
    wanted = set(ids)
    return [row for row in await _verify(session) if row[1] in wanted]


async def _chain_seq(session: AsyncSession, row_id: uuid.UUID) -> int:
    return (
        await session.execute(
            text("SELECT chain_seq FROM audit_logs WHERE id = :i").bindparams(i=row_id)
        )
    ).scalar_one()


async def _tail(session: AsyncSession) -> tuple:
    row = (
        await session.execute(
            text("SELECT chain_seq, row_hash FROM audit_logs ORDER BY chain_seq DESC LIMIT 1")
        )
    ).one()
    return tuple(row)


async def test_a_healthy_ledger_verifies_clean(owner_session: AsyncSession) -> None:
    written = [await _append(owner_session), await _append(owner_session)]
    assert await _problems_for(owner_session, written) == []


async def test_each_row_links_to_the_one_before_it(owner_session: AsyncSession) -> None:
    await _append(owner_session)
    first = await _tail(owner_session)
    await _append(owner_session)
    second = await _tail(owner_session)

    assert second[0] == first[0] + 1
    prev = (
        await owner_session.execute(
            text("SELECT prev_hash FROM audit_logs WHERE chain_seq = :s").bindparams(s=second[0])
        )
    ).scalar_one()
    assert prev == first[1]


async def test_editing_a_row_is_named_by_position(owner_session: AsyncSession) -> None:
    marker = f"probe.target.{uuid.uuid4().hex[:8]}"
    await _append(owner_session)
    await _append(owner_session, action=marker, note="original")
    await _append(owner_session)
    target = (
        await owner_session.execute(
            text("SELECT chain_seq, id FROM audit_logs WHERE action = :a").bindparams(a=marker)
        )
    ).one()

    # The realistic attack: the owner role disables the triggers, edits, re-enables.
    # The tamper stays inside this transaction and is rolled back: the ledger is
    # shared with every other test in this database, so a destructive case must
    # not commit. The verifier reads the tampered row because it is in the same
    # transaction.
    await owner_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
    await owner_session.execute(
        text("UPDATE audit_logs SET metadata = CAST(:m AS jsonb) WHERE id = :i").bindparams(
            m='{"note": "rewritten"}', i=target.id
        )
    )
    await owner_session.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER USER"))

    problems = await _problems_for(owner_session, [target.id])
    assert problems, "a rewritten row must not verify clean"
    assert problems[0][0] == target.chain_seq
    assert "hash mismatch" in problems[0][2]
    await owner_session.rollback()


async def test_deleting_a_row_breaks_the_chain_at_the_gap(owner_session: AsyncSession) -> None:
    marker = f"probe.vanish.{uuid.uuid4().hex[:8]}"
    await _append(owner_session)
    await _append(owner_session, action=marker)
    after = await _append(owner_session)
    target = (
        await owner_session.execute(
            text("SELECT chain_seq, id FROM audit_logs WHERE action = :a").bindparams(a=marker)
        )
    ).one()

    # Rolled back: a deleted ledger row cannot be restored, and this database is
    # shared with the rest of the suite.
    await owner_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
    await owner_session.execute(
        text("DELETE FROM audit_logs WHERE id = :i").bindparams(i=target.id)
    )
    await owner_session.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER USER"))

    problems = await _problems_for(owner_session, [after])
    assert problems, "a deleted row must not verify clean"
    assert problems[0][0] == target.chain_seq + 1
    assert "gap" in problems[0][2]
    await owner_session.rollback()


async def test_a_rolled_back_append_does_not_leave_a_hole(owner_session: AsyncSession) -> None:
    """A failed transaction must not look like a deleted row.

    The position used to come from a sequence, so a rollback burned a number and
    the next committed row was reported as a gap — the finding a deleted row
    produces, from an ordinary failed request. 20261212000500 derives the
    position from the ledger instead.
    """
    first = await _append(owner_session)
    first_seq = await _chain_seq(owner_session, first)

    await owner_session.execute(
        text(
            "INSERT INTO audit_logs (action, entity_type, metadata) "
            "VALUES ('probe.burned', 'probe', '{}')"
        )
    )
    await owner_session.rollback()

    kept = await _append(owner_session)
    assert await _chain_seq(owner_session, kept) == first_seq + 1
    assert await _problems_for(owner_session, [kept]) == []


async def test_the_guard_cannot_be_bypassed_by_a_plain_insert(owner_session: AsyncSession) -> None:
    """A caller that supplies its own position and hashes still gets the trigger's."""
    await _append(owner_session)
    tail = await _tail(owner_session)
    marker = f"probe.supplied.{uuid.uuid4().hex[:8]}"
    await owner_session.execute(
        text(
            "INSERT INTO audit_logs (action, entity_type, metadata, chain_seq, "
            "prev_hash, row_hash) VALUES (:a, 'probe', '{}', :s, :p, :r)"
        ).bindparams(a=marker, s=tail[0], p="f" * 64, r="f" * 64)
    )
    await owner_session.commit()
    supplied = (
        await owner_session.execute(
            text("SELECT prev_hash, row_hash FROM audit_logs WHERE action = :a").bindparams(
                a=marker
            )
        )
    ).one()
    assert supplied.prev_hash != "f" * 64
    assert supplied.row_hash != "f" * 64
    inserted = (
        await owner_session.execute(
            text("SELECT id FROM audit_logs WHERE action = :a").bindparams(a=marker)
        )
    ).one()
    assert await _problems_for(owner_session, [inserted.id]) == []
