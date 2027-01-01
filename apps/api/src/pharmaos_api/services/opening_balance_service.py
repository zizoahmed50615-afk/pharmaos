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
#: The two sides that name a party and post to that party's ledger.
_PARTY_SIDES = {"customer", "supplier"}
#: The three the plan's 5.14 names: figures a pharmacy states about itself - the cash in the safe,
#: the stock on the shelves, and the capital those represent. They name no party, they carry no
#: lines, and approving them posts NO ledger entries: there is no cash, stock or capital account in
#: this tree until 11.3/11.9, and putting a figure nobody owes into a customer or supplier statement
#: would be worse than leaving it out.
_OPERATIONAL_SIDES = {"cash", "stock", "capital"}
_SIDES = _PARTY_SIDES | _OPERATIONAL_SIDES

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
        # `collection_reversal` is the same movement as the collection it undoes, in the other
        # direction: leaving it out let a collection taken before the cutover and reversed after
        # it keep the side reading "approved" over a balance that had changed since it was signed.
        "   AND entry_type IN ('credit_sale', 'collection', 'return_relief',"
        "                       'collection_reversal')"
        "   AND created_at > :t"
    ),
    "supplier": (
        "SELECT COUNT(*) FROM supplier_ledger_entries"
        " WHERE branch_id = :b AND NOT is_deleted"
        # A REVERSAL IS A MOVEMENT. Leaving it out let a pharmacy that cleared a cheque before
        # the cutover and had it come back afterwards keep reading "approved" over a payable that
        # had risen since the figures were signed. The list is every type that moves this side's
        # money; a type added to the ledger has to be added here in the same change.
        "   AND entry_type IN ('purchase_invoice', 'supplier_payment',"
        "                       'supplier_payment_reversal')"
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

#: "The branch has traded past this figure" for the operational sides, which have no ledger to ask.
#: Stock moves when stock moves; cash moves when the drawer does; capital is the figure that only
#: makes sense while both of the others are still correctable.
#: DID THE BRANCH MOVE ON THE ACCOUNT SINCE THE FIGURE WAS SIGNED? This is what turns an approved
#: balance into a locked one, so it may only answer yes for a movement that MOVED something.
#:
#: A MOVEMENT WITH A ZERO DELTA IS NOT THE BRANCH MOVING (30 Dec 2026, red chunk 134). The expiry
#: sweep writes a `stock_movements` row with `quantity_delta = 0` - its own comment says the
#: physical quantity does not move, and the row records that the SELLABLE stock changed - and this
#: count read it as the branch trading on a signed balance: an approved figure turned `locked`
#: because a background job ran, which is a screen telling a pharmacist their signed number is
#: invalid for no reason they caused. The rule is the one the state means: a movement that moves
#: nothing is not a movement of the balance. The same filter applies to cash, where a zero-amount
#: movement is equally not a transaction, and to the capital count, which sums the two.
_OPERATIONAL_LATER_SQL: dict[str, str] = {
    "stock": (
        "SELECT COUNT(*) FROM stock_movements"
        " WHERE branch_id = :b AND NOT is_deleted AND created_at > :t"
        "   AND quantity_delta <> 0"
    ),
    "cash": (
        "SELECT COUNT(*) FROM cash_movements"
        " WHERE branch_id = :b AND NOT is_deleted AND created_at > :t"
        "   AND amount <> 0"
    ),
    "capital": (
        "SELECT (SELECT COUNT(*) FROM stock_movements"
        "         WHERE branch_id = :b AND NOT is_deleted AND created_at > :t"
        "           AND quantity_delta <> 0)"
        "     + (SELECT COUNT(*) FROM cash_movements"
        "         WHERE branch_id = :b AND NOT is_deleted AND created_at > :t"
        "           AND amount <> 0)"
    ),
}

#: What the branch's shelves were worth at cost ON THE SWITCH DAY: quantity times the batch's
#: purchase price, over the batches that were sellable stock on that day. Reported BESIDE the
#: recorded figure so a reader sees the difference rather than a number that agrees with itself.
#:
#: WHY A DAY AND NOT "NOW" (30 Dec 2026, found by a real frame and a real seed). This query used to
#: ask "active batches, this second". The stock figure was approved against a shelf worth 115,620;
#: an hour later the expiry sweep marked a lot expired, the live query stopped counting it, and the
#: card showed a 33,300 difference on a balance that had just been signed as correct. Nothing had
#: moved on the shelf - the instrument had changed its question. So the question is fixed to the
#: switch date, and the answer is rebuilt from the movement ledger rather than read off the current
#: row: a batch's quantity ON THAT DAY is its quantity now, minus every movement dated after it.
#: That single identity is what makes an approved figure stay put when stock is sold, written off,
#: or swept afterwards, and it needs no initial movement to exist - a batch whose ledger is empty
#: has its current quantity, which is what it had then.
#:
#: Two filters are the population, and both are facts about the switch day, not about now:
#:   expiry_date >= the day     a lot that had already expired was not sellable stock that day
#:   NOT is_deleted             a deleted lot was never there
#: `status` is deliberately NOT one of them: the sweep writes it, so filtering on it is what let a
#: later run change an earlier answer.
_STOCK_AT_COST_SQL = (
    "SELECT COALESCE(SUM(GREATEST(b.quantity - COALESCE(later.moved, 0), 0) * b.purchase_price), 0)"
    " FROM medication_batches b"
    " LEFT JOIN ("
    "   SELECT m.batch_id, SUM(m.quantity_delta) AS moved"
    "   FROM stock_movements m"
    "   WHERE NOT m.is_deleted AND m.business_day > CAST(:d AS date)"
    "   GROUP BY m.batch_id"
    " ) later ON later.batch_id = b.id"
    " WHERE b.branch_id = :b AND NOT b.is_deleted AND b.expiry_date >= CAST(:d AS date)"
)


@dataclass(frozen=True)
class OpeningLine:
    #: The party the line names. None on the operational sides (cash, stock, capital), which name no
    #: party at all: there is one figure per side and it belongs to the branch.
    party_id: uuid.UUID | None
    amount: Decimal
    # A carried-over distributor invoice keeps its own number: it is the debt a
    # pharmacy can pay and dispute line by line, and the reason the column exists.
    reference: str | None = None
    note: str | None = None


def _q(value: Decimal) -> Decimal:
    return Decimal(value).quantize(_CENTS, rounding=ROUND_HALF_UP)


async def _stock_at_cost(session: AsyncSession, *, branch_id: uuid.UUID, as_of: date) -> Decimal:
    """What the shelves were worth at cost on `as_of`: one query, one day, one answer.

    The screen's comparison and the approval's identity read the SAME number from the same place,
    because two answers to "what was on the shelf" is the defect this pair exists to end.
    """
    return _q(
        Decimal(
            str(
                (
                    await session.execute(text(_STOCK_AT_COST_SQL).bindparams(b=branch_id, d=as_of))
                ).scalar_one()
            )
        )
    )


async def _side_state(session: AsyncSession, *, branch_id: uuid.UUID, side: str) -> dict[str, Any]:
    """What this branch's opening balance on one side actually is, right now."""
    row = (
        (
            await session.execute(
                text(
                    # THE NAME BESIDE THE ID. A screen that prints `approved_by` prints a UUID: a
                    # machine identifier where a pharmacist expects the person who signed. The name
                    # is a fact about a person and it belongs in the payload, not in a lookup the
                    # browser would have to be given a permission for.
                    "SELECT ob.id, ob.status, ob.version, ob.currency_code, ob.switch_date,"
                    " ob.total_amount, ob.note, ob.approved_by, u.full_name AS approved_by_name,"
                    " ob.approved_at, ob.self_approved, ob.created_at,"
                    " ob.reversed_at, ob.reversal_reason"
                    " FROM opening_balances ob"
                    " LEFT JOIN users u ON u.id = ob.approved_by"
                    " WHERE ob.branch_id = :b AND ob.side = :s AND NOT ob.is_deleted"
                    # live row first, then the newest superseded one, so a reversal is
                    # still visible to the screen after it has been replaced by a draft
                    " ORDER BY (ob.status IN ('draft', 'approved')) DESC, ob.created_at DESC"
                    " LIMIT 1"
                ).bindparams(b=branch_id, s=side)
            )
        )
        .mappings()
        .first()
    )

    posted_total = _q(Decimal("0.00"))
    posted_rows = 0
    if side in _PARTY_SIDES:
        posted = (
            (await session.execute(text(_POSTED_SQL[side]).bindparams(b=branch_id)))
            .mappings()
            .one()
        )
        posted_total = _q(Decimal(str(posted["total"])))
        posted_rows = int(posted["n"])
    elif row is not None and row["status"] == "approved":
        # NOTHING IS POSTED FOR THE OPERATIONAL SIDES (5.14): the approved row IS the fact, so
        # "posted" means "recorded and signed", and the count is one. A screen can therefore tell
        # "approved figure" from "nothing recorded yet" without a ledger to ask.
        posted_total = _q(Decimal(str(row["total_amount"])))
        posted_rows = 1

    later_real = 0
    if row is not None and row["status"] == "approved":
        later_sql = _LATER_REAL_SQL[side] if side in _PARTY_SIDES else _OPERATIONAL_LATER_SQL[side]
        later_real = int(
            (
                await session.execute(text(later_sql).bindparams(b=branch_id, t=row["approved_at"]))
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

    # WHAT THE TREE COMPUTES, BESIDE WHAT WAS RECORDED (5.14). The plan's done-when is that the
    # recorded figures match the operational balances; a figure compared with itself proves nothing,
    # so the tree's own valuation is reported next to the claim and the difference is named: stock
    # against the shelves on the switch date, capital against what the four sides add up to. None
    # for cash, which this tree cannot compute, rather than a zero that would read as agreement.
    operational_total: str | None = None
    difference: str | None = None
    if side == "stock":
        # THE DAY THE FIGURE IS ABOUT. A recorded side carries the day it was stated for; a side
        # with nothing recorded is a question about today's shelf, which is what a person is about
        # to state. One date in, one definition out.
        as_of = row["switch_date"] if row is not None else pharmacy_today()
        at_cost = await _stock_at_cost(session, branch_id=branch_id, as_of=as_of)
        operational_total = str(at_cost)
        if row is not None and row["status"] == "approved":
            difference = str(_q(Decimal(str(row["total_amount"])) - at_cost))
    elif side == "capital":
        # CAPITAL IS DERIVED, SO THE SERVER SAYS WHAT IT DERIVES TO. The identity was computed in
        # this module only at approval, which left the screen asking a person to type a figure the
        # system already knew - and refusing it if they typed anything else. Reported beside the
        # recorded figure, the same way the stock side reports the shelves, so the card can show
        # "recorded" and "what the four sides add up to" and the person can see the gap before
        # pressing anything.
        expected = await _capital_from_operational_sides(session, branch_id=branch_id)
        operational_total = str(expected)
        # A VERDICT NEEDS ALL FOUR TERMS. The sum above counts approved rows only, so with a side
        # still unapproved it is a partial total; reporting a difference against it would say the
        # recorded figure disagrees when the arithmetic is simply not finished. The partial figure
        # still travels (the entry form pre-fills from it) and the difference stays None until every
        # one of the four has a signed row, which is the same condition approval refuses on.
        if row is not None and row["status"] == "approved":
            approved_sides = int(
                (
                    await session.execute(
                        text(
                            "SELECT count(DISTINCT side) FROM opening_balances"
                            " WHERE branch_id = :b AND status = 'approved' AND NOT is_deleted"
                            "   AND side IN ('cash', 'stock', 'customer', 'supplier')"
                        ).bindparams(b=branch_id)
                    )
                ).scalar_one()
            )
            if approved_sides == 4:
                difference = str(_q(Decimal(str(row["total_amount"])) - expected))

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
        # What the screen renders: who signed it, in words. Null only when the row names no user or
        # that user is gone, which is why the screen must not fall back to printing the id.
        "approved_by_name": (
            row["approved_by_name"] if row is not None and row["approved_by_name"] else None
        ),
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
        # The operational comparison, for the three sides 5.14 names. None where this tree has no
        # figure to compare against, so a reader never mistakes "not computable" for "matches".
        "operational_total": operational_total,
        "difference": difference,
        "locked": state in {"locked", "predates_approval"},
    }


async def get_state(session: AsyncSession, *, branch_id: uuid.UUID) -> dict[str, Any]:
    """Every side, each with the state a screen has to render."""
    return {
        "branch_id": str(branch_id),
        "sides": [
            await _side_state(session, branch_id=branch_id, side=side)
            for side in ("customer", "supplier", "cash", "stock", "capital")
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
    if side in _OPERATIONAL_SIDES:
        # ONE FIGURE, NO PARTY. Cash in the safe, stock on the shelves and the capital behind them
        # are statements about the branch, not about anybody who owes it - so a line with a party
        # on these sides is a mistake worth refusing rather than ignoring, and more than one figure
        # is a claim this row cannot hold.
        if len(lines) != 1:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    f"The {side} opening balance is one figure for the branch; "
                    f"this draft carries {len(lines)}."
                ),
            )
        if lines[0].party_id is not None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    f"The {side} opening balance names no party: it is the branch's own figure. "
                    "A party balance belongs on the customer or supplier side."
                ),
            )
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
    # THE OPERATIONAL SIDES CARRY NO LINES: their claim is the one figure in `total_amount`, and a
    # party list there would be a list of parties nobody wrote.
    payload = (
        []
        if side in _OPERATIONAL_SIDES
        else [
            {
                "party_id": str(line.party_id),
                "amount": str(_q(line.amount)),
                "reference": (line.reference or None),
                "note": (line.note or None),
            }
            for line in lines
        ]
    )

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
    if side in _PARTY_SIDES and not lines:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="The draft carries no lines.")

    if side == "capital":
        # FOUR TERMS OR NO CAPITAL. The identity below sums APPROVED rows only, so a side with no
        # approved row contributes zero and the arithmetic agrees with a balance sheet missing a
        # term: measured 30 Dec 2026, capital was approved at 161,150.00 with customers and
        # suppliers absent, and the same 161,150.00 is wrong the moment those sides hold a balance
        # nobody has signed. The screen refuses to offer the figure until all four are signed, but a
        # rule enforced only in a form is a habit, not a rule about money - the cutover import and
        # any future screen calls this same service. So the refusal lives here, and it names the
        # sides that are not signed rather than a difference, because there is none to name yet.
        signed = set(
            (
                await session.execute(
                    text(
                        "SELECT DISTINCT side FROM opening_balances"
                        " WHERE branch_id = :b AND status = 'approved' AND NOT is_deleted"
                        "   AND side IN ('cash', 'stock', 'customer', 'supplier')"
                    ).bindparams(b=row["branch_id"])
                )
            )
            .scalars()
            .all()
        )
        unsigned = [
            term for term in ("cash", "stock", "customer", "supplier") if term not in signed
        ]
        if unsigned:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message=(
                    "This capital figure cannot be approved yet: capital is the sum of four signed "
                    "figures, and these are not approved: "
                    + ", ".join(unsigned)
                    + ". Approve them, "
                    "then approve capital."
                ),
                # THE VALUES CROSS THE WIRE SO THE ARABIC SCREEN CAN SAY THEM. The API writes
                # English and the app is Arabic, so a refusal whose only copy is this sentence
                # reached a pharmacist as «بيانات غير صالحة» (measured on 990c966, 31 Dec 2026).
                # The client renders errors.E-VAL-001-opening-capital-sides from these fields.
                details={"reason": "opening_capital_unapproved_sides", "sides": unsigned},
            )

        # THE IDENTITY THAT MAKES THE THREE FIGURES ONE BALANCE SHEET (5.14). Capital is what the
        # owner has in the business: the cash in the safe plus the stock on the shelves plus what
        # customers owe, less what distributors are owed. Approving a capital figure that does not
        # equal that sum would record a balance sheet that does not balance, and the difference is
        # named so the person can fix the figure they got wrong rather than guess which one it was.
        expected = await _capital_from_operational_sides(session, branch_id=row["branch_id"])
        recorded = _q(Decimal(str(row["total_amount"])))
        if recorded != expected:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message=(
                    "This capital figure does not match the operational balances: cash + stock + "
                    f"customers - suppliers is {expected}, and this draft says {recorded} "
                    f"(difference {_q(recorded - expected)}). Correct the capital figure, or the "
                    "side it disagrees with, then approve."
                ),
                details={
                    "reason": "opening_capital_mismatch",
                    "expected": str(expected),
                    "recorded": str(recorded),
                    "difference": str(_q(recorded - expected)),
                },
            )

    if side == "stock":
        # THE SHELF THE FIGURE CLAIMS TO DESCRIBE. Capital's identity is checked against a stock
        # figure that nothing checked: a pharmacy could approve "the shelves are worth 4,000" on
        # shelves it had just counted at 3,000, and the capital identity would balance happily on
        # the wrong number. So stock is refused unless it equals the shelf ON THE SWITCH DATE - the
        # same query the screen compares with, on the same day - and the refusal names the
        # difference and both ways out.
        shelf = await _stock_at_cost(session, branch_id=row["branch_id"], as_of=row["switch_date"])
        recorded = _q(Decimal(str(row["total_amount"])))
        if recorded != shelf:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message=(
                    f"This stock figure does not match the shelves on {row['switch_date']}: the "
                    f"shelves were worth {shelf} at cost that day and this draft says {recorded} "
                    f"(difference {_q(recorded - shelf)}). Correct the figure, or change the "
                    "switch date if the count was taken on another day, then approve."
                ),
                details={
                    "reason": "opening_stock_mismatch",
                    "switch_date": str(row["switch_date"]),
                    "shelf": str(shelf),
                    "recorded": str(recorded),
                    "difference": str(_q(recorded - shelf)),
                },
            )

    for line in lines if side in _PARTY_SIDES else []:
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

    for line in row["lines"] or [] if row["side"] in _PARTY_SIDES else []:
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


async def _capital_from_operational_sides(
    session: AsyncSession, *, branch_id: uuid.UUID
) -> Decimal:
    """What capital must be for the recorded figures to describe one balance sheet.

    Read from the APPROVED rows only: a draft is a claim nobody signed, and a figure that counts
    drafts would let an unapproved number move an approved one. A side with nothing approved is
    zero here, which is the same answer the screen gives for it.
    """
    totals: dict[str, Decimal] = {}
    for side in ("cash", "stock", "customer", "supplier"):
        value = (
            await session.execute(
                text(
                    "SELECT COALESCE(SUM(total_amount), 0) FROM opening_balances"
                    " WHERE branch_id = :b AND side = :s AND status = 'approved'"
                    "   AND NOT is_deleted"
                ).bindparams(b=branch_id, s=side)
            )
        ).scalar_one()
        totals[side] = _q(Decimal(str(value)))
    return _q(totals["cash"] + totals["stock"] + totals["customer"] - totals["supplier"])
