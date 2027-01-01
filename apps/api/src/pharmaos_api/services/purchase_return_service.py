"""Purchase returns: stock going back to the distributor, and the payable going down.

The gap this closes: supplier_ledger_entries could hold a purchase_invoice, a
supplier_payment and an opening_balance, so the payable could only grow and only a
payment could bring it down. A pharmacy that hands a crate of expired stock back
carried a debt it did not have, and nothing in the product disagreed.

Two structures, the same shape the customer side already uses:
  - the DOCUMENT (purchase_returns + items), draft -> posted | cancelled;
  - ONE NEGATIVE LEDGER ENTRY on posting, type 'purchase_return', tied to the
    document. The payable stays SUM(amount) for ever, so a return nets against it
    like any other entry and no report needs a special case.

A draft moves nothing: no stock, no money. Posting is the moment, and it is one
transaction - the units leave the batch, the movement is written, the ledger row
lands, the document is marked posted. A second post is refused, so a double click
cannot take the stock twice or pay the debt down twice.

The arithmetic that is easy to get wrong, and is tested directly: a return against
an invoice must reduce the payable ONCE. It does, because nothing here touches the
invoice or the order - the return is its own entry with its own sign, and the
payable is their sum. A return larger than the outstanding debt leaves the supplier
in credit, which is real (they owe the pharmacy) and storable, exactly as a
supplier in credit was storable in the opening-balance work.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.db import settle
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import StockMovement, User
from pharmaos_api.services import audit_service, idempotency, inventory_service
from pharmaos_api.timeutil import pharmacy_today

_MONEY = Decimal("0.01")
_COST = Decimal("0.0001")
_QTY = Decimal("0.001")


@dataclass(frozen=True)
class PurchaseReturnLine:
    batch_id: uuid.UUID
    quantity: Decimal
    reason: str | None = None


def _q(value: Decimal, step: Decimal = _MONEY) -> Decimal:
    return Decimal(value).quantize(step, rounding=ROUND_HALF_UP)


async def _supplier_payable(session: AsyncSession, supplier_id: uuid.UUID) -> Decimal:
    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE supplier_id = :s AND NOT is_deleted"
            ).bindparams(s=supplier_id)
        )
    ).scalar_one()
    return _q(Decimal(str(total)))


async def create_draft(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    lines: list[PurchaseReturnLine],
    return_date: dt.date,
    reason: str | None = None,
    purchase_order_id: uuid.UUID | None = None,
    commit: bool = True,
) -> dict[str, Any]:
    """Stage the return. Nothing leaves the shelf and nothing moves in the ledger."""
    if not lines:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="A return needs at least one line."
        )

    currency = (
        await session.execute(
            text("SELECT currency_code FROM branches WHERE id = :b").bindparams(b=branch_id)
        )
    ).scalar_one()

    return_id = uuid.uuid4()
    total = Decimal("0.00")
    rows: list[dict[str, Any]] = []
    for line in lines:
        quantity = _q(line.quantity, _QTY)
        if quantity <= 0:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="A return line needs a quantity above zero.",
            )
        batch = (
            (
                await session.execute(
                    text(
                        "SELECT id, medication_id, quantity, held_quantity, purchase_price,"
                        "       supplier_id"
                        " FROM medication_batches"
                        " WHERE id = :b AND branch_id = :br AND NOT is_deleted"
                    ).bindparams(b=line.batch_id, br=branch_id)
                )
            )
            .mappings()
            .first()
        )
        if batch is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                404,
                message="The batch this line names is not in this branch.",
            )
        # Whose goods are these? A purchase return lowers the payable of the
        # supplier who delivered the lot, so the batch's own supplier and the
        # supplier named on the document must be the same party. They used to be
        # two independent facts - the batch was looked up by id + branch only - so
        # goods from one distributor could be returned against another's account:
        # that balance fell for a delivery it never made, and the real supplier
        # kept a debt for goods that went back.
        #
        # Whose goods are these? A purchase return lowers the payable of the
        # supplier who delivered the lot, so the batch's own supplier and the
        # supplier named on the document must be the same party. They used to be
        # two independent facts - the batch was looked up by id + branch only - so
        # goods from one distributor could be returned against another's account:
        # that balance fell for a delivery it never made, and the real supplier
        # kept a debt for goods that went back.
        #
        # Two refusals, because the two cases are different facts:
        #   * the lot names a DIFFERENT supplier - a wrong document;
        #   * the lot names NO supplier - unknown provenance. A guess here is
        #     silent, and a return moves money against a named distributor, so the
        #     lot has to be attributed before it can go back.
        if batch["supplier_id"] is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message=(
                    f"Batch {batch['id']} has no supplier recorded, so this return "
                    "cannot say whose balance to reduce. Record the supplier on the "
                    "batch first."
                ),
                details={"batch_id": str(batch["id"])},
            )
        if batch["supplier_id"] is not None and uuid.UUID(str(batch["supplier_id"])) != uuid.UUID(
            str(supplier_id)
        ):
            actual = (
                await session.execute(
                    text("SELECT name FROM suppliers WHERE id = :s").bindparams(
                        s=batch["supplier_id"]
                    )
                )
            ).scalar_one_or_none()
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message=(
                    f"This batch came from {actual or 'another supplier'}, not from the "
                    "supplier named on this return. A return reduces the balance of the "
                    "supplier who delivered the goods."
                ),
                details={
                    "batch_id": str(batch["id"]),
                    "batch_supplier_id": str(batch["supplier_id"]),
                    "batch_supplier_name": actual,
                    "return_supplier_id": str(supplier_id),
                },
            )
        unit_cost = _q(Decimal(str(batch["purchase_price"])), _COST)
        amount = _q(quantity * unit_cost)
        total += amount
        rows.append(
            {
                "batch_id": batch["id"],
                "medication_id": batch["medication_id"],
                "quantity": quantity,
                "unit_cost": unit_cost,
                "amount": amount,
            }
        )

    await session.execute(
        text(
            "INSERT INTO purchase_returns"
            " (id, branch_id, supplier_id, purchase_order_id, status, return_date, reason,"
            "  currency_code, total_amount, created_by, updated_by)"
            " VALUES (CAST(:i AS uuid), :b, :s, :po, 'draft', :d, :r, :c, :t, :u, :u)"
        ).bindparams(
            i=str(return_id),
            b=branch_id,
            s=supplier_id,
            po=purchase_order_id,
            d=return_date,
            r=reason,
            c=currency,
            t=_q(total),
            u=actor.id,
        )
    )
    for row in rows:
        await session.execute(
            text(
                "INSERT INTO purchase_return_items"
                " (purchase_return_id, medication_id, batch_id, quantity, unit_cost, amount,"
                "  created_by, updated_by)"
                " VALUES (CAST(:r AS uuid), :m, :b, :q, :c, :a, :u, :u)"
            ).bindparams(
                r=str(return_id),
                m=row["medication_id"],
                b=row["batch_id"],
                q=row["quantity"],
                c=row["unit_cost"],
                a=row["amount"],
                u=actor.id,
            )
        )
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=branch_id,
        entity_type="purchase_return",
        entity_id=return_id,
        metadata={
            "event": "purchase_return_drafted",
            "supplier_id": str(supplier_id),
            "total": str(_q(total)),
        },
    )
    if commit:
        await settle(session)
    return await get(session, return_id=return_id)


async def post(
    session: AsyncSession,
    *,
    actor: User,
    return_id: uuid.UUID,
    commit: bool = True,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """The moment: the units leave the batch, and the payable goes down by their cost.

    THE CLIENT'S RETRY KEY IS ANSWERED, NOT DISCARDED (2026-12-29). The route received an
    Idempotency-Key on every request and read none of it, so a client whose answer was lost retried
    into a 409 that says "posted already ... there is nothing to retry". The money was safe - a
    second post writes nothing - but the caller was told an operation that succeeded had failed,
    and the next move after a failed post is to stage the return again by hand. With the key on the
    row, the same attempt gets the same document back, and a DIFFERENT key on an already-posted
    return still gets the 409, because that is a different attempt asking for a second posting.
    """
    idem_fingerprint = (
        idempotency.fingerprint({"action": "post", "purchase_return_id": str(return_id)})
        if idempotency_key is not None
        else None
    )
    header = (
        (
            await session.execute(
                text(
                    "SELECT id, branch_id, supplier_id, status, currency_code, total_amount,"
                    " posted_at, idempotency_key, idempotency_fingerprint"
                    " FROM purchase_returns WHERE id = :i AND NOT is_deleted FOR UPDATE"
                ).bindparams(i=return_id)
            )
        )
        .mappings()
        .first()
    )
    if header is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Purchase return not found.")
    if header["status"] == "posted":
        # THE SAME ATTEMPT IS ANSWERED FROM THE DOCUMENT. Same key, same return: this is the client
        # retrying a request whose answer it never saw, and the document it asked for is the answer.
        if (
            idempotency_key is not None
            and header["idempotency_key"] == idempotency_key
            and header["idempotency_fingerprint"] == idem_fingerprint
        ):
            return await get(session, return_id=return_id)
        # A RETRIED POST IS THE SAME DOCUMENT, NOT A MISTAKE (the stocktake and opening shape). The
        # client whose answer was lost retries, and "only a draft can be posted" is true about the
        # state and silent about the outcome: the units DID leave the batch and the payable DID go
        # down, once. A caller reading the old sentence cannot tell "already done" from "wrong", and
        # the next move after "wrong" is to stage the return again by hand.
        posted_at = header["posted_at"]
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "This return was posted already"
                + (f" at {posted_at.isoformat()}" if posted_at is not None else "")
                + " and the units left the batch once. There is nothing to retry."
            ),
            details={"purchase_return_id": str(return_id), "status": "posted"},
        )
    if header["status"] != "draft":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                f"Only a draft can be posted; this return is {header['status']}."
                " Posting it again would take the stock twice."
            ),
        )

    items = (
        (
            await session.execute(
                text(
                    "SELECT id, batch_id, medication_id, quantity, unit_cost, amount"
                    " FROM purchase_return_items WHERE purchase_return_id = :r AND NOT is_deleted"
                    " ORDER BY created_at, id"
                ).bindparams(r=return_id)
            )
        )
        .mappings()
        .all()
    )
    if not items:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="The return carries no lines.")

    total = Decimal("0.00")
    for item in items:
        quantity = _q(Decimal(str(item["quantity"])), _QTY)
        batch = (
            (
                await session.execute(
                    text(
                        "SELECT id, quantity, held_quantity, status, purchase_price, cost_source"
                        " FROM medication_batches WHERE id = :b FOR UPDATE"
                    ).bindparams(b=item["batch_id"])
                )
            )
            .mappings()
            .first()
        )
        if batch is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message="The batch this line names no longer exists.",
            )
        # HELD UNITS ARE NOT THE PHARMACY'S TO SEND BACK (2027-01-01). `held_quantity` is a slice
        # of `quantity` - a customer return waiting for a pharmacist's decision - and every other
        # downward movement of a lot refuses to cut into it: a sale takes `quantity -
        # held_quantity`, a manual adjustment refuses to go below `held_quantity`, and a write-off
        # takes its units out of the hold as well. The cap here was `quantity` alone, so a return
        # could take units somebody had set aside for inspection and leave the sellable figure
        # negative, while the payable fell for goods that never left.
        on_hand = Decimal(str(batch["quantity"]))
        held = Decimal(str(batch["held_quantity"]))
        sellable = on_hand - held
        if quantity > sellable:
            # Refused, not clamped: a return of more than the lot can give is a wrong
            # document, and taking what is there would leave the paperwork lying.
            raise ApiError(
                ErrorCode.STOCK_INSUFFICIENT,
                409,
                message=(
                    (
                        f"{held} unit(s) of this batch are held pending inspection; "
                        if held > 0
                        else ""
                    )
                    + f"the lot can give {sellable} and this line returns {quantity}."
                    " A return cannot take more than the lot has."
                ),
                details={
                    "batch_id": str(item["batch_id"]),
                    "on_hand": str(sellable),
                    "held_quantity": str(held),
                },
            )
        await session.execute(
            text(
                "UPDATE medication_batches"
                " SET quantity = quantity - :q,"
                "     status = CASE WHEN quantity - :q = 0 THEN 'depleted' ELSE status END,"
                "     updated_by = :u, updated_at = NOW()"
                " WHERE id = :b"
            ).bindparams(q=quantity, u=actor.id, b=item["batch_id"])
        )
        session.add(
            StockMovement(
                branch_id=header["branch_id"],
                batch_id=item["batch_id"],
                movement_type="return_out",
                # WHAT THE RETURNED UNITS COST, not what the supplier is being charged for them: the
                # batch's own price, and None when nobody recorded where that price came from.
                unit_cost=(
                    None
                    if batch["cost_source"] == "unknown"
                    else Decimal(str(batch["purchase_price"]))
                ),
                quantity_delta=-quantity,
                reference_type="return",
                reference_id=return_id,
                reason="purchase_return",
                created_by=actor.id,
            )
        )
        total += Decimal(str(item["amount"]))
        await inventory_service.recompute_cached_quantity(
            session, header["branch_id"], item["medication_id"]
        )

    total = _q(total)
    await session.execute(
        text(
            "INSERT INTO supplier_ledger_entries"
            " (branch_id, supplier_id, entry_type, amount, purchase_return_id, note,"
            "  business_day, created_by)"
            " VALUES (:b, :s, 'purchase_return', :a, CAST(:r AS uuid), :n, :bd, :u)"
        ).bindparams(
            b=header["branch_id"],
            s=header["supplier_id"],
            a=-total,
            r=str(return_id),
            n=f"purchase return {return_id}"[:200],
            u=actor.id,
            bd=pharmacy_today(),
        )
    )
    await session.execute(
        text(
            "UPDATE purchase_returns"
            " SET status = 'posted', posted_at = NOW(), posted_by = :u, total_amount = :t,"
            "     idempotency_key = :k, idempotency_fingerprint = :f,"
            "     updated_by = :u, updated_at = NOW()"
            " WHERE id = :i"
        ).bindparams(
            u=actor.id,
            t=total,
            i=return_id,
            k=idempotency_key,
            f=idem_fingerprint,
        )
    )
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=header["branch_id"],
        entity_type="purchase_return",
        entity_id=return_id,
        metadata={
            "event": "purchase_return_posted",
            "supplier_id": str(header["supplier_id"]),
            "total": str(total),
            "lines": len(items),
        },
    )
    if commit:
        await settle(session)
    return await get(session, return_id=return_id)


async def cancel(
    session: AsyncSession,
    *,
    actor: User,
    return_id: uuid.UUID,
    reason: str,
    commit: bool = True,
) -> dict[str, Any]:
    """Throw a draft away, with a reason. A posted return cannot be cancelled."""
    if not reason.strip():
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A cancellation needs a reason.")
    header = (
        (
            await session.execute(
                text(
                    "SELECT id, branch_id, status FROM purchase_returns"
                    " WHERE id = :i AND NOT is_deleted FOR UPDATE"
                ).bindparams(i=return_id)
            )
        )
        .mappings()
        .first()
    )
    if header is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Purchase return not found.")
    if header["status"] != "draft":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "A posted return has already taken the stock and reduced the payable;"
                " correct it with a new document, not by cancelling this one."
            ),
        )
    await session.execute(
        text(
            "UPDATE purchase_returns"
            " SET status = 'cancelled', cancelled_at = NOW(), cancel_reason = :r,"
            "     updated_by = :u, updated_at = NOW()"
            " WHERE id = :i"
        ).bindparams(r=reason.strip(), u=actor.id, i=return_id)
    )
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=header["branch_id"],
        entity_type="purchase_return",
        entity_id=return_id,
        metadata={"event": "purchase_return_cancelled", "reason": reason.strip()},
    )
    if commit:
        await settle(session)
    return await get(session, return_id=return_id)


async def get(session: AsyncSession, *, return_id: uuid.UUID) -> dict[str, Any]:
    header = (
        (
            await session.execute(
                text(
                    "SELECT id, branch_id, supplier_id, purchase_order_id, status, return_date,"
                    " reason, currency_code, total_amount, posted_at, cancel_reason"
                    " FROM purchase_returns WHERE id = :i AND NOT is_deleted"
                ).bindparams(i=return_id)
            )
        )
        .mappings()
        .first()
    )
    if header is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Purchase return not found.")
    items = (
        (
            await session.execute(
                text(
                    "SELECT id, medication_id, batch_id, quantity, unit_cost, amount"
                    " FROM purchase_return_items WHERE purchase_return_id = :r AND NOT is_deleted"
                    " ORDER BY created_at, id"
                ).bindparams(r=return_id)
            )
        )
        .mappings()
        .all()
    )
    return {
        "id": str(header["id"]),
        "branch_id": str(header["branch_id"]),
        "supplier_id": str(header["supplier_id"]),
        "purchase_order_id": (
            str(header["purchase_order_id"]) if header["purchase_order_id"] else None
        ),
        "status": header["status"],
        "return_date": header["return_date"].isoformat(),
        "reason": header["reason"],
        "currency_code": header["currency_code"],
        "total_amount": str(_q(Decimal(str(header["total_amount"])))),
        "posted_at": header["posted_at"].isoformat() if header["posted_at"] else None,
        "cancel_reason": header["cancel_reason"],
        "lines": [
            {
                "id": str(item["id"]),
                "medication_id": str(item["medication_id"]),
                "batch_id": str(item["batch_id"]),
                "quantity": str(item["quantity"]),
                "unit_cost": str(item["unit_cost"]),
                "amount": str(item["amount"]),
            }
            for item in items
        ],
    }


async def list_returns(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    clauses = ["branch_id = :b", "NOT is_deleted"]
    params: dict[str, Any] = {"b": branch_id, "l": min(max(limit, 1), 200)}
    if supplier_id is not None:
        clauses.append("supplier_id = :s")
        params["s"] = supplier_id
    if status is not None:
        clauses.append("status = :st")
        params["st"] = status
    rows = (
        (
            await session.execute(
                text(
                    "SELECT id, supplier_id, status, return_date, total_amount,"  # noqa: S608
                    " currency_code"
                    f" FROM purchase_returns WHERE {' AND '.join(clauses)}"
                    " ORDER BY created_at DESC, id DESC LIMIT :l"
                ).bindparams(**params)
            )
        )
        .mappings()
        .all()
    )
    return {
        "count": len(rows),
        "returns": [
            {
                "id": str(r["id"]),
                "supplier_id": str(r["supplier_id"]),
                "status": r["status"],
                "return_date": r["return_date"].isoformat(),
                "total_amount": str(_q(Decimal(str(r["total_amount"])))),
                "currency_code": r["currency_code"],
            }
            for r in rows
        ],
    }


__all__ = [
    "PurchaseReturnLine",
    "cancel",
    "create_draft",
    "get",
    "list_returns",
    "post",
]
