"""Opening balances: a claim until approved, a fact after, history once locked.

The owner's rule (accepted 2026-12-14 23:50 EET with «خلاص ضيف كل حاجة بالصور»):
opening balances are a draft until approved, then locked.

States, and who may move them:
  draft      -> approved   an approver (`inventory.opening_approve`). Posts the
                            ledger entries in one transaction, so the ledger only
                            ever holds facts.
  approved   -> superseded only while NOT locked: a reversal document is posted and
                            the row is superseded, then a new draft can be raised.
  locked                   derived, not a transition: an approved balance is locked
                            once the branch posts its first real document on that
                            side. Nothing can unlock it.

A balance posted before this table existed has no row here. It is reported as
`predates_approval`, locked, with approved_by None - never as approved, because that
would invent a signature, and never as draft, because that would invite somebody to
"re-approve" figures that are already part of a running ledger.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.db import settle
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import User
from pharmaos_api.services import audit_service, idempotency
from pharmaos_api.timeutil import pharmacy_today

_CENTS = Decimal("0.01")
_SIDES = {"customer", "supplier"}

# Every statement below is static text, and the side picks one from a fixed set. No
# SQL here is built from a value: the hardening ratchet reads the syntax tree, so a
# `# noqa` on an f-string is not an argument, it is a suppressed finding.
_POSTED_SQL: dict[str, str] = {
    "customer": (
        "SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS n"
        " FROM customer_ledger_entries"
        " WHERE branch_id = :b AND entry_type = 'opening_balance' AND NOT is_deleted"
    ),
    "supplier": (
        "SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS n"
        " FROM supplier_ledger_entries"
        " WHERE branch_id = :b AND entry_type = 'opening_balance' AND NOT is_deleted"
    ),
}
# "The branch has started trading on this side" - the fact that locks an approved
# balance. The entry types are in the statement, not in a parameter, for the same
# reason: they are a fixed property of the ledger, not caller input.
_LATER_REAL_SQL: dict[str, str] = {
    "customer": (
        "SELECT COUNT(*) FROM customer_ledger_entries"
        " WHERE branch_id = :b AND NOT is_deleted"
        "   AND entry_type IN ('credit_sale', 'collection', 'return_relief')"
        "   AND created_at > :t"
    ),
    "supplier": (
        "SELECT COUNT(*) FROM supplier_ledger_entries"
        " WHERE branch_id = :b AND NOT is_deleted"
        "   AND entry_type IN ('purchase_invoice', 'supplier_payment')"
        "   AND created_at > :t"
    ),
}
# The customer ledger has no reference column: a carried-over debt has no document
# number, so the line's reference goes in the note instead. That difference is why
# there are two insert statements rather than one with a column name spliced in.
_APPROVE_INSERT_SQL: dict[str, str] = {
    "customer": (
        "INSERT INTO customer_ledger_entries"
        " (branch_id, customer_id, entry_type, amount, note, business_day, created_by)"
        " VALUES (:b, CAST(:p AS uuid), 'opening_balance', :a, :n, :d, :u)"
    ),
    "supplier": (
        "INSERT INTO supplier_ledger_entries"
        " (branch_id, supplier_id, entry_type, amount, reference, note, business_day,"
        "  created_by)"
        " VALUES (:b, CAST(:p AS uuid), 'opening_balance', :a, :ref, :n, :d, :u)"
    ),
}
# A reversal is a note on both sides, so it uses the form without a reference column.
_REVERSE_INSERT_SQL: dict[str, str] = {
    "customer": (
        "INSERT INTO customer_ledger_entries"
        " (branch_id, customer_id, entry_type, amount, note, business_day, created_by)"
        " VALUES (:b, CAST(:p AS uuid), 'opening_balance', :a, :n, :d, :u)"
    ),
    "supplier": (
        "INSERT INTO supplier_ledger_entries"
        " (branch_id, supplier_id, entry_type, amount, note, business_day, created_by)"
        " VALUES (:b, CAST(:p AS uuid), 'opening_balance', :a, :n, :d, :u)"
    ),
}
#: Only the supplier ledger carries a document number.
_HAS_REFERENCE: dict[str, bool] = {"customer": False, "supplier": True}


@dataclass(frozen=True)
class OpeningLine:
    party_id: uuid.UUID
    amount: Decimal
    # A carried-over distributor invoice keeps its own number: it is the debt a
    # pharmacy can pay and dispute line by line, and the reason the column exists.
    reference: str | None = None
    note: str | None = None


def _q(value: Decimal) -> Decimal:
    return Decimal(value).quantize(_CENTS, rounding=ROUND_HALF_UP)


async def _side_state(session: AsyncSession, *, branch_id: uuid.UUID, side: str) -> dict[str, Any]:
    """What this branch's opening balance on one side actually is, right now."""
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, status, version, currency_code, switch_date, total_amount,"
                    " note, approved_by, approved_at, self_approved, created_at,"
                    " reversed_at, reversal_reason"
                    " FROM opening_balances"
                    " WHERE branch_id = :b AND side = :s AND NOT is_deleted"
                    # live row first, then the newest superseded one, so a reversal is
                    # still visible to the screen after it has been replaced by a draft
                    " ORDER BY (status IN ('draft', 'approved')) DESC, created_at DESC LIMIT 1"
                ).bindparams(b=branch_id, s=side)
            )
        )
        .mappings()
        .first()
    )

    posted = (
        (await session.execute(text(_POSTED_SQL[side]).bindparams(b=branch_id))).mappings().one()
    )
    posted_total = _q(Decimal(str(posted["total"])))
    posted_rows = int(posted["n"])

    later_real = 0
    if row is not None and row["status"] == "approved":
        later_real = int(
            (
                await session.execute(
                    text(_LATER_REAL_SQL[side]).bindparams(b=branch_id, t=row["approved_at"])
                )
            ).scalar_one()
        )

    if row is None and posted_rows > 0:
        # Posted before this table existed: locked, and never signed.
        state = "predates_approval"
    elif row is None:
        state = "none"
    elif row["status"] == "approved":
        state = "locked" if later_real > 0 else "approved"
    elif row["status"] == "draft":
        state = "draft"
    elif posted_total == 0:
        # Reversed: both the posting and its reversal stay in the ledger and net to
        # nothing, so the side is free for a corrected draft - and the screen can say
        # why the old one went.
        state = "reversed"
    else:
        # A superseded balance whose entries do not net to zero: something else put
        # opening rows in the ledger. Locked, because nobody can say what is right.
        state = "locked"

    return {
        "side": side,
        "state": state,
        "id": str(row["id"]) if row is not None else None,
        "version": int(row["version"]) if row is not None else None,
        "currency_code": row["currency_code"] if row is not None else None,
        "switch_date": row["switch_date"].isoformat() if row is not None else None,
        "total_amount": str(_q(Decimal(str(row["total_amount"])))) if row is not None else None,
        "note": row["note"] if row is not None else None,
        "approved_by": str(row["approved_by"]) if row is not None and row["approved_by"] else None,
        "approved_at": (
            row["approved_at"].isoformat() if row is not None and row["approved_at"] else None
        ),
        "self_approved": bool(row["self_approved"]) if row is not None else False,
        "reversed_at": (
            row["reversed_at"].isoformat() if row is not None and row["reversed_at"] else None
        ),
        "reversal_reason": row["reversal_reason"] if row is not None else None,
        # What a screen must say, so that "not approved yet" is never shown as zero.
        "posted_total": str(posted_total),
        "posted_rows": posted_rows,
        "locked": state in {"locked", "predates_approval"},
    }


