"""One operation, written once, linked to everything it touched.

This is the writing half of the event foundation (migration 20261223000300). It does not add a
second ledger: `audit_service.record` still writes the row, the chain still hashes it, the audit
screen still reads it. What this module adds is the LINK — the fact that one event concerns an
employee, a customer, an invoice, its tender rows and a batch at the same time.

WHY A CALLER USES THIS INSTEAD OF `audit_service.record` DIRECTLY. The ledger has always answered
"who did what, when, to which one thing". It could not answer "show me everything that happened to
this person, or to this invoice", which is the question the employee phase — and every phase after
it — is built on. A writer that records the event and forgets the links produces a ledger that is
correct and unreadable, so the two go together in one call.

WHAT IS STORED WHERE, and why:

* `why` — the reason — goes into `metadata['reason']`, which the chain hashes. A reason kept
  outside the hashed row could be edited without breaking anything.
* `who approved it` goes into `metadata['approved_by']` (id and username snapshot, so the record
  survives a rename) AND becomes an `approver` link, so the approver's own page shows what they
  authorized.
* `what it touched` becomes link rows, one per (entity, relation).

The writer never decides whether an operation is allowed. Authorization belongs to the caller (the
route's permission guard and the service's own rules); this module records what happened.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import User
from pharmaos_api.services import audit_service

#: The relations a link may carry. The same set the database CHECK enforces (20261223000300);
#: duplicated here so a programming error is a Python ValueError with a readable message rather
#: than a constraint violation at flush time.
RELATIONS = frozenset(
    {"subject", "actor", "approver", "counterparty", "source", "result", "context"}
)

_ENTITY_TYPE = re.compile(r"^[a-z][a-z0-9_]{1,49}$")


@dataclass(frozen=True)
class EventLink:
    """One record this operation touched, and what it was to the operation."""

    entity_type: str
    entity_id: uuid.UUID
    relation: str = "subject"

    def __post_init__(self) -> None:
        if self.relation not in RELATIONS:
            raise ValueError(f"unknown link relation: {self.relation!r}")
        if not _ENTITY_TYPE.match(self.entity_type):
            raise ValueError(f"entity_type must be a lowercase slug: {self.entity_type!r}")


def _dedupe(links: Iterable[EventLink]) -> list[EventLink]:
    seen: set[tuple[str, uuid.UUID, str]] = set()
    out: list[EventLink] = []
    for link in links:
        key = (link.entity_type, link.entity_id, link.relation)
        if key in seen:
            continue
        seen.add(key)
        out.append(link)
    return out


async def record(
    session: AsyncSession,
    action: str,
    *,
    actor: User | None = None,
    branch_id: uuid.UUID | None = None,
    entity: tuple[str, uuid.UUID] | None = None,
    links: Sequence[EventLink] = (),
    reason: str | None = None,
    approved_by: User | None = None,
    metadata: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> uuid.UUID:
    """Write the event and its links in the caller's transaction. Returns the event id.

    `entity` is shorthand for the subject link every event usually has; `links` carries the rest.
    The actor becomes an `employee`/`actor` link and the approver an `employee`/`approver` link,
    derived here as well as by the database trigger (20261223000300), which writes the subject and
    actor links for EVERY writer, including the dozens of call sites that still use
    `audit_service.record` directly. The duplication is deliberate and harmless (the insert is
    ON CONFLICT DO NOTHING): the trigger is the guarantee, and this is the readable statement of
    the same intent at the call site.
    """
    derived: list[EventLink] = []
    if entity is not None:
        derived.append(EventLink(entity_type=entity[0], entity_id=entity[1], relation="subject"))
    if actor is not None:
        derived.append(EventLink(entity_type="employee", entity_id=actor.id, relation="actor"))
    if approved_by is not None:
        derived.append(
            EventLink(entity_type="employee", entity_id=approved_by.id, relation="approver")
        )
    all_links = _dedupe([*derived, *links])

    payload: dict[str, Any] = dict(metadata or {})
    if reason is not None:
        cleaned = reason.strip()
        if not cleaned:
            raise ValueError("reason must not be blank when it is given")
        payload["reason"] = cleaned
    if approved_by is not None:
        # The id AND the name: the ledger's own lesson (20260711000600) is that a snapshot keeps
        # the record meaningful after the account is renamed or removed.
        payload["approved_by"] = str(approved_by.id)
        payload["approved_by_username"] = approved_by.username

    entity_type = entity[0] if entity is not None else None
    entity_id = entity[1] if entity is not None else None

    audit_id = await audit_service.record(
        session,
        action,
        actor=actor,
        branch_id=branch_id,
        entity_type=entity_type,
        entity_id=entity_id,
        ip_address=ip_address,
        metadata=payload,
    )
    await link(session, audit_id, all_links)
    return audit_id


async def link(
    session: AsyncSession, audit_id: uuid.UUID, links: Iterable[EventLink]
) -> None:
    """Add links to an event already written. Idempotent: a repeated link is a no-op."""
    rows = [
        {
            "audit_id": audit_id,
            "entity_type": item.entity_type,
            "entity_id": item.entity_id,
            "relation": item.relation,
        }
        for item in _dedupe(links)
    ]
    if not rows:
        return
    await session.execute(
        text(
            "INSERT INTO audit_event_links (audit_id, entity_type, entity_id, relation) "
            "VALUES (:audit_id, :entity_type, :entity_id, :relation) "
            "ON CONFLICT DO NOTHING"
        ),
        rows,
    )
