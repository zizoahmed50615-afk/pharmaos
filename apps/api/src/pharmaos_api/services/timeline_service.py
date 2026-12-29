"""Reading an operation back: the timeline of one person, or of one document.

The write side is `services/event_log.py`; this module is what a person uses. It answers the
question the employee phase is built on — "open this employee and read the whole chain" — and it
answers it for any linked entity, because a customer page, an invoice page and a debt page in the
later phases ask the same question with a different id.

WHAT AN ENTRY CARRIES, and why each field is there:

* `source` — which append-only record the entry came from. Today every entry is `audit`; the
  contract exists so a later source (the customer lane's document branches, a real events table)
  is one more branch of the same query rather than a second history with a second shape;
* `amount_direction` — whether the money came IN or went OUT, which is not the sign of `amount`:
  a sign is the ledger's convention and a screen that renders a collection from a negative sign
  prints a debt. `None` means the source did not say, and a screen must not infer it from the
  sign — the readers set it from what happened;
* `sequence` — THE ORDERING KEY, and it is not `at`. Two rows written in one transaction share
  `created_at` to the microsecond (NOW() is the transaction clock), so ordering a history by the
  timestamp alone hands the tie to a random UUID and a person's morning comes back shuffled. Every
  source must supply a sequence that is unique within it and increases with the order things
  happened; for the ledger that is `chain_seq`, assigned under an advisory lock when the row is
  inserted, so it is exactly the order the rows were written. The reader sorts by it and never
  by the clock;
* `subject_label` — the thing acted on in a person's words (an invoice number, a drug name, a
  username) instead of a UUID, so a screen does not have to resolve one to say what happened;
* `action` and `family` — what happened, and the group the audit screen already filters by;
* `at` — when, in the pharmacy's day (the window is half-open local days, the same convention the
  reports and audit routes use, so a timeline and the report it is checked against describe the
  same days);
* `role` — what the READ entity was to this event: actor, approver, or subject. This is the field
  that makes one query answer both "what did they do" and "what did they approve", which the
  specification keeps apart on purpose and a single `actor` column cannot;
* `approver` — who authorized it, when somebody did (metadata snapshot, written by event_log);
* `reason` — why, when the writer recorded one;
* `amount` + `currency_code` — money, and only as a figure when a currency can be named. A bare
  number on a money row is the defect this product has already paid for twice;
* `links` — everything else the operation touched, so a reader can walk from a sale to its
  customer and its tender rows without a second call.

ORDERING, FOR EVERY SOURCE. The contract's sort key is
`(at DESC, source ASC, sequence DESC, id DESC)` — the timestamp first because a history reads by
time, then the source name and the source's own sequence, then the row id. A source may NOT order
by `created_at` alone: two rows written in one transaction share it to the microsecond (NOW() is
the transaction clock), so a timestamp-only order hands the tie to a random UUID. This reader is
one source today, so `ORDER BY created_at DESC, chain_seq DESC` is the same key with the source
constant; a union reader applies the full key.

A timeline is a READ over the ledger. It never invents an entry: if an act was not audited, it is
not here, and the report says so rather than filling the gap with a plausible row.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.services.audit_query_service import _money, _reference, family_of

#: A page of one person's history. Deep enough to read a shift, bounded so a lifetime of sales
#: cannot be pulled in one request; the caller pages with `before`.
DEFAULT_LIMIT = 100
MAX_LIMIT = 500


#: The direction of the money on an event, where the action itself says it. A sign is the ledger's
#: convention (a refund is negative because the ledger is a sum); the direction is the fact a
#: person reads. Actions that move no money, and actions not listed here, stay None: the source
#: did not say, and the screen must not guess.
_MONEY_IN = ("invoice.created", "receivable.collected", "cash_drawer.pay_in", "store_credit.spent")
_MONEY_OUT = (
    "return.created",
    "exchange.created",
    "cash_drawer.pay_out",
    "expense.created",
    "purchase_order.received",
)


def _direction(action: str, amount: str | None, metadata: dict[str, Any]) -> str | None:
    stated = metadata.get("amount_direction")
    if isinstance(stated, str) and stated in ("in", "out"):
        return stated
    if amount is None:
        return None
    if action in _MONEY_IN:
        return "in"
    if action in _MONEY_OUT:
        return "out"
    return None


def _entry(
    row: Any, links: list[dict[str, object]], *, read_entity: tuple[str, uuid.UUID]
) -> dict[str, object]:
    metadata: dict[str, Any] = row.metadata if isinstance(row.metadata, dict) else {}
    amount, currency = _money(metadata)
    if amount is not None and currency is None:
        currency = row.branch_currency
    # The read entity's own relation to this event. A row can match on more than one link (an
    # employee who is both actor and approver is impossible in practice, but a subject link and
    # an actor link on the same person is not), so the strongest relation wins: actor, then
    # approver, then subject.
    relations = [
        link["relation"]
        for link in links
        if link["entity_type"] == read_entity[0] and str(link["entity_id"]) == str(read_entity[1])
    ]
    role = next(
        (name for name in ("actor", "approver", "subject") if name in relations),
        relations[0] if relations else "context",
    )
    reference = _reference(metadata)
    return {
        "source": "audit",
        "id": str(row.id),
        "chain_seq": int(row.chain_seq) if row.chain_seq is not None else None,
        # The source-neutral name for the same fact. A later source that is not the ledger
        # supplies its own; the reader sorts on this field, not on `at`.
        "sequence": int(row.chain_seq) if row.chain_seq is not None else None,
        "subject_label": reference,
        "at": row.created_at.isoformat() if row.created_at is not None else None,
        "action": row.action,
        "family": family_of(row.action),
        "role": role,
        "actor": {
            "id": str(row.actor_user_id) if row.actor_user_id is not None else None,
            "username": row.actor_username,
            "full_name": row.actor_full_name,
        },
        "approver": (
            {
                "id": metadata.get("approved_by"),
                "username": metadata.get("approved_by_username"),
            }
            if metadata.get("approved_by") or metadata.get("approved_by_username")
            else None
        ),
        "reason": metadata.get("reason"),
        "branch": {
            "id": str(row.branch_id) if row.branch_id is not None else None,
            "name": row.branch_name,
        },
        "entity": {
            "type": row.entity_type,
            "id": str(row.entity_id) if row.entity_id is not None else None,
            "reference": reference,
        },
        "amount": amount if currency else None,
        "currency_code": currency if amount is not None else None,
        "amount_direction": _direction(row.action, amount if currency else None, metadata),
        "links": links,
        "metadata": metadata,
        "ip_address": row.ip_address,
    }


def _window(
    date_from: dt.date | None, date_to: dt.date | None
) -> tuple[dt.datetime, dt.datetime] | None:
    """The half-open local-day window, or None when no window was asked for.

    Both bounds are built from dates the caller named (or the pharmacy's own day), never from a
    server clock reading: the same convention the audit and reports routes use.
    """
    if date_from is None and date_to is None:
        return None
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="date_from must be on or before date_to.",
        )
    start = date_from if date_from is not None else date_to
    end = date_to if date_to is not None else date_from
    if start is None or end is None:  # one of them is not None: _window's caller guarantees it
        return None
    return (
        dt.datetime.combine(start, dt.time.min),
        dt.datetime.combine(end + dt.timedelta(days=1), dt.time.min),
    )


async def for_entity(
    session: AsyncSession,
    entity_type: str,
    entity_id: uuid.UUID,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    actions: tuple[str, ...] | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, object]:
    """Everything the ledger says touched one record, newest first.

    One query for the page and one for the links on it, not one per entry: a timeline that costs a
    query per row is the N+1 the specification names, and it shows as a slow employee page on a
    pharmacy with two years of history.

    `allowed` is the caller's branches, and it filters the EVENT rather than the person: an entry
    carries the branch the act happened in, and a manager reading a colleague who works in two
    shops reads only the acts in their own. A row with NO branch is kept - an account-level act (a
    sign-in, a permission change) belongs to the person and not to a branch, and dropping it would
    answer "what happened to this record" with a history that has holes in it.
    """
    if limit < 1 or limit > MAX_LIMIT:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"limit must be between 1 and {MAX_LIMIT}.",
        )
    if offset < 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="offset must not be negative.")

    window = _window(date_from, date_to)
    # TWO CLAUSES, because they run in two places: the link filter inside the subquery that
    # decides WHICH events, the event filter on the outer read that decides WHICH of those are in
    # the window. Mixing them is how a query references an alias that is not in scope.
    link_where = ["l.entity_type = :entity_type", "l.entity_id = :entity_id"]
    event_where: list[str] = []
    params: dict[str, object] = {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "limit": limit,
        "offset": offset,
    }
    if window is not None:
        event_where.append("a.created_at >= :from_ts AND a.created_at < :to_ts")
        params["from_ts"] = window[0]
        params["to_ts"] = window[1]
    if actions:
        event_where.append("a.action = ANY(:actions)")
        params["actions"] = list(actions)
    if allowed is not None:
        event_where.append("(a.branch_id IS NULL OR a.branch_id = ANY(:allowed))")
        params["allowed"] = sorted(allowed)
    link_clause = " AND ".join(link_where)
    event_clause = (" AND " + " AND ".join(event_where)) if event_where else ""

    rows = (
        await session.execute(
            text(f"""
                SELECT a.id, a.chain_seq, a.created_at, a.action,
                       a.actor_user_id, a.actor_username, u.full_name AS actor_full_name,
                       a.branch_id, b.name AS branch_name, b.currency_code AS branch_currency,
                       a.entity_type, a.entity_id, host(a.ip_address) AS ip_address, a.metadata
                  FROM audit_logs a
                  JOIN (
                        SELECT DISTINCT l.audit_id
                          FROM audit_event_links l
                         WHERE {link_clause}
                       ) m ON m.audit_id = a.id
                  LEFT JOIN users u ON u.id = a.actor_user_id
                  LEFT JOIN branches b ON b.id = a.branch_id
                 WHERE 1 = 1{event_clause}
                 ORDER BY a.chain_seq DESC
                 LIMIT :limit OFFSET :offset
                """),  # noqa: S608 - the clause is built from constants above
            params,
        )
    ).all()

    total = int(
        (
            await session.execute(
                text(f"""
                    SELECT count(*) FROM audit_logs a
                      JOIN (
                            SELECT DISTINCT l.audit_id
                              FROM audit_event_links l
                             WHERE {link_clause}
                           ) m ON m.audit_id = a.id
                     WHERE 1 = 1{event_clause}
                    """),  # noqa: S608
                params,
            )
        ).scalar_one()
    )

    ids = [row.id for row in rows]
    by_event: dict[uuid.UUID, list[dict[str, object]]] = {event_id: [] for event_id in ids}
    if ids:
        link_rows = (
            await session.execute(
                text(
                    "SELECT audit_id, entity_type, entity_id, relation FROM audit_event_links "
                    "WHERE audit_id = ANY(:ids) ORDER BY relation, entity_type"
                ),
                {"ids": ids},
            )
        ).all()
        for link_row in link_rows:
            by_event[link_row.audit_id].append(
                {
                    "entity_type": link_row.entity_type,
                    "entity_id": str(link_row.entity_id),
                    "relation": link_row.relation,
                }
            )

    entries = [
        _entry(row, by_event.get(row.id, []), read_entity=(entity_type, entity_id)) for row in rows
    ]
    return {
        "entity": {"type": entity_type, "id": str(entity_id)},
        "window": (
            {
                "date_from": window[0].date().isoformat(),
                "date_to": (window[1] - dt.timedelta(days=1)).date().isoformat(),
            }
            if window is not None
            else None
        ),
        "entries": entries,
        "total": total,
        "next_offset": offset + len(entries) if offset + len(entries) < total else None,
    }


async def for_employee(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    actions: tuple[str, ...] | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    allowed: frozenset[uuid.UUID] | None = None,
) -> dict[str, object]:
    """One person's timeline: what they did, what they approved, and what was done to their record.

    All three are the same query. The `role` on each entry says which it was, because a manager
    reading "who changed this person's permissions" and "what did this person sell" is reading one
    history with two kinds of row, and splitting it into two screens is how the third kind — an
    approval — ends up in neither.
    """
    return await for_entity(
        session,
        "employee",
        user_id,
        date_from=date_from,
        date_to=date_to,
        actions=actions,
        limit=limit,
        offset=offset,
        allowed=allowed,
    )