async def get_state(session: AsyncSession, *, branch_id: uuid.UUID) -> dict[str, Any]:
    """Both sides, each with the state a screen has to render."""
    return {
        "branch_id": str(branch_id),
        "sides": [
            await _side_state(session, branch_id=branch_id, side="customer"),
            await _side_state(session, branch_id=branch_id, side="supplier"),
        ],
    }


async def save_draft(
    session: AsyncSession,
    *,
    actor: User | None,
    branch_id: uuid.UUID,
    side: str,
    lines: list[OpeningLine],
    switch_date: date,
    currency_code: str,
    note: str | None = None,
    commit: bool = True,
) -> dict[str, Any]:
    """Create or replace the DRAFT for one side. Never touches the ledger."""
    if side not in _SIDES:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown opening side.")
    if not lines:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="An opening balance needs lines.")
    for line in lines:
        if _q(line.amount) == 0:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="An opening line cannot be zero; leave the party out instead.",
            )

    current = await _side_state(session, branch_id=branch_id, side=side)
    if current["state"] in {"locked", "predates_approval"}:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="This opening balance is locked: the branch has traded since it was posted.",
        )
    if current["state"] == "approved":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="An approved opening balance cannot be replaced; reverse it first.",
        )

    actor_id = getattr(actor, "id", None)
    total = _q(sum((_q(line.amount) for line in lines), Decimal("0.00")))
    payload = [
        {
            "party_id": str(line.party_id),
            "amount": str(_q(line.amount)),
            "reference": (line.reference or None),
            "note": (line.note or None),
        }
        for line in lines
    ]

    if current["state"] == "draft":
        # Replace in place, version up: the draft is a claim, and a claim that was
        # wrong once is worth knowing about.
        await session.execute(
            text(
                "UPDATE opening_balances"
                " SET version = version + 1, total_amount = :t, lines = CAST(:l AS JSONB),"
                "     switch_date = :d, currency_code = :c, note = :n, updated_by = :u,"
                "     updated_at = NOW()"
                " WHERE id = CAST(:i AS uuid)"
            ).bindparams(
                t=total,
                l=_json(payload),
                d=switch_date,
                c=currency_code,
                n=note,
                u=actor_id,
                i=current["id"],
            )
        )
        balance_id = current["id"]
    else:
        balance_id = str(uuid.uuid4())
        await session.execute(
            text(
                "INSERT INTO opening_balances"
                " (id, branch_id, side, status, version, currency_code, switch_date,"
                "  total_amount, lines, note, created_by, updated_by)"
                " VALUES (CAST(:i AS uuid), :b, :s, 'draft', 1, :c, :d, :t,"
                "         CAST(:l AS JSONB), :n, :u, :u)"
            ).bindparams(
                i=balance_id,
                b=branch_id,
                s=side,
                c=currency_code,
                d=switch_date,
                t=total,
                l=_json(payload),
                n=note,
                u=actor_id,
            )
        )

    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=branch_id,
        entity_type="opening_balance",
        entity_id=uuid.UUID(balance_id),
        metadata={"side": side, "event": "opening_balance_drafted", "total": str(total)},
    )
    if commit:
        await settle(session)
    return await _side_state(session, branch_id=branch_id, side=side)


