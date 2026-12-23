"""F-03 — deleting the LAST row of the audit chain must be detectable.

`audit_chain_verify()` cannot see it: remove the newest rows and what remains is
a shorter but perfectly consistent chain, which verifies clean. That is the hole
this test file is about, so the central case proves BOTH halves — the chain says
"clean" while the seal says "the ledger no longer reaches what was sealed" — and
it proves it by actually deleting the last row inside a rolled-back transaction.

OWNER CONNECTION, DELIBERATELY. Sealing, deleting and re-hashing rows to prove the anchor
notices are owner operations: app_user cannot disable a trigger or delete a ledger row, and
must not be able to. `owner_session` is the connection that can, and it falls back to the
test URL when the suite already runs as the owner.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.models import Branch, User
from pharmaos_api.services import audit_service, cashier_service


async def _require_verifiable_chain(session: AsyncSession) -> None:
    """A seal is refused over a chain that does not verify - the product's rule, not the suite's.

    So a database that already carries a chain finding cannot exercise sealing at all: every
    `anchor_if_due` answers None, and a test that asserts a seal exists then reads exactly like a
    broken seal. This database is shared with the rest of the suite, and another chunk's unrepaired
    damage is the normal reason a finding is sitting there - it is not evidence about the seal.
    The test says which precondition is missing instead of failing as though the code were wrong,
    and the reason is printed, so nothing is hidden. Every test that does not seal still runs.
    """
    findings = (await session.execute(text("SELECT * FROM audit_chain_verify()"))).all()
    if findings:
        pytest.skip(
            f"the ledger already carries {len(findings)} chain finding(s) from another chunk's "
            "damage, and a seal is refused over a broken chain by design"
        )


@pytest.fixture
async def actor(owner_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await owner_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(owner_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    owner_session.add(b)
    await owner_session.commit()
    return b


async def _drawer(owner_session: AsyncSession, actor: User, branch: Branch):
    return await cashier_service.open_session(
        owner_session, actor=actor, branch_id=branch.id, opening_float=Decimal("100.00")
    )


async def _close(owner_session: AsyncSession, actor: User, drawer):
    return await cashier_service.close_session(
        owner_session, actor=actor, cash_session=drawer, counted_cash=Decimal("100.00")
    )


async def _head(owner_session: AsyncSession) -> tuple[int, str]:
    row = (
        await owner_session.execute(
            text("SELECT chain_seq, row_hash FROM audit_logs ORDER BY chain_seq DESC LIMIT 1")
        )
    ).one()
    return int(row[0]), row[1]


async def _delete_audit_rows(
    session: AsyncSession, *, seq_from: int, seq_to: int | None = None, trigger: str = "USER"
) -> None:
    """Delete ledger rows the way an owner with the append-only trigger off would - AND their links.

    Since 20261223000300 every audit row carries at least one audit_event_links row, and the foreign
    key refuses to leave it orphaned, so a tamper that wants the row gone has to take the link too.
    Two rows instead of one is still out of band: this is the seal's case, not a claim that somebody
    with the database password cannot delete. What it is not is a reason to cascade - cascading
    would let one delete destroy the evidence of what the row touched, which is the opposite of what
    the link table is for.
    """
    last = seq_from if seq_to is None else seq_to
    await session.execute(text(f"ALTER TABLE audit_logs DISABLE TRIGGER {trigger}"))
    # The link table has its own append-only trigger (trg_event_links_immutable), so a tamper that
    # takes the link has to get past that one too. Two guards on the row and one foreign key on the
    # link: this is the whole reason the sloppy tamper is refused.
    await session.execute(text("ALTER TABLE audit_event_links DISABLE TRIGGER USER"))
    try:
        await session.execute(
            text(
                "DELETE FROM audit_event_links WHERE audit_id IN ("
                "  SELECT id FROM audit_logs WHERE chain_seq BETWEEN :a AND :b)"
            ),
            {"a": seq_from, "b": last},
        )
        await session.execute(
            text("DELETE FROM audit_logs WHERE chain_seq BETWEEN :a AND :b"),
            {"a": seq_from, "b": last},
        )
    finally:
        await session.execute(text("ALTER TABLE audit_event_links ENABLE TRIGGER USER"))
        await session.execute(text(f"ALTER TABLE audit_logs ENABLE TRIGGER {trigger}"))


async def _delete_last_row(owner_session: AsyncSession) -> int:
    """Delete the newest ledger row the way an owner with the trigger off would."""
    seq, _ = await _head(owner_session)
    await _delete_audit_rows(owner_session, seq_from=seq)
    return seq


async def test_closing_the_drawer_seals_the_chain_head(
    owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    await _require_verifiable_chain(owner_session)
    drawer = await _drawer(owner_session, actor, branch)
    await _close(owner_session, actor, drawer)

    seal = await audit_service.session_seal(owner_session, drawer.id)
    assert seal is not None
    seq, row_hash = await _head(owner_session)
    # The seal is the head as it stood at close, and the ledger still reaches it.
    assert int(seal["chain_seq"]) <= seq
    sealed_row = (
        await owner_session.execute(
            text("SELECT row_hash FROM audit_logs WHERE chain_seq = :s").bindparams(
                s=seal["chain_seq"]
            )
        )
    ).scalar_one()
    assert sealed_row == seal["row_hash"]
    assert row_hash  # the chain has a head to seal at all


async def test_deleting_the_last_row_is_detected_by_the_seal_and_not_by_the_chain(
    owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The acceptance case: the newest row at close time is the sealed row.

    Deleting it leaves a ledger that is one row shorter and perfectly consistent,
    so `audit_chain_verify()` reports nothing new. The seal is what notices.
    """
    await _require_verifiable_chain(owner_session)
    drawer = await _drawer(owner_session, actor, branch)
    await _close(owner_session, actor, drawer)
    sealed = await audit_service.session_seal(owner_session, drawer.id)
    assert sealed is not None
    seq, _ = await _head(owner_session)
    assert seq == int(sealed["chain_seq"])

    chain_before = (await audit_service.integrity(owner_session))["chain"]
    await _delete_last_row(owner_session)

    after = await audit_service.integrity(owner_session)
    assert after["chain"] == chain_before, "the chain alone cannot see a truncated tail"
    # THE FINDING MUST NAME THIS TEST'S SEAL. `assert after["anchors"]` was satisfied by any
    # damage at all - including another chunk's, on a database this suite shares - so it passed
    # whether or not the truncation above was noticed. Findings are judged by identity, the way
    # test_audit_hash_chain.py judges them.
    mine = [a for a in after["anchors"] if int(a["chain_seq"]) == int(sealed["chain_seq"])]
    assert mine, "a truncated tail must not look intact"
    assert "tail truncated" in mine[0]["problem"]
    assert after["intact"] is False
    await owner_session.rollback()


