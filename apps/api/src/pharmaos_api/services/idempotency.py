"""F-05 — one retry key per movement, answered from the document itself.

A sale has carried `idempotency_key` + `idempotency_fingerprint` since F-004: the
key is written on the invoice in the same transaction as the stock and the money,
so a retry finds the invoice it already created. Every other movement that posts
money or stock — a credit note, an exchange, a drawer movement, an expense, a debt
collection, a parked cart — had nothing of the kind, so a double-click or a retry
after a timeout did the work twice.

This module is that rule, in one place, so all of them answer identically:

* no key at all                     -> E-IDM-001 (400): refused, not guessed at
* same key, same request            -> the original row, no second effect
* same key, different request       -> 409: the key was used for something else
* two rows for one key              -> 409: support must look (the partial unique
  index in 20261212000700 makes this unreachable; the check is the tripwire)

The advisory lock serialises two concurrent retries of the same key, so the
second one reads the first one's row instead of racing it into the unique index.

Deliberately the same shape as `sales_service.create_sale` (same lock key, same
fingerprint encoding) rather than a second convention: a till that retries any
of these requests is doing the same thing it does when it retries a sale.

Two things about keys that were being rediscovered per route, so they are written
down here instead (ruling of 2026-12-16):

* WHERE THE KEY COMES FROM. The `idempotency_key` body field or the
  `Idempotency-Key` header, and the body wins when a client sends both. The header
  is the canonical form for new clients; the body stays accepted because the sale
  route is proved on it. `normalize_key` below is the only place that rule should
  be implemented - `routers/pos.py` still repeats it inline for the sale and should
  be switched over, which changes no behaviour (same 8..80 rule, same two errors).

* KEYS ARE NOT ONE SHARED NAMESPACE, and that is deliberate rather than an
  oversight. The key and its fingerprint live on the row they protect (invoice,
  parked_sale, return, exchange, cash movement, expense, customer-ledger entry),
  each with its own partial unique index on (branch, created_by, key). A park key
  and a sale key with the same string therefore do not collide - and equally
  cannot see each other, so one key reused across two kinds of movement produces
  both effects with neither flagged as a conflict. That is why the till gives park
  and sale their own key slots on the client; a single shared slot would silently
  allow both. The only thing shared is the advisory lock name, which serialises
  across types and is merely conservative.

  Which is the point to hold on to: THE KEY IDENTIFIES ONE ATTEMPT AT ONE
  DOCUMENT. Reusing it across document types buys nothing and hides nothing - it
  is not a transaction id, it is not a session id, and it will not stop a second
  kind of movement from happening under the same string.
"""

import hashlib
import json
import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode

KEY_MIN_LENGTH = 8
KEY_MAX_LENGTH = 80

_AMBIGUOUS = "Idempotency key is ambiguous; contact support before retrying."


def read_key(*, body_key: str | None, header_key: str | None) -> str | None:
    """The client's retry key from wherever it sent it, or None when it sent none.

    The single implementation of WHERE a key comes from, so no route repeats it:
    the body field wins over the header, because a screen that sends both is not
    ambiguous - the body is what describes the request.

    Whether a key is REQUIRED is the caller's decision, not this function's, and
    that is deliberate: a sale, a parked cart, a return, an exchange, a drawer
    movement, an expense and a debt collection refuse a request without one
    (`normalize_key`), while a goods-in receipt still accepts one because the
    desktop receive screen sends none today. Making requiredness a property of
    this helper would have turned every goods-in from the app into a 400 the day
    the header was plumbed through.
    """
    raw = body_key if body_key is not None else header_key
    key = raw.strip() if raw is not None else ""
    if not key:
        return None
    if not KEY_MIN_LENGTH <= len(key) <= KEY_MAX_LENGTH:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid Idempotency-Key.")
    return key


def normalize_key(*, body_key: str | None, header_key: str | None) -> str:
    """The client's retry key, validated once at the router boundary.

    Refuses a request that carries none: these are the movements where a retry
    after a lost response would otherwise post money or stock twice.
    """
    key = read_key(body_key=body_key, header_key=header_key)
    if key is None:
        raise ApiError(ErrorCode.IDEMPOTENCY_KEY_REQUIRED, 400)
    return key


def fingerprint(payload: Mapping[str, Any]) -> str:
    """Canonical digest of everything the client controls in this request.

    A retry with the same key but a different amount, invoice or line set is a
    conflict, not an invitation to return an unrelated document.
    """
    encoded = json.dumps(dict(payload), ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


async def lock(
    session: AsyncSession, *, branch_id: uuid.UUID, actor_id: uuid.UUID, key: str
) -> None:
    """One writer at a time per (branch, actor, key) until this transaction ends."""
    await lock_named(session, scope=f"idem:{branch_id}", actor_id=actor_id, key=key)


async def lock_named(session: AsyncSession, *, scope: str, actor_id: uuid.UUID, key: str) -> None:
    """The same lock under a scope the caller names.

    A movement without a branch (a loyalty adjustment is scoped to the customer) still needs one
    writer at a time per key, so the scope is a string rather than a column: `idem:<branch>` for
    everything that has a branch, and `idem:customer:<id>` for the ledger row that does not. The
    name is still shared across kinds of movement, which is merely conservative.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
        {"k": f"{scope}:{actor_id}:{key}"},
    )


async def replay(
    session: AsyncSession,
    model: Any,
    *,
    branch_id: uuid.UUID,
    actor_id: uuid.UUID,
    key: str,
    fingerprint_value: str,
    conflict_message: str,
    owner_id: uuid.UUID | None = None,
) -> Any | None:
    """The row this key already produced, or None when this is the first attempt.

    Call `lock` first: without it two concurrent retries can both see None.

    `owner_id` is the row's `created_by` when that is not the caller. A cash session is
    created by the cashier who opened it and closed by a manager, so the close's replay has
    to look under the drawer's owner rather than under the person pressing the button.
    """
    return await replay_where(
        session,
        model,
        where={"branch_id": branch_id},
        actor_id=actor_id,
        key=key,
        fingerprint_value=fingerprint_value,
        conflict_message=conflict_message,
        owner_id=owner_id,
    )


async def replay_where(
    session: AsyncSession,
    model: Any,
    *,
    where: Mapping[str, Any],
    actor_id: uuid.UUID,
    key: str,
    fingerprint_value: str,
    conflict_message: str,
    owner_id: uuid.UUID | None = None,
) -> Any | None:
    """`replay` for a movement whose key is scoped by a column other than branch.

    A loyalty adjustment belongs to a customer, not to a branch, so its key is looked up under
    (customer_id, created_by, key) - the same partial unique index shape, one column different.
    The empty `where` is refused rather than guessed at: an unscoped lookup would answer with
    another customer's row.
    """
    if not where:
        raise ValueError(
            "replay_where needs at least one scope column; an unscoped replay is a bug."
        )
    conditions = [
        model.created_by == (owner_id if owner_id is not None else actor_id),
        model.idempotency_key == key,
    ]
    conditions.extend(getattr(model, column) == value for column, value in where.items())
    rows = (
        (
            await session.execute(
                select(model).where(*conditions).order_by(model.created_at, model.id)
            )
        )
        .scalars()
        .all()
    )
    if len(rows) > 1:
        raise ApiError(ErrorCode.SYNC_CONFLICT, 409, message=_AMBIGUOUS)
    if not rows:
        return None
    existing = rows[0]
    if existing.idempotency_fingerprint != fingerprint_value:
        raise ApiError(ErrorCode.SYNC_CONFLICT, 409, message=conflict_message)
    return existing