async def approve(
    session: AsyncSession,
    *,
    actor: User,
    balance_id: uuid.UUID,
    commit: bool = True,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Turn the claim into a fact: post the ledger entries, in one transaction.

    THE CLIENT'S RETRY KEY IS ANSWERED, NOT DISCARDED (2026-12-29). The route received an
    Idempotency-Key on every request and read none of it, so a retry after a lost response was told
    the approval "stands and ... there is nothing to retry" - true about the ledger, false about the
    outcome the caller needed. With the key on the row, the same attempt gets the same document
    back; a different key on an approved balance still gets the 409, because that is a second
    approval being asked for.
    """
    idem_fingerprint = (
        idempotency.fingerprint({"action": "approve", "opening_balance_id": str(balance_id)})
        if idempotency_key is not None
        else None
    )
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, branch_id, side, status, total_amount, lines, switch_date,"
                    " currency_code, created_by, idempotency_key, idempotency_fingerprint"
                    " FROM opening_balances WHERE id = :i AND NOT is_deleted FOR UPDATE"
                ).bindparams(i=balance_id)
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Opening balance not found.")
    if row["status"] == "approved":
        # THE SAME ATTEMPT IS ANSWERED FROM THE DOCUMENT: same key, same balance, so this is the
        # client retrying a request whose answer it never saw, and the document is the answer.
        if (
            idempotency_key is not None
            and row["idempotency_key"] == idempotency_key
            and row["idempotency_fingerprint"] == idem_fingerprint
        ):
            return await _side_state(session, branch_id=row["branch_id"], side=row["side"])
        # A LOST RESPONSE IS NOT A FAILED APPROVAL. "Only a draft can be approved" is true about
        # the state and silent about the outcome: the approval HAD landed and the ledger entries HAD
        # posted. This names the approval and says it stands, the same shape stocktake approval
        # answers with (E-STK-010) - one refusal vocabulary for one situation.
        approved = (
            await session.execute(
                text(
                    "SELECT approved_at, approved_by FROM opening_balances WHERE id = :i"
                ).bindparams(i=balance_id)
            )
        ).first()
        when = approved[0].isoformat() if approved and approved[0] else "an earlier attempt"
        who = str(approved[1]) if approved and approved[1] else "an earlier attempt"
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                f"This opening balance was approved at {when} by {who}; the approval stands and "
                "the ledger entries were posted once. There is nothing to retry."
            ),
        )
    if row["status"] != "draft":
        raise ApiError(ErrorCode.VALIDATION_FAILED, 409, message="Only a draft can be approved.")

    side = row["side"]
    lines = row["lines"] or []
    if not lines:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="The draft carries no lines.")

    for line in lines:
        note = line.get("note") or f"opening balance approved {row['switch_date']}"
        params: dict[str, Any] = {
            "b": row["branch_id"],
            "p": line["party_id"],
            "a": Decimal(str(line["amount"])),
            "n": note,
            "u": actor.id,
        }
        # Neither side's opening balance settles a document, so both record their own day.
        params["d"] = pharmacy_today()
        if _HAS_REFERENCE[side]:
            params["ref"] = line.get("reference")
        await session.execute(text(_APPROVE_INSERT_SQL[side]).bindparams(**params))

    self_approved = row["created_by"] is not None and row["created_by"] == actor.id
    await session.execute(
        text(
            "UPDATE opening_balances"
            " SET status = 'approved', approved_by = :a, approved_at = NOW(),"
            "     self_approved = :s, idempotency_key = :k, idempotency_fingerprint = :f,"
            "     updated_by = :a, updated_at = NOW()"
            " WHERE id = :i"
        ).bindparams(
            a=actor.id,
            s=self_approved,
            i=balance_id,
            k=idempotency_key,
            f=idem_fingerprint,
        )
    )
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=row["branch_id"],
        entity_type="opening_balance",
        entity_id=balance_id,
        metadata={
            "side": side,
            "event": "opening_balance_approved",
            "total": str(row["total_amount"]),
            "lines": len(lines),
            "self_approved": self_approved,
        },
    )
    if commit:
        await settle(session)
    return await _side_state(session, branch_id=row["branch_id"], side=side)


async def reverse(
    session: AsyncSession,
    *,
    actor: User,
    balance_id: uuid.UUID,
    reason: str,
    commit: bool = True,
) -> dict[str, Any]:
    """Undo an approved balance that is still correctable, as a document.

    Reachable from a screen, because a correction that needs an API call is a
    correction that does not happen and a number that stays wrong.
    """
    if not reason.strip():
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A reversal needs a reason.")
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, branch_id, side, status, lines FROM opening_balances"
                    " WHERE id = :i AND NOT is_deleted FOR UPDATE"
                ).bindparams(i=balance_id)
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Opening balance not found.")
    if row["status"] != "approved":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 409, message="Only an approved balance can be reversed."
        )

    state = await _side_state(session, branch_id=row["branch_id"], side=row["side"])
    if state["state"] == "locked":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "This balance is locked: the branch has traded since it was approved. "
                "Correct it with an adjustment dated today, not by rewriting day one."
            ),
        )

    for line in row["lines"] or []:
        await session.execute(
            text(_REVERSE_INSERT_SQL[row["side"]]).bindparams(
                b=row["branch_id"],
                p=line["party_id"],
                a=-Decimal(str(line["amount"])),
                n=f"opening balance reversed: {reason.strip()}",
                u=actor.id,
                d=pharmacy_today(),
            )
        )
    await session.execute(
        text(
            "UPDATE opening_balances"
            " SET status = 'superseded', reversed_at = NOW(), reversal_reason = :r,"
            "     updated_by = :u, updated_at = NOW()"
            " WHERE id = :i"
        ).bindparams(r=reason.strip(), u=actor.id, i=balance_id)
    )
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=row["branch_id"],
        entity_type="opening_balance",
        entity_id=balance_id,
        metadata={
            "side": row["side"],
            "event": "opening_balance_reversed",
            "reason": reason.strip(),
        },
    )
    if commit:
        await settle(session)
    return await _side_state(session, branch_id=row["branch_id"], side=row["side"])


def _json(payload: list[dict[str, str]]) -> str:
    import json

    return json.dumps(payload)
