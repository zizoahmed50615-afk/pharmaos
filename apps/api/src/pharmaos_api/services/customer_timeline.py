"""The customer timeline: one read that answers "what happened with this person".

THE SHAPE IS THE SHARED TIMELINE'S SHAPE, NOT A SECOND ONE. `services/timeline_service.py`
(the employees lane's foundation, built on its own branch and not yet in this tree at the
commit this was written against) defines one event contract and one reader, `for_entity`.
Every field below is that contract, spelled the same way, so that when it lands this module
becomes ONE ENTRY in its `SOURCES` list and `for_customer` becomes `for_entity('customer',
customer_id)` with nothing else changed:

    id, chain_seq, at, action, family, role,
    actor {id, username, full_name}, approver {id, username},
    reason, entity {type, id, reference}, links [{entity_type, entity_id, relation}],
    amount, currency_code, branch {id, name}, ip_address, metadata

and the read answers {entity, window, entries, total, next_offset}.

WHAT IT CANNOT CARRY, named rather than worked around (these are the four things the customer
lane needs added to the shared contract, and they are additive fields, not a second shape):

1. `amount_direction` - "charge" or "relief", relative to the customer's account. The sign of
   the amount is the LEDGER's convention, not the reader's: a credit sale is +120 and a
   collection is -120, and a screen that renders either without knowing which way the money
   went prints a payment as a debt. Every money row here sets it, and it is null where the
   amount is not money on account (a loyalty movement has points, not currency).
2. `tiebreak` - a stable order for two events written by the same transaction. `chain_seq`
   exists only where the source sits on the audit chain; ledger rows, loyalty rows and store
   credit rows do not, and a sale and its ledger entry share a timestamp to the microsecond.
   Until the contract carries one, this module orders by (at, id) and says so.
3. `source` - the discriminator naming the table an entry came from (the lane is adding it).
   Without it, "invoice" and "invoice line" are both `entity.type` values a reader has to know.
4. `label` - a human-readable subject for a row that has no document ("دفعة نقدية على الحساب").
   The lane is adding it; until then a client renders `action`.

THE SOURCES ARE THE RECORDS THEMSELVES, NOT A NEW TABLE. Invoices, the receivables ledger, the
loyalty ledger, store credit, credit notes and the clinical record are all append-only or
effectively so, and each already records who, when and (where it applies) why. Reading them is
reading the truth; a new events table written beside them would be a second history that drifts
from the first, and the audit ledger already exists for the deliberate acts that have no
document of their own (an edit, a merge, an identifier reveal).

WHAT IS DELIBERATELY ABSENT. Prescriptions are not on this timeline: they are health records
with their own screen and their own permission, and folding a prescription's contents into a
list that a branch manager reads would widen who sees a diagnosis. The clinical record appears
as the FACT that an allergy was recorded, never as a line the timeline invents.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.money import to_piastre

#: The most entries one page of a timeline returns. The page is read at a counter, and a
#: customer with ten years of history must not turn one request into a megabyte.
MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 50

#: How the seven sources are unioned into one ordered list. Every branch projects the same
#: columns in the same order, because a UNION that relies on position and is written twice
#: drifts the first time somebody adds a field to one of them.
_UNION = """
WITH events AS (
    -- 1. THE SALE. The customer is the counterparty; the cashier is the actor.
    SELECT 'invoice:' || i.id::text AS id,
           i.created_at AS at,
           'invoice.created'::text AS action,
           'sales'::text AS family,
           'counterparty'::text AS role,
           i.created_by AS actor_id,
           NULL::uuid AS approver_id,
           NULL::text AS reason,
           'invoice'::text AS entity_type,
           i.id AS entity_id,
           i.invoice_number::text AS entity_reference,
           i.total AS amount,
           i.currency_code::text AS currency_code,
           'charge'::text AS amount_direction,
           i.branch_id AS branch_id,
           jsonb_build_object('status', i.status, 'payment_method', i.payment_method) AS metadata,
           i.id AS tiebreak
      FROM invoices i
     WHERE i.customer_id = :cid AND i.is_deleted = FALSE{branch_invoice}

    UNION ALL
    -- 2. THE RECEIVABLES LEDGER. One row per movement on the account, signed, with the
    -- document it names. `credit_sale` is the debt a sale created; `collection` is money
    -- taken; `return_relief` is a credit note cancelling debt; `collection_reversal` undoes
    -- a collection; `opening_balance` is the position the pharmacy started with; and
    -- `merge_transfer` is a balance moving between two accounts.
    SELECT 'ledger:' || e.id::text,
           e.created_at,
           CASE e.entry_type
               WHEN 'credit_sale' THEN 'receivable.credit_sale'
               WHEN 'collection' THEN 'receivable.collected'
               WHEN 'collection_reversal' THEN 'receivable.collection_reversed'
               WHEN 'return_relief' THEN 'receivable.return_relief'
               WHEN 'opening_balance' THEN 'receivable.opening_balance'
               WHEN 'merge_transfer' THEN 'customer.balance_transferred'
               ELSE 'receivable.' || e.entry_type
           END,
           'money'::text,
           'subject'::text,
           e.created_by,
           NULL::uuid,
           e.note,
           'customer_ledger_entry'::text,
           e.id,
           NULL::text,
           e.amount,
           -- THE BRANCH CARRIES THE CURRENCY, not the customer: an account has no currency
           -- of its own, and a subselect on a column that does not exist is a read that
           -- fails at the first row rather than at review.
           (SELECT b.currency_code FROM branches b WHERE b.id = e.branch_id),
           CASE WHEN e.amount >= 0 THEN 'charge' ELSE 'relief' END,
           e.branch_id,
           jsonb_build_object('entry_type', e.entry_type, 'method', e.method,
                              'business_day', e.business_day,
                              'invoice_id', e.invoice_id, 'return_id', e.return_id),
           e.id
      FROM customer_ledger_entries e
     WHERE e.customer_id = :cid AND e.is_deleted = FALSE{branch_ledger}

    UNION ALL
    -- 3. THE CREDIT NOTE. Reached either directly (returns.customer_id) or through the
    -- invoice it credits, in two indexed halves rather than one OR - the same shape the
    -- profile uses, for the same measured reason.
    SELECT 'return:' || r.id::text,
           r.created_at,
           'return.created'::text,
           'money'::text,
           'counterparty'::text,
           r.created_by,
           NULL::uuid,
           r.reason,
           'return'::text,
           r.id,
           r.return_number::text,
           r.total,
           r.currency_code::text,
           'relief'::text,
           r.branch_id,
           jsonb_build_object('refund_method', r.refund_method,
                              'invoice_id', r.original_invoice_id),
           r.id
      FROM returns r
     WHERE r.is_deleted = FALSE
       AND (r.customer_id = :cid{branch_return_direct}
            OR r.original_invoice_id IN (
                SELECT i2.id FROM invoices i2
                 WHERE i2.customer_id = :cid AND i2.is_deleted = FALSE{branch_return_via}))

    UNION ALL
    -- 4. LOYALTY. Points are not money, so `amount` is null and the movement is in metadata;
    -- a client that printed 12 points as 12 pounds would be inventing a currency.
    SELECT 'loyalty:' || l.id::text,
           l.created_at,
           CASE l.txn_type
               WHEN 'earn' THEN 'loyalty.earned'
               WHEN 'redeem' THEN 'loyalty.redeemed'
               ELSE 'loyalty.adjusted'
           END,
           'people'::text,
           'subject'::text,
           l.created_by,
           NULL::uuid,
           l.reason,
           'loyalty_transaction'::text,
           l.id,
           NULL::text,
           NULL::numeric,
           NULL::text,
           NULL::text,
           NULL::uuid,
           jsonb_build_object('points_delta', l.points_delta, 'txn_type', l.txn_type,
                              'reference_type', l.reference_type,
                              'reference_id', l.reference_id),
           l.id
      FROM loyalty_transactions l
     WHERE l.customer_id = :cid AND l.is_deleted = FALSE

    UNION ALL
    -- 5. STORE CREDIT. Money the pharmacy holds for the customer: issued by a return,
    -- spent at the till. The direction is the opposite of the receivables ledger - issuing
    -- credit is money the shop owes them - so it is named here rather than left to the sign.
    SELECT 'store_credit:' || s.id::text,
           s.created_at,
           CASE s.entry_type
               WHEN 'issue' THEN 'store_credit.issued'
               ELSE 'store_credit.spent'
           END,
           'money'::text,
           'subject'::text,
           s.created_by,
           NULL::uuid,
           NULL::text,
           'customer_store_credit_entry'::text,
           s.id,
           NULL::text,
           s.amount,
           (SELECT b.currency_code FROM branches b WHERE b.id = s.branch_id),
           CASE WHEN s.amount >= 0 THEN 'relief' ELSE 'charge' END,
           s.branch_id,
           jsonb_build_object('entry_type', s.entry_type, 'invoice_id', s.invoice_id,
                              'return_id', s.return_id),
           s.id
      FROM customer_store_credit_entries s
     WHERE s.customer_id = :cid AND s.is_deleted = FALSE

    UNION ALL
    -- 6. THE CLINICAL RECORD. The FACT that an allergy or a condition was recorded, by whom
    -- and when - the flag row itself is deleted on erasure, so this is the only surviving
    -- trace, and the label is health data that a reader with customers.history.view may see.
    SELECT 'clinical:' || f.id::text,
           f.created_at,
           'customer.clinical_flag_added'::text,
           'people'::text,
           'subject'::text,
           f.created_by,
           NULL::uuid,
           f.note,
           'customer_clinical_flag'::text,
           f.id,
           NULL::text,
           NULL::numeric,
           NULL::text,
           NULL::text,
           f.branch_id,
           jsonb_build_object('kind', f.kind, 'label', f.label, 'severity', f.severity),
           f.id
      FROM customer_clinical_flags f
     WHERE f.customer_id = :cid AND f.is_deleted = FALSE

    UNION ALL
    -- 7. THE AUDIT LEDGER, for the acts that have no document of their own: the record was
    -- created, edited, merged, revealed or erased. `metadata` names the FIELDS that changed
    -- and never their values - a phone number in a timeline is the PII the erasure removes.
    SELECT 'audit:' || a.id::text,
           a.created_at,
           a.action,
           'people'::text,
           'subject'::text,
           a.actor_user_id,
           NULL::uuid,
           NULL::text,
           'customer'::text,
           a.entity_id,
           NULL::text,
           NULL::numeric,
           NULL::text,
           NULL::text,
           a.branch_id,
           a.metadata,
           a.id
      FROM audit_logs a
     WHERE a.entity_type = 'customer' AND a.entity_id = :cid
       -- ONLY THE ACTS THAT HAVE NO DOCUMENT OF THEIR OWN. A collection is audited against the
       -- customer as well as written to the ledger, so an unfiltered audit branch printed every
       -- collection twice - once as money and once as a log line - and a timeline that repeats
       -- itself is a timeline a reader stops trusting. The `customer.*` family is exactly the
       -- set with no row anywhere else: created, updated, deleted, merged, branches changed,
       -- identifiers revealed, clinical flag added or removed.
       AND a.action LIKE 'customer.%'
)
"""


def _scope(
    branch_column: str, allowed_branch_ids: Collection[uuid.UUID] | None
) -> tuple[str, dict[str, Any]]:
    """A branch filter fragment and its bound values, for one source."""
    if allowed_branch_ids is None:
        return "", {}
    ids = [str(b) for b in allowed_branch_ids]
    if not ids:
        return " AND FALSE", {}
    return f" AND {branch_column} = ANY(CAST(:scope_branches AS uuid[]))", {
        "scope_branches": ids
    }


def _entry(
    row: Any,
    actors: dict[uuid.UUID, dict[str, Any]],
    branches: dict[uuid.UUID, str],
) -> dict[str, object]:
    """THE ONLY PLACE AN EVENT IS BUILT. One row in, one contract entry out.

    Kept as one function for the same reason the shared reader has one: two constructors
    produce two shapes, and the second one is always the one that misses a field.
    """
    actor = actors.get(row["actor_id"]) if row["actor_id"] else None
    links: list[dict[str, str]] = []
    metadata = dict(row["metadata"] or {})
    for relation, entity_type in (("invoice", "invoice"), ("return", "return")):
        linked = metadata.get(f"{relation}_id")
        if linked is not None:
            links.append(
                {
                    "entity_type": entity_type,
                    "entity_id": str(linked),
                    "relation": "settles" if relation == "invoice" else "credits",
                }
            )
    amount = row["amount"]
    return {
        "id": row["id"],
        "chain_seq": None,
        "at": row["at"].isoformat(),
        "action": row["action"],
        "family": row["family"],
        "role": row["role"],
        "actor": (
            {"id": str(actor["id"]), "username": actor["username"], "full_name": actor["full_name"]}
            if actor
            else None
        ),
        "approver": None,
        "reason": row["reason"],
        "entity": {
            "type": row["entity_type"],
            "id": str(row["entity_id"]) if row["entity_id"] else None,
            "reference": row["entity_reference"],
        },
        "links": links,
        "amount": str(to_piastre(Decimal(amount))) if amount is not None else None,
        "currency_code": row["currency_code"],
        "amount_direction": row["amount_direction"],
        "branch": (
            {"id": str(row["branch_id"]), "name": branches.get(row["branch_id"])}
            if row["branch_id"] is not None
            else None
        ),
        "ip_address": None,
        "metadata": metadata,
        "tiebreak": str(row["tiebreak"]),
    }


async def for_customer(
    session: AsyncSession,
    customer_id: uuid.UUID,
    *,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
    since: dt.date | None = None,
    until: dt.date | None = None,
    actions: Collection[str] | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
) -> dict[str, object]:
    """One customer's history, newest first, in the shared contract's shape.

    `total` is the number of entries the filters match, not the page: a screen that pages a
    history needs the denominator or it cannot say "3 of 47".
    """
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    fragments = {
        "branch_invoice": _scope("i.branch_id", allowed_branch_ids),
        "branch_ledger": _scope("e.branch_id", allowed_branch_ids),
        "branch_return_direct": _scope("r.branch_id", allowed_branch_ids),
        "branch_return_via": _scope("i2.branch_id", allowed_branch_ids),
    }
    sql = _UNION.format(**{name: fragment for name, (fragment, _) in fragments.items()})
    params: dict[str, Any] = {"cid": str(customer_id)}
    for _, values in fragments.values():
        params.update(values)
    where: list[str] = []
    if since is not None:
        where.append("at >= CAST(:since AS date)")
        params["since"] = since
    if until is not None:
        # `until` is inclusive of the day it names: a reader who asks for "up to today" means
        # today's visits too, and a bare `at <= date` would drop all of them.
        where.append("at < CAST(:until AS date) + INTERVAL '1 day'")
        params["until"] = until
    if actions:
        where.append("action = ANY(CAST(:actions AS text[]))")
        params["actions"] = sorted(actions)
    sql += "SELECT *, count(*) OVER () AS total FROM events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY at DESC, tiebreak DESC LIMIT :lim OFFSET :off"
    params.update({"lim": capped, "off": max(offset, 0)})

    rows = (await session.execute(text(sql), params)).mappings().all()

    actor_ids = {row["actor_id"] for row in rows if row["actor_id"] is not None}
    actors: dict[uuid.UUID, dict[str, Any]] = {}
    if actor_ids:
        for actor in (
            await session.execute(
                text(
                    "SELECT id, username, full_name FROM users "
                    "WHERE id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": [str(a) for a in actor_ids]},
            )
        ).mappings():
            actors[actor["id"]] = dict(actor)

    # Two lookups for the whole page, not one per row: a timeline of fifty entries is fifty
    # chances to write an N+1, and the counter is where it would be felt.
    branch_ids = {row["branch_id"] for row in rows if row["branch_id"] is not None}
    branches: dict[uuid.UUID, str] = {}
    if branch_ids:
        for branch in (
            await session.execute(
                text(
                    "SELECT id, name FROM branches WHERE id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": [str(b) for b in branch_ids]},
            )
        ).mappings():
            branches[branch["id"]] = branch["name"]

    entries = [_entry(row, actors, branches) for row in rows]

    return {
        "entity": {"type": "customer", "id": str(customer_id)},
        "window": {
            "since": since.isoformat() if since else None,
            "until": until.isoformat() if until else None,
        },
        "entries": entries,
        "total": int(rows[0]["total"]) if rows else 0,
        "next_offset": (max(offset, 0) + len(entries)) if len(entries) == capped else None,
    }
