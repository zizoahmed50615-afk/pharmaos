"""Audit-log writer (CLAUDE.md append-only audit trail).

Two write patterns:

- record(session, ...): enqueues the audit row in the CALLER's transaction, so
  the audit entry and the audited state change commit or roll back together
  (correct for successful operations — invoice.created commits with the invoice).

- record_independent(...): writes the audit row in its OWN transaction/session,
  so it persists even if the surrounding operation fails. Use for failure and
  incident events that must be recorded regardless (ereceipt.failed,
  cash_session.discrepancy, sync.failed).

`metadata` must never contain sensitive data (passwords, national IDs, tokens);
it holds structured, non-sensitive context only.
"""

import uuid
from typing import Any, TypedDict

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AUDITED_OPERATIONS, AuditAction
from pharmaos_api.models import AuditLog
from pharmaos_api.models.user import User
from pharmaos_api.security import client_identity
from pharmaos_api.services import anchor_log_service


def _validate_action(action: str) -> None:
    if action not in AUDITED_OPERATIONS:
        # Programming error — an unregistered action code was used.
        raise ValueError(f"unknown audit action: {action!r}")


def _build_entry(
    *,
    action: str,
    actor: User | None,
    actor_username: str | None,
    branch_id: uuid.UUID | None,
    entity_type: str | None,
    entity_id: uuid.UUID | None,
    ip_address: str | None,
    metadata: dict[str, Any] | None,
) -> AuditLog:
    if ip_address is None:
        # A row written inside a request carries the real client address (the
        # till gateway's vouched address when there is one). Rows written from
        # background work have no request and stay NULL rather than claiming
        # 127.0.0.1.
        ip_address = client_identity.effective_address()
    return AuditLog(
        action=action,
        actor_user_id=actor.id if actor is not None else None,
        actor_username=actor.username if actor is not None else actor_username,
        branch_id=branch_id,
        entity_type=entity_type,
        entity_id=entity_id,
        ip_address=ip_address,
        metadata_=metadata or {},
    )


