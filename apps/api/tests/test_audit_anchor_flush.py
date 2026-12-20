"""A seal taken inside a request covers that request's own audit rows.

WHY THIS TEST EXISTS. The chain position is now assigned by a DEFERRABLE
constraint trigger at COMMIT (20261217001200), so a row inserted by this request
has no position yet when the seal is taken. Without forcing the pending appends,
`audit_chain_anchor()` reads the head from BEFORE this request's rows and seals
underneath them: the seal still verifies, still reports clean, and no longer
means "the ledger up to here" - it means "the ledger up to here, minus whatever
this request just did". Silent, and exactly the kind of seal that fails to
protect the one close that mattered.

The seal therefore runs `SET CONSTRAINTS trg_audit_chain_append IMMEDIATE` before
reading the head. This test drives the real path: open a drawer (which writes
audit rows) and seal the chain in the SAME transaction, then require the seal to
sit on top of those rows.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.services import audit_service, cashier_service


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _max_seq(session: AsyncSession) -> int | None:
    value = (await session.execute(text("SELECT max(chain_seq) FROM audit_logs"))).scalar_one()
    return None if value is None else int(value)


async def _seal(session: AsyncSession, branch: Branch, drawer, actor: User) -> tuple[int, str]:
    """The seal the Z-report path takes, verbatim (cashier_service.close_session)."""
    row = (
        await session.execute(
            text(
                "SELECT chain_seq, row_hash FROM audit_chain_anchor("
                " :b, :s, 'session_close', :a)"
            ).bindparams(b=branch.id, s=drawer.id, a=actor.id)
        )
    ).first()
    assert row is not None, "the seal returned nothing"
    return int(row[0]), str(row[1])


async def test_a_seal_covers_the_audit_rows_this_transaction_wrote(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    committed_head = await _max_seq(db_session)

    # Opening the drawer writes audit rows in THIS transaction. They have no
    # chain position yet: the append is deferred to commit.
    drawer = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("100.00")
    )
    pending = (
        await db_session.execute(text("SELECT count(*) FROM audit_logs WHERE chain_seq IS NULL"))
    ).scalar_one()
    assert pending >= 1, "the drawer should have written at least one audit row"
    assert await _max_seq(db_session) == committed_head, (
        "positions are assigned at commit; if this already moved, the append is not deferred "
        "and this test is no longer testing the seal"
    )

    # Seal inside the same transaction, exactly as the Z-report path does.
    sealed_seq, sealed_hash = await _seal(db_session, branch, drawer, actor)

    # The seal must sit ON TOP of this transaction's rows, not underneath them.
    head_now = await _max_seq(db_session)
    assert head_now is not None
    assert sealed_seq == head_now, "the seal went underneath this transaction's own audit rows"
    assert head_now > (committed_head or 0), "the seal did not reach this transaction's rows"
    left_pending = (
        await db_session.execute(text("SELECT count(*) FROM audit_logs WHERE chain_seq IS NULL"))
    ).scalar_one()
    assert left_pending == 0, "the seal forced the appends, so nothing is left unpositioned"

    # And the sealed row is the one the seal names, hashed.
    sealed_row_hash = (
        await db_session.execute(
            text("SELECT row_hash FROM audit_logs WHERE chain_seq = :s").bindparams(s=sealed_seq)
        )
    ).scalar_one()
    assert sealed_row_hash == sealed_hash

    await db_session.commit()
    # THE CLAIM IS ABOUT THIS TEST'S ROWS AND THIS TEST'S SEAL, not about the ledger. This
    # database is shared with the rest of the suite, so `integrity()["chain"] == []` was a
    # statement about every other chunk's history: it passes on a freshly migrated database and
    # fails on a shared one as soon as anything else has damaged the chain. Findings are judged
    # by identity, the way test_audit_hash_chain.py judges them.
    report = await audit_service.integrity(db_session)
    mine = {
        str(row[0])
        for row in (
            await db_session.execute(
                text("SELECT id FROM audit_logs WHERE chain_seq > :h"),
                {"h": committed_head or 0},
            )
        ).all()
    }
    assert mine, "the drawer wrote no positioned rows, so there is nothing to verify"
    assert [p for p in report["chain"] if str(p["id"]) in mine] == [], (
        "the verifier names a row this test wrote"
    )
    assert [a for a in report["anchors"] if int(a["chain_seq"]) == sealed_seq] == [], (
        "the seal this test took does not verify over its own position"
    )
    assert await _max_seq(db_session) == sealed_seq


async def test_the_close_itself_seals_on_top_of_its_own_rows(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The end-to-end shape: close a drawer and the seal is the head, not below it."""
    drawer = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch.id, opening_float=Decimal("100.00")
    )
    await cashier_service.close_session(
        db_session, actor=actor, cash_session=drawer, counted_cash=Decimal("100.00")
    )
    seal = await audit_service.session_seal(db_session, drawer.id)
    assert seal is not None
    assert int(seal["chain_seq"]) == await _max_seq(db_session)
