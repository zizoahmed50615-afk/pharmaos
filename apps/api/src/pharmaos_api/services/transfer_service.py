"""Stock moved between two branches of the same pharmacy (20261222140000).

The ledger already had the words for this and no writer for them: `stock_movements` accepts
`transfer_out` and `transfer_in`, and the inventory report printed both buckets as a permanent
zero, which under that label reads as "no transfers this period". A pharmacy with two branches
could not move a box between them.

THE DOCUMENT IS THE RULE, and its three states are the whole design:

    draft     written down, nothing moved. Editable by cancellation only.
    sent      the units have LEFT the sending branch. They are in transit: not on any shelf, and
              still the pharmacy's goods.
    received  the units have ARRIVED at the receiving branch, as a new batch at the cost they
              left with.

Why not one atomic both-sides move: the goods spend time in a car. An atomic transfer would make
stock disappear from one branch and appear in the other the same instant, so a stocktake taken
while the box was in transit would be wrong in both places and neither branch could say where it
was. The in-transit figure is therefore derived from `status = 'sent'` at read time, never stored:
a second copy of a fact is how the two records disagree later.

WHAT EACH SIDE WRITES, and why both are needed:

  * sending: decrement the source batch, write `transfer_out` with the transfer's id as the
    reference, recompute the branch cache - the same three steps every other stock path takes.
  * receiving: create the batch at the receiving branch (`transfer_in` movement, purchase price =
    the cost frozen on the line), so the receiving branch's reports value the goods at what they
    cost rather than at zero.

Both are in the caller's transaction. A request that dies between them has done nothing at all,
which is the only acceptable outcome for a stock move.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.branch_access import authorize_branch
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    BranchTransfer,
    BranchTransferLine,
    MedicationBatch,
    StockMovement,
    User,
)
from pharmaos_api.services import audit_service, inventory_service, numbering
from pharmaos_api.timeutil import pharmacy_today

_QTY = Decimal("0.001")

STATUS_DRAFT = "draft"
STATUS_SENT = "sent"
STATUS_RECEIVED = "received"
STATUS_CANCELLED = "cancelled"


def _q3(value: Decimal) -> Decimal:
    return Decimal(value).quantize(_QTY, rounding=ROUND_HALF_UP)


async def _transfer_for_update(
    session: AsyncSession, transfer_id: uuid.UUID
) -> BranchTransfer | None:
    return (
        await session.execute(
            select(BranchTransfer).where(BranchTransfer.id == transfer_id).with_for_update()
        )
    ).scalar_one_or_none()


async def _lines(session: AsyncSession, transfer_id: uuid.UUID) -> list[BranchTransferLine]:
    return list(
        (
            await session.execute(
                select(BranchTransferLine)
                .where(
                    BranchTransferLine.transfer_id == transfer_id,
                    BranchTransferLine.is_deleted.is_(False),
                )
                .order_by(BranchTransferLine.created_at, BranchTransferLine.id)
            )
        )
        .scalars()
        .all()
    )


async def create_draft(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    to_branch_id: uuid.UUID,
    lines: list[tuple[uuid.UUID, Decimal]],
    note: str | None = None,
) -> BranchTransfer:
    """Write a transfer down. Nothing moves until it is sent.

    `lines` are (source_batch_id, quantity in smallest units). The medication comes from the batch
    rather than from the caller: a line that names a batch of a different medicine than it claims
    is a line nobody can reconcile.
    """
    if branch_id == to_branch_id:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A transfer needs two different branches.",
        )
    if not lines:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="A transfer needs at least one line."
        )

    destination = await session.get(Branch, to_branch_id)
    if destination is None or destination.is_deleted or not destination.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown receiving branch.")

    seen: set[uuid.UUID] = set()
    for batch_id, quantity in lines:
        if quantity <= 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
        if batch_id in seen:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="The same batch appears twice; one line per batch.",
            )
        seen.add(batch_id)

    number = await numbering.next_number(session, branch_id=branch_id, doc_type=numbering.TRANSFER)
    transfer = BranchTransfer(
        branch_id=branch_id,
        to_branch_id=to_branch_id,
        transfer_number=number,
        status=STATUS_DRAFT,
        note=note.strip() if note and note.strip() else None,
        business_day=pharmacy_today(),
        created_by=actor.id,
        updated_by=actor.id,
    )
    session.add(transfer)
    await session.flush()

    for batch_id, quantity in lines:
        batch = await session.get(MedicationBatch, batch_id)
        if batch is None or batch.is_deleted:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown batch.")
        if batch.branch_id != branch_id:
            # The stock has to be in the branch that is sending it. A line pointing at another
            # branch's batch would decrement a shelf nobody at this counter can see.
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="A transfer line must come from a batch in the sending branch.",
            )
        session.add(
            BranchTransferLine(
                transfer_id=transfer.id,
                medication_id=batch.medication_id,
                source_batch_id=batch.id,
                quantity=_q3(quantity),
                unit_cost=batch.purchase_price,
                created_by=actor.id,
                updated_by=actor.id,
            )
        )
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.BRANCH_TRANSFER_DRAFTED,
        actor=actor,
        branch_id=branch_id,
        entity_type="branch_transfer",
        entity_id=transfer.id,
        metadata={
            "transfer_number": transfer.transfer_number,
            "to_branch_id": str(to_branch_id),
            "lines": len(lines),
        },
    )
    return transfer


async def send(session: AsyncSession, *, actor: User, transfer_id: uuid.UUID) -> BranchTransfer:
    """Send it: the units leave the sending branch and are in transit.

    Every line is decremented from its own batch under a row lock, so two transfers cannot send
    the same units and a send cannot race a sale out of the same shelf.
    """
    transfer = await _transfer_for_update(session, transfer_id)
    if transfer is None or transfer.is_deleted:
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    # SENDING MOVES STOCK OFF ONE BRANCH'S SHELF, SO IT TAKES MEMBERSHIP OF THAT BRANCH.
    #
    # The route guard treats a transfer as many-to-many - a member of either end may address the
    # document - which is right for READING a document two branches share and wrong for these two
    # mutations. Without this, a manager of the RECEIVING branch could send, taking stock out of a
    # branch they are not a member of, and the same user's GET /inventory?branch_id=<sender> is
    # refused by the guard: the guard is live for them and this route walked around it.
    await authorize_branch(session, actor, transfer.branch_id)
    if transfer.status != STATUS_DRAFT:
        raise ApiError(
            ErrorCode.TRANSFER_INVALID_STATE,
            409,
            details={"status": transfer.status, "expected": [STATUS_DRAFT]},
        )

    lines = await _lines(session, transfer.id)
    if not lines:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A transfer needs lines.")

    for line in lines:
        batch = (
            await session.execute(
                select(MedicationBatch)
                .where(MedicationBatch.id == line.source_batch_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if batch is None or batch.is_deleted:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown batch.")
        available = batch.quantity - batch.held_quantity
        if available < line.quantity:
            # A transfer may not send units the shelf does not hold. Unlike a sale at the counter
            # there is no customer waiting, and the remedy (receive stock, correct the count) is
            # available before anything leaves.
            raise ApiError(
                ErrorCode.STOCK_INSUFFICIENT,
                409,
                details={
                    "batch_id": str(batch.id),
                    "available": str(available),
                    "requested": str(line.quantity),
                },
            )
        batch.quantity = batch.quantity - line.quantity
        if batch.quantity == 0:
            batch.status = "depleted"
        batch.updated_by = actor.id
        session.add(
            StockMovement(
                branch_id=transfer.branch_id,
                batch_id=batch.id,
                movement_type="transfer_out",
                # The cost travels with the stock; the receiving batch inherits the same provenance.
                unit_cost=inventory_service.movement_unit_cost(batch),
                quantity_delta=-line.quantity,
                reference_type="branch_transfer",
                reference_id=transfer.id,
                created_by=actor.id,
            )
        )
        await inventory_service.recompute_cached_quantity(
            session, transfer.branch_id, batch.medication_id
        )

    transfer.status = STATUS_SENT
    transfer.sent_at = dt.datetime.now(dt.UTC)
    transfer.sent_by = actor.id
    transfer.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.BRANCH_TRANSFER_SENT,
        actor=actor,
        branch_id=transfer.branch_id,
        entity_type="branch_transfer",
        entity_id=transfer.id,
        metadata={"transfer_number": transfer.transfer_number, "lines": len(lines)},
    )
    await session.flush()
    return transfer


async def receive(session: AsyncSession, *, actor: User, transfer_id: uuid.UUID) -> BranchTransfer:
    """Receive it: the units arrive at the receiving branch as batches at the cost they left with.

    Each line becomes a NEW batch at the destination, carrying the source batch's number and
    expiry, priced at the unit cost frozen when the transfer was drafted. Receiving twice is
    refused by the state, not by a flag: a received transfer is finished.
    """
    transfer = await _transfer_for_update(session, transfer_id)
    if transfer is None or transfer.is_deleted:
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    # RECEIVING CREATES STOCK IN THE DESTINATION, so it takes membership of the destination - the
    # mirror of send(). The document stays addressable by either branch for reading; acting on one
    # side of it is a different question and this is where it is answered.
    await authorize_branch(session, actor, transfer.to_branch_id)
    if transfer.status != STATUS_SENT:
        raise ApiError(
            ErrorCode.TRANSFER_INVALID_STATE,
            409,
            details={"status": transfer.status, "expected": [STATUS_SENT]},
        )

    lines = await _lines(session, transfer.id)
    for line in lines:
        source = await session.get(MedicationBatch, line.source_batch_id)
        if source is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown source batch.")
        received = await inventory_service.receive_batch(
            session,
            actor=actor,
            branch_id=transfer.to_branch_id,
            medication_id=line.medication_id,
            batch_number=source.batch_number,
            expiry_date=source.expiry_date,
            quantity=line.quantity,
            purchase_price=line.unit_cost,
            # THE PROVENANCE TRAVELS WITH THE COST. line.unit_cost is the sending batch's own cost,
            # frozen at send, so the receiving batch inherits where that cost came from - a lot
            # priced from an invoice stays 'invoice' across a branch transfer, and a lot whose cost
            # nobody recorded stays 'unknown' instead of becoming a claim by moving.
            cost_source=source.cost_source,
            reference_type="branch_transfer",
            reference_id=transfer.id,
            movement_type="transfer_in",
            # The expiry already passed while the box was in the car: receiving it is still the
            # honest record of what arrived, and the batch lands expired, which is what it is.
            allow_expired=True,
        )
        line.receiving_batch_id = received.id
        line.updated_by = actor.id

    transfer.status = STATUS_RECEIVED
    transfer.received_at = dt.datetime.now(dt.UTC)
    transfer.received_by = actor.id
    transfer.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.BRANCH_TRANSFER_RECEIVED,
        actor=actor,
        branch_id=transfer.to_branch_id,
        entity_type="branch_transfer",
        entity_id=transfer.id,
        metadata={"transfer_number": transfer.transfer_number, "lines": len(lines)},
    )
    await session.flush()
    return transfer


async def cancel(session: AsyncSession, *, actor: User, transfer_id: uuid.UUID) -> BranchTransfer:
    """Cancel a DRAFT. A sent transfer is finished by receiving it, not by cancelling it.

    Nothing has moved on a draft, so cancelling has nothing to put back. On a sent transfer the
    goods are already out of the building; "cancel" would have to invent a return, and a return
    that nobody counted is the defect this document exists to prevent.
    """
    transfer = await _transfer_for_update(session, transfer_id)
    if transfer is None or transfer.is_deleted:
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    if transfer.status != STATUS_DRAFT:
        raise ApiError(
            ErrorCode.TRANSFER_INVALID_STATE,
            409,
            details={"status": transfer.status, "expected": [STATUS_DRAFT]},
        )
    transfer.status = STATUS_CANCELLED
    transfer.cancelled_at = dt.datetime.now(dt.UTC)
    transfer.cancelled_by = actor.id
    transfer.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.BRANCH_TRANSFER_CANCELLED,
        actor=actor,
        branch_id=transfer.branch_id,
        entity_type="branch_transfer",
        entity_id=transfer.id,
        metadata={"transfer_number": transfer.transfer_number},
    )
    await session.flush()
    return transfer


async def in_transit(session: AsyncSession, *, branch_id: uuid.UUID) -> dict[str, object]:
    """What this branch has sent that has not arrived, and what is on its way to it.

    Derived from the documents (status = 'sent'), never stored: the moment a second copy of this
    figure exists, it is a figure that can disagree with the documents.
    """
    outgoing = (
        await session.execute(
            text(
                "SELECT COUNT(DISTINCT t.id) AS documents,"
                " COALESCE(SUM(l.quantity), 0) AS units"
                " FROM branch_transfers t"
                " JOIN branch_transfer_lines l ON l.transfer_id = t.id AND NOT l.is_deleted"
                " WHERE t.branch_id = :b AND t.status = 'sent' AND NOT t.is_deleted"
            ).bindparams(b=branch_id)
        )
    ).one()
    incoming = (
        await session.execute(
            text(
                "SELECT COUNT(DISTINCT t.id) AS documents,"
                " COALESCE(SUM(l.quantity), 0) AS units"
                " FROM branch_transfers t"
                " JOIN branch_transfer_lines l ON l.transfer_id = t.id AND NOT l.is_deleted"
                " WHERE t.to_branch_id = :b AND t.status = 'sent' AND NOT t.is_deleted"
            ).bindparams(b=branch_id)
        )
    ).one()
    return {
        "outgoing": {
            "documents": int(outgoing.documents),
            "units": str(_q3(Decimal(outgoing.units))),
        },
        "incoming": {
            "documents": int(incoming.documents),
            "units": str(_q3(Decimal(incoming.units))),
        },
    }


def view(
    transfer: BranchTransfer,
    lines: list[BranchTransferLine],
    *,
    include_cost: bool = True,
) -> dict[str, object]:
    """The document as a payload. `include_cost=False` drops the per-line cost.

    The cost a transfer carries is money the receiving branch's stock is valued at, so it follows
    the same rule as every other cost in this product: `reports.financial` decides who sees it
    (services/financial_redaction.py). A pharmacist who may move stock is not automatically
    allowed to read what it cost.
    """
    return {
        "id": str(transfer.id),
        "transfer_number": transfer.transfer_number,
        "branch_id": str(transfer.branch_id),
        "to_branch_id": str(transfer.to_branch_id),
        "status": transfer.status,
        "business_day": transfer.business_day.isoformat(),
        "note": transfer.note,
        "sent_at": transfer.sent_at.isoformat() if transfer.sent_at else None,
        "received_at": transfer.received_at.isoformat() if transfer.received_at else None,
        "cancelled_at": transfer.cancelled_at.isoformat() if transfer.cancelled_at else None,
        "lines": [
            {
                "id": str(line.id),
                "medication_id": str(line.medication_id),
                "source_batch_id": str(line.source_batch_id),
                "receiving_batch_id": (
                    str(line.receiving_batch_id) if line.receiving_batch_id else None
                ),
                "quantity": str(line.quantity),
                **({"unit_cost": str(line.unit_cost)} if include_cost else {}),
            }
            for line in lines
        ],
    }
