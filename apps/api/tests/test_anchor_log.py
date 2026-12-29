"""F-03c — the seal is also written outside the database.

The anchor rows are append-only by trigger, but an attacker with the database
password owns the database: drop the trigger, cut the tail, delete the anchor row
that would have caught it. The log file on disk is the second opinion — and the
acceptance here is exactly the attack: cut the tail, re-seal, and the check must
still say the ledger is not intact because of what the file remembers.
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.models import User
from pharmaos_api.services import anchor_log_service, audit_service


@pytest.fixture
def anchor_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the log at a temp directory: tests must never touch the device log."""
    monkeypatch.setenv("PHARMAOS_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    from sqlalchemy import select

    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _move_head(db_session: AsyncSession, actor: User) -> int:
    await audit_service.record(
        db_session,
        AuditAction.USER_PROFILE_CHANGED,
        actor=actor,
        entity_type="user",
        entity_id=actor.id,
        metadata={"note": "anchor log test"},
    )
    await db_session.commit()
    return int((await audit_service.anchor_gap(db_session))["head_seq"])


async def test_a_seal_is_written_to_the_file_with_its_own_hash_chain(
    db_session: AsyncSession, actor: User, anchor_dir: Path
) -> None:
    await _move_head(db_session, actor)
    sealed = await audit_service.anchor_if_due(db_session, max_age_minutes=0)
    assert sealed is not None

    path = anchor_log_service.log_path(anchor_dir)
    assert path.exists()
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert lines[-1]["chain_seq"] == sealed["chain_seq"]
    assert lines[-1]["row_hash"] == sealed["row_hash"]
    assert lines[-1]["prev_hash"]
    assert anchor_log_service.verify(anchor_dir) == []


async def test_the_file_catches_a_tail_cut_and_re_seal(
    db_session: AsyncSession, owner_session: AsyncSession, actor: User, anchor_dir: Path
) -> None:
    """The acceptance case: the database is made to look shorter and healthy.

    The attack runs on the OWNER connection (2026-12-21): it disables the
    append-only triggers and deletes audit rows, which is exactly what the
    serving role may not do - the attacker the file is defending against is
    someone who owns the database. The seal and the product's own writes stay on
    db_session (app_user); the rows are read back on the same owner connection
    the attack ran in, because they are not committed.

    Everything inside the database agrees afterwards — the trigger was disabled
    for the delete, a fresh seal covers the new head, and the chain verifies. The
    file is the only thing that still knows the ledger used to be longer.
    """
    await _move_head(db_session, actor)
    first = await audit_service.anchor_if_due(db_session, max_age_minutes=0)
    assert first is not None
    sealed_seq = int(str(first["chain_seq"]))

    # The attack, inside a savepoint so the shared database is not damaged.
    class _RollBackError(Exception):
        pass

    problems: list[str] = []
    try:
        async with owner_session.begin_nested():
            await owner_session.execute(
                text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_immutable")
            )
            # The links go first. audit_event_links references audit_logs (20261223000300), so a
            # tail cut on the ledger alone is refused by the foreign key before the immutable
            # trigger is ever reached - and an attacker with the database would hit the same wall.
            # The simulation has to be an attack that can actually run, or it proves nothing about
            # what the file notices afterwards.
            # audit_event_links is append-only in its own right (20261223000300), so the attacker
            # has to take that trigger down as well - the same move the test already makes on the
            # ledger. Both locks off is what "an attacker with the database" means here.
            await owner_session.execute(
                text("ALTER TABLE audit_event_links DISABLE TRIGGER trg_event_links_immutable")
            )
            await owner_session.execute(
                text(
                    "DELETE FROM audit_event_links WHERE audit_id IN "
                    "(SELECT id FROM audit_logs WHERE chain_seq >= :s)"
                ),
                {"s": sealed_seq},
            )
            await owner_session.execute(
                text("DELETE FROM audit_logs WHERE chain_seq >= :s"), {"s": sealed_seq}
            )
            await owner_session.execute(
                text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_immutable")
            )
            await owner_session.execute(
                text("ALTER TABLE audit_event_links ENABLE TRIGGER trg_event_links_immutable")
            )
            await owner_session.execute(
                text("ALTER TABLE audit_chain_anchors DISABLE TRIGGER trg_audit_anchors_immutable")
            )
            await owner_session.execute(
                text("DELETE FROM audit_chain_anchors WHERE chain_seq >= :s"),
                {"s": sealed_seq},
            )
            await owner_session.execute(
                text("ALTER TABLE audit_chain_anchors ENABLE TRIGGER trg_audit_anchors_immutable")
            )
            # Re-seal what is left: the database now looks consistent.
            await owner_session.execute(
                text("SELECT audit_chain_anchor(NULL, NULL, 'cadence', NULL)")
            )
            rows = (
                await owner_session.execute(
                    text("SELECT chain_seq, row_hash FROM audit_chain_anchors")
                )
            ).all()
            problems = anchor_log_service.compare_with_database(
                [{"chain_seq": int(str(r[0])), "row_hash": str(r[1])} for r in rows],
                anchor_dir,
            )
            raise _RollBackError
    except _RollBackError:
        pass

    assert problems, "a tail cut and re-sealed must be contradicted by the log"
    assert any("anchor log outside the database" in p for p in problems), problems


async def test_a_missing_log_is_a_finding_not_a_pass(anchor_dir: Path) -> None:
    """Deleting the file must not read as 'nothing to compare, all good'."""
    problems = anchor_log_service.verify(anchor_dir)
    assert problems and "missing" in problems[0]


def test_editing_a_line_in_the_log_is_detected(anchor_dir: Path) -> None:
    anchor_log_service.append(chain_seq=10, row_hash="a" * 64, data_dir=anchor_dir)
    anchor_log_service.append(chain_seq=11, row_hash="b" * 64, data_dir=anchor_dir)

    path = anchor_log_service.log_path(anchor_dir)
    lines = path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["row_hash"] = "c" * 64
    lines[0] = json.dumps(tampered, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    problems = anchor_log_service.verify(anchor_dir)
    assert any("edited" in p or "does not follow" in p for p in problems), problems


def test_removing_a_line_from_the_log_breaks_its_chain(anchor_dir: Path) -> None:
    for seq in (20, 21, 22):
        anchor_log_service.append(chain_seq=seq, row_hash=str(seq) * 64, data_dir=anchor_dir)
    path = anchor_log_service.log_path(anchor_dir)
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")

    problems = anchor_log_service.verify(anchor_dir)
    assert any("does not follow" in p for p in problems), problems