async def record(
    session: AsyncSession,
    action: str,
    *,
    actor: User | None = None,
    actor_username: str | None = None,
    branch_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> uuid.UUID:
    """Add an audit entry to the caller's transaction (does NOT commit).

    Returns the entry's id, which is the key a link is written against
    (services/event_log.py). The id is read back from the row the insert produced rather than
    invented here: `audit_logs.id` has a server default, so a caller that made one up would
    write links pointing at an event that does not exist.

    `actor_username` names the actor when there is no `User` to point at — the
    failed-login case, where the account may not exist at all. It never carries a
    password or a token, only the name that was tried.
    """
    _validate_action(action)
    entry = _build_entry(
        action=action,
        actor=actor,
        actor_username=actor_username,
        branch_id=branch_id,
        entity_type=entity_type,
        entity_id=entity_id,
        ip_address=ip_address,
        metadata=metadata,
    )
    session.add(entry)
    await session.flush()
    return entry.id


async def record_export(
    session: AsyncSession,
    *,
    actor: User | None,
    branch_id: uuid.UUID | None,
    metadata: dict[str, Any],
) -> uuid.UUID:
    """Record that the trail left the building, and return the entry's own id.

    The file is built on the screen, but the event is written HERE, by the chain service,
    because a row hand-built by a router into a hash-chained table is false evidence. The
    metadata is the whole of what the reader chose: the window, the filters, the sort and
    how many entries the file held - so the entry answers "what exactly did they take"
    without a second read of the file.
    """
    _validate_action(AuditAction.AUDIT_EXPORTED)
    entry = _build_entry(
        action=AuditAction.AUDIT_EXPORTED,
        actor=actor,
        actor_username=None,
        branch_id=branch_id,
        entity_type="audit_log",
        entity_id=None,
        ip_address=None,
        metadata=metadata,
    )
    # The id is generated here rather than left to the column's server default: the position
    # is read back by id straight after the flush, and an id the database assigned but the
    # object never received would make that read find nothing and report "no position" for a
    # row that exists.
    entry.id = uuid.uuid4()
    session.add(entry)
    await session.flush()
    # `chain_seq` is the table's own sequence, not a mapped column: it is read back from the
    # row the insert produced rather than guessed or assigned here, because the position in
    # the chain is the database's fact and a service that invents one is a chain that lies.
    # THE POSITION IS NOT KNOWN YET, AND THAT IS THE CHAIN'S DESIGN. `chain_seq`, `prev_hash`
    # and `row_hash` are assigned when the transaction commits, not when the row is inserted:
    # inside the transaction this row reads back with all three NULL, which a psql probe on
    # this database confirms. So the writer returns the entry's id and the caller finds the
    # position in the trail afterwards rather than inventing one here.
    return entry.id


async def record_independent(
    action: str,
    *,
    actor: User | None = None,
    actor_username: str | None = None,
    branch_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Write an audit entry in a fresh, independent transaction (persists on failure).

    THE LOCK TIMEOUT IS A SAFETY NET, NOT A FIX. The audit-chain trigger
    (20261212000500) takes `pg_advisory_xact_lock(hashtext('pharmaos.audit_chain'))`
    to assign a dense chain position, and a transaction-scoped lock is held until
    the transaction ends. Since a request now holds its transaction for its whole
    life, a request that has written an audit row holds that lock; this function
    opens a SECOND connection, so it cannot inherit the lock and waits for it. The
    wait is on the request that is waiting for this call: a deadlock with no
    timeout, which is a pharmacy's till freezing on a failed login.

    Three seconds, because that is already far longer than the append takes (it is
    one INSERT under a lock held for microseconds when nothing else holds it), and
    short enough that a till reports a failure instead of hanging. When the
    structural fix lands - the chain position assigned by a DEFERRABLE constraint
    trigger at COMMIT, so the lock is held only for the commit - this timeout should
    stay as the backstop for whatever reaches the chain next.
    """
    _validate_action(action)
    from pharmaos_api.db import get_session_factory

    async with get_session_factory()() as session:
        # SET LOCAL: scoped to this session's transaction, which is this write only.
        await session.execute(text("SET LOCAL lock_timeout = '3s'"))
        session.add(
            _build_entry(
                action=action,
                actor=actor,
                actor_username=actor_username,
                branch_id=branch_id,
                entity_type=entity_type,
                entity_id=entity_id,
                ip_address=ip_address,
                metadata=metadata,
            )
        )
        await session.commit()


class ChainProblem(TypedDict):
    """One row whose link or hash does not hold."""

    chain_seq: int
    id: str
    problem: str


class AnchorProblem(TypedDict):
    """One seal the ledger no longer satisfies."""

    anchor_id: str
    chain_seq: int
    problem: str


class AnchorGap(TypedDict):
    """How much of the ledger sits beyond the newest seal."""

    sealed_seq: int | None
    head_seq: int
    rows_unsealed: int
    seal_age_minutes: int | None


class LedgerIntegrity(TypedDict):
    """The answer `integrity()` gives, typed so every caller gets it.

    Without this, `dict[str, object]` forces each caller to cast or to reach into a
    value the type system calls `object` - which is how the alert rule that reads this
    reached main with six mypy errors.
    """

    chain: list[ChainProblem]
    anchors: list[AnchorProblem]
    anchor_log: list[str]
    gap: AnchorGap
    intact: bool


async def integrity(session: AsyncSession) -> LedgerIntegrity:
    """F-03 — is the ledger intact, and does it still reach what we sealed?

    Two different questions, deliberately kept apart in the answer:

    * `chain` — every row whose link or hash does not hold (`audit_chain_verify`).
      This cannot see the last rows being deleted: the remainder is consistent.
    * `anchors` — every seal the ledger no longer satisfies
      (`audit_chain_anchor_check`). This is what catches a truncated tail: the
      head is behind a position that was sealed and printed on a Z report.

    Empty in both lists is the healthy state.
    """
    chain: list[ChainProblem] = [
        {"chain_seq": int(row[0]), "id": str(row[1]), "problem": str(row[2])}
        for row in (await session.execute(text("SELECT * FROM audit_chain_verify()"))).all()
    ]
    anchors: list[AnchorProblem] = [
        {"anchor_id": str(row[0]), "chain_seq": int(row[1]), "problem": str(row[2])}
        for row in (await session.execute(text("SELECT * FROM audit_chain_anchor_check()"))).all()
    ]
    gap = await anchor_gap(session)
    # F-03c: the anchor log outside the database, checked against the rows.
    anchor_log_problems = anchor_log_service.verify()
    anchor_rows = (
        await session.execute(
            text("SELECT chain_seq, row_hash FROM audit_chain_anchors ORDER BY chain_seq")
        )
    ).all()
    anchor_log_problems += anchor_log_service.compare_with_database(
        [{"chain_seq": int(r[0]), "row_hash": str(r[1])} for r in anchor_rows]
    )
    return {
        "chain": chain,
        "anchors": anchors,
        "anchor_log": anchor_log_problems,
        # F-03b: how much of the ledger is newer than the newest seal. Not a
        # verdict — an unsealed tail is normal between two cadence seals — but it
        # is the region a tail deletion would go unnoticed in, so it is reported
        # rather than left implicit.
        "gap": gap,
        "intact": not chain and not anchors and not anchor_log_problems,
    }


async def anchor_if_due(
    session: AsyncSession, *, max_age_minutes: int = 60, max_rows: int = 200
) -> dict[str, object] | None:
    """F-03b: seal the chain head when the clock or the row count says so.

    Idempotent: writes nothing when the head has not moved since the newest seal.
    The scheduler calls it on a cadence, which bounds how much of the ledger sits
    outside a seal — the window before the first drawer close and after the last
    one used to have no seal at all.

    `max_age_minutes` and `max_rows` are the two limits: whichever is reached
    first seals the head. Tests drive them to zero/one to exercise the path
    without waiting for the clock.
    """
    row = (
        await session.execute(
            text("SELECT * FROM audit_chain_anchor_if_due('cadence', :age, :rows)"),
            {"age": max_age_minutes, "rows": max_rows},
        )
    ).first()
    await session.commit()
    if row is None:
        return None
    seal = {"chain_seq": int(row[0]), "row_hash": str(row[1])}
    # F-03c: the same seal goes to a file outside the database, after the row is
    # durable. A database-only attacker can delete both the tail and the anchor
    # row that would catch it; the file still remembers the ledger was longer.
    anchor_log_service.append(chain_seq=int(str(seal["chain_seq"])), row_hash=str(seal["row_hash"]))
    return seal


async def anchor_gap(session: AsyncSession) -> AnchorGap:
    row = (await session.execute(text("SELECT * FROM audit_chain_anchor_gap()"))).one()
    return {
        "sealed_seq": int(row[0]) if row[0] is not None else None,
        "head_seq": int(row[1]),
        "rows_unsealed": int(row[2]),
        "seal_age_minutes": int(row[3]) if row[3] is not None else None,
    }


async def session_seal(
    session: AsyncSession, cash_session_id: uuid.UUID
) -> dict[str, object] | None:
    """The seal written when this drawer closed — the line the Z report prints."""
    row = (
        await session.execute(
            text(
                "SELECT chain_seq, row_hash, created_at FROM audit_chain_anchors "
                "WHERE cash_session_id = :s ORDER BY chain_seq DESC LIMIT 1"
            ).bindparams(s=cash_session_id)
        )
    ).first()
    if row is None:
        return None
    return {
        "chain_seq": int(row[0]),
        "row_hash": row[1],
        "sealed_at": row[2].isoformat(),
    }