async def test_a_row_written_after_the_seal_is_covered_by_the_next_seal(
    owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The window the seal does not cover, pinned so nobody reads more into it.

    A seal is a statement about the ledger UP TO the sealed position. Rows written
    after it are protected once the next drawer closes; until then deleting them
    leaves a ledger that still satisfies every existing seal. That is why the seal
    is taken at every close rather than once a day.
    """
    await _require_verifiable_chain(owner_session)
    drawer = await _drawer(owner_session, actor, branch)
    await _close(owner_session, actor, drawer)
    sealed = await audit_service.session_seal(owner_session, drawer.id)
    assert sealed is not None
    await audit_service.record(
        owner_session, AuditAction.CASH_MOVEMENT_RECORDED, actor=actor, branch_id=branch.id
    )
    await owner_session.commit()

    await _delete_last_row(owner_session)
    after = await audit_service.integrity(owner_session)
    assert after["anchors"] == [], "the seal covers its own position, not later rows"
    await owner_session.rollback()


async def test_deleting_the_sealed_row_itself_is_detected(
    owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    await _require_verifiable_chain(owner_session)
    drawer = await _drawer(owner_session, actor, branch)
    await _close(owner_session, actor, drawer)
    sealed = await audit_service.session_seal(owner_session, drawer.id)
    assert sealed is not None

    # Truncate back to just before the sealed position - links too, or the key refuses it.
    await _delete_audit_rows(
        owner_session, seq_from=int(sealed["chain_seq"]), seq_to=10**9
    )

    problems = await audit_service.integrity(owner_session)
    mine = [a for a in problems["anchors"] if int(a["chain_seq"]) == int(sealed["chain_seq"])]
    assert mine, "the sealed row is gone and nothing said so"
    assert problems["intact"] is False
    await owner_session.rollback()


async def test_the_seal_table_is_append_only(
    owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    drawer = await _drawer(owner_session, actor, branch)
    await _close(owner_session, actor, drawer)

    with pytest.raises(Exception) as caught:
        await owner_session.execute(text("DELETE FROM audit_chain_anchors"))
        await owner_session.commit()
    assert "append-only" in str(caught.value)
    await owner_session.rollback()


async def test_a_fresh_drawer_close_with_no_anchor_yet_is_not_a_finding(
    owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A device that has never closed a drawer has nothing sealed — and that is
    not evidence of tampering."""
    report = await audit_service.integrity(owner_session)
    # No seal, no truncation finding. A SHARED DATABASE MAY ALREADY CARRY SEAL FINDINGS from
    # another chunk's damage, and those are a different question: this test's subject is a
    # device with nothing sealed, and a database that has seal findings is not one. Skipping
    # says so; asserting emptiness here would report the environment's history as this test's
    # verdict, and would pass on a clean database while proving nothing about the code.
    if report["anchors"]:
        pytest.skip(
            "this database already carries seal findings from another chunk's damage "
            f"({len(report['anchors'])} of them), so it cannot show that a ledger with no seal "
            "has none"
        )
    assert report["anchors"] == []


async def _move_head(owner_session: AsyncSession, actor: User) -> int:
    """Write one audit row so the head is ahead of the newest seal."""
    await audit_service.record(
        owner_session,
        AuditAction.USER_PROFILE_CHANGED,
        actor=actor,
        entity_type="user",
        entity_id=actor.id,
        metadata={"note": "cadence test"},
    )
    await owner_session.commit()
    return int((await audit_service.anchor_gap(owner_session))["head_seq"])


async def test_the_cadence_seal_covers_a_head_no_drawer_closed_on(
    owner_session: AsyncSession, actor: User
) -> None:
    """F-03b: the blind window before the first close, and after the last one.

    Seals used to be written only when a drawer closed. A device whose drawer is
    open all day, or a fresh device nobody has closed a shift on, had rows outside
    any seal — and a tail deleted there leaves a ledger that passes every check.
    The cadence seal covers the head without waiting for a business event.
    """
    await _require_verifiable_chain(owner_session)
    head = await _move_head(owner_session, actor)
    assert (await audit_service.anchor_gap(owner_session))["rows_unsealed"] >= 1

    sealed = await audit_service.anchor_if_due(owner_session, max_age_minutes=0)
    assert sealed is not None
    assert sealed["chain_seq"] == head

    gap = await audit_service.anchor_gap(owner_session)
    assert gap["sealed_seq"] == gap["head_seq"]
    assert gap["rows_unsealed"] == 0


async def test_the_cadence_seal_is_idempotent(owner_session: AsyncSession, actor: User) -> None:
    """Called on a schedule, it writes nothing when the head has not moved."""
    await _require_verifiable_chain(owner_session)
    await _move_head(owner_session, actor)
    assert await audit_service.anchor_if_due(owner_session, max_age_minutes=0) is not None
    assert await audit_service.anchor_if_due(owner_session, max_age_minutes=0) is None


class _RollBackDamageError(Exception):
    """Raised inside the savepoint so the damage never reaches the database."""


async def test_deleting_the_sealed_row_is_detected(
    owner_session: AsyncSession, actor: User
) -> None:
    """The seal is only useful if breaking it shows up in the integrity answer.

    The damage is done inside a savepoint and rolled back: the audit tables are
    append-only by design, so a test that really deleted a sealed row would leave
    every later test in this database reading a broken ledger.
    """
    await _require_verifiable_chain(owner_session)
    await _move_head(owner_session, actor)
    sealed = await audit_service.anchor_if_due(owner_session, max_age_minutes=0)
    assert sealed is not None

    report: dict[str, object] = {}
    try:
        async with owner_session.begin_nested():
            # What a device owner with the database password can do: disable the
            # append-only trigger, delete the sealed row, re-enable it.
            await _delete_audit_rows(
                owner_session,
                seq_from=int(sealed["chain_seq"]),
                trigger="trg_audit_immutable",
            )
            report = await audit_service.integrity(owner_session)
            raise _RollBackDamageError
    except _RollBackDamageError:
        pass

    assert report["intact"] is False
    # SCOPED TO THIS TEST'S SEAL. `any("tail truncated" ...)` over every finding would pass on
    # another chunk's damage without this test's deletion being noticed at all - a green that
    # proves nothing, which is worse than a red.
    problems = [
        row["problem"]
        for row in report["anchors"]  # type: ignore[index,union-attr]
        if int(row["chain_seq"]) == int(sealed["chain_seq"])
    ]
    assert any("tail truncated" in problem for problem in problems), (
        "no finding names this test's seal, so the deletion went unnoticed: "
        f"findings were {report['anchors']}"
    )


async def test_a_broken_chain_is_not_sealed(owner_session: AsyncSession, actor: User) -> None:
    """A seal says "this is what the ledger was". Over a broken chain that is a lie.

    The damage is done inside a savepoint, like the deletion test above: the point
    is what the sealing function does while the chain is broken, not to leave this
    database broken for every later test.
    """
    await _require_verifiable_chain(owner_session)
    await _move_head(owner_session, actor)
    assert await audit_service.anchor_if_due(owner_session, max_age_minutes=0) is not None

    await _move_head(owner_session, actor)  # the head moved again, so a seal is due
    sealed: list[object] = ["not run"]
    try:
        async with owner_session.begin_nested():
            await owner_session.execute(
                text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_immutable")
            )
            await owner_session.execute(
                text(
                    "UPDATE audit_logs SET row_hash = 'forged' "
                    "WHERE chain_seq = (SELECT MIN(chain_seq) FROM audit_logs)"
                )
            )
            await owner_session.execute(
                text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_immutable")
            )
            sealed = list(
                (
                    await owner_session.execute(
                        text("SELECT * FROM audit_chain_anchor_if_due('cadence', 0, 1)")
                    )
                ).all()
            )
            raise _RollBackDamageError
    except _RollBackDamageError:
        pass

    assert sealed == [], "the seal function vouched for a chain that does not verify"


async def test_a_broken_chain_is_not_re_verified_on_every_tick(
    owner_session: AsyncSession, actor: User
) -> None:
    """The refusal stands; only the re-check is throttled.

    A broken chain used to be re-walked by every cadence tick, which turns an
    incident into a verification storm on the device that is already in trouble. The
    backoff is a row, not a variable, so a restart does not reset it.
    """
    await _require_verifiable_chain(owner_session)
    await _move_head(owner_session, actor)
    assert await audit_service.anchor_if_due(owner_session, max_age_minutes=0) is not None
    await _move_head(owner_session, actor)  # due again

    try:
        async with owner_session.begin_nested():
            original = (
                await owner_session.execute(
                    text(
                        "SELECT row_hash FROM audit_logs "
                        "WHERE chain_seq = (SELECT MIN(chain_seq) FROM audit_logs)"
                    )
                )
            ).scalar_one()
            await owner_session.execute(
                text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_immutable")
            )
            await owner_session.execute(
                text(
                    "UPDATE audit_logs SET row_hash = 'forged' "
                    "WHERE chain_seq = (SELECT MIN(chain_seq) FROM audit_logs)"
                )
            )
            await owner_session.execute(
                text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_immutable")
            )

            first = list(
                (
                    await owner_session.execute(
                        text("SELECT * FROM audit_chain_anchor_if_due('cadence', 0, 1)")
                    )
                ).all()
            )
            refused_at = (
                await owner_session.execute(
                    text("SELECT last_refusal_at FROM audit_chain_anchor_state")
                )
            ).scalar_one()

            second = list(
                (
                    await owner_session.execute(
                        text("SELECT * FROM audit_chain_anchor_if_due('cadence', 0, 1)")
                    )
                ).all()
            )
            refused_again = (
                await owner_session.execute(
                    text("SELECT last_refusal_at FROM audit_chain_anchor_state")
                )
            ).scalar_one()

            # Repair the row and move the refusal past the backoff: the first check
            # that finds the chain clean seals on that same tick, with no second wait.
            await owner_session.execute(
                text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_immutable")
            )
            await owner_session.execute(
                text(
                    "UPDATE audit_logs SET row_hash = :h "
                    "WHERE chain_seq = (SELECT MIN(chain_seq) FROM audit_logs)"
                ),
                {"h": original},
            )
            await owner_session.execute(
                text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_immutable")
            )
            await owner_session.execute(
                text(
                    "UPDATE audit_chain_anchor_state "
                    "SET last_refusal_at = NOW() - INTERVAL '30 minutes'"
                )
            )
            third = list(
                (
                    await owner_session.execute(
                        text("SELECT * FROM audit_chain_anchor_if_due('cadence', 0, 1)")
                    )
                ).all()
            )
            cleared = (
                await owner_session.execute(
                    text("SELECT last_refusal_at FROM audit_chain_anchor_state")
                )
            ).scalar_one()
            raise _RollBackDamageError
    except _RollBackDamageError:
        pass

    assert first == [], "a broken chain is still refused"
    assert second == []
    assert refused_at is not None
    assert refused_again == refused_at, "inside the backoff the ledger is not re-walked"
    assert third != [], "a repaired chain seals on the same tick"
    assert cleared is None, "and the refusal state is cleared with it"


async def test_the_unsealed_window_is_reported_not_hidden(
    owner_session: AsyncSession, actor: User
) -> None:
    """Rows written after the newest seal are where a deletion would hide.

    They cannot be sealed before they exist, so the honest thing is to say how
    much of the ledger sits outside a seal — instead of letting "intact: true"
    imply it covers everything.
    """
    await _require_verifiable_chain(owner_session)
    await _move_head(owner_session, actor)
    await audit_service.anchor_if_due(owner_session, max_age_minutes=0)
    head_before = int((await audit_service.anchor_gap(owner_session))["head_seq"])
    unsealed_before = int((await audit_service.anchor_gap(owner_session))["rows_unsealed"])

    await _move_head(owner_session, actor)

    gap = await audit_service.anchor_gap(owner_session)
    assert gap["head_seq"] == head_before + 1
    assert gap["rows_unsealed"] == 1
    # Nothing was broken — the tail is simply not covered yet, which is what
    # `gap` exists to say.
    # `intact` is not asserted here: another test in this file deliberately
    # truncates a sealed row, and this database is append-only, so that damage
    # outlives it. What this test owns is the gap report.
    report = await audit_service.integrity(owner_session)
    # A DELTA, NOT A WHOLE-LEDGER COUNT. `rows_unsealed` counts every row newer than the newest
    # seal, so on a database this suite shares it counts other chunks' rows too: asserting it
    # equals 1 is a claim about the database's size that no test in a shared suite can make.
    # What this test owns is that its one new row widened the window by exactly one.
    assert report["gap"]["rows_unsealed"] == unsealed_before + 1

    sealed = await audit_service.anchor_if_due(owner_session, max_age_minutes=0)
    assert sealed is not None and sealed["chain_seq"] == head_before + 1
    assert (await audit_service.anchor_gap(owner_session))["rows_unsealed"] == 0


async def test_a_direct_delete_of_a_linked_audit_row_is_refused(
    owner_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The link table is a second lock on the ledger, and nothing tested it until a tamper hit it.

    With the append-only trigger off - the strongest thing a device owner can do short of dropping
    the constraint - a delete that would orphan an audit_event_links row is still refused by the
    foreign key. The seal is the detector of last resort; this is a lock in front of it, and the
    difference matters: a row that cannot disappear is a row the seal never has to notice.

    This behaviour arrived with 20261223000300 and was only ever observed by accident, when five
    tests that delete a row went red because the key refused them. A guard that exists by accident
    is one nobody knows they have.
    """
    await _require_verifiable_chain(owner_session)
    drawer = await _drawer(owner_session, actor, branch)
    await _close(owner_session, actor, drawer)
    seq, _ = await _head(owner_session)
    await owner_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
    try:
        with pytest.raises(IntegrityError):
            await owner_session.execute(
                text("DELETE FROM audit_logs WHERE chain_seq = :s"), {"s": seq}
            )
    finally:
        # The statement aborted the transaction; rolling back also puts the trigger back.
        await owner_session.rollback()
