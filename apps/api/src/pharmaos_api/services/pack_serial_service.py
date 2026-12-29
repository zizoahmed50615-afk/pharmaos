"""Pack serials (P2-M3): per-pack GS1 serial capture + dispense linkage.

EDA track & trace (decrees 161/475/2025): every 2D pack carries GTIN + expiry +
batch + a random serial. We persist those serials on RECEIVE (linked to the
batch) and mark them DISPENSED (linked to the invoice) on sale — the trail the
national-reporting module (P2-M11, tt_events) will submit.

Both mutating functions run inside the CALLER's transaction (no commit):
receiving is atomic with the batch, dispensing is atomic with the invoice. A
duplicate (gtin, serial_number) is rejected — decree 804 defines a duplicate
serial as a "non-compliant product" (E-TT-002).
"""

import uuid

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import MedicationBatch, PackSerial, User
from pharmaos_api.services.compliance import tt_service

MAX_PAGE_SIZE = 100


def _clean(serials: list[str]) -> list[str]:
    """Trim, drop blanks, de-duplicate within the request (order-preserving)."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in serials:
        value = raw.strip()
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out


async def capture_received(
    session: AsyncSession,
    *,
    actor: User,
    batch: MedicationBatch,
    gtin: str | None,
    serials: list[str],
) -> int:
    """Persist scanned pack serials for a just-received batch (no commit).

    Returns the count captured. Requires a GTIN when serials are present. A
    duplicate (gtin, serial) rolls the whole receive back with E-TT-002."""
    clean = _clean(serials)
    if not clean:
        return 0
    code = (gtin or "").strip()
    if not code:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="GTIN is required to capture pack serials."
        )
    packs: list[PackSerial] = []
    for serial in clean:
        pack = PackSerial(
            branch_id=batch.branch_id,
            batch_id=batch.id,
            serial_number=serial,
            gtin=code,
            status="in_stock",
            tt_report_status="pending",
            created_by=actor.id,
            updated_by=actor.id,
        )
        session.add(pack)
        packs.append(pack)
    try:
        # A savepoint, so a duplicate serial discards only the packs of this call
        # and not the receive that was already written in the same request.
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise ApiError(
            ErrorCode.PACK_SERIAL_DUPLICATE, 409, message="Duplicate pack serial (GTIN + serial)."
        ) from exc
    # P2-M11: enqueue a 'receive' track & trace event per captured pack (outbox,
    # atomic with the receive — never blocks on the national system).
    tt_service.enqueue_receive(session, actor=actor, packs=packs)
    return len(clean)


async def link_dispensed(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    invoice_id: uuid.UUID,
    serials: list[str],
    dispensed_batch_ids: set[uuid.UUID],
) -> int:
    """Mark scanned serials dispensed and link them to the invoice (no commit).

    Each serial must be in_stock in this branch AND belong to a batch actually
    dispensed in this sale (review C1: closes the serial↔batch reconciliation
    gap — a scanned pack whose batch the FEFO pick did not decrement means the
    physical stock and the system's batch selection disagree, rejected with
    E-TT-003). Any failure rolls the whole sale back (nothing persists)."""
    clean = _clean(serials)
    dispensed: list[PackSerial] = []
    for serial in clean:
        pack = (
            await session.execute(
                select(PackSerial)
                .where(
                    PackSerial.branch_id == branch_id,
                    PackSerial.serial_number == serial,
                    PackSerial.status == "in_stock",
                    PackSerial.is_deleted.is_(False),
                )
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if pack is None:
            # Say WHICH pack and WHY, so the cashier can act instead of guessing.
            # Two different situations deserve two different sentences: a serial
            # nobody ever received, and a pack that exists but is not in stock
            # (already dispensed, returned, quarantined).
            other = (
                await session.execute(
                    select(PackSerial.status)
                    .where(
                        PackSerial.branch_id == branch_id,
                        PackSerial.serial_number == serial,
                        PackSerial.is_deleted.is_(False),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            detail = (
                "no pack with this serial was ever received in this branch"
                if other is None
                else f"this pack is '{other}', not in stock"
            )
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=f"Pack {serial} cannot be dispensed: {detail}.",
            )
        if pack.batch_id not in dispensed_batch_ids:
            raise ApiError(
                ErrorCode.PACK_SERIAL_MISMATCH,
                422,
                message=(
                    f"Pack {serial} is not from a batch dispensed in this sale, so "
                    "the scanned pack and the stock the sale took disagree."
                ),
            )
        pack.status = "dispensed"
        pack.dispensed_invoice_id = invoice_id
        pack.updated_by = actor.id
        dispensed.append(pack)
    # P2-M11: enqueue a 'dispense' track & trace event per pack (outbox, atomic
    # with the sale).
    tt_service.enqueue_dispense(session, actor=actor, packs=dispensed, invoice_id=invoice_id)
    return len(clean)


async def list_serials(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    batch_id: uuid.UUID | None = None,
    status: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions: list[ColumnElement[bool]] = [
        PackSerial.branch_id == branch_id,
        PackSerial.is_deleted.is_(False),
    ]
    if batch_id is not None:
        conditions.append(PackSerial.batch_id == batch_id)
    if status is not None:
        conditions.append(PackSerial.status == status)
    total = (
        await session.execute(select(func.count(PackSerial.id)).where(*conditions))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(PackSerial)
                .where(*conditions)
                .order_by(PackSerial.created_at.desc(), PackSerial.id)
                .offset(max(skip, 0))
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(p.id),
            "batch_id": str(p.batch_id),
            "serial_number": p.serial_number,
            "gtin": p.gtin,
            "status": p.status,
            "dispensed_invoice_id": str(p.dispensed_invoice_id) if p.dispensed_invoice_id else None,
            "tt_report_status": p.tt_report_status,
        }
        for p in rows
    ], int(total)
