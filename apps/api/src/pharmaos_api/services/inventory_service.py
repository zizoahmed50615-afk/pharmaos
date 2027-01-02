"""Inventory (P1-M7): receiving by batch, adjustments, and the derived cache.
 CLAUDE.md rules enforced here:
- Batches are the ONLY quantity truth; every change writes a stock_movement
  (never a bare UPDATE of quantity).
- branch_inventory.cached_quantity is DERIVED and updated in the SAME
  transaction as the movement; a rebuild command + drift check verify
  Invariant: cached_quantity == SUM(active batches' quantity).
- Receiving prefills from a 2D GS1 scan (GTIN/expiry/batch) — pack_serials persistence is Phase 2.
- Adjustments REQUIRE a reason and audit stock.adjusted; quarantining a batch
  audits batch.quarantined.
"""

import csv
import datetime as dt
import io
import re
import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, cast

from sqlalchemy import bindparam, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.db import settle
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Customer,
    DataSubject,
    Invoice,
    InvoiceItem,
    MaintenanceRun,
    Medication,
    MedicationBatch,
    MedicationPackaging,
    MedicationPriceHistory,
    ReceiptPriceCheck,
    StockMovement,
    StocktakeLine,
    User,
)
from pharmaos_api.services import (
    audit_service,
    catalog_price_service,
    catalog_search,
    catalog_service,
    pack_serial_service,
    receipt_price_service,
)
from pharmaos_api.services.csv_safe import csv_safe
from pharmaos_api.services.reporting_service import CSV_MAX_ROWS, MAX_REPORT_RANGE_DAYS
from pharmaos_api.services.stock_rules import (
    EXPIRY_CRITICAL_DAYS,
    EXPIRY_MID_DAYS,
    EXPIRY_WARNING_DAYS,
    IS_LOW_STOCK_SQL,
    IS_OUT_OF_STOCK_SQL,
    LOW_STOCK_THRESHOLD_SQL,
    SELLABLE_BATCH_SQL,
)
from pharmaos_api.timeutil import pharmacy_today

# Unit (smallest-unit) purchase price keeps 4 decimals (column NUMERIC(14,4)): a 25.00
# box of 14 strips costs 1.7857 per strip, not 1.79.
PURCHASE_PRICE_QUANT = Decimal("0.0001")
_QTY = Decimal("0.001")


def _require_stored_precision(value: Decimal, quant: Decimal, label: str) -> None:
    """Refuse a quantity/cost the column cannot hold exactly.

    Every ledger column here is fixed-point (quantities NUMERIC(12,3), unit costs
    NUMERIC(14,4)). A value with more decimals is silently rounded by the database
    while any Python arithmetic and any money computed from it use the raw value,
    so an operator who types 0.0004 gets a successful response for an operation
    that stored 0.000. Reject it at the boundary instead of rounding it away.
    """
    if value != value.quantize(quant, rounding=ROUND_HALF_UP):
        # Decimal.exponent is an int for every finite value; the type also allows
        # the special-form strings, which a quantize() argument never is.
        exp = quant.as_tuple().exponent
        places = -exp if isinstance(exp, int) else 0
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"{label} supports at most {places} decimal places.",
        )


_BATCH_STATUSES = {"active", "quarantined", "expired", "recalled", "depleted"}
# Statuses whose stock is held OUT of sale but still on the shelf (capital locked
# up) — the batch report sums their value separately from sellable (active) stock.
_LOCKED_STATUSES = ("quarantined", "expired", "recalled")
_REPORT_STATUSES = ("active", "quarantined", "expired", "recalled", "depleted")
MAX_PAGE_SIZE = 100
# Shelf-code contract (M0/M2 — mirrors normalize_shelf_code() in migration
# 20260711003100 and packages/shared/src/shelf_location_vectors.json):
# normalize FIRST (accept a-3/A 3/b٧-digits), then validate ^[A-Z]{1,2}[1-9][0-9]?$.
# Two letters are allowed because real pharmacies shelve by aisle+rack (AA1, AB12);
# one letter + 1..99 stays valid, so every existing code is unchanged.
# ASCII-only translate (no locale UPPER); NBSP via escape, never a pasted byte.
_SHELF_PATTERN = re.compile(r"^[A-Z]{1,2}[1-9][0-9]?$")
_SHELF_TABLE = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz٠١٢٣٤٥٦٧٨٩",
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
)
_SHELF_STRIP = (" ", "\t", "\r", "\n", "\u00a0", "-", "_")

#: Sentinel for PATCH fields absent from the payload (no change) — distinct
#: from an explicit null/"" which means CLEAR per the ratified contract.
_UNSET: Any = object()


def normalize_shelf_location(raw: str | None) -> str | None:
    """Normalize-first shelf validation. None/blank -> None (clear, not an
    error); anything else is stripped, ASCII-mapped and pattern-checked.
    Raises ApiError(VALIDATION_FAILED, 422) on invalid codes."""
    if raw is None:
        return None
    s = raw.strip().translate(_SHELF_TABLE)
    for ch in _SHELF_STRIP:
        s = s.replace(ch, "")
    if not s:
        return None
    if not _SHELF_PATTERN.match(s):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Invalid shelf_location (e.g. B7 or AA1)."
        )
    return s


# Low-stock threshold and expiry windows: defined ONCE in services/stock_rules.py.
# They are re-exported here because this module was their home first and half the
# tree imports them from it; a second definition would be the bug the module
# exists to prevent.
LOW_STOCK_THRESHOLD_SQL = LOW_STOCK_THRESHOLD_SQL
_LOW_THRESHOLD = LOW_STOCK_THRESHOLD_SQL  # internal shorthand (list/report queries)
# The dashboard's 30 / 60 / 90 reporting windows are the shared constants under
# the names this module has always used (EXPIRY_CRITICAL_DAYS / EXPIRY_MID_DAYS /
# EXPIRY_WARNING_DAYS); these two aliases were a second copy of the same numbers.
NEAR_EXPIRY_CRITICAL_DAYS = EXPIRY_CRITICAL_DAYS
NEAR_EXPIRY_WARNING_DAYS = EXPIRY_WARNING_DAYS


async def recompute_cached_quantity(
    session: AsyncSession, branch_id: uuid.UUID, medication_id: uuid.UUID
) -> None:
    """Set the derived cache for ONE product to the batch truth (no commit).

    The cache holds a number the batch rows already own, so it is RECOMPUTED after
    a movement instead of being nudged by a delta. A delta is only correct if every
    previous delta was, and the sale path proved it was not: four units sold from a
    cache row that had drifted to 0 left cached_quantity at -4 while the shelf held
    4996. A recompute cannot disagree with the rows it sums and cannot go negative.

    sellable = quantity - held_quantity: units held for inspection are inside the
    lot but are not stock anybody may sell (20261217001000).

    The flush is load-bearing: `session.execute(text(...))` does NOT autoflush, so
    without it the sum reads the batch rows as they were BEFORE the caller's change
    and the cache keeps the old number (measured: a 100 -> 97 sale left the cache at
    100). Pushing the caller's pending rows down first makes this function correct
    from any call site, in any order.
    """
    await session.flush()
    await session.execute(text("""
            INSERT INTO branch_inventory (branch_id, medication_id, cached_quantity)
            VALUES (:b, :m, COALESCE((
                SELECT SUM(mb.quantity - mb.held_quantity) FROM medication_batches mb
                WHERE mb.branch_id = :b AND mb.medication_id = :m
                  AND NOT mb.is_deleted AND mb.status = 'active'), 0))
            ON CONFLICT (branch_id, medication_id)
            DO UPDATE SET cached_quantity = EXCLUDED.cached_quantity
            """).bindparams(b=branch_id, m=medication_id))


def movement_unit_cost(batch: MedicationBatch) -> Decimal | None:
    """What one of this batch's units cost when the value moved, or None if nobody recorded it.

    NULL IS THE ANSWER FOR 'unknown', NOT THE PRICE. A batch whose cost_source is unknown may
    carry a real 0.00 or a placeholder somebody typed to get the lot onto the shelf, and the
    tree cannot tell them apart - so the movement records "no cost" rather than a figure that
    would be read as one. A batch priced from an invoice or by a person carries its price,
    including a genuine zero, because then somebody said so.

    The movement is append-only, so what is written here is the cost for good: this is the one place
    a price can be frozen for the reports that read it later.
    """
    if batch.cost_source == "unknown":
        return None
    return batch.purchase_price


async def receive_batch(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    medication_id: uuid.UUID,
    batch_number: str,
    expiry_date: dt.date,
    quantity: Decimal,
    purchase_price: Decimal,
    supplier_id: uuid.UUID | None = None,
    reference_type: str = "manual",
    reference_id: uuid.UUID | None = None,
    gtin: str | None = None,
    serials: list[str] | None = None,
    shelf_location: str | None = None,
    allow_expired: bool = False,
    idempotency_key: str | None = None,
    # Which kind of arrival this is. `purchase_in` for a delivery; `transfer_in` for stock that
    # came from another branch of the same pharmacy (20261222140000), so the movement report can
    # tell a transfer from a purchase instead of counting both as stock that appeared.
    movement_type: str = "purchase_in",
    # WHERE THE PRICE CAME FROM (20270101030000). The default is 'unknown', and it is not a
    # placeholder for an answer: a caller that does not say where the price came from has not
    # recorded it, which is exactly what 'unknown' means. Every production caller states its own -
    # receive_stock and the two imports say 'manual', the purchase-order receipt says 'invoice',
    # a branch transfer passes the sending batch's answer through - so the default only catches a
    # call site that genuinely has nothing to say, and the reports treat it as unpriced rather than
    # trusting the figure.
    cost_source: str = "unknown",
) -> MedicationBatch:
    """Core receiving primitive: batch row + purchase_in movement + cache delta
    in the CALLER's transaction (NO commit — the caller commits).

    reference_type/reference_id link the movement to its source (e.g. a
    purchase_order), so goods-receipt against a PO is auditable through the same
    stock_movements ledger. Reused by receive_stock (standalone) and by the
    purchase-order receive flow (many lines, one commit).

    Shelf contract (M2): an absent/blank shelf is a no-op and NEVER clears an
    existing slot; a provided code is normalized first, then written ONLY when
    the current slot is NULL (first receipt wins — later moves go through
    PATCH /inventory/settings), audited as settings-changed in the same tx."""
    if quantity <= 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
    _require_stored_precision(quantity, _QTY, "Quantity")
    if purchase_price < 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative price.")
    _require_stored_precision(purchase_price, PURCHASE_PRICE_QUANT, "Purchase price")
    # A purchase order must never receive stock that has already expired. An
    # opening balance is different: a pharmacy switching over is holding expired
    # stock right now, and dropping it would make their total unreconcilable and
    # hide the write-off the expiry screen exists to show. Only the pilot import
    # passes allow_expired, and the row still lands dated as it is.
    if expiry_date <= pharmacy_today() and not allow_expired:
        raise ApiError(ErrorCode.BATCH_EXPIRED, 422, message="Cannot receive expired stock.")

    # M11 hardening: validate references EXPLICITLY — an unknown id must be a
    # clean 422/404 for the UI, never a 500 from the FK violation.
    branch = await session.get(Branch, branch_id)
    if branch is None or branch.is_deleted or not branch.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")
    medication = (
        await session.execute(
            select(Medication).where(
                Medication.id == medication_id, Medication.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if medication is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Medication not found.")
    if supplier_id is not None:
        supplier_exists = (
            await session.execute(
                text("SELECT 1 FROM suppliers WHERE id = :s AND NOT is_deleted").bindparams(
                    s=supplier_id
                )
            )
        ).scalar_one_or_none()
        if supplier_exists is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown supplier.")

    # A RECEIPT THAT ARRIVES TWICE RECEIVES TWICE (20261227000500). The key is optional - the
    # desktop receive screen sends none today - but when a client does send one, a retry after a
    # lost response is answered from the batch it already created, not added again.
    # The lock goes first: without it two concurrent retries can both find nothing and both write.
    fingerprint_value = ""
    if idempotency_key is not None:
        from pharmaos_api.services import idempotency as idem

        await idem.lock(session, branch_id=branch_id, actor_id=actor.id, key=idempotency_key)
        fingerprint_value = idem.fingerprint(
            {
                "medication_id": str(medication_id),
                "batch_number": batch_number,
                "expiry_date": expiry_date.isoformat(),
                "quantity": str(quantity),
                "purchase_price": str(purchase_price),
                "supplier_id": str(supplier_id) if supplier_id else None,
            }
        )
        # THE BOUNDARY, ANNOTATED: idempotency.replay takes a model: Any and answers Any, and the
        # value it returns here is either the row the same key wrote before or None. Declared as the
        # model the caller then returns.
        existing: MedicationBatch | None = await idem.replay(
            session,
            MedicationBatch,
            branch_id=branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=fingerprint_value,
            conflict_message=(
                "This Idempotency-Key was already used for a different receipt. Send a new key."
            ),
        )
        if existing is not None:
            return existing

    batch = MedicationBatch(
        branch_id=branch_id,
        medication_id=medication_id,
        batch_number=batch_number,
        expiry_date=expiry_date,
        quantity=quantity,
        purchase_price=purchase_price,
        cost_source=cost_source,
        supplier_id=supplier_id,
        created_by=actor.id,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=fingerprint_value or None,
    )
    session.add(batch)
    await session.flush()
    session.add(
        StockMovement(
            branch_id=branch_id,
            batch_id=batch.id,
            movement_type=movement_type,
            unit_cost=movement_unit_cost(batch),
            quantity_delta=quantity,
            reference_type=reference_type,
            reference_id=reference_id,
            created_by=actor.id,
        )
    )
    await recompute_cached_quantity(session, branch_id, medication_id)
    # Shortages hook (النواقص): if the cached total now passes the shared
    # threshold, open shortage rows close as received (re-armed) and waiting
    # customers get an in-app notification. Lazy import — shortage_service
    # imports this module. Same transaction; the caller commits.
    from pharmaos_api.services import shortage_service

    await shortage_service.close_on_receive(
        session,
        branch_id=branch_id,
        medication_id=medication_id,
        new_total=(
            await session.execute(
                text(
                    "SELECT cached_quantity FROM branch_inventory "
                    "WHERE branch_id = :b AND medication_id = :m"
                ),
                {"b": branch_id, "m": medication_id},
            )
        ).scalar_one(),
    )
    if shelf_location is not None:
        code = normalize_shelf_location(shelf_location)
        if code is not None:
            res = await session.execute(
                text(
                    "UPDATE branch_inventory SET shelf_location = :s, "
                    "updated_by = :actor "
                    "WHERE branch_id = :b AND medication_id = :m "
                    "AND NOT is_deleted AND shelf_location IS NULL"
                ).bindparams(s=code, actor=actor.id, b=branch_id, m=medication_id)
            )
            updated = getattr(res, "rowcount", 0) or 0
            if updated:
                await audit_service.record(
                    session,
                    AuditAction.SETTINGS_CHANGED,
                    actor=actor,
                    branch_id=branch_id,
                    entity_type="medication",
                    entity_id=medication_id,
                    metadata={
                        "scope": "stock_settings",
                        "shelf_location_old": None,
                        "shelf_location": code,
                        "source": reference_type,
                    },
                )
    # P2-M3: capture scanned 2D pack serials for this batch (EDA track & trace).
    if serials:
        await pack_serial_service.capture_received(
            session, actor=actor, batch=batch, gtin=gtin or medication.gtin, serials=serials
        )
    return batch


async def _resolve_packaging(
    session: AsyncSession,
    medication_id: uuid.UUID,
    packaging_id: uuid.UUID,
) -> tuple[MedicationPackaging, Decimal]:
    """Validate that packaging_id belongs to medication_id and return (pkg, factor)."""
    pkg = (
        await session.execute(
            select(MedicationPackaging).where(
                MedicationPackaging.id == packaging_id,
                MedicationPackaging.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if pkg is None or pkg.medication_id != medication_id:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Packaging does not match medication."
        )
    factor = await catalog_service.smallest_unit_factor(session, medication_id, pkg.level)
    return pkg, factor


async def _apply_receipt_selling_price(
    session: AsyncSession,
    *,
    actor: User,
    medication_id: uuid.UUID,
    pkg: MedicationPackaging,
    selling_price: Decimal,
    batch: MedicationBatch,
) -> None:
    """Record a selling-price change made at goods receipt.

    A pack with any commercial record is price-managed: the database refuses a
    direct write to medication_packaging.selling_price (E-CAT-006), so the change
    is recorded as a new append-only price version instead, which the mirror
    trigger then reflects. A pack with no record yet keeps the legacy path, which
    still owns the column.

    The cost is deliberately NOT copied onto the price version: that column is
    NUMERIC(12,2) and the batch cost is 4 decimals, so writing it here would
    round it. The exact cost lives on the receipt price check row.
    """
    if not await catalog_price_service.pack_is_price_managed(session, pkg.id):
        await _update_packaging_selling_price(
            session,
            actor=actor,
            medication_id=medication_id,
            pkg=pkg,
            selling_price=selling_price,
        )
        return
    if pkg.selling_price == selling_price:
        return
    # A version is a snapshot of every commercial column, so the approved public
    # price has to be carried forward explicitly: dropping it here would silently
    # end the gap comparison for this pack from the next receipt onwards.
    open_version = await catalog_price_service.current_price(
        session, packaging_id=pkg.id, branch_id=batch.branch_id
    )
    await catalog_price_service.record_price(
        session,
        actor=actor,
        packaging_id=pkg.id,
        selling_price=selling_price,
        price_source="manual",
        public_price=open_version.public_price if open_version is not None else None,
        supplier_id=batch.supplier_id,
        note=f"receipt: batch {batch.batch_number}",
        commit=False,
    )
    await session.refresh(pkg)


async def _update_packaging_selling_price(
    session: AsyncSession,
    *,
    actor: User,
    medication_id: uuid.UUID,
    pkg: MedicationPackaging,
    selling_price: Decimal,
) -> None:
    """Update ONE explicit packaging level's selling_price and record
    MedicationPriceHistory. The level is always chosen by the caller — there is no
    "default level" guessing, so the price can never land on a different unit than
    the one the operator was looking at."""
    if pkg.selling_price != selling_price:
        session.add(
            MedicationPriceHistory(
                medication_id=medication_id,
                packaging_id=pkg.id,
                old_price=pkg.selling_price,
                new_price=selling_price,
                price_source="manual",
                created_by=actor.id,
            )
        )
        pkg.selling_price = selling_price
        pkg.price_source = "manual"
        pkg.price_updated_at = func.now()
        pkg.updated_by = actor.id


async def receive_stock(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    medication_id: uuid.UUID,
    batch_number: str,
    expiry_date: dt.date,
    quantity: Decimal,
    purchase_price: Decimal,
    selling_price: Decimal | None = None,
    supplier_id: uuid.UUID | None = None,
    reference_type: str = "manual",
    reference_id: uuid.UUID | None = None,
    gtin: str | None = None,
    serials: list[str] | None = None,
    shelf_location: str | None = None,
    packaging_id: uuid.UUID | None = None,
    public_price: Decimal | None = None,
    idempotency_key: str | None = None,
) -> MedicationBatch:
    """Receive one batch as a standalone atomic operation (commits).

    Without packaging_id, quantity/purchase_price are taken as the SMALLEST
    unit (back-compat + the GS1 per-pack path). With packaging_id, they are at
    that packaging level (e.g. boxes at 120/box) and are converted to the
    smallest unit for the batch ledger — same rule as PO receiving.

    When selling_price is provided (packaging_id is then required), that packaging
    level's selling_price is updated in the same transaction with a MedicationPriceHistory row."""
    if selling_price is not None and packaging_id is None:
        # The price belongs to ONE sale unit; guessing the "default" level would let a
        # direct API call reprice a box while the cost was entered per tablet.
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="selling_price requires packaging_id (the unit the price applies to).",
        )
    if public_price is not None:
        # Optional, and optional for a reason: a forced field gets guessed, and a
        # guess then becomes evidence. When it IS given it is money at 2 decimals.
        if public_price < 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative price.")
        if public_price != public_price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="public_price must have at most two decimal places.",
            )
    pkg: MedicationPackaging | None = None
    factor: Decimal = Decimal("1")
    if packaging_id is not None:
        pkg, factor = await _resolve_packaging(session, medication_id, packaging_id)
        # Validate what the operator typed BEFORE the pack conversion rounds it: a
        # 1.0004 box would otherwise become 1.000 smallest units with no complaint.
        _require_stored_precision(quantity, _QTY, "Quantity")
        _require_stored_precision(purchase_price, PURCHASE_PRICE_QUANT, "Purchase price")
        quantity = (quantity * factor).quantize(_QTY, rounding=ROUND_HALF_UP)
        purchase_price = (purchase_price / factor).quantize(
            PURCHASE_PRICE_QUANT, rounding=ROUND_HALF_UP
        )
    batch = await receive_batch(
        session,
        idempotency_key=idempotency_key,
        actor=actor,
        branch_id=branch_id,
        medication_id=medication_id,
        batch_number=batch_number,
        expiry_date=expiry_date,
        quantity=quantity,
        purchase_price=purchase_price,
        # A PERSON TYPED THIS ONE. receive_stock is the receive screen and the direct API receipt:
        # whatever the figure is, a human put it there, and that is what the column says.
        cost_source="manual",
        supplier_id=supplier_id,
        reference_type=reference_type,
        reference_id=reference_id,
        gtin=gtin,
        serials=serials,
        shelf_location=shelf_location,
    )
    # pkg is set whenever selling_price is (guarded at the top of this function).
    if selling_price is not None and pkg is not None:
        if selling_price < 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative price.")
        await _apply_receipt_selling_price(
            session,
            actor=actor,
            medication_id=medication_id,
            pkg=pkg,
            selling_price=selling_price,
            batch=batch,
        )
    if pkg is not None:
        # A price change above is either a pending column write (legacy path) or a
        # trigger-maintained mirror (price-managed path); flush, then read the
        # price actually in force before the margin is computed from it.
        await session.flush()
        await session.refresh(pkg)
        await receipt_price_service.assess_receipt(
            session,
            actor=actor,
            batch=batch,
            packaging_id=pkg.id,
            pack_factor=factor,
            selling_price=pkg.selling_price,
            public_price_observed=public_price,
        )
    await session.flush()
    await session.refresh(batch)
    return batch


async def update_batch_purchase_price(
    session: AsyncSession,
    *,
    actor: User,
    batch: MedicationBatch,
    purchase_price: Decimal,
    packaging_id: uuid.UUID | None = None,
    reason: str,
) -> MedicationBatch:
    """Correct a batch's unit purchase_price (audited as settings.changed).

    FORWARD-LOOKING ONLY: invoice lines already written keep the unit cost frozen
    in invoice_items.unit_cost, so this never changes reported profit for goods
    already sold — it affects stock valuation and sales made AFTER the correction.
    A non-blank reason is mandatory (it is a financial change, like an adjustment).
    """
    reason = reason.strip()
    if not reason:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A reason is required.")
    if purchase_price < 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative price.")
    if packaging_id is not None:
        _, factor = await _resolve_packaging(session, batch.medication_id, packaging_id)
        _require_stored_precision(purchase_price, PURCHASE_PRICE_QUANT, "Purchase price")
        purchase_price = (purchase_price / factor).quantize(
            PURCHASE_PRICE_QUANT, rounding=ROUND_HALF_UP
        )
    _require_stored_precision(purchase_price, PURCHASE_PRICE_QUANT, "Purchase price")
    # A CORRECTION IS A PERSON SAYING THE PRICE, so it is 'manual' even when the number does not
    # move: a lot whose cost nobody had recorded, confirmed at 0.00 by the pharmacist who knows it
    # was free, is no longer 'unknown' - somebody answered. The early return below still returns
    # without an audit row, because nothing changed in the money.
    cost_source_before = batch.cost_source
    batch.cost_source = "manual"
    if purchase_price == batch.purchase_price:
        return batch
    old_price = batch.purchase_price
    batch.purchase_price = purchase_price
    batch.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.SETTINGS_CHANGED,
        actor=actor,
        branch_id=batch.branch_id,
        entity_type="batch",
        entity_id=batch.id,
        metadata={
            "scope": "batch_purchase_price",
            "old_purchase_price": str(old_price),
            "new_purchase_price": str(purchase_price),
            "old_cost_source": cost_source_before,
            "new_cost_source": "manual",
            "reason": reason,
        },
    )
    await session.flush()
    await session.refresh(batch)
    return batch


async def _apply_batch_adjustment(
    session: AsyncSession,
    *,
    actor: User,
    batch: MedicationBatch,
    quantity_delta: Decimal,
    reason: str,
    reference_type: str = "manual",
    reference_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    idempotency_fingerprint: str | None = None,
) -> StockMovement:
    """Core adjustment WITHOUT committing: batch quantity + status transition,
    one 'adjustment' stock_movement, cache delta, audit — all in the CALLER's
    transaction. Returns the movement (flushed so its id is readable) so a
    composing feature (stocktake approval) can link the line to its ledger
    row. adjust_batch is the committing standalone wrapper.

    State rules (F1): active→depleted when quantity reaches 0; a depleted
    batch that regains positive quantity with a valid expiry returns to
    active. Cache rule: (new_qty if active else 0) − (old_qty if was active).
    """
    old_quantity = batch.quantity
    was_active = batch.status == "active"
    _require_stored_precision(quantity_delta, _QTY, "Quantity change")
    new_quantity = old_quantity + quantity_delta
    # A hold is a slice of the quantity, so a downward adjustment may not cut into
    # it: the units are physically there and somebody is still to decide about them.
    # Writing the adjustment anyway would either break the CHECK or, worse, quietly
    # sell stock that was meant to be inspected.
    if new_quantity < batch.held_quantity:
        raise ApiError(
            ErrorCode.STOCK_INSUFFICIENT,
            409,
            message=(
                f"{batch.held_quantity} unit(s) of this batch are held pending inspection; "
                "release or write them off before adjusting the batch below that."
            ),
        )
    if batch.status == "active" and new_quantity == 0:
        batch.status = "depleted"
    elif batch.status == "depleted" and new_quantity > 0 and batch.expiry_date >= pharmacy_today():
        batch.status = "active"
    batch.quantity = new_quantity
    batch.updated_by = actor.id
    # Recompute rather than nudge: the batch row is the truth and it has just moved.
    if batch.status == "active" or was_active:
        await recompute_cached_quantity(session, batch.branch_id, batch.medication_id)
    movement = StockMovement(
        branch_id=batch.branch_id,
        batch_id=batch.id,
        movement_type="adjustment",
        unit_cost=movement_unit_cost(batch),
        quantity_delta=quantity_delta,
        reference_type=reference_type,
        reference_id=reference_id,
        reason=reason.strip(),
        created_by=actor.id,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=idempotency_fingerprint,
    )
    session.add(movement)
    await session.flush()  # movement.id is read by composing callers
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=batch.branch_id,
        entity_type="batch",
        entity_id=batch.id,
        metadata={
            "delta": str(quantity_delta),
            "reason": reason.strip(),
            "reference_type": reference_type,
        },
    )
    return movement


async def adjust_batch(
    session: AsyncSession,
    *,
    actor: User,
    batch: MedicationBatch,
    quantity_delta: Decimal,
    reason: str,
    idempotency_key: str | None = None,
) -> MedicationBatch:
    """Manual adjustment (count correction/damage): movement + cache + audit — one tx."""
    if not reason.strip():
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Reason is required.")
    if quantity_delta == 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Zero adjustment.")
    if batch.quantity + quantity_delta < 0:
        raise ApiError(ErrorCode.STOCK_INSUFFICIENT, 409)

    # A DOUBLE-CLICK ADJUSTS TWICE (20261227000600). Ten damaged units become twenty off the
    # shelf and the report has two rows for one event. The movement is the effect, so the key
    # lives on it: a retry finds the movement it already wrote and returns the batch as it
    # stands, without applying the delta again. The lock goes first, or two concurrent retries
    # both find nothing.
    fingerprint_value = ""
    if idempotency_key is not None:
        from pharmaos_api.services import idempotency as idem

        await idem.lock(session, branch_id=batch.branch_id, actor_id=actor.id, key=idempotency_key)
        fingerprint_value = idem.fingerprint(
            {
                "batch_id": str(batch.id),
                "quantity_delta": str(quantity_delta),
                "reason": reason.strip(),
            }
        )
        existing = await idem.replay(
            session,
            StockMovement,
            branch_id=batch.branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=fingerprint_value,
            conflict_message=(
                "This Idempotency-Key was already used for a different adjustment. Send a new key."
            ),
        )
        if existing is not None:
            return batch

    await _apply_batch_adjustment(
        session,
        actor=actor,
        batch=batch,
        quantity_delta=quantity_delta,
        reason=reason,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=fingerprint_value or None,
    )
    await session.flush()
    await session.refresh(batch)
    return batch


async def set_batch_status(
    session: AsyncSession, *, actor: User, batch: MedicationBatch, status: str, reason: str
) -> MedicationBatch:
    """Change batch status. Quarantine removes the batch's quantity from the
    derived cache (a quarantined batch is not sellable stock) and audits."""
    if status not in _BATCH_STATUSES:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown status.")
    if status == batch.status:
        return batch

    was_countable = batch.status == "active"
    now_countable = status == "active"
    if was_countable and not now_countable:
        session.add(
            StockMovement(
                branch_id=batch.branch_id,
                batch_id=batch.id,
                movement_type="quarantine",
                # NO VALUE MOVES ON A QUARANTINE: the shelf keeps the box and only its sellability
                # changes, so there is nothing to price. NULL here is the truth, not a gap.
                unit_cost=None,
                quantity_delta=Decimal(0),  # physical qty unchanged; sellable stock changed
                reference_type="manual",
                reason=reason.strip() or status,
                created_by=actor.id,
            )
        )

    batch.status = status
    batch.updated_by = actor.id
    # AFTER the status lands: the recompute sums ACTIVE batches, so it has to read
    # the new status or it would copy the old sellable figure back into the cache.
    if was_countable != now_countable:
        await recompute_cached_quantity(session, batch.branch_id, batch.medication_id)
    if status == "quarantined":
        await audit_service.record(
            session,
            AuditAction.BATCH_QUARANTINED,
            actor=actor,
            branch_id=batch.branch_id,
            entity_type="batch",
            entity_id=batch.id,
            metadata={"reason": reason.strip() or "manual"},
        )
    await session.flush()
    await session.refresh(batch)
    return batch


async def write_off_damaged(
    session: AsyncSession,
    *,
    actor: User,
    batch_id: uuid.UUID,
    quantity: Decimal,
    reason: str,
    commit: bool = True,
    idempotency_key: str | None = None,
) -> dict[str, object]:
    """Destroy damaged units: they leave the lot, the hold and the damaged count together.

    Without this, a damaged return is stuck: `release_hold` refuses it (correctly) and
    an adjustment may not cut the lot below the hold (also correctly), so the units sit
    in `quantity` for ever and the pharmacy's stock is overstated by everything it has
    thrown away. The rule "a damaged return never becomes sellable" is right; a rule
    with no exit is a rule that quietly corrupts the count instead.

    The three figures move by the same amount, so `quantity - held_quantity` (sellable)
    does not change: these units were never sellable, and destroying them does not make
    them so. The movement carries a negative delta, so SUM(quantity_delta) still equals
    the stored count.
    """
    clean_reason = reason.strip()
    if not clean_reason:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A write-off needs a written reason; it is the record of destroyed stock.",
        )
    q = Decimal(quantity).quantize(_QTY, rounding=ROUND_HALF_UP)
    if q <= 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="A write-off takes a quantity above zero."
        )
    batch = await session.get(MedicationBatch, batch_id, with_for_update=True)
    if batch is None or batch.is_deleted:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Batch not found.")
    # THE KEY IS ANSWERED BEFORE THE STATE IS JUDGED, and the order is load-bearing: a retry of a
    # write-off that SUCCEEDED finds the damaged count already at zero, so any check that reads the
    # state first refuses the retry as "nothing damaged here" - a refusal that reports failure for a
    # success. Measured 27 Dec 2026: with the check first, the retry answered 422 while the first
    # call had answered 200.
    # A DOUBLE-CLICK DESTROYS THE STOCK TWICE. The units leave the lot, the hold and the damaged
    # count on each call, so a retried request takes them off the books a second time. The movement
    # is the effect, so the key lives on it (20261227000600) and a retry returns the batch as it
    # stands. The lock goes first, or two concurrent retries both find nothing.
    fingerprint_value = ""
    if idempotency_key is not None:
        from pharmaos_api.services import idempotency as idem

        await idem.lock(session, branch_id=batch.branch_id, actor_id=actor.id, key=idempotency_key)
        fingerprint_value = idem.fingerprint(
            {
                "batch_id": str(batch.id),
                "quantity": str(q),
                "reason": clean_reason,
                "kind": "damaged",
            }
        )
        existing = await idem.replay(
            session,
            StockMovement,
            branch_id=batch.branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=fingerprint_value,
            conflict_message=(
                "This Idempotency-Key was already used for a different write-off. Send a new key."
            ),
        )
        if existing is not None:
            return {
                "batch_id": str(batch.id),
                "quantity": str(batch.quantity),
                "held_quantity": str(batch.held_quantity),
                "damaged_quantity": str(batch.damaged_quantity),
                "sellable": str(batch.quantity - batch.held_quantity),
            }

    available = batch.damaged_quantity
    if q > available:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                f"{available} unit(s) of this batch are recorded as damaged; "
                f"the write-off asks for {q}."
            ),
            details={"damaged_quantity": str(available)},
        )

    batch.quantity = batch.quantity - q
    batch.held_quantity = batch.held_quantity - q
    batch.damaged_quantity = batch.damaged_quantity - q
    if batch.status == "active" and batch.quantity == 0:
        batch.status = "depleted"
    batch.updated_by = actor.id
    session.add(
        StockMovement(
            branch_id=batch.branch_id,
            batch_id=batch.id,
            movement_type="expiry_writeoff",
            unit_cost=movement_unit_cost(batch),
            quantity_delta=-q,
            reference_type="manual",
            # The cause is a field, not a prefix: a report groups by it and nobody can
            # type over it. The reason stays the sentence a person wrote.
            writeoff_cause="damaged",
            reason=clean_reason[:200],
            created_by=actor.id,
            idempotency_key=idempotency_key,
            idempotency_fingerprint=fingerprint_value or None,
        )
    )
    await recompute_cached_quantity(session, batch.branch_id, batch.medication_id)
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=batch.branch_id,
        entity_type="batch",
        entity_id=batch.id,
        metadata={
            "scope": "damaged_writeoff",
            "quantity": str(q),
            "reason": clean_reason,
            "damaged_after": str(batch.damaged_quantity),
        },
    )
    if commit:
        await settle(session)
    return {
        "batch_id": str(batch.id),
        "quantity": str(batch.quantity),
        "held_quantity": str(batch.held_quantity),
        "damaged_quantity": str(batch.damaged_quantity),
        "sellable": str(batch.quantity - batch.held_quantity),
    }


async def write_off_expired(
    session: AsyncSession,
    *,
    actor: User,
    batch_id: uuid.UUID,
    quantity: Decimal,
    reason: str,
    commit: bool = True,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    """Destroy expired units on a person's instruction, and take them out of the count.

    WHY THIS EXISTS, AND HOW IT DIFFERS FROM THE SWEEP. `expiry_sweep` runs unattended
    at boot: it flips ACTIVE past-expiry lots to 'expired' and writes one movement per
    lot with `quantity_delta 0`, because it cannot know whether the box is still on the
    shelf. So the sweep marks and leaves the units in the count, which is correct for a
    machine and useless for a pharmacist standing in front of a box that has to go in
    the bin. Without this, expired stock never leaves sellable stock on the record and
    the pharmacy's stock is overstated by everything it has thrown away.

    The distinction is the whole design: the sweep records what the system inferred, a
    human write-off records what a person asserted. Same movement type, same cause
    field, different delta, and `reference_type` says which one wrote it ('system' vs
    'manual') so a report can separate the two without either lying about the other.

    Expired units are not held: they sit in `quantity` and are excluded from selling by
    their status, not by a hold. So the count comes down and the hold does not move -
    except that the count may never fall below the hold, because the hold is a physical
    fact about units that are still in the shop. A written-off unit can never become
    sellable again: there is no path from here back into stock.
    """
    clean_reason = reason.strip()
    if not clean_reason:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A write-off needs a written reason; it is the record of destroyed stock.",
        )
    q = Decimal(quantity).quantize(_QTY, rounding=ROUND_HALF_UP)
    if q <= 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="A write-off takes a quantity above zero."
        )
    batch = await session.get(MedicationBatch, batch_id, with_for_update=True)
    if batch is None or batch.is_deleted:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Batch not found.")
    # THE KEY IS ANSWERED BEFORE THE STATE IS JUDGED, for the same measured reason as the damaged
    # write-off: a retry of a write-off that succeeded finds the count lower (or the lot depleted),
    # and a state-first check refuses the retry as a mistake.
    # A DOUBLE-CLICK DESTROYS THE STOCK TWICE, the same defect the damaged write-off had: the units
    # leave the count on each call. The movement carries the key (20261227000600), so a retry finds
    # what it already wrote and answers with the batch as it stands.
    fingerprint_value = ""
    if idempotency_key is not None:
        from pharmaos_api.services import idempotency as idem

        await idem.lock(session, branch_id=batch.branch_id, actor_id=actor.id, key=idempotency_key)
        fingerprint_value = idem.fingerprint(
            {
                "batch_id": str(batch.id),
                "quantity": str(q),
                "reason": clean_reason,
                "kind": "expired",
            }
        )
        existing = await idem.replay(
            session,
            StockMovement,
            branch_id=batch.branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=fingerprint_value,
            conflict_message=(
                "This Idempotency-Key was already used for a different write-off. Send a new key."
            ),
        )
        if existing is not None:
            return {
                "batch_id": str(batch.id),
                "quantity": str(batch.quantity),
                "held_quantity": str(batch.held_quantity),
                "sellable": str(batch.quantity - batch.held_quantity),
            }

    expired = batch.status == "expired" or (
        batch.expiry_date is not None and batch.expiry_date < pharmacy_today()
    )
    if not expired:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "This batch has not expired. An expired write-off is for stock past its "
                "date; anything else is an adjustment or a damaged write-off."
            ),
            details={"status": batch.status, "expiry_date": str(batch.expiry_date)},
        )
    writable = batch.quantity - batch.held_quantity
    if q > writable:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                f"{writable} unit(s) of this batch can be written off; the rest are held "
                f"and a write-off cannot strand a hold. The write-off asks for {q}."
            ),
            details={"writable": str(writable), "held_quantity": str(batch.held_quantity)},
        )

    batch.quantity = batch.quantity - q
    if batch.quantity == 0:
        batch.status = "depleted"
    batch.updated_by = actor.id
    session.add(
        StockMovement(
            branch_id=batch.branch_id,
            batch_id=batch.id,
            movement_type="expiry_writeoff",
            unit_cost=movement_unit_cost(batch),
            quantity_delta=-q,
            reference_type="manual",
            # The other cause of destruction, in the field a report groups by. The
            # sweep writes 'expired' too, and reference_type is what tells them apart.
            writeoff_cause="expired",
            reason=clean_reason[:200],
            created_by=actor.id,
            idempotency_key=idempotency_key,
            idempotency_fingerprint=fingerprint_value or None,
        )
    )
    await recompute_cached_quantity(session, batch.branch_id, batch.medication_id)
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=batch.branch_id,
        entity_type="batch",
        entity_id=batch.id,
        metadata={
            "scope": "expired_writeoff",
            "quantity": str(q),
            "reason": clean_reason,
            "quantity_after": str(batch.quantity),
        },
    )
    if commit:
        await settle(session)
    return {
        "batch_id": str(batch.id),
        "quantity": str(batch.quantity),
        "held_quantity": str(batch.held_quantity),
        "sellable": str(batch.quantity - batch.held_quantity),
    }


async def release_hold(
    session: AsyncSession,
    *,
    actor: User,
    batch: MedicationBatch,
    quantity: Decimal,
    reason: str,
) -> MedicationBatch:
    """Release held units back to sellable stock (movement + cache + audit, one tx).

    A customer return lands in the lot it was sold from with the returned units
    held (20261217001000). A pharmacist then inspects the pack, and this is that
    decision: those units become sellable again. Nothing physical moves, so the
    movement carries a delta of 0 and the reason - the same shape the quarantine
    movement uses, because both change what may be sold, not what is on the shelf.
    The movement type stays 'adjustment' rather than adding a tenth word to
    chk_movement_type and to every report that enumerates the vocabulary; the
    reason string and the audit row carry the distinction.
    """
    if quantity <= 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
    _require_stored_precision(quantity, _QTY, "Quantity")
    if not reason.strip():
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Reason is required.")
    if batch.status != "active":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Only an active batch can release held stock.",
        )
    # Damaged units are held for ever (20261218000100): they came back from a
    # customer in no state to sell, so the releasable pool is the hold MINUS them.
    # This is the one path a held unit has back to the shelf, so the floor lives
    # here instead of being trusted to the caller.
    releasable = batch.held_quantity - batch.damaged_quantity
    if quantity > releasable:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                f"Only {releasable} unit(s) of this batch can be released; "
                f"{batch.damaged_quantity} came back damaged and never become sellable."
            ),
        )
    batch.held_quantity = batch.held_quantity - quantity
    batch.updated_by = actor.id
    session.add(
        StockMovement(
            branch_id=batch.branch_id,
            batch_id=batch.id,
            movement_type="adjustment",
            # A RELEASE MOVES NO VALUE: the units were held, not gone, and the shelf total never
            # changed. NULL is what that is.
            unit_cost=None,
            quantity_delta=Decimal(0),  # physical qty unchanged; sellable stock changed
            reference_type="manual",
            reason=f"hold_released: {reason.strip()}",
            created_by=actor.id,
        )
    )
    await recompute_cached_quantity(session, batch.branch_id, batch.medication_id)
    await audit_service.record(
        session,
        AuditAction.STOCK_ADJUSTED,
        actor=actor,
        branch_id=batch.branch_id,
        entity_type="batch",
        entity_id=batch.id,
        metadata={
            "scope": "hold_released",
            "quantity": str(quantity),
            "held_after": str(batch.held_quantity),
            "reason": reason.strip(),
        },
    )
    await session.flush()
    await session.refresh(batch)
    return batch


async def update_stock_settings(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    medication_id: uuid.UUID,
    reorder_point: Decimal | None | Any = _UNSET,
    min_stock_level: Decimal | None | Any = _UNSET,
    max_stock_level: Decimal | None | Any = _UNSET,
    shelf_location: str | None | Any = _UNSET,
) -> dict[str, object]:
    """Set per-medication stock thresholds + shelf slot on the derived cache row.

    This touches NO quantity (batches stay the sole truth — CLAUDE.md rule 15),
    so no stock_movement is written; the change is audited as settings-changed
    WITH old/new values in the same transaction.
    Missing cache row is created with quantity 0 (medication known but never
    received). At least one field must be provided.

    ABSENT vs EXPLICIT NULL, for every field including the three numbers. The
    router passes _UNSET when the key is absent from the payload, and that means
    NO CHANGE; an explicit null means CLEAR to NULL. A form cannot otherwise
    express "make this empty": with COALESCE on the numeric columns, clearing a
    box on screen sent null and the stored number survived, so the screen and
    the record disagreed. The two halves are pinned by
    test_clearing_a_threshold_writes_null and
    test_omitting_a_threshold_leaves_it_alone.

    Shelf contract (M2): an explicit null/"" clears to NULL after normalization;
    anything else is normalized FIRST (a-3 -> A3) then pattern-checked (E-VAL-001 on failure)."""
    reorder_provided = reorder_point is not _UNSET
    min_provided = min_stock_level is not _UNSET
    max_provided = max_stock_level is not _UNSET
    for label, value, provided in (
        ("reorder_point", reorder_point, reorder_provided),
        ("min_stock_level", min_stock_level, min_provided),
        ("max_stock_level", max_stock_level, max_provided),
    ):
        if provided and value is not None and value < 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message=f"{label} must be >= 0.")
    shelf_provided = shelf_location is not _UNSET
    shelf = normalize_shelf_location(cast("str | None", shelf_location)) if shelf_provided else None
    if not (reorder_provided or min_provided or max_provided or shelf_provided):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Nothing to update.")
    medication = (
        await session.execute(
            select(Medication).where(
                Medication.id == medication_id, Medication.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if medication is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Medication not found.")
    branch = await session.get(Branch, branch_id)
    if branch is None or branch.is_deleted or not branch.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")
    current = (
        (
            await session.execute(
                text(
                    "SELECT shelf_location, reorder_point, min_stock_level, max_stock_level "
                    "FROM branch_inventory "
                    "WHERE branch_id = :b AND medication_id = :m AND NOT is_deleted"
                ).bindparams(b=branch_id, m=medication_id)
            )
        )
        .mappings()
        .first()
    )
    old_shelf = current["shelf_location"] if current else None
    # THE CEILING IS CHECKED AGAINST THE EFFECTIVE TRIGGER, NOT AGAINST THE MINIMUM.
    # The suggestion is capped at max - on_hand, and the trigger is
    # COALESCE(reorder_point, min_stock_level, 0). A ceiling between the minimum and the reorder
    # point passes a max >= min check and still cannot clear the trigger: the row stays low and
    # orders one unit at a time forever. So the pair that has to be coherent is (ceiling, trigger),
    # and the message names which of the two numbers the ceiling is below.
    effective_reorder = (
        reorder_point if reorder_provided else (current["reorder_point"] if current else None)
    )
    effective_min = (
        min_stock_level if min_provided else (current["min_stock_level"] if current else None)
    )
    trigger = (
        effective_reorder
        if effective_reorder is not None and effective_reorder > 0
        else (effective_min or Decimal(0))
    )
    # THE ORDER POINT MUST NOT SIT BELOW THE SAFETY STOCK. Below means the trigger fires after the
    # buffer is already spent: stock falls under the safety stock first and only then is anyone
    # told to order. Equal is legal on purpose - with the order point AT the safety stock you
    # reorder the moment you touch the buffer, and that is also what an EMPTY order point means,
    # because the shortage query falls back to the safety stock. A rule that refused equal would
    # refuse the number the product already uses when the field is blank.
    # Effective values (stored or supplied), unlike the ceiling rule below: BOTH numbers are on the
    # settings form, so either one can be edited and there is no dead end to avoid. Zero counts as
    # unset, the same way the shortage query treats it.
    if (
        effective_reorder is not None
        and effective_min is not None
        and effective_reorder > 0
        and effective_min > 0
        and effective_reorder < effective_min
    ):
        raise ApiError(
            ErrorCode.STOCK_REORDER_BELOW_SAFETY,
            422,
            details={
                "reorder_point": str(effective_reorder),
                "min_stock_level": str(effective_min),
            },
        )
    # THE REFUSAL IS ABOUT THE PAIR THE CALLER SENDS, NOT ABOUT A STORED CEILING.
    # The stock settings form no longer offers a ceiling field, so a ceiling saved earlier (by the
    # catalogue import, or by an API client) can sit below a trigger the pharmacist raises today.
    # Comparing against that stored value would refuse an edit with no way to satisfy it: the
    # number the message names is not on the form. So only a ceiling supplied in this request is
    # checked. A stored ceiling is inert data - nothing computes with it since the suggestion
    # stopped being capped - and lifting or rewriting it behind the user's back would be a silent
    # write. When a caller sends both numbers, the pair still has to be coherent.
    if (
        max_provided
        and max_stock_level is not None
        and max_stock_level > 0
        and max_stock_level < trigger
    ):
        below = (
            "reorder_point" if effective_reorder and effective_reorder > 0 else "min_stock_level"
        )
        raise ApiError(
            ErrorCode.STOCK_CEILING_BELOW_TRIGGER,
            422,
            details={"field": below, "ceiling": str(max_stock_level), "trigger": str(trigger)},
        )
    row = (
        (
            await session.execute(
                text("""
                INSERT INTO branch_inventory
                    (branch_id, medication_id, cached_quantity, reorder_point,
                     min_stock_level, max_stock_level, shelf_location, created_by)
                VALUES (:b, :m, 0, :reorder, :min, :max, :shelf_ins, :actor)
                ON CONFLICT (branch_id, medication_id) DO UPDATE SET
                    reorder_point = CASE WHEN :reorder_set
                                         THEN CAST(:reorder AS NUMERIC)
                                         ELSE branch_inventory.reorder_point END,
                    min_stock_level = CASE WHEN :min_set
                                           THEN CAST(:min AS NUMERIC)
                                           ELSE branch_inventory.min_stock_level END,
                    max_stock_level = CASE WHEN :max_set
                                           THEN CAST(:max AS NUMERIC)
                                           ELSE branch_inventory.max_stock_level END,
                    shelf_location = CASE WHEN :shelf_set
                                          THEN CAST(:shelf AS VARCHAR)
                                          ELSE branch_inventory.shelf_location END,
                    updated_by = :actor
                RETURNING id, cached_quantity, reorder_point,
                          min_stock_level, max_stock_level, shelf_location
                """).bindparams(
                    b=branch_id,
                    m=medication_id,
                    reorder=reorder_point if reorder_provided else None,
                    min=min_stock_level if min_provided else None,
                    max=max_stock_level if max_provided else None,
                    reorder_set=reorder_provided,
                    min_set=min_provided,
                    max_set=max_provided,
                    shelf_ins=shelf if shelf_provided else None,
                    shelf=shelf,
                    shelf_set=shelf_provided,
                    actor=actor.id,
                )
            )
        )
        .mappings()
        .first()
    )
    if row is None:  # pragma: no cover — the upsert always returns its row
        raise RuntimeError("stock settings upsert returned no row")
    metadata: dict[str, object] = {
        "scope": "stock_settings",
        "reorder_point": (
            str(reorder_point) if reorder_provided and reorder_point is not None else None
        ),
        "min_stock_level": (
            str(min_stock_level) if min_provided and min_stock_level is not None else None
        ),
        "max_stock_level": (
            str(max_stock_level) if max_provided and max_stock_level is not None else None
        ),
    }
    if shelf_provided:
        metadata["shelf_location_old"] = old_shelf
        metadata["shelf_location"] = shelf
    await audit_service.record(
        session,
        AuditAction.SETTINGS_CHANGED,
        actor=actor,
        branch_id=branch_id,
        entity_type="medication",
        entity_id=medication_id,
        metadata=metadata,
    )
    await session.flush()
    return {
        "branch_id": str(branch_id),
        "medication_id": str(medication_id),
        "cached_quantity": str(row["cached_quantity"]),
        "reorder_point": str(row["reorder_point"]) if row["reorder_point"] is not None else None,
        "min_stock_level": (
            str(row["min_stock_level"]) if row["min_stock_level"] is not None else None
        ),
        "max_stock_level": (
            str(row["max_stock_level"]) if row["max_stock_level"] is not None else None
        ),
        "shelf_location": row["shelf_location"],
    }


# --------------------------- shelf bulk import (M5) ---------------------------

SHELF_IMPORT_MAX_BYTES = 2 * 1024 * 1024
SHELF_IMPORT_MAX_ROWS = 2000
SHELF_IMPORT_COLUMNS = ("barcode_or_name", "shelf")


async def _resolve_import_medication(
    session: AsyncSession, key: str
) -> tuple[uuid.UUID | None, str | None]:
    """Deterministic medication resolution for one import key.

    Barcode exact match first; otherwise an EXACT (case-insensitive, no
    wildcards) trade_name / trade_name_ar match. Returns (id, None) on a
    unique hit, else (None, 'unknown_medication' | 'ambiguous_name').
    Fuzzy/trigram matching is deliberately NOT used — a slot must never
    land on a guessed medication."""
    hit = (
        await session.execute(
            text(
                "SELECT bc.medication_id FROM medication_barcodes bc "
                "JOIN medications m ON m.id = bc.medication_id "
                "WHERE bc.barcode = :k AND NOT bc.is_deleted AND NOT m.is_deleted"
            ).bindparams(k=key)
        )
    ).scalar_one_or_none()
    if hit is not None:
        return hit, None
    names = (
        (
            await session.execute(
                text(
                    "SELECT id FROM medications WHERE NOT is_deleted "
                    "AND (trade_name ILIKE :k OR trade_name_ar ILIKE :k)"
                ).bindparams(k=key)
            )
        )
        .scalars()
        .all()
    )
    unique = list(dict.fromkeys(names))
    if len(unique) == 1:
        return unique[0], None
    if not unique:
        return None, "unknown_medication"
    return None, "ambiguous_name"


async def import_shelf_locations(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    rows: list[dict[str, str]],
    dry_run: bool = True,
) -> dict[str, object]:
    """Bulk shelf assignment from parsed spreadsheet rows.

    Contract (M5): dry_run validates everything and writes nothing; execute
    FULLY re-validates (a preview may be stale) then applies best-effort
    per-row through update_stock_settings — one raced row never rolls back
    the rest. Audit granularity is per-row settings.changed (each slot
    assignment is its own settings change) plus the summary counts returned
    here. Quantity is never touched (drift stays clean by construction).
    Rows for catalog medications with no cache row yet create a 0-quantity
    slot row — consistent with PATCH, never a phantom batch."""
    branch = await session.get(Branch, branch_id)
    if branch is None or branch.is_deleted or not branch.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")

    parsed: list[dict[str, object]] = []
    for i, raw in enumerate(rows):
        excel_row = i + 2  # 1-based + header row
        key = (raw.get("barcode_or_name") or "").strip()
        shelf_raw = (raw.get("shelf") or "").strip()
        if not key:
            parsed.append({"row": excel_row, "ok": False, "reason": "empty_key"})
            continue
        try:
            code = normalize_shelf_location(shelf_raw or None)
        except ApiError:
            parsed.append(
                {
                    "row": excel_row,
                    "key": key,
                    "shelf": shelf_raw,
                    "ok": False,
                    "reason": "invalid_shelf",
                }
            )
            continue
        if code is None:
            parsed.append(
                {
                    "row": excel_row,
                    "key": key,
                    "shelf": shelf_raw,
                    "ok": False,
                    "reason": "empty_shelf",
                }
            )
            continue
        med_id, err = await _resolve_import_medication(session, key)
        if err is not None or med_id is None:
            parsed.append(
                {
                    "row": excel_row,
                    "key": key,
                    "shelf": code,
                    "ok": False,
                    "reason": err or "unknown_medication",
                }
            )
            continue
        parsed.append(
            {"row": excel_row, "key": key, "shelf": code, "ok": True, "medication_id": med_id}
        )

    # Same medication twice in one file (even with the same slot): reject
    # every occurrence — no silent last-wins.
    seen: dict[uuid.UUID, int] = {}
    for p in parsed:
        if p["ok"]:
            mid = cast("uuid.UUID", p["medication_id"])
            seen[mid] = seen.get(mid, 0) + 1
    dupes = {mid for mid, n in seen.items() if n > 1}
    if dupes:
        for p in parsed:
            if p["ok"] and p["medication_id"] in dupes:
                p["ok"] = False
                p["reason"] = "duplicate_in_file"

    rejected = [
        {
            "row": p["row"],
            "key": p.get("key"),
            "shelf": p.get("shelf"),
            "code": "E-VAL-001",
            "reason": p["reason"],
        }
        for p in parsed
        if not p["ok"]
    ]
    valid = [p for p in parsed if p["ok"]]
    # Resolved once for both modes: the preview reports what WOULD be applied and the
    # execute reports what was resolvable before the writes, and both need the names.
    names: dict[uuid.UUID, tuple[str, str | None]] = {}
    if valid:
        name_rows = (
            await session.execute(
                select(Medication.id, Medication.trade_name, Medication.trade_name_ar).where(
                    Medication.id.in_([p["medication_id"] for p in valid])
                )
            )
        ).all()
        names = {r[0]: (r[1], r[2]) for r in name_rows}
    if dry_run:
        return {
            "branch_id": str(branch_id),
            "dry_run": True,
            "total": len(rows),
            # One shape for both modes. A preview applies nothing, so `applied` is 0 and
            # `rows` is empty - present rather than absent, because a body that drops keys
            # in one mode makes the screen branch on presence and get the mode nobody
            # tested. `valid`/`valid_count` say what WOULD be applied.
            "applied": 0,
            "rows": [],
            "valid_count": len(valid),
            "valid": [
                {
                    "row": p["row"],
                    "medication_id": str(p["medication_id"]),
                    "trade_name": names.get(cast("uuid.UUID", p["medication_id"]), ("?", None))[0],
                    "trade_name_ar": names.get(cast("uuid.UUID", p["medication_id"]), ("?", None))[
                        1
                    ],
                    "shelf": p["shelf"],
                }
                for p in valid
            ],
            "rejected": rejected,
        }

    applied: list[dict[str, object]] = []
    apply_errors: list[dict[str, object]] = list(rejected)
    for p in valid:
        try:
            await update_stock_settings(
                session,
                actor=actor,
                branch_id=branch_id,
                medication_id=cast("uuid.UUID", p["medication_id"]),
                shelf_location=cast("str", p["shelf"]),
            )
        except ApiError as e:
            apply_errors.append(
                {
                    "row": p["row"],
                    "key": p.get("key"),
                    "shelf": p.get("shelf"),
                    "code": e.code,
                    "reason": "apply_failed",
                }
            )
            continue
        med = await session.get(Medication, cast("uuid.UUID", p["medication_id"]))
        applied.append(
            {
                "row": p["row"],
                "medication_id": str(p["medication_id"]),
                "trade_name": med.trade_name if med else "?",
                "trade_name_ar": med.trade_name_ar if med else None,
                "shelf": p["shelf"],
            }
        )
    # By the file's own sequence, numerically. This was sorted by str(row), which reads
    # 10, 100, 101, 102, 11 - a list a pharmacy fixing a spreadsheet cannot work down, and it
    # only showed up in the execute path: the preview returns the rows in the order they were
    # read, so the two modes disagreed about the same file.
    apply_errors.sort(key=lambda e: int(e["row"]))
    return {
        "branch_id": str(branch_id),
        "dry_run": False,
        "total": len(rows),
        "applied": len(applied),
        "rows": applied,
        # The preview's fields, present in this mode too for the same reason: what was
        # resolvable before the writes, whether or not each write then landed.
        "valid_count": len(valid),
        "valid": [
            {
                "row": p["row"],
                "medication_id": str(p["medication_id"]),
                "trade_name": names.get(cast("uuid.UUID", p["medication_id"]), ("?", None))[0],
                "trade_name_ar": names.get(cast("uuid.UUID", p["medication_id"]), ("?", None))[1],
                "shelf": p["shelf"],
            }
            for p in valid
        ],
        "rejected": apply_errors,
    }


async def received_medication_ids(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_ids: Collection[uuid.UUID],
) -> set[str]:
    """The ids of these products that have at least one batch row at this branch.

    A product the pharmacy added to its catalogue and has never received has no batch row and no
    cache row. That is a different fact from "there are none left": a product received and sold
    out keeps its batch rows at quantity 0 and its cache row, and it is empty, not new. The
    catalogue says which one it is looking at, and the till answers with E-STK-009 rather than
    E-STK-001 for the one that was never stocked.
    """
    unique_ids = list(dict.fromkeys(medication_ids))
    if not unique_ids:
        return set()
    rows = (
        await session.execute(
            select(MedicationBatch.medication_id)
            .where(
                MedicationBatch.branch_id == branch_id,
                MedicationBatch.medication_id.in_(unique_ids),
                MedicationBatch.is_deleted.is_(False),
            )
            .distinct()
        )
    ).scalars()
    return {str(mid) for mid in rows}


async def get_cached_quantity(
    session: AsyncSession, *, branch_id: uuid.UUID, medication_id: uuid.UUID
) -> Decimal | None:
    """The figure every list screen reads for one product, or None when there is no row.

    None and zero are different facts and this keeps them apart: no row means the branch has
    never had a record of the product, a row saying 0 means it has and there is none. The sell
    gate only asks this question when the batch rows came up short, to tell a plain shortage
    from a cache that disagrees with them.
    """
    row = (
        (
            await session.execute(
                text(
                    "SELECT cached_quantity FROM branch_inventory "
                    "WHERE branch_id = :b AND medication_id = :m AND NOT is_deleted"
                ),
                {"b": branch_id, "m": medication_id},
            )
        )
        .scalars()
        .first()
    )
    return Decimal(row) if row is not None else None


async def drift_check(session: AsyncSession, branch_id: uuid.UUID) -> list[dict[str, str]]:
    """Compare cache vs. truth. Returns drifted rows (empty = invariant holds)."""
    rows = (await session.execute(text("""
                SELECT COALESCE(c.medication_id, t.medication_id) AS medication_id,
                       COALESCE(c.cached_quantity, 0) AS cached,
                       COALESCE(t.truth, 0) AS truth
                FROM (SELECT medication_id, cached_quantity FROM branch_inventory
                      WHERE branch_id = :b AND NOT is_deleted) c
                FULL OUTER JOIN (
                    SELECT medication_id, SUM(quantity - held_quantity) AS truth
                    FROM medication_batches
                    WHERE branch_id = :b AND NOT is_deleted AND status = 'active'
                    GROUP BY medication_id) t
                  ON t.medication_id = c.medication_id
                WHERE COALESCE(c.cached_quantity, 0) <> COALESCE(t.truth, 0)
                """).bindparams(b=branch_id))).all()
    return [{"medication_id": str(r[0]), "cached": str(r[1]), "truth": str(r[2])} for r in rows]


async def rebuild_cache(session: AsyncSession, branch_id: uuid.UUID) -> int:
    """Rebuild the derived cache from batch truth (periodic + at boot). Returns row count."""
    await session.execute(text("""
            INSERT INTO branch_inventory (branch_id, medication_id, cached_quantity)
            SELECT :b, medication_id, SUM(quantity - held_quantity) FROM medication_batches
            WHERE branch_id = :b AND NOT is_deleted AND status = 'active'
            GROUP BY medication_id
            ON CONFLICT (branch_id, medication_id)
            DO UPDATE SET cached_quantity = EXCLUDED.cached_quantity
            """).bindparams(b=branch_id))
    # Zero out cache rows whose truth disappeared (e.g. all batches quarantined).
    await session.execute(text("""
            UPDATE branch_inventory bi SET cached_quantity = 0
            WHERE bi.branch_id = :b AND bi.cached_quantity <> 0 AND NOT EXISTS (
                SELECT 1 FROM medication_batches mb
                WHERE mb.branch_id = :b AND mb.medication_id = bi.medication_id
                  AND NOT mb.is_deleted AND mb.status = 'active'
                GROUP BY mb.medication_id HAVING SUM(mb.quantity - mb.held_quantity) <> 0)
            """).bindparams(b=branch_id))
    await session.flush()
    count = (
        await session.execute(
            text("SELECT COUNT(*) FROM branch_inventory WHERE branch_id = :b").bindparams(
                b=branch_id
            )
        )
    ).scalar_one()
    return int(count)


async def heal_cache_drift(session: AsyncSession) -> dict[str, dict[str, object]]:
    """Rebuild the derived cache wherever it disagrees with batch truth. Per-branch summary.

    THE REPAIR USED TO RUN ONLY AT BOOT, and a pharmacy does not restart its server between
    sales: drift that arrived mid-day - a partial restore, a support person's SQL fix, a
    hand-run script - stayed on every list screen until the next restart, while the till
    refused the sale. `boot_check_and_heal` and the periodic task in main.py both call this,
    so the cadence and the boot path cannot drift apart.

    Rebuilding is always safe because the cache holds nothing the batch rows do not: it is a
    copy, and this re-copies it. The caller logs what was repaired - a silent repair of a
    number somebody wrote by hand would hide the event that needs explaining.
    """
    branch_ids = (
        (await session.execute(select(Branch.id).where(Branch.is_deleted.is_(False))))
        .scalars()
        .all()
    )
    summary: dict[str, dict[str, object]] = {}
    for branch_id in branch_ids:
        drift = await drift_check(session, branch_id)
        residual = len(drift)
        if drift:
            await rebuild_cache(session, branch_id)
            # ONE RE-CHECK, because this runs beside live sales. The rebuild sums the batch rows
            # as the statement sees them, so a sale that commits between that read and this
            # upsert can leave the row holding a sum that is one sale stale - the heal would
            # then have written the very disagreement it repairs. A second pass closes that
            # window; `residual` is what is STILL wrong after it, which is the only figure that
            # means somebody is rewriting the column as fast as it is repaired.
            residual = len(await drift_check(session, branch_id))
            if residual:
                await rebuild_cache(session, branch_id)
                residual = len(await drift_check(session, branch_id))
        stale_shortages: list[str] = []
        if drift:
            # THE ALERT THE HEAL DOES NOT CLEAR, REPORTED RATHER THAN LEFT. A shortage row is
            # opened from the cached figure (`shortage_service.sync_auto`) and closed only by a
            # RECEIVE (`close_on_receive`), so a row that a drifted cache opened stays open after
            # the cache is repaired - a pharmacist chasing stock that was never missing. The
            # state machine has no honest status for "the record was wrong", so the heal does not
            # invent one: it names the rows so the caller can say so, and the shortages screen
            # owns the transition.
            # fmt: off  (black splits the closing paren away from its noqa; the suppression
            #            only holds where ruff reports the finding, so this block keeps its shape)
            stale_shortages = [
                str(row)
                for row in (
                    await session.execute(
                        text(f"""
                            SELECT s.id
                            FROM shortage_items s
                            JOIN branch_inventory bi
                              ON bi.branch_id = s.branch_id AND bi.medication_id = s.medication_id
                            WHERE s.branch_id = :b AND s.kind = 'pharmacy'
                              AND s.source LIKE 'auto\\_%' AND s.status IN ('open', 'ordered')
                              AND NOT s.is_deleted AND NOT bi.is_deleted
                              AND (CASE WHEN {_LOW_THRESHOLD} > 0
                                        THEN bi.cached_quantity >= {_LOW_THRESHOLD}
                                        ELSE bi.cached_quantity > 0 END)
                            """).bindparams(  # noqa: S608 (fragment is a module constant)
                            b=branch_id
                        )
                    )
                )
                .scalars()
                .all()
            ]
            # fmt: on
        summary[str(branch_id)] = {
            "drifted": len(drift),
            "healed": bool(drift),
            "medications": [row["medication_id"] for row in drift],
            "residual": residual,
            "stale_shortages": stale_shortages,
        }
    return summary


async def get_batch(
    session: AsyncSession,
    batch_id: uuid.UUID,
    *,
    for_update: bool = False,
    branch_id: uuid.UUID | None = None,
) -> MedicationBatch:
    """Fetch a live batch, optionally under a row lock and/or branch-scoped.

    Mutating callers MUST pass for_update=True: the adjust/status paths are
    read-modify-write on an ABSOLUTE quantity, so an unlocked read races any
    concurrent sale (lost update). With the lock, the ordering matches the
    sale path exactly — batch row first, then branch_inventory (the
    recompute_cached_quantity upsert) — so adjust-vs-sale cannot deadlock."""
    stmt = select(MedicationBatch).where(
        MedicationBatch.id == batch_id, MedicationBatch.is_deleted.is_(False)
    )
    if branch_id is not None:
        stmt = stmt.where(MedicationBatch.branch_id == branch_id)
    if for_update:
        stmt = stmt.with_for_update()
    batch = (await session.execute(stmt)).scalar_one_or_none()
    if batch is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Batch not found.")
    return batch


# --------------------------- read models (UI screens) ---------------------------


async def nearest_expiry(
    session: AsyncSession, *, branch_id: uuid.UUID, medication_id: uuid.UUID
) -> tuple[dt.date, int] | None:
    """The expiry date a sale would pick first (FEFO), and the days left on it.

    Same filter as ``create_sale``: active, non-deleted, non-expired batches with
    stock. The till asks this at scan time so the cashier can tell the customer
    BEFORE the money is taken, not after the invoice is printed.
    """
    today = pharmacy_today()
    expiry = (
        await session.execute(
            select(MedicationBatch.expiry_date)
            .where(
                MedicationBatch.branch_id == branch_id,
                MedicationBatch.medication_id == medication_id,
                MedicationBatch.is_deleted.is_(False),
                MedicationBatch.status == "active",
                MedicationBatch.quantity > 0,
                MedicationBatch.expiry_date >= today,
            )
            .order_by(MedicationBatch.expiry_date, MedicationBatch.received_at, MedicationBatch.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if expiry is None:
        return None
    return expiry, (expiry - today).days


def near_expiry_level(days_left: int) -> str | None:
    """The bucket the alert rules already use: 0-30 critical, 31-90 warning."""
    if days_left <= NEAR_EXPIRY_CRITICAL_DAYS:
        return "critical"
    if days_left <= NEAR_EXPIRY_WARNING_DAYS:
        return "warning"
    return None


async def get_ledger_quantity_map(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_ids: Collection[uuid.UUID],
) -> dict[str, Decimal]:
    """The count as the LEDGER holds it, per medication, for the POS to say out loud.

    `get_sellable_stock_map` answers "what can be sold from here", and it clamps:
    a lot at or below zero contributes nothing, because a counter cannot sell from a
    shelf that is not there. That clamp is right for the counter and WRONG to leave
    unqualified, because after an over-sale the stored count is negative and the
    screen would otherwise imply the count is zero - the opposite of the record (20261218000300).

    So this is the same sum WITHOUT the positivity filter: active, non-deleted,
    non-expired lots, quantity minus held, negative when sales exceeded the count.
    The POS shows it only when it IS negative, which is the one case where the two figures disagree.
    """
    unique_ids = list(dict.fromkeys(medication_ids))
    if not unique_ids:
        return {}
    today = pharmacy_today()
    stmt = (
        select(
            MedicationBatch.medication_id,
            func.coalesce(func.sum(MedicationBatch.quantity - MedicationBatch.held_quantity), 0),
        )
        .where(
            MedicationBatch.branch_id == branch_id,
            MedicationBatch.medication_id.in_(unique_ids),
            MedicationBatch.is_deleted.is_(False),
            MedicationBatch.status == "active",
            MedicationBatch.expiry_date >= today,
        )
        .group_by(MedicationBatch.medication_id)
    )
    return {str(med_id): Decimal(qty) for med_id, qty in (await session.execute(stmt)).all()}


def sellable_stock_subquery(branch_id: uuid.UUID) -> Any:
    """(medication_id, on_hand) per medication for one branch, as a joinable subquery.

    Matches ``sales_service.create_sale`` exactly: active, non-deleted,
    non-expired (``expiry_date >= pharmacy_today()``) batches with positive
    SELLABLE quantity - held units are inside the lot but are not for sale (20261217001000).

    ONE DEFINITION, TWO READERS. ``get_sellable_stock_map`` fills the catalogue's
    stock column from this subquery, and the catalogue list joins it to sort by
    stock. Ordering by a second copy of these conditions is how "sellable stock"
    would come to mean two things: the column would say 12 while the order said a
    different 12. Anything that changes what sellable means changes it here.
    """
    today = pharmacy_today()
    return (
        select(
            MedicationBatch.medication_id.label("medication_id"),
            func.coalesce(
                func.sum(MedicationBatch.quantity - MedicationBatch.held_quantity), 0
            ).label("on_hand"),
        )
        .where(
            MedicationBatch.branch_id == branch_id,
            MedicationBatch.is_deleted.is_(False),
            MedicationBatch.status == "active",
            MedicationBatch.expiry_date >= today,
            MedicationBatch.quantity > MedicationBatch.held_quantity,
        )
        .group_by(MedicationBatch.medication_id)
        .subquery()
    )


async def stock_truth_for(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_ids: Collection[uuid.UUID],
) -> dict[str, tuple[Decimal, Decimal]]:
    """(on_hand, sellable) per medication for ONE PAGE of ids, in a single grouped read.

    Two facts, and the list screen needs both because it is asked two questions:

    * ``on_hand`` is the cache's own definition - active, non-deleted batches, quantity minus
      held - which is exactly what ``drift_check`` sums. Comparing ``cached_quantity`` with
      THIS number is what makes a disagreement flag mean real drift, and not the ordinary
      difference between stock that exists and stock that can be sold.
    * ``sellable`` is the gate's definition: the same sum minus expired lots and minus lots
      whose sellable part is already held. It is what the till can dispense, and it is lower
      than ``on_hand`` for every product that has expired stock on the shelf - which is a fact
      about the shelf, not a defect in the records.

    Collapsing the two into one number would make the inventory list answer either the
    stocktake question or the till question, and it is asked both.
    """
    unique_ids = list(dict.fromkeys(medication_ids))
    if not unique_ids:
        return {}
    today = pharmacy_today()
    rows = (
        await session.execute(
            text(f"""
                SELECT mb.medication_id AS medication_id,
                       COALESCE(SUM(mb.quantity - mb.held_quantity), 0) AS on_hand,
                       COALESCE(SUM(CASE WHEN {SELLABLE_BATCH_SQL}
                           THEN mb.quantity - mb.held_quantity ELSE 0 END), 0) AS sellable
                FROM medication_batches mb
                WHERE mb.branch_id = :b AND NOT mb.is_deleted AND mb.status = 'active'
                  AND mb.medication_id IN :ids
                GROUP BY mb.medication_id
                """).bindparams(bindparam("ids", expanding=True)),  # noqa: S608 (constant)
            {"b": branch_id, "ids": unique_ids, "today": today},
        )
    ).all()
    found = {str(r[0]): (Decimal(r[1]), Decimal(r[2])) for r in rows}
    return {str(mid): found.get(str(mid), (Decimal(0), Decimal(0))) for mid in unique_ids}


async def pricing_summary(session: AsyncSession) -> dict[str, int]:
    """How many of the levels the till can sell carry a price it can actually charge.

    THE PANEL'S OTHER BLIND SPOT. `catalog` asks whether the pharmacy has items and `stock` asks
    whether any of them is on a shelf; neither asks whether the price on the level the till would
    add to a line is above zero. An imported catalogue routinely arrives without prices - the
    supplier file carries packs and names, not the pharmacy's own retail price - and a shelf of
    zero-priced items rings up at zero, which is a sale that costs the pharmacy its stock and its
    margin and looks like a normal sale on every report.

    The level set is the one `search_pos_catalog` sells from: a packaging row that is sellable and
    not deleted, on a medication that is active and not deleted. A price of exactly zero counts as
    unpriced, and so does a negative one: both are "no price was ever set here", and the second is
    a data error the same screen fixes.
    """
    row = (await session.execute(text("""
                SELECT
                  count(*) AS sellable_packaging,
                  count(*) FILTER (WHERE p.selling_price > 0) AS priced_packaging
                FROM medication_packaging p
                JOIN medications m ON m.id = p.medication_id
                WHERE NOT p.is_deleted AND p.is_sellable
                  AND NOT m.is_deleted AND m.is_active
                """))).one()
    sellable = int(row.sellable_packaging)
    priced = int(row.priced_packaging)
    return {
        "sellable_packaging": sellable,
        "priced_packaging": priced,
        "unpriced_packaging": sellable - priced,
    }


async def shelf_stock_summary(session: AsyncSession) -> dict[str, int]:
    """What this device could ring up today, asked in the till's own words.

    THE READINESS SCREEN'S QUESTION IS NOT "IS THERE A CATALOGUE". A pharmacy can import thirty
    thousand items and have nothing on a shelf the till can sell, and until 2026-12-29 the
    first-run screen counted medication rows and called that ready. The shape it was written from
    is gone: the wizard imports through ``POST /catalog/import``, which writes real batches
    (quantity, batch, expiry through ``receive_batch``; the shelf on ``branch_inventory``), so
    there is no second place a pharmacist's stock can land.

    The rule is NOT restated here. ``SELLABLE_BATCH_SQL`` is the till's own predicate (active,
    not deleted, not expired, quantity above what is held), and the packaging EXISTS is the same
    condition ``search_pos_catalog`` applies: an item with no sellable level cannot be priced or
    added to a line, so counting it as sellable stock would be the same lie one layer down.

    Returns two counts, because "zero" has two different causes and the screen has to name the
    right one:

    * ``sellable_items`` - items the till could add to a line today. Zero means not ready.
    * ``items_with_batches`` - items that have batch rows at all, sellable or not. This is what
      separates "nobody entered stock" from "stock exists but is expired or fully held".

    NO THIRD COUNT FROM ``catalog_demo_stock``. This function used to read that table to report
    ``imported_but_invisible`` - rows the demo importer wrote that no inventory query reads. That
    made the readiness panel a reader of the one table the stock queries deliberately ignore, and
    the population rule in ``tests/test_import_stock_population.py`` failed on it. The table is
    the demo path's alone now, and nothing in the pharmacy's paths reads it.
    """
    today = pharmacy_today()
    row = (
        await session.execute(
            text(f"""
                SELECT
                  count(*) FILTER (WHERE EXISTS (
                      SELECT 1 FROM medication_batches mb
                      WHERE mb.medication_id = m.id AND {SELLABLE_BATCH_SQL}
                  )) AS sellable_items,
                  count(*) FILTER (WHERE EXISTS (
                      SELECT 1 FROM medication_batches mb
                      WHERE mb.medication_id = m.id AND NOT mb.is_deleted
                        AND mb.status = 'active'
                  )) AS items_with_batches
                FROM medications m
                WHERE NOT m.is_deleted AND m.is_active
                  AND EXISTS (
                      SELECT 1 FROM medication_packaging p
                      WHERE p.medication_id = m.id AND NOT p.is_deleted AND p.is_sellable
                  )
                """),  # noqa: S608 (constant fragments, no user input)
            {"today": today},
        )
    ).one()
    return {
        "sellable_items": int(row[0]),
        "items_with_batches": int(row[1]),
    }


async def get_sellable_stock_map(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_ids: Collection[uuid.UUID],
) -> dict[str, Decimal]:
    """Sellable stock (in smallest unit) per medication for one branch.

    Reads ``sellable_stock_subquery`` - the same expression the catalogue list
    orders by - so the number in the column and the order of the column cannot disagree.
    """
    unique_ids = list(dict.fromkeys(medication_ids))
    if not unique_ids:
        return {}
    stock = sellable_stock_subquery(branch_id)
    stmt = select(stock.c.medication_id, stock.c.on_hand).where(
        stock.c.medication_id.in_(unique_ids)
    )
    rows = (await session.execute(stmt)).all()
    out: dict[str, Decimal] = {str(mid): Decimal(0) for mid in unique_ids}
    for med_id, qty in rows:
        out[str(med_id)] = Decimal(qty)
    return out


#: Why a batch the shelf holds cannot be sold, in the order a pharmacist deals with
#: them. Expiry leads because it is the only one with a deadline, and because it is
#: the one the till already names at checkout (E-STK-002), so a line with more than
#: one kind of dead stock still leads with the reason the counter has seen before.
_UNUSABLE_REASON_RANK = {"expired": 0, "recalled": 1, "quarantined": 2, "held": 3}


@dataclass(frozen=True)
class UnusableBatch:
    """The one batch that explains why a medication has nothing sellable."""

    reason: str
    batch_number: str
    expiry_date: dt.date


def _unusable_reason(
    *,
    status: str,
    expiry_date: dt.date,
    quantity: Decimal,
    held_quantity: Decimal,
    today: dt.date,
) -> str | None:
    """Why this batch is not sellable, or None when it is (or holds nothing).

    The vocabulary is what a pharmacist can act on, and it is the same set of facts
    ``sales_service.create_sale`` refuses on: a date that has passed, a status the
    batch was put into (recalled, quarantined), or units held for a customer return
    that has not been inspected yet (20261217001000).

    A depleted batch carrying a positive quantity is a cache the ledger never sells
    from and the counter cannot repair, so it gets no reason rather than a reason nobody can use.
    """
    if expiry_date < today or status == "expired":
        return "expired"
    if status == "recalled":
        return "recalled"
    if status == "quarantined":
        return "quarantined"
    if status == "active" and quantity - held_quantity <= 0:
        return "held"
    return None


async def get_unusable_stock(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_ids: Collection[uuid.UUID],
) -> dict[str, UnusableBatch]:
    """For each medication with nothing sellable, the batch to blame and the reason.

    The complement of `get_sellable_stock_map`, read from the same table for the same
    branch: a batch is a candidate exactly when that function's filter rejects it
    while the shelf still holds units - expired, recalled, quarantined, or fully held
    for an inspection. A medication with no batches at all is NOT in the answer:
    "there is none" and "there is some and none of it can be sold" are different
    facts, and only the second one has a batch to name.

    ONE batch per medication. The screen renders one sentence under the line, so a
    list of every exclusion would be a report rather than an answer. It names the
    batch whose reason comes first in `_UNUSABLE_REASON_RANK`, then the earliest
    expiry, then the oldest received batch - an order that does not move when a
    quantity is counted again.
    """
    unique_ids = list(dict.fromkeys(medication_ids))
    if not unique_ids:
        return {}
    today = pharmacy_today()
    stmt = (
        select(
            MedicationBatch.medication_id,
            MedicationBatch.batch_number,
            MedicationBatch.expiry_date,
            MedicationBatch.status,
            MedicationBatch.quantity,
            MedicationBatch.held_quantity,
        )
        .where(
            MedicationBatch.branch_id == branch_id,
            MedicationBatch.medication_id.in_(unique_ids),
            MedicationBatch.is_deleted.is_(False),
            MedicationBatch.quantity > 0,
        )
        .order_by(MedicationBatch.expiry_date, MedicationBatch.received_at, MedicationBatch.id)
    )
    out: dict[str, UnusableBatch] = {}
    for med_id, batch_number, expiry_date, status, quantity, held_quantity in (
        await session.execute(stmt)
    ).all():
        reason = _unusable_reason(
            status=status,
            expiry_date=expiry_date,
            quantity=quantity,
            held_quantity=held_quantity,
            today=today,
        )
        if reason is None:
            continue
        key = str(med_id)
        named = out.get(key)
        # Rows arrive earliest expiry first, oldest batch first, so a tie on reason
        # keeps the batch the loop saw first: nothing to compare beyond the rank.
        if named is None or _UNUSABLE_REASON_RANK[reason] < _UNUSABLE_REASON_RANK[named.reason]:
            out[key] = UnusableBatch(
                reason=reason, batch_number=batch_number, expiry_date=expiry_date
            )
    return out


async def get_last_counted_at(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_ids: Collection[uuid.UUID],
) -> dict[str, dt.datetime]:
    """When each medication was last physically counted, from the stocktake lines.

    Absent means nobody has counted it in a stocktake - which is the ordinary case, not an
    error: the ledger's figure comes from receipts and sales. Returning the date rather
    than a boolean lets a caller judge staleness itself instead of the API inventing a
    threshold that no one agreed to.
    """
    unique_ids = list(dict.fromkeys(medication_ids))
    if not unique_ids:
        return {}
    stmt = (
        select(StocktakeLine.medication_id, func.max(StocktakeLine.counted_at))
        .where(
            StocktakeLine.branch_id == branch_id,
            StocktakeLine.medication_id.in_(unique_ids),
            StocktakeLine.counted_at.is_not(None),
            StocktakeLine.is_deleted.is_(False),
        )
        .group_by(StocktakeLine.medication_id)
    )
    return {str(med_id): counted_at for med_id, counted_at in (await session.execute(stmt)).all()}


async def get_counted_medications(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_ids: Collection[uuid.UUID],
) -> set[str]:
    """Which of these medications this branch's ledger holds a record of at all.

    The difference this answers: a zero that was counted is a fact about the shelf, and
    a zero that was never counted is an absence of knowledge. `get_sellable_stock_map`
    seeds every requested id with 0, so a drug the branch has never stocked and a drug
    whose last lot was sold both came back as "0" and the screen had to word them the same way.

    A live batch row is that record: it exists because somebody received the drug, and
    it survives at quantity 0 (status `depleted`) when the last of it goes out, which is
    exactly the "counted, and there is none" case. No row at all means nobody has ever
    put this drug on this branch's shelf, so a figure for it is a placeholder rather than a count.
    """
    unique_ids = list(dict.fromkeys(medication_ids))
    if not unique_ids:
        return set()
    stmt = (
        select(MedicationBatch.medication_id)
        .where(
            MedicationBatch.branch_id == branch_id,
            MedicationBatch.medication_id.in_(unique_ids),
            MedicationBatch.is_deleted.is_(False),
        )
        .group_by(MedicationBatch.medication_id)
    )
    return {str(med_id) for (med_id,) in (await session.execute(stmt)).all()}


async def get_shelf(
    session: AsyncSession, *, branch_id: uuid.UUID, medication_id: uuid.UUID
) -> str | None:
    """Branch-scoped shelf slot for one medication (None when never slotted).
    Read-only helper for POS enrichment — the catalog stays the source of
    truth for the medication itself; only the slot comes from this branch."""
    return (
        await session.execute(
            text(
                "SELECT shelf_location FROM branch_inventory "
                "WHERE branch_id = :b AND medication_id = :m AND NOT is_deleted"
            ).bindparams(b=branch_id, m=medication_id)
        )
    ).scalar_one_or_none()


async def list_inventory(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    search: str | None = None,
    low_stock_only: bool = False,
    shelf: str | None = None,
    zone: str | None = None,
    sort: str = "stock",
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    """Stock-on-hand per medication for a branch (reads the derived cache).

    Search uses the shared Arabic pair (arabic_search_fold + the character-gram arm) and also
    matches the scientific name; with the default sort, low-stock ranks first
    so the reorder queue is always on top. `shelf` is an EXACT slot code
    (normalized first: b7 -> B7);
    `zone` is a single-letter prefix (B matches B7 but never B71 confusion —
    codes are at most letter+2 digits). `sort="location"` replaces the
    low-stock-first order with the numeric shelf walk
    (A2 before A10, NULLS LAST) for stocktaking.
    """
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    where = ["bi.branch_id = :b", "NOT bi.is_deleted", "NOT m.is_deleted"]
    params: dict[str, object] = {"b": branch_id}
    if search and search.strip():
        where.append(
            # THE ARABIC ARMS ARE THE TREE'S SHARED PAIR, NOT normalize_arabic().
            #
            # This block used normalize_arabic() for the FTS query and a pg_trgm `%` arm, and
            # neither answered a name typed without the hamza. Measured on the row stored as
            # «مؤمن 500 مجم»:
            #   * normalize_arabic('مؤمن') <> normalize_arabic('مومن') - it folds the alef hamza
            #     but not waw/yeh hamza or a bare hamza - so the FTS query carried a different
            #     token than the stored vector, and the trigram arm returned false outright:
            #     normalize_arabic('مؤمن 500 مجم') % normalize_arabic('مومن') = false. The old
            #     predicate matched 0 rows; the pair below matches it by all three arms.
            #   * the `%` arm needs trigrams, and the device cluster is created with ICU ar-EG
            #     (backup_service.py:1333, gate_environment.py:105) and reports datcollate=C,
            #     where show_trgm('بانادول') is EMPTY - nothing to compare. A C.UTF-8 cluster
            #     returns 8 trigrams for the same word, so Arabic search works on a developer's
            #     box and cannot match on the device. Reproduce both:
            #         initdb -D /tmp/c --locale=C --locale-provider=builtin --builtin-locale=C
            #             --encoding=UTF8      -> show_trgm('بانادول') = {}
            #         initdb -D /tmp/u --locale=C.UTF-8 --encoding=UTF8
            #                                      -> show_trgm('بانادول') = 8 trigrams
            # The character-gram arm is a tsquery over single characters (20261223001700), so it
            # answers a substring on ANY collation, and arabic_search_fold() is the fold the
            # customer list and the prescription register already use.
            #
            # KNOWN DIVERGENCE, with its cost: normalize_arabic() stays on the catalogue key
            # path (catalog_search.py), because folding ؤ/ئ there would re-key stored rows and
            # needs its own migration. Until then a catalogue lookup typed without the hamza can
            # still miss where this list finds it. Tracked as its own item; do not "fix" it by
            # editing that fold in place.
            "(m.search_vector @@ plainto_tsquery('arabic_simple', arabic_search_fold(:q)) "
            "OR m.search_chargram @@ arabic_char_query(arabic_search_squash(:q)) "
            "OR arabic_search_fold(coalesce(m.trade_name_ar, '')) "
            "ILIKE '%' || arabic_search_fold(:q) || '%' "
            "OR m.trade_name ILIKE '%' || :q || '%' "
            "OR m.scientific_name ILIKE '%' || :q || '%')"
        )
        params["q"] = search.strip()
    if shelf is not None:
        code = normalize_shelf_location(shelf)
        if code is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Invalid shelf_location (e.g. B7 or AA1)."
            )
        where.append("bi.shelf_location = :shelf")
        params["shelf"] = code
    if zone is not None:
        z = zone.strip().upper()
        if len(z) != 1 or not ("A" <= z <= "Z"):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Invalid zone (single letter A-Z)."
            )
        # Stored codes are normalized uppercase — LIKE (not ILIKE) on the
        # varchar_pattern_ops prefix index.
        where.append("bi.shelf_location LIKE :zone_pf")
        params["zone_pf"] = z + "%"
    if low_stock_only:
        where.append(f"({IS_LOW_STOCK_SQL})")
    where_sql = " AND ".join(where)
    if sort == "location":
        order_sql = (
            "bi.shelf_location IS NULL, "
            "SUBSTRING(bi.shelf_location, 1, 1), "
            "CAST(SUBSTRING(bi.shelf_location, 2) AS INT), m.trade_name"
        )
    elif sort == "stock":
        order_sql = "low_stock DESC, m.trade_name"
    else:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid sort.")

    total = (
        await session.execute(
            text(
                f"SELECT COUNT(*) FROM branch_inventory bi "  # noqa: S608 (fragments are constant)
                f"JOIN medications m ON m.id = bi.medication_id WHERE {where_sql}"
            ).bindparams(**params)
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT bi.medication_id, m.trade_name, m.trade_name_ar, bi.cached_quantity,
                       bi.min_stock_level, bi.max_stock_level, bi.reorder_point,
                       bi.shelf_location,
                       ({IS_LOW_STOCK_SQL}) AS low_stock,
                       (
                           SELECT mp.selling_price
                           FROM medication_packaging mp
                           WHERE mp.medication_id = m.id
                             AND NOT mp.is_deleted
                           ORDER BY mp.is_default_sale DESC, mp.is_sellable DESC, mp.level ASC
                           LIMIT 1
                       ) AS selling_price,
                       -- THE BATCH CODE, IN THE ROW, ALWAYS. «في المخزون المفروض كود التشغيلة يكون
                       -- ظاهر دائما»: until now the only place a batch code was drawn was the
                       -- batches modal, which is exactly the "behind a panel" state he was
                       -- objecting to. This is the batch the till would dispense first - the same
                       -- restriction the availability subquery above uses (active, not deleted,
                       -- something left to give) - ordered by expiry, because the first box off the
                       -- shelf is the one
                       -- with the shortest life. NULL means no batch is recorded, which the screen
                       -- must say out loud rather than leaving a cell blank: a blank cell reads as
                       -- "this product has no batch" when the truth is "we did not record one".
                       (
                           SELECT mb.batch_number
                           FROM medication_batches mb
                           WHERE mb.branch_id = :b
                             AND mb.medication_id = m.id
                             AND NOT mb.is_deleted
                             AND mb.status = 'active'
                             AND mb.quantity > mb.held_quantity
                           ORDER BY mb.expiry_date ASC NULLS LAST, mb.batch_number ASC, mb.id ASC
                           LIMIT 1
                       ) AS batch_code
                FROM branch_inventory bi JOIN medications m ON m.id = bi.medication_id
                WHERE {where_sql}
                ORDER BY {order_sql}
                OFFSET :skip LIMIT :lim
                """  # noqa: S608 (all interpolated fragments are constant; values are bound)
            ).bindparams(**params, skip=max(skip, 0), lim=capped)
        )
    ).all()
    # THE FIGURES THIS LIST COULD NOT DEFEND BEFORE (19 Dec). The row's number comes from the
    # derived cache, which is right until somebody writes the cache or the batches by hand; the
    # till reads the batches, so a drifted cache made this screen say 100 while the counter could
    # not sell one unit. Two extra facts, for the page's ids only, in one grouped read:
    # `sellable_quantity` is what the till can dispense, and `stock_disagrees` is the cache
    # disagreeing with the batch rows it is derived from. The sort and the low-stock filter stay
    # on the cached column - that is what keeps this list cheap - so the flag is how a reader
    # learns the row they are sorting by is not the shelf.
    truth = await stock_truth_for(session, branch_id=branch_id, medication_ids=[r[0] for r in rows])
    out: list[dict[str, object]] = []
    for r in rows:
        on_hand, sellable = truth.get(str(r[0]), (Decimal(0), Decimal(0)))
        cached = Decimal(str(r[3]))
        out.append(
            {
                "medication_id": str(r[0]),
                "trade_name": r[1],
                "trade_name_ar": r[2],
                "cached_quantity": str(r[3]),
                "min_stock_level": str(r[4]) if r[4] is not None else None,
                "max_stock_level": str(r[5]) if r[5] is not None else None,
                "reorder_point": str(r[6]) if r[6] is not None else None,
                "shelf_location": r[7],
                "low_stock": bool(r[8]),
                "selling_price": str(r[9]) if r[9] is not None else None,
                "batch_code": r[10],
                "on_hand_quantity": str(on_hand),
                "sellable_quantity": str(sellable),
                "stock_disagrees": cached != on_hand,
            }
        )
    return out, int(total)


#: Branch overlay for the POS name search: stock, shelf and what is actually
#: sellable in this branch for the ids the ranking engine already chose. Kept as
#: a module constant (not an f-string built at the call site) so the hardening
#: guard has one literal to read.
#:
#: The last three columns are the ones a cashier needs to CHOOSE between two rows
#: that read almost the same, and until 2026-12-16 the search carried none of
#: them: the row drew a name and a stock count and the price was nowhere in the
#: response, so a cashier picked what to sell without seeing what it costs.
#:
#: selling_price is the server's own default-sale rule, character for character
#: the subquery the inventory list already uses (is_default_sale, then a sellable
#: level, then the shallowest). Two screens quoting different prices for the same
#: pack is a defect waiting for a customer to notice it, so the rule lives in both
#: places deliberately rather than being re-derived here.
#:
#: strength and scientific_name are the identity fields that separate near-
#: identical trade names (same brand at 500mg and 1g; two brands of one salt).
#: Both are nullable in the catalog and NULL means unknown, never "same as".
_POS_OVERLAY_SQL = """
SELECT m.id, m.trade_name, m.trade_name_ar,
       COALESCE(bi.cached_quantity, 0) AS cached_quantity,
       bi.shelf_location,
       COALESCE((
           SELECT SUM(mb.quantity - mb.held_quantity)
           FROM medication_batches mb
           WHERE mb.branch_id = :b
             AND mb.medication_id = m.id
             AND NOT mb.is_deleted
             AND mb.status = 'active'
             AND mb.expiry_date >= :today
             AND mb.quantity > mb.held_quantity
       ), 0) AS available_quantity,
       m.strength,
       m.scientific_name,
       (
           SELECT mp.selling_price
           FROM medication_packaging mp
           WHERE mp.medication_id = m.id
             AND NOT mp.is_deleted
           ORDER BY mp.is_default_sale DESC, mp.is_sellable DESC, mp.level ASC
           LIMIT 1
       ) AS selling_price
FROM medications m
LEFT JOIN branch_inventory bi
  ON bi.branch_id = :b
 AND bi.medication_id = m.id
 AND NOT bi.is_deleted
WHERE m.id IN :ids
  AND NOT m.is_deleted
  AND m.is_active
  AND EXISTS (
      SELECT 1 FROM medication_packaging p
      WHERE p.medication_id = m.id
        AND NOT p.is_deleted
        AND p.is_sellable
  )
"""


async def search_pos_catalog(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    search: str,
    limit: int = 50,
) -> list[dict[str, object]]:
    """Search the POS catalog while overlaying branch stock metadata.

    POS name search must start from the global catalog, not
    ``branch_inventory``: a catalog item can be sellable but have no cache row
    yet (or currently be out of stock).  The left join keeps those items
    searchable and reports zero stock instead of hiding them.

    Stock is not the only precondition, and the query is honest about the
    second one: a medication with no sellable row in ``medication_packaging``
    is excluded here, because the till cannot price or add a line it has no
    sale unit for.  That exclusion is deliberate - a cashier's list must not
    fill with items they cannot add - and it is why the catalog editor says,
    where the packaging section is empty, that the product will not appear at
    the till until a level exists.  Hiding the item without saying why is the
    defect this docstring used to hide; do not read the paragraph above as a
    promise that every active medication is searchable.
    """
    term = search.strip()
    if not term:
        return []
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    today = pharmacy_today()
    # The ranking lives in catalog_search (the same layers the catalog list
    # uses); this function only overlays what belongs to the branch. Doing it in
    # this order is what keeps a name match from being buried by stock order.
    hits = await catalog_search.search_medication_ids(
        session, query=term, limit=capped, active_only=True
    )
    if not hits:
        return []
    ordered_ids = [hit.medication_id for hit in hits]
    rows = (
        await session.execute(
            text(_POS_OVERLAY_SQL).bindparams(bindparam("ids", expanding=True)),
            {"b": branch_id, "ids": ordered_ids, "today": today},
        )
    ).all()
    by_id = {row[0]: row for row in rows}
    tier_of = {hit.medication_id: catalog_search.match_tier(hit.match) for hit in hits}
    # An explicit loop, not a comprehension over a generator: the id has to be in
    # scope where "match" reads tier_of, and a generator's own variable is not.
    # That was a NameError on every search that returned a row, which the POS
    # search test caught at the merge commit.
    found = []
    for med_id in ordered_ids:
        row = by_id.get(med_id)
        if row is None:
            continue
        found.append(
            {
                "medication_id": str(row[0]),
                "trade_name": row[1],
                "trade_name_ar": row[2],
                "cached_quantity": str(row[3]),
                "shelf_location": row[4],
                "available_quantity": str(row[5]),
                # The price the till would charge, computed here and never in the
                # client: a client that multiplies or looks up a price of its own
                # will eventually disagree with the server that took the money.
                "price": str(row[8]) if row[8] is not None else None,
                # NULL is "the catalogue does not say", not "same as the other row".
                "strength": row[6],
                "scientific_name": row[7],
                # How it matched, in the three tiers the screen shows. Without it the
                # counter cannot tell a fuzzy hit from the pack the pharmacist typed,
                # and a fuzzy hit can look nothing like the query.
                "match": tier_of[med_id],
            }
        )
    return found


async def list_batches(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_id: uuid.UUID | None = None,
    status: str | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    """Batches for a branch, FEFO order (nearest expiry first). Carries the
    medication name so a branch-wide near-expiry view needs no extra lookups."""
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions = [
        MedicationBatch.branch_id == branch_id,
        MedicationBatch.is_deleted.is_(False),
    ]
    if medication_id is not None:
        conditions.append(MedicationBatch.medication_id == medication_id)
    if status is not None:
        conditions.append(MedicationBatch.status == status)

    total = (
        await session.execute(select(func.count(MedicationBatch.id)).where(*conditions))
    ).scalar_one()
    rows = (
        await session.execute(
            select(
                MedicationBatch,
                Medication.trade_name,
                Medication.trade_name_ar,
                ReceiptPriceCheck,
            )
            .join(Medication, Medication.id == MedicationBatch.medication_id)
            .outerjoin(ReceiptPriceCheck, ReceiptPriceCheck.batch_id == MedicationBatch.id)
            .where(*conditions)
            .order_by(MedicationBatch.expiry_date, MedicationBatch.received_at, MedicationBatch.id)
            .offset(max(skip, 0))
            .limit(capped)
        )
    ).all()
    return [
        {
            "id": str(b.id),
            "branch_id": str(b.branch_id),
            "medication_id": str(b.medication_id),
            "trade_name": trade_name,
            "trade_name_ar": trade_name_ar,
            "batch_number": b.batch_number,
            "expiry_date": b.expiry_date.isoformat(),
            "quantity": str(b.quantity),
            # Stock inside the lot that is not sellable until a pharmacist releases it -
            # BatchListRowData extends BatchData, which declares it, and this row was the
            # one place that never sent it, so the batches list 500'd for every caller.
            "held_quantity": str(b.held_quantity),
            "purchase_price": str(b.purchase_price),
            "supplier_id": str(b.supplier_id) if b.supplier_id else None,
            "status": b.status,
            "received_at": b.received_at.isoformat(),
            # What the receipt recorded for this batch (margin and the comparison
            # with the approved price), so the batches list can show it without a
            # second request. None for a batch received without a packaging level.
            "price_check": (
                None
                if check is None
                else {
                    "selling_price": str(check.selling_price),
                    "cost_per_sale_unit": str(check.cost_per_sale_unit),
                    "margin_percent": (
                        None if check.margin_percent is None else float(check.margin_percent)
                    ),
                    "public_price_on_file": (
                        None
                        if check.public_price_on_file is None
                        else str(check.public_price_on_file)
                    ),
                    "verdict": check.verdict,
                    "corroboration": check.corroboration,
                }
            ),
        }
        for b, trade_name, trade_name_ar, check in rows
    ], total


# --------------------------- expiry alerts + batch reports (M4) ---------------------------


def _bucket_for(days_left: int) -> str:
    """Map days-to-expiry to an alert bucket (30 / 60 / 90 windows)."""
    if days_left < 0:
        return "expired"
    if days_left <= EXPIRY_CRITICAL_DAYS:
        return "within_30"
    if days_left <= EXPIRY_MID_DAYS:
        return "within_60"
    return "within_90"


async def expiry_alerts(session: AsyncSession, *, branch_id: uuid.UUID) -> dict[str, object]:
    """Near-expiry alerts for a branch's ACTIVE (sellable) batches, bucketed by
    days-to-expiry per CLAUDE.md ALERT_RULES:

      expired    (danger)   — already past expiry but still active (awaiting the
                              sweep); the sale path already refuses these.
      within_30  (critical) — expires in 0..30 days.
      within_60  (warning)  — expires in 31..60 days.
      within_90  (warning)  — expires in 61..90 days (the reporting horizon).

    Read-only over medication_batches (idx_batches_expiry). Only ACTIVE batches
    count — quarantined/expired stock is not a near-expiry SELLABLE-stock concern
    and appears in batch_status_report instead. Value = remaining quantity x unit
    purchase price. Every Decimal is stringified (JSON envelope has no Decimal)."""
    today = pharmacy_today()
    cutoff = today + dt.timedelta(days=EXPIRY_WARNING_DAYS)
    rows = (await session.execute(text("""
                SELECT b.id, b.medication_id, m.trade_name, m.trade_name_ar,
                       b.batch_number, b.expiry_date, b.quantity, b.purchase_price, b.status
                FROM medication_batches b
                JOIN medications m ON m.id = b.medication_id
                WHERE b.branch_id = :b AND NOT b.is_deleted
                  AND b.quantity > 0
                  -- A BATCH PAST ITS DATE IS EXPIRED WHETHER OR NOT SOMEBODY PRESSED THE SWEEP.
                  -- The sweep is bookkeeping about who noticed, not about what is out of date, and
                  -- this tab is the answer to "what of mine is out of date", not a to-do list for
                  -- the sweep. Counting only still-active past-date rows made the expired bucket
                  -- print 0 on every day after a sweep - which is every day - while 563 units sat
                  -- past date. Near-expiry buckets stay active-only: quarantined stock is not
                  -- sellable stock and belongs to the batch report.
                  AND (b.status = 'active' OR b.expiry_date < :today)
                  AND b.expiry_date <= :cutoff
                ORDER BY b.expiry_date, m.trade_name, b.id
                """).bindparams(b=branch_id, cutoff=cutoff, today=today))).all()

    severity = {
        "expired": "danger",
        "within_30": "critical",
        "within_60": "warning",
        "within_90": "warning",
    }
    grouped: dict[str, list[dict[str, object]]] = {name: [] for name in severity}
    for r in rows:
        days_left = (r.expiry_date - today).days
        quantity = Decimal(r.quantity)
        value = (quantity * Decimal(r.purchase_price)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        grouped[_bucket_for(days_left)].append(
            {
                "batch_id": str(r.id),
                "medication_id": str(r.medication_id),
                "trade_name": r.trade_name,
                "trade_name_ar": r.trade_name_ar,
                "batch_number": r.batch_number,
                "expiry_date": r.expiry_date.isoformat(),
                "days_left": days_left,
                "quantity": str(quantity),
                "purchase_price": str(r.purchase_price),
                "value": str(value),
                # THE LIST HAS TO SAY WHICH OF THESE IS STILL ON THE SHELF. This tab now counts
                # past-date batches whatever their status, so the row carries the status too:
                # «مسحوبة» means somebody pulled it, «على الرف» means the medicine is physically
                # there and has to be taken off the shelf. Without it the reader cannot tell stock
                # that must be destroyed from stock that must be removed.
                "status": r.status,
            }
        )

    buckets: dict[str, object] = {}
    total_count = 0
    total_qty = Decimal(0)
    total_val = Decimal(0)
    for name, sev in severity.items():
        batches = grouped[name]
        bucket_qty = sum((Decimal(str(x["quantity"])) for x in batches), Decimal(0))
        bucket_val = sum((Decimal(str(x["value"])) for x in batches), Decimal(0))
        buckets[name] = {
            "severity": sev,
            "count": len(batches),
            "total_quantity": str(bucket_qty),
            "total_value": str(bucket_val),
            "batches": batches,
        }
        total_count += len(batches)
        total_qty += bucket_qty
        total_val += bucket_val

    # WHEN THE SWEEP LAST RAN BY ITSELF, AS A FACT RATHER THAN A GUESS. The sweep lowers the
    # derived quantity, so a number on the stock screen can drop at a time nobody chose; a header
    # that says when it last happened turns that into the product working instead of a support
    # call. Read from the RUN RECORD, not from the stock ledger, and that is the difference
    # between a true line and a plausible one: the ledger holds one row per quarantined BATCH, so
    # a person pressing the button wrote the same reason the cadence writes and moved a line that
    # says "automatic", and a run that quarantined nothing wrote nothing at all - a shelf where
    # nothing expires for a week read as a cadence that had stopped. Manual runs are recorded and
    # excluded here: the label is about what the product did on its own.
    last_sweep = (await session.execute(text("""
                SELECT MAX(ran_at) FROM maintenance_runs
                WHERE job = :job AND trigger <> 'manual'
                """).bindparams(job=EXPIRY_SWEEP_JOB))).scalar_one_or_none()

    return {
        "as_of": today.isoformat(),
        "last_sweep_at": last_sweep.isoformat() if last_sweep is not None else None,
        "windows": {
            "critical_days": EXPIRY_CRITICAL_DAYS,
            "mid_days": EXPIRY_MID_DAYS,
            "warning_days": EXPIRY_WARNING_DAYS,
        },
        "buckets": buckets,
        "totals": {
            "count": total_count,
            "total_quantity": str(total_qty),
            "total_value": str(total_val),
        },
    }


async def batch_status_report(session: AsyncSession, *, branch_id: uuid.UUID) -> dict[str, object]:
    """Batch inventory by status for a branch: per-status count / quantity /
    value, plus the sellable (active) vs. locked-up (quarantined+expired+recalled)
    capital split. Backed by idx_batches_branch_status for the selective slices."""
    rows = (await session.execute(text("""
                SELECT status, COUNT(*) AS n,
                       COALESCE(SUM(quantity), 0) AS q,
                       COALESCE(SUM(quantity * purchase_price), 0) AS v,
                       COALESCE(SUM(held_quantity), 0) AS h,
                       COALESCE(SUM(held_quantity * purchase_price), 0) AS hv
                FROM medication_batches
                WHERE branch_id = :b AND NOT is_deleted
                GROUP BY status
                """).bindparams(b=branch_id))).all()
    # Held units are inside an active batch but are not sellable, so the sellable
    # capital figure has to leave them out (20261217001000).
    held_value = Decimal(
        (
            await session.execute(
                text(
                    "SELECT COALESCE(SUM(held_quantity * purchase_price), 0) "
                    "FROM medication_batches "
                    "WHERE branch_id = :b AND NOT is_deleted AND status = 'active'"
                ).bindparams(b=branch_id)
            )
        ).scalar_one()
    )
    agg: dict[str, tuple[int, Decimal, Decimal, Decimal, Decimal]] = {
        r.status: (int(r.n), Decimal(r.q), Decimal(r.v), Decimal(r.h), Decimal(r.hv)) for r in rows
    }

    by_status: dict[str, object] = {}
    total_count = 0
    total_value = Decimal(0)
    locked_value = Decimal(0)
    zero = (0, Decimal(0), Decimal(0), Decimal(0), Decimal(0))
    for status in _REPORT_STATUSES:
        count, quantity, value, bucket_held, bucket_held_value = agg.get(status, zero)
        value = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        by_status[status] = {
            "count": count,
            "total_quantity": str(quantity),
            "total_value": str(value),
            "held_quantity": str(bucket_held),
            "held_value": str(bucket_held_value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        }
        total_count += count
        total_value += value
        if status in _LOCKED_STATUSES:
            locked_value += value
    sellable_value = (agg.get("active", zero)[2] - held_value).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    # A BATCH PAST ITS DATE IS NEVER SELLABLE, SWEPT OR NOT. The sweep is a button, not a cadence:
    # a pharmacy that never presses it was counting stock that expired two weeks ago inside
    # «قيمة المخزون القابل للبيع», and the tile next to it calls that same stock غير قابل للبيع in
    # its own caption («منتهي + محجوز + مسحوب»). The money moves to the locked figure, so
    # sellable + locked still equals the branch's total at cost.
    expired_unswept_value = Decimal(
        (
            await session.execute(
                text(
                    "SELECT COALESCE(SUM(quantity * purchase_price), 0) "
                    "FROM medication_batches "
                    "WHERE branch_id = :b AND NOT is_deleted AND status = 'active' "
                    "AND expiry_date < :today"
                ).bindparams(b=branch_id, today=pharmacy_today())
            )
        ).scalar_one()
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sellable_value = (sellable_value - expired_unswept_value).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    locked_value = (locked_value + expired_unswept_value).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    return {
        "branch_id": str(branch_id),
        "by_status": by_status,
        "sellable_value": str(sellable_value),
        "locked_value": str(locked_value),
        "totals": {"batch_count": total_count, "total_value": str(total_value)},
    }


# --------------------------- inventory reports (P3-M2) ---------------------------

# Movement vocabulary (chk_movement_type) — every by-type bucket is always
# present in the report (zero-filled), so the UI never has to guess which
# types exist.
#
# WHAT EACH BUCKET MEANS, in one sentence each, because a bucket whose definition
# cannot be written in one sentence is a bucket that will be wrong:
#
#   purchase_in      stock this branch received from a supplier (PO receipt, or a
#                    standalone receipt typed into the inventory screen).
#   sale_out         stock this branch sold. NOT stock that left by any other route.
#   return_in        stock a customer brought back to this branch.
#   return_out       stock this branch sent back to a supplier (purchase return).
#   adjustment       a counted correction to what the system believed was here,
#                    including the stocktake variance and the opening balance.
#   quarantine       stock held out of sale but still on the shelf (damaged, recalled).
#   expiry_writeoff  stock written off because the DATE passed, not because a sweep ran.
#   transfer_in      stock that arrived at THIS branch from another branch of the same
#                    pharmacy, recorded at the receiving branch.
#   transfer_out     stock that left THIS branch for another branch of the same
#                    pharmacy, recorded at the sending branch.
#
# THE LAST TWO HAVE NO WRITER IN THIS RELEASE. Nothing in the tree records a
# transfer movement, so both buckets are permanently zero and a zero under that
# label reads as "there were no transfers this period" — a claim about a
# capability the product does not have yet. Until inter-branch transfer ships,
# the report should say so rather than print a measured-looking 0. They stay in
# the vocabulary because chk_movement_type already accepts them and dropping a
# value from a check constraint is a migration with its own risk.
_MOVEMENT_TYPES = (
    "purchase_in",
    "sale_out",
    # IN THE CONSTRAINT SINCE 20261223000500 AND MISSING FROM THIS TUPLE, so the report zero-filled
    # every other type and not this one: a cancelled sale simply vanished from a report whose whole
    # promise is that every bucket is present whether or not it has rows.
    "sale_cancelled",
    "return_in",
    "return_out",
    "adjustment",
    "quarantine",
    "expiry_writeoff",
    "transfer_in",
    "transfer_out",
    # OPENING STOCK, WHICH IS NOT A PURCHASE. Written by exactly two callers - the catalogue import
    # and the legacy cutover - and by nothing else. A bucket that is zero for every pharmacy that
    # has never imported is an empty bucket, not a dead value.
    "opening_in",
)


def _validate_range(date_from: dt.date, date_to: dt.date) -> None:
    if date_from > date_to:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="date_from must be on or before date_to."
        )
    if (date_to - date_from).days >= MAX_REPORT_RANGE_DAYS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Date range is too long (maximum {MAX_REPORT_RANGE_DAYS} days).",
        )


async def stock_level_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    low_stock_only: bool = False,
    sort: str = "stock",
    skip: int = 0,
    limit: int = 50,
) -> dict[str, object]:
    """Reports-tier view of a branch's stock levels against reorder policy.

    Reuses list_inventory's cache-backed, index-served query (same
    idx_inventory_branch path the operational /inventory screen uses) rather
    than re-deriving it, and adds the branch-WIDE out-of-stock/low-stock
    summary ALERT_RULES cares about (low_stock: cached_quantity <=
    reorder_point; out_of_stock: cached_quantity == 0). Distinct from
    GET /inventory (inventory.view, every role) by permission tier
    (reports.inventory) and by surfacing that summary a manager reviews,
    rather than only an operational picking list.
    """
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    rows, total = await list_inventory(
        session,
        branch_id=branch_id,
        low_stock_only=low_stock_only,
        sort=sort,
        skip=skip,
        limit=capped,
    )
    items: list[dict[str, object]] = []
    for row in rows:
        qty = Decimal(str(row["cached_quantity"]))
        if qty == 0:
            status = "out_of_stock"
        elif row["low_stock"]:
            status = "low_stock"
        else:
            status = "ok"
        items.append({**row, "status": status})

    counts = (await session.execute(text(f"""
                SELECT
                    COUNT(*) FILTER (WHERE {IS_OUT_OF_STOCK_SQL}) AS out_of_stock,
                    COUNT(*) FILTER (WHERE {IS_LOW_STOCK_SQL}) AS low_stock,
                    COUNT(*) AS total_skus
                FROM branch_inventory bi
                JOIN medications m ON m.id = bi.medication_id
                WHERE bi.branch_id = :b AND NOT bi.is_deleted AND NOT m.is_deleted
                """).bindparams(b=branch_id))).one()  # noqa: S608 (fragments are constant)

    return {
        "branch_id": str(branch_id),
        "items": items,
        "pagination": {"skip": skip, "limit": capped, "total": total},
        "summary": {
            "total_skus": int(counts.total_skus),
            "low_stock_count": int(counts.low_stock),
            "out_of_stock_count": int(counts.out_of_stock),
        },
    }


def _csv_safe(value: str | None) -> str:
    """CSV formula-injection neutralization — the shared mitigation lives in
    services.csv_safe (trade_name/trade_name_ar are free text, so a leading
    =/+/-/@ would execute as a formula in Excel/Sheets on open)."""
    return csv_safe(value)


async def stock_level_report_csv(
    session: AsyncSession, *, branch_id: uuid.UUID, low_stock_only: bool = False
) -> str:
    """The stock-level list (matching SKUs up to CSV_MAX_ROWS — export
    is an occasional admin action per CLAUDE.md's `reports.export` rate limit,
    not a hot path) as a spreadsheet-ready CSV. Mirrors list_inventory's
    WHERE-fragment convention rather than paging through it in a loop."""
    where = ["bi.branch_id = :b", "NOT bi.is_deleted", "NOT m.is_deleted"]
    if low_stock_only:
        where.append(f"({IS_LOW_STOCK_SQL})")
    where_sql = " AND ".join(where)
    rows = (await session.execute(text(f"""
                SELECT m.trade_name, m.trade_name_ar, bi.cached_quantity, bi.reorder_point,
                       bi.shelf_location,
                       ({IS_LOW_STOCK_SQL}) AS low_stock
                FROM branch_inventory bi JOIN medications m ON m.id = bi.medication_id
                WHERE {where_sql}
                ORDER BY m.trade_name
                LIMIT {CSV_MAX_ROWS}
                """).bindparams(b=branch_id))).all()  # noqa: S608 (fragments are constant)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "trade_name_ar",
            "trade_name",
            "cached_quantity",
            "reorder_point",
            "shelf_location",
            "status",
        ]
    )
    for r in rows:
        qty = Decimal(r.cached_quantity)
        status = "out_of_stock" if qty == 0 else ("low_stock" if r.low_stock else "ok")
        writer.writerow(
            [
                _csv_safe(r.trade_name_ar) if r.trade_name_ar else "",
                _csv_safe(r.trade_name),
                str(qty),
                str(r.reorder_point) if r.reorder_point is not None else "",
                r.shelf_location or "",
                status,
            ]
        )
    return "\ufeff" + buf.getvalue()


async def inventory_valuation_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    skip: int = 0,
    limit: int = 50,
) -> dict[str, object]:
    """Per-medication valuation of a branch's ACTIVE (sellable) stock —
    quantity x purchase_price, ranked by value descending. Served by the
    existing idx_batches_branch_med (branch_id, medication_id) WHERE
    NOT is_deleted AND status='active' partial index — the exact predicate
    batch_status_report's sellable_value already sums branch-wide; this report
    breaks that same figure out per SKU. Branch totals are read FROM
    batch_status_report (not recomputed) so the two reports can never disagree."""
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    totals = await batch_status_report(session, branch_id=branch_id)

    total_skus = (await session.execute(text("""
                SELECT COUNT(*) FROM (
                    SELECT medication_id FROM medication_batches
                    WHERE branch_id = :b AND NOT is_deleted
                      AND status = 'active' AND quantity > held_quantity
                    GROUP BY medication_id
                ) x
                """).bindparams(b=branch_id))).scalar_one()

    rows = (await session.execute(text("""
                SELECT b.medication_id, m.trade_name, m.trade_name_ar,
                       SUM(b.quantity - b.held_quantity) AS qty,
                       SUM((b.quantity - b.held_quantity) * b.purchase_price) AS value
                FROM medication_batches b
                JOIN medications m ON m.id = b.medication_id
                WHERE b.branch_id = :b AND NOT b.is_deleted
                  AND b.status = 'active' AND b.quantity > b.held_quantity
                GROUP BY b.medication_id, m.trade_name, m.trade_name_ar
                ORDER BY value DESC, qty DESC
                OFFSET :skip LIMIT :lim
                """).bindparams(b=branch_id, skip=max(skip, 0), lim=capped))).all()

    items = [
        {
            "medication_id": str(r.medication_id),
            "trade_name": r.trade_name,
            "trade_name_ar": r.trade_name_ar,
            "quantity": str(Decimal(r.qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)),
            "value": str(Decimal(r.value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        }
        for r in rows
    ]

    return {
        "branch_id": str(branch_id),
        "items": items,
        "pagination": {"skip": skip, "limit": capped, "total": int(total_skus)},
        "totals": {
            "sellable_value": totals["sellable_value"],
            "locked_value": totals["locked_value"],
        },
    }


async def oversell_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    limit: int = 50,
) -> dict[str, object]:
    """Oversell variances for a branch over an inclusive local-day range.

    THE FIGURE THAT MATTERS IS OUTSTANDING, NOT SHORTFALL. shortfall is what the sale recorded
    that day - it is frozen, because a variance row is evidence of a past sale. A return is a
    later event, so what has come back accumulates in shortfall_returned beside it. A report
    that summed shortfall would keep reporting units a customer has already handed back, and
    the pharmacy would read a stock problem that is partly settled.

    So this returns both: `shortfall_quantity` is how wrong the map was in the period, and
    `outstanding_quantity` is how much of it is still unaccounted for. `value` is the frozen
    shortfall value at the cost recorded at the sale; `outstanding_value` is the same value
    scaled to what remains outstanding, which is the number to carry into a margin conversation.
    """
    _validate_range(date_from, date_to)
    p: dict[str, object] = {
        "b": branch_id,
        "f": date_from,
        "t_excl": date_to + dt.timedelta(days=1),
        "lim": limit,
    }
    rows = (await session.execute(text("""
                SELECT ov.medication_id, m.trade_name, m.trade_name_ar,
                       COUNT(*) AS lines,
                       COALESCE(SUM(ov.shortfall), 0) AS shortfall_qty,
                       COALESCE(SUM(ov.shortfall_returned), 0) AS returned_qty,
                       COALESCE(SUM(ov.shortfall - ov.shortfall_returned), 0) AS outstanding_qty,
                       COALESCE(SUM(ov.shortfall_value), 0) AS value,
                       COALESCE(SUM(
                           ROUND((ov.shortfall - ov.shortfall_returned) * ov.unit_cost, 2)
                       ), 0) AS outstanding_value
                FROM oversell_variances ov
                JOIN medications m ON m.id = ov.medication_id
                WHERE ov.branch_id = :b AND NOT ov.is_deleted
                  AND ov.acknowledged_at >= :f AND ov.acknowledged_at < :t_excl
                GROUP BY ov.medication_id, m.trade_name, m.trade_name_ar
                ORDER BY outstanding_value DESC, shortfall_qty DESC
                LIMIT :lim
                """).bindparams(**p))).all()
    items = [
        {
            "medication_id": str(r.medication_id),
            "trade_name": r.trade_name,
            "trade_name_ar": r.trade_name_ar,
            "lines": int(r.lines),
            "shortfall_quantity": str(
                Decimal(r.shortfall_qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            ),
            "returned_quantity": str(
                Decimal(r.returned_qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            ),
            "outstanding_quantity": str(
                Decimal(r.outstanding_qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            ),
            "value": str(Decimal(r.value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "outstanding_value": str(
                Decimal(r.outstanding_value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            ),
        }
        for r in rows
    ]
    return {
        "branch_id": str(branch_id),
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "line_count": sum(i["lines"] for i in items),
        "shortfall_quantity": str(
            sum((Decimal(i["shortfall_quantity"]) for i in items), Decimal("0.000"))
        ),
        "returned_quantity": str(
            sum((Decimal(i["returned_quantity"]) for i in items), Decimal("0.000"))
        ),
        "outstanding_quantity": str(
            sum((Decimal(i["outstanding_quantity"]) for i in items), Decimal("0.000"))
        ),
        "value": str(sum((Decimal(i["value"]) for i in items), Decimal("0.00"))),
        "outstanding_value": str(
            sum((Decimal(i["outstanding_value"]) for i in items), Decimal("0.00"))
        ),
        "items": items,
    }


def _piasters(value: Decimal) -> Decimal:
    """A money amount as the row prints it: rounded to the piaster, half up.

    HALF UP rather than Decimal's default HALF EVEN, because the reader is not a banker: they
    multiply the two cells in front of them, and 1 x 4.1650 has to give the 4.17 the cell shows.
    One function, so the row and the total cannot drift into two conventions again.
    """
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _sum_piasters(values: Iterable[Decimal]) -> Decimal:
    """The set-wide value: the sum of the ROUNDED rows, never a rounded sum of products.

    SUM(ROUND(product, 2)) in SQL looks equivalent and is not: Postgres rounds numeric half away
    from zero, and the row was rounded in Python half even, so ten rows of 4.1650 printed 4.16
    each under a total of 41.70. A total built out of the values the rows print equals its cells
    by construction, and no future change to either engine's rounding can break that.
    """
    return sum((_piasters(v) for v in values), Decimal("0.00"))


async def oversell_variance_lines(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    q: str | None = None,
    skip: int = 0,
    limit: int = 50,
    include_money: bool = True,
) -> dict[str, object]:
    """The oversold sale LINES for a branch, newest first, with the filters that narrow them.

    `oversell_report` above answers "how wrong was the map this period, per medicine". This
    answers the question the person who has to walk to the shelf asks: WHICH sale, which
    medicine, how many units were not on the shelf, how many have come back, and how many are
    still outstanding. One row per oversell variance, so the invoice number travels with it.

    Three figures, and the report keeps them apart on purpose: `shortfall` is what the sale
    recorded that day and never moves; `returned` accumulates later returns against the
    unbatched part; `outstanding` is the difference and is the only one that says whether
    anything still needs a physical count. A report that showed the frozen shortfall alone
    would keep reporting units a customer has already handed back.

    THE FILTER IS ONE FRAGMENT AND BOTH QUERIES USE IT. The rows are a page; the summary is
    every row the filter matches. Two queries that build their own WHERE clause drift, and the
    day they drift the summary describes a different set than the list under it - which reads
    as arithmetic that does not add up and destroys trust in the whole screen.

    `include_money` is decided by the caller from the financial permission, never by this
    function: unit cost and the two values are omitted for a reader who may not see money,
    and the counts stay, because counting a shelf is not a financial act.
    """
    if date_to is None:
        date_to = pharmacy_today()
    if date_from is None:
        date_from = date_to - dt.timedelta(days=29)
    _validate_range(date_from, date_to)
    q_norm = (q or "").strip() or None
    p: dict[str, object] = {
        "b": branch_id,
        "f": date_from,
        "t_excl": date_to + dt.timedelta(days=1),
        "q": q_norm,
        "q_like": f"%{q_norm}%" if q_norm else None,
        "lim": limit,
        "off": skip,
    }
    # One fragment, interpolated into both queries below. Every query that uses it joins
    # medications, because the drug filter is on the medication's name.
    where = """
                WHERE ov.branch_id = :b AND NOT ov.is_deleted
                  AND ov.acknowledged_at >= :f AND ov.acknowledged_at < :t_excl
                  AND (
                      CAST(:q AS text) IS NULL
                      OR m.trade_name ILIKE :q_like
                      OR COALESCE(m.trade_name_ar, '') ILIKE :q_like
                  )
    """
    rows = (
        await session.execute(
            text(
                f"""
                SELECT ov.id, ov.acknowledged_at, ov.invoice_id, i.invoice_number,
                       ov.medication_id, m.trade_name, m.trade_name_ar,
                       ov.quantity_sold, ov.quantity_allocated,
                       ov.shortfall, ov.shortfall_returned,
                       ov.unit_cost, ov.shortfall_value, ov.unit_cost_source,
                       u.full_name AS acknowledged_by
                FROM oversell_variances ov
                JOIN medications m ON m.id = ov.medication_id
                JOIN invoices i ON i.id = ov.invoice_id
                LEFT JOIN users u ON u.id = ov.acknowledged_by
                {where}
                ORDER BY ov.acknowledged_at DESC, ov.id DESC
                LIMIT :lim OFFSET :off
                """  # noqa: S608 - {where} is the constant literal above; every value is a bindparam
            ).bindparams(**p)
        )
    ).all()
    # The totals query has no LIMIT/OFFSET, so it binds without them. Passing the pager's
    # parameters to a statement that does not declare them is an error, not a no-op.
    p_totals = {k: v for k, v in p.items() if k not in ("lim", "off")}
    totals = (
        await session.execute(
            text(
                f"""
                SELECT COUNT(*) AS lines,
                       COALESCE(SUM(ov.shortfall), 0) AS shortfall_qty,
                       COALESCE(SUM(ov.shortfall_returned), 0) AS returned_qty,
                       COALESCE(SUM(ov.shortfall - ov.shortfall_returned), 0) AS outstanding_qty,
                       COALESCE(SUM(ov.shortfall_value), 0) AS value,
                       -- THE UNITS THE MONEY TOTAL CANNOT PRICE, COUNTED OVER THE SAME SET THE
                       -- TOTAL COVERS. The screen used to count them on the page it was showing,
                       -- which is a different population: page two held no uncosted row, so a
                       -- set-wide total printed with no qualification at all. A total and its
                       -- qualification have to answer about the same rows.
                       COALESCE(SUM(
                           CASE WHEN ov.unit_cost_source = 'none'
                                THEN ov.shortfall - ov.shortfall_returned
                                ELSE 0 END
                       ), 0) AS uncosted_units
                FROM oversell_variances ov
                JOIN medications m ON m.id = ov.medication_id
                {where}
                """  # noqa: S608 - {where} is the constant literal above; every value is a bindparam
            ).bindparams(**p_totals)
        )
    ).one()

    # THE SET-WIDE VALUE IS THE SUM OF THE ROUNDED ROW VALUES, NOT A ROUNDED SUM OF PRODUCTS.
    # The row renders `(outstanding * unit_cost)` rounded to a piaster and the summary used to come
    # from `SUM(ROUND(product, 2))` in SQL. Postgres rounds numeric half AWAY FROM ZERO, Python's
    # Decimal rounds HALF EVEN, so a row at unit cost 4.1650 printed 4.16 while the total counted
    # 4.17: ten such rows put the summary a tenth of a pound above the column it summarises, on the
    # screen whose whole job is to be the number somebody trusts. Summing products in SQL can never
    # agree with the cells - it is a different convention in a different engine, and matching the
    # two
    # by hand is a promise that the next change to either one breaks. So the total is built from the
    # same values the rows print: rounded once, in one place, half up, which is also what a reader
    # gets multiplying the two cells in front of them. It equals its cells by construction.
    outstanding_total = Decimal("0.00")
    if include_money:
        priced = (
            await session.execute(
                text(
                    f"""
                    SELECT (ov.shortfall - ov.shortfall_returned) * ov.unit_cost AS product
                    FROM oversell_variances ov
                    JOIN medications m ON m.id = ov.medication_id
                    {where}
                    """  # noqa: S608 - {where} is the constant literal above; every value is a bindparam
                ).bindparams(**p_totals)
            )
        ).all()
        outstanding_total = _sum_piasters(Decimal(r.product) for r in priced)

    def q3(v: object) -> str:
        return str(Decimal(v).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))

    items: list[dict[str, object]] = []
    for r in rows:
        outstanding = Decimal(r.shortfall) - Decimal(r.shortfall_returned)
        item: dict[str, object] = {
            "variance_id": str(r.id),
            "acknowledged_at": r.acknowledged_at.isoformat(),
            "invoice_id": str(r.invoice_id),
            "invoice_number": r.invoice_number,
            "medication_id": str(r.medication_id),
            "trade_name": r.trade_name,
            "trade_name_ar": r.trade_name_ar,
            "quantity_sold": q3(r.quantity_sold),
            "quantity_allocated": q3(r.quantity_allocated),
            "shortfall": q3(r.shortfall),
            "shortfall_returned": q3(r.shortfall_returned),
            "outstanding": q3(outstanding),
            "unit_cost_source": r.unit_cost_source,
            "acknowledged_by": r.acknowledged_by,
        }
        if include_money:
            item["unit_cost"] = str(
                Decimal(r.unit_cost).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            )
            item["shortfall_value"] = str(
                Decimal(r.shortfall_value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            )
            item["outstanding_value"] = str(_piasters(outstanding * Decimal(r.unit_cost)))
        items.append(item)

    out: dict[str, object] = {
        "branch_id": str(branch_id),
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "q": q_norm,
        "skip": skip,
        "limit": limit,
        "line_count": int(totals.lines),
        "shortfall_quantity": q3(totals.shortfall_qty),
        "returned_quantity": q3(totals.returned_qty),
        "outstanding_quantity": q3(totals.outstanding_qty),
        "items": items,
    }
    if include_money:
        out["value"] = str(Decimal(totals.value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        out["outstanding_value"] = str(outstanding_total)
        out["uncosted_units"] = q3(totals.uncosted_units)
    return out


async def movement_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
    mover_limit: int = 10,
) -> dict[str, object]:
    """Stock-movement analysis for a branch over an inclusive local-day range:
    totals by movement_type, plus fast/slow movers ranked by 'sale_out' volume
    (pharmaos-phase-3-execution-plan-analytics.md P3-M2: "تحليل الحركة ...
    وبطيء/سريع الحركة"). Backed by ix_stock_movements_branch_type_day
    (branch_id, movement_type, business_day) — the day the movement BELONGS to, recorded when it
    was written, not a day derived from `created_at` at read time (20261229001300). A read-time
    cast resolves against the connection's timezone, so correcting a pharmacy's zone re-files last
    month's movements into another month; the stored day cannot be re-filed. Same rule as
    reporting_service.sales_report (P3-M1), whose window is already the business day.

    Fast/slow volume is NET sold units (sale_out minus return_in). Slow movers are
    medications CURRENTLY IN STOCK at this branch
    (branch_inventory row with cached_quantity > 0), ranked by their LOWEST
    sale_out volume in the range (zero first) — a stagnant-shelf-space signal,
    distinct from items simply never stocked here at all.
    """
    _validate_range(date_from, date_to)
    # BOTH BOUNDS ARE DATES, because the column they bound is a date. `date_to + 1 day` existed to
    # make a timestamp comparison half-open; a DATE column needs no such trick, and `BETWEEN` on
    # business_day is inclusive on both ends exactly as the caller's range is.
    p: dict[str, object] = {
        "b": branch_id,
        "f": date_from,
        "t": date_to,
    }

    # 1) Totals by movement type — the branch's full ledger vocabulary is
    # always present (zero-filled) so a caller never has to special-case a
    # type that had no activity this range.
    type_rows = (await session.execute(text("""
                SELECT movement_type, COUNT(*) AS n, COALESCE(SUM(quantity_delta), 0) AS net_qty
                FROM stock_movements
                WHERE branch_id = :b AND NOT is_deleted
                  AND business_day BETWEEN :f AND :t
                GROUP BY movement_type
                """).bindparams(**p))).all()
    by_type: dict[str, object] = {t: {"count": 0, "net_quantity": "0.000"} for t in _MOVEMENT_TYPES}
    for r in type_rows:
        by_type[r.movement_type] = {
            "count": int(r.n),
            "net_quantity": str(
                Decimal(r.net_qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            ),
        }
    total_movements = sum(int(r.n) for r in type_rows)

    # 2) Fast movers: top medications by sale_out volume in the range.
    fast_rows = (await session.execute(text("""
                SELECT b.medication_id, m.trade_name, m.trade_name_ar,
                       SUM(-sm.quantity_delta) AS qty_sold
                FROM stock_movements sm
                JOIN medication_batches b ON b.id = sm.batch_id
                JOIN medications m ON m.id = b.medication_id
                WHERE sm.branch_id = :b AND NOT sm.is_deleted AND NOT b.is_deleted
                  AND sm.movement_type IN ('sale_out', 'return_in')
                  AND sm.business_day BETWEEN :f AND :t
                GROUP BY b.medication_id, m.trade_name, m.trade_name_ar
                HAVING SUM(-sm.quantity_delta) > 0
                ORDER BY qty_sold DESC
                LIMIT :lim
                """).bindparams(**p, lim=mover_limit))).all()
    fast_movers = [
        {
            "medication_id": str(r.medication_id),
            "trade_name": r.trade_name,
            "trade_name_ar": r.trade_name_ar,
            "qty_sold": str(Decimal(r.qty_sold).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)),
        }
        for r in fast_rows
    ]

    # 3) Slow movers: currently-stocked SKUs LEFT JOINed to their sale_out
    # volume in the range (0 if none sold at all).
    slow_rows = (await session.execute(text("""
                SELECT bi.medication_id, m.trade_name, m.trade_name_ar, bi.cached_quantity,
                       GREATEST(COALESCE(sold.qty_sold, 0), 0) AS qty_sold
                FROM branch_inventory bi
                JOIN medications m ON m.id = bi.medication_id
                LEFT JOIN (
                    SELECT b.medication_id, SUM(-sm.quantity_delta) AS qty_sold
                    FROM stock_movements sm
                    JOIN medication_batches b ON b.id = sm.batch_id
                    WHERE sm.branch_id = :b AND NOT sm.is_deleted AND NOT b.is_deleted
                      AND sm.movement_type IN ('sale_out', 'return_in')
                      AND sm.business_day BETWEEN :f AND :t
                    GROUP BY b.medication_id
                ) sold ON sold.medication_id = bi.medication_id
                WHERE bi.branch_id = :b AND NOT bi.is_deleted AND NOT m.is_deleted
                  AND bi.cached_quantity > 0
                ORDER BY qty_sold ASC, bi.cached_quantity DESC
                LIMIT :lim
                """).bindparams(**p, lim=mover_limit))).all()
    slow_movers = [
        {
            "medication_id": str(r.medication_id),
            "trade_name": r.trade_name,
            "trade_name_ar": r.trade_name_ar,
            "cached_quantity": str(r.cached_quantity),
            "qty_sold": str(Decimal(r.qty_sold).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)),
        }
        for r in slow_rows
    ]

    # 4) IN TRANSIT — its own figure, not a movement type and not folded into either branch's
    # stock. Goods in a car are on nobody's shelf: the sending branch's `transfer_out` already
    # happened, the receiving branch's `transfer_in` has not, and a report that showed only the
    # two movement buckets would leave the units unaccounted for in between. Derived from the
    # documents (status = 'sent'), because a stored copy of this is a copy that can disagree.
    from pharmaos_api.services import transfer_service

    transit = await transfer_service.in_transit(session, branch_id=branch_id)

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "total_movements": total_movements,
        "by_type": by_type,
        "fast_movers": fast_movers,
        "slow_movers": slow_movers,
        "in_transit": transit,
    }


async def expiry_waste_report(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
) -> dict[str, object]:
    """Expiry & waste analytics (P3-M3): buckets + waste value + a forward
    trend + locked/expired capital — reusing expiry_alerts and
    batch_status_report per the execution plan rather than re-deriving them
    (both re-verified against their actual return shapes from source before
    wiring this up, not from memory).

    Two different time semantics share this one report, documented explicitly
    so the date range's scope is never ambiguous:
      - `buckets` (from expiry_alerts) and `trend` are ALWAYS "as of today" —
        near-expiry risk on ACTIVE stock does not take a date range; today's
        90-day horizon is today's horizon regardless of what range the caller
        passed for the waste side.
      - `waste_swept` respects [date_from, date_to] — it answers "how much
        was written off as expired DURING this period."

    Waste-value correctness note (verified from expiry_sweep's own source
    before writing this, not assumed by analogy with sale_out): expiry_sweep
    writes each expiry_writeoff movement with quantity_delta = 0 — the batch's
    PHYSICAL quantity is untouched by expiry (only its SELLABLE-cache
    contribution is removed, same convention as quarantine). So waste value
    can NOT be read from SUM(quantity_delta) the way sale_out volume is in
    movement_report — that would always be zero. It is instead the swept
    batches' own stored `quantity x purchase_price`, joined from the movement
    (whose `business_day` is the day the write-off belongs to, recorded when it was written) to the
    batch (which
    still carries the real quantity). The aggregation groups by batch_id BEFORE
    summing, so a batch with more than one expiry_writeoff movement in the
    range (a manual re-activation of an expired batch lets the next sweep
    write a second one) still contributes its quantity/value ONCE — the batch's
    physical units did not double. Deliberately NOT filtered by the batch's
    CURRENT status — the movement log is the historical record of what
    happened during the period; a batch's status filter would let a later
    reclassification retroactively rewrite history.
    """
    _validate_range(date_from, date_to)

    buckets = await expiry_alerts(session, branch_id=branch_id)
    status_report = await batch_status_report(session, branch_id=branch_id)
    by_status = cast("dict[str, dict[str, object]]", status_report["by_status"])

    waste_row = (await session.execute(text("""
                SELECT COUNT(*) AS n,
                       COALESCE(SUM(qty), 0) AS qty,
                       COALESCE(SUM(qty * price), 0) AS value
                FROM (
                    SELECT sm.batch_id, MAX(b.quantity) AS qty, MAX(b.purchase_price) AS price
                    FROM stock_movements sm
                    JOIN medication_batches b ON b.id = sm.batch_id
                    WHERE sm.branch_id = :b AND NOT sm.is_deleted AND NOT b.is_deleted
                      AND sm.movement_type = 'expiry_writeoff'
                      AND sm.business_day BETWEEN :f AND :t
                    GROUP BY sm.batch_id
                ) sub
                """).bindparams(b=branch_id, f=date_from, t=date_to))).one()

    # Forward trend: ACTIVE stock's value by week-of-expiry over the same
    # EXPIRY_WARNING_DAYS horizon expiry_alerts already uses (13 weekly
    # buckets covering days 0-90; the last bucket is a partial 7-day week).
    # Wrapped in an inner ORDER BY expiry_date subquery deliberately: without
    # it, the WHERE clause (branch_id + status='active') matches THREE
    # different overlapping partial indexes equally well
    # (idx_batches_branch_med, idx_batches_branch_status, idx_batches_expiry)
    # and different Postgres instances/table-statistics states picked
    # different ones non-deterministically (caught by running the full suite
    # against a genuinely fresh database — a query-plan guard using the
    # un-wrapped query passed locally but was flaky). The inner ORDER BY
    # deterministically prefers idx_batches_expiry on every instance tested,
    # and it's also the semantically correct choice: expiry_date lands in the
    # Index Cond itself rather than a post-scan Filter, which is the tightest
    # possible scan for a date-range query.
    weeks = -(-EXPIRY_WARNING_DAYS // 7)  # ceil division
    trend_rows = (
        await session.execute(text("""
                SELECT week_idx, COUNT(*) AS n, SUM(qty) AS qty, SUM(qty * price) AS value
                FROM (
                    SELECT LEAST(FLOOR((expiry_date - CURRENT_DATE) / 7.0), :max_week)::int
                               AS week_idx,
                           quantity AS qty, purchase_price AS price
                    FROM medication_batches
                    WHERE branch_id = :b AND NOT is_deleted AND status = 'active'
                      AND quantity > 0
                      AND expiry_date >= CURRENT_DATE
                      AND expiry_date <= CURRENT_DATE + :horizon
                    ORDER BY expiry_date
                ) sub
                GROUP BY week_idx
                """).bindparams(b=branch_id, max_week=weeks - 1, horizon=EXPIRY_WARNING_DAYS))
    ).all()
    trend: list[dict[str, object]] = [
        {"week": i, "count": 0, "quantity": "0.000", "value": "0.00"} for i in range(weeks)
    ]
    for r in trend_rows:
        trend[int(r.week_idx)] = {
            "week": int(r.week_idx),
            "count": int(r.n),
            "quantity": str(Decimal(r.qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)),
            "value": str(Decimal(r.value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        }

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "as_of": buckets["as_of"],
        "buckets": buckets["buckets"],
        "expired_value": by_status["expired"]["total_value"],
        "locked_value": status_report["locked_value"],
        "waste_swept": {
            "count": int(waste_row.n),
            "quantity": str(
                Decimal(waste_row.qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            ),
            "value": str(
                Decimal(waste_row.value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            ),
        },
        "trend": trend,
    }


async def list_branches_min(session: AsyncSession) -> list[dict[str, str]]:
    """Minimal active-branch list for operational branch selection (inventory is
    branch-scoped). Distinct from the settings-guarded branch config endpoint."""
    rows = (
        await session.execute(
            select(Branch.id, Branch.name, Branch.currency_code)
            .where(Branch.is_deleted.is_(False), Branch.is_active.is_(True))
            .order_by(Branch.name)
        )
    ).all()
    return [{"id": str(r[0]), "name": r[1], "currency_code": r[2]} for r in rows]


# ------------------------------ suppliers (minimal) ------------------------------


async def list_suppliers(session: AsyncSession) -> list[dict[str, str]]:
    rows = (
        await session.execute(
            text("SELECT id, name FROM suppliers WHERE NOT is_deleted ORDER BY name")
        )
    ).all()
    return [{"id": str(r[0]), "name": r[1]} for r in rows]


async def create_supplier(session: AsyncSession, *, actor: User, name: str) -> dict[str, str]:
    """Minimal (Q2) supplier: name only. Full supplier management is Phase 2."""
    clean = name.strip()
    if not clean:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Supplier name is required.")
    row = (
        await session.execute(
            text(
                "INSERT INTO suppliers (name, created_by, updated_by) "
                "VALUES (:n, :a, :a) RETURNING id, name"
            ).bindparams(n=clean, a=actor.id)
        )
    ).one()
    await session.flush()
    return {"id": str(row[0]), "name": row[1]}


# --------------------------- expiry sweep (M11) ---------------------------


#: The job name the maintenance_runs rows carry for this sweep. Writer and reader share it
#: so a rename cannot leave the label reading a job nobody writes.
EXPIRY_SWEEP_JOB = "expiry_sweep"


def _scope_word(allowed_branch_ids: Collection[uuid.UUID] | None) -> str | list[str]:
    """The scope a run row records: the word "all" for a global caller, else the branch ids.

    ONE SPELLING, TWO WRITERS. `start_expiry_sweep` and the end-of-sweep row on the no-run_id path
    both record it, and they must agree - the reader compares the stored value against "all" and
    against the caller's own set, so a second spelling would be a second meaning.
    """
    if allowed_branch_ids is None:
        return "all"
    return sorted(str(b) for b in allowed_branch_ids)


# HOW MANY BATCHES ONE SWEEP TRANSACTION MAY HOLD A LOCK ON. The sweep commits per chunk, so this
# is the ceiling on how long a till can be blocked behind it: at the measured 1.55 ms per swept
# lot, 200 lots is about a third of a second. It is a lock bound, not a batch-size tuning knob -
# raising it buys nothing and lengthens the window.
EXPIRY_SWEEP_CHUNK = 200


#: HOW LONG A RUN ROW MAY SAY "running" BEFORE A READER CALLS IT INTERRUPTED. The state lives in the
#: row, so a process that dies mid-sweep leaves a row saying "running" for ever; the ceiling is what
#: turns that into an honest answer. It is generous on purpose - a full sweep of a large device is
#: minutes, not seconds - and a run that outlives it is not "still working", it is a run nobody is
#: driving. Measured against `ran_at`, which the row writes when it starts.
EXPIRY_SWEEP_RUN_CEILING_SECONDS = 900


def _run_state(outcome: dict[str, object]) -> str:
    """The state a row carries. Absent means "finished", which is what every row written before
    this shape existed means - they were written at the end, after the sweep returned."""
    state = outcome.get("state")
    return state if isinstance(state, str) else "finished"


async def start_expiry_sweep(
    session: AsyncSession,
    *,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
    trigger: Literal["auto", "boot", "cli", "manual"] = "manual",
    commit: bool = True,
) -> uuid.UUID:
    """Write the RUN ROW BEFORE THE SWEEP STARTS and return its id.

    A caller that answers before the work finishes needs something to answer with, and it has to be
    a row: an id held in memory is an id a second process cannot read, and a run that dies would
    leave nothing behind to say it was ever attempted. The branch scope goes in the row too, so a
    reader can refuse a caller who could not have run this sweep.
    """
    row = MaintenanceRun(
        job=EXPIRY_SWEEP_JOB,
        trigger=trigger,
        outcome={"state": "running", "scope": _scope_word(allowed_branch_ids)},
    )
    session.add(row)
    # THE CALLER OWNS THE TRANSACTION, SO THE CALLER SAYS WHETHER IT ENDS HERE. The row must be
    # readable by a second process BEFORE the answer, which is why the manual route passes its own
    # session and lets this commit; a caller inside a request passes commit=False and the request's
    # boundary commits it with everything else. Guarded rather than unconditional for the reason
    # test_transaction_boundary gives: an unguarded commit in a service is a commit nobody can
    # attribute to a boundary.
    if commit:
        await session.commit()
    else:
        await session.flush()
    return row.id


async def read_expiry_run(session: AsyncSession, run_id: uuid.UUID) -> dict[str, object] | None:
    """What happened to one run, read from its row and nothing else.

    `interrupted` is DERIVED, not stored: a row still saying "running" past the ceiling means the
    process that wrote it is gone. Saying "running" for ever would be the same lie as a green step
    named Publish that published nothing.
    """
    row = await session.get(MaintenanceRun, run_id)
    if row is None or row.job != EXPIRY_SWEEP_JOB:
        return None
    outcome = dict(row.outcome or {})
    state = _run_state(outcome)
    if state == "running":
        age = (dt.datetime.now(dt.UTC) - row.ran_at).total_seconds()
        if age > EXPIRY_SWEEP_RUN_CEILING_SECONDS:
            state = "interrupted"
    swept = outcome.get("swept")
    # A SCOPE THAT CANNOT BE READ IS REPORTED AS ABSENT, NOT AS ITSELF. The route refuses a scoped
    # caller whose run has no readable scope, and the response model declares `list[str] | "all" |
    # None` - so a row carrying a dict or a number here would fail the model and answer 500 to the
    # one caller allowed to see it. Normalising in the reader keeps the malformed value out of the
    # envelope without pretending it was readable: absent and unreadable are the same answer to the
    # question the route asks.
    raw_scope = outcome.get("scope")
    if raw_scope == "all":
        scope: str | list[str] | None = "all"
    elif isinstance(raw_scope, list):
        scope = [str(b) for b in raw_scope]
    else:
        scope = None
    return {
        "run_id": str(row.id),
        "state": state,
        "swept": swept if isinstance(swept, int) else None,
        "started_at": row.ran_at.isoformat(),
        "finished_at": outcome.get("finished_at"),
        "scope": scope,
    }


async def expiry_sweep(
    session: AsyncSession,
    *,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
    trigger: Literal["auto", "boot", "cli", "manual"] = "auto",
    run_id: uuid.UUID | None = None,
    commit: bool = True,
) -> dict[str, int]:
    """Mark past-expiry ACTIVE batches as 'expired' and remove their quantity
    from the derived cache — expired stock must never look sellable on any
    screen. Runs at boot and via the CLI (cron-able on the device).

    Ledger: one expiry_writeoff movement per swept batch (delta 0 — the
    physical quantity is unchanged; the SELLABLE stock changed, same convention
    as quarantine). The sale path already refuses expired batches by date; the
    sweep aligns statuses and the cache with that reality.

    The RUN is recorded separately, one maintenance_runs row per invocation, because the
    ledger can only record effects: a sweep that quarantined nothing has no batch to hang a
    movement on, and a screen reading only the ledger cannot tell that sweep from one that
    never happened. `trigger` is what started it - the cadence, the boot path, the CLI, or a
    person pressing the button - so the header's «آخر حجر تلقائي» stops moving when a human
    presses it.
    """
    today = pharmacy_today()
    swept = 0
    # THE SWEEP COMMITS PER CHUNK, SO THE LOCK IT TAKES IS BOUNDED. The predicate and the index are
    # unchanged - the branch filter and the date bound are the WHERE they always were, and
    # idx_batches_expiry ON (branch_id, expiry_date) WHERE status='active' serves them - so this was
    # never a full scan. What was wrong is the LOCK: with_for_update() over the whole matching set
    # held every one of those batches until the sweep's transaction ended, and the tills sell from
    # the same rows. At the measured 1.55 ms per swept lot, a 7,000-lot switchover blocked selling
    # for about eleven seconds in the busiest moment a pharmacy has.
    #
    # NO ORDER BY AND NO KEYSET, AND THAT IS DELIBERATE. Each chunk sets its rows to 'expired', so
    # after the commit they no longer match `status == 'active'` and cannot come back in the next
    # iteration; a LIMIT loop terminates on the predicate itself. An ORDER BY would sort the whole
    # remaining set on every pass to buy an ordering nothing here needs.
    while True:
        chunk = list(
            (
                await session.execute(
                    select(MedicationBatch)
                    .where(
                        MedicationBatch.is_deleted.is_(False),
                        MedicationBatch.status == "active",
                        MedicationBatch.expiry_date < today,
                        # F-001: a non-global caller sweeps only its member branches.
                        *(
                            [MedicationBatch.branch_id.in_(list(allowed_branch_ids))]
                            if allowed_branch_ids is not None
                            else []
                        ),
                    )
                    .limit(EXPIRY_SWEEP_CHUNK)
                    .with_for_update()
                )
            ).scalars()
        )
        if not chunk:
            break
        for batch in chunk:
            session.add(
                StockMovement(
                    branch_id=batch.branch_id,
                    batch_id=batch.id,
                    movement_type="expiry_writeoff",
                    # THE SWEEP MARKS, IT DOES NOT REMOVE: the delta is zero, no value leaves
                    # the ledger, and pricing this row would put a number on a movement that
                    # moved nothing.
                    unit_cost=None,
                    quantity_delta=Decimal(0),  # physical qty unchanged; sellable stock changed
                    reference_type="system",
                    # The other cause: expired, not damaged. A report can now tell them
                    # apart without reading anybody's prose.
                    writeoff_cause="expired",
                    reason="expiry_sweep",
                )
            )
            batch.status = "expired"
            # After the status lands: the recompute sums ACTIVE batches only.
            await recompute_cached_quantity(session, batch.branch_id, batch.medication_id)
        swept += len(chunk)
        if len(chunk) < EXPIRY_SWEEP_CHUNK:
            break
        # THE COMMIT IS THE POINT OF THE CHUNK: it releases this chunk's row locks before the next
        # one is taken, so a batch the sweep has not reached yet is never held behind it. A caller
        # that owns a transaction passes commit=False and gets one flush per chunk instead - the
        # locks are then held to the end, which is the caller's choice to make and not something
        # this function can see.
        if commit:
            await session.commit()
        else:
            await session.flush()
    # Same transaction as the last chunk: a run that rolled back did not happen, and a run recorded
    # without its effects would be the lie this table exists to end. A sweep that dies mid-way has
    # committed the chunks it finished - their movements are in the ledger - and has no run header,
    # which is the truthful shape of a partial sweep rather than a header that claims a total.
    # THE ROW IS FINISHED, NOT WRITTEN AT THE END, when a caller created it before the work started:
    # the id it answered with has to keep meaning the same run. A caller that passed no id gets the
    # old shape - one row, written once, at the end - so boot, the CLI and the nightly keep behaving
    # exactly as they did.
    finished_at = dt.datetime.now(dt.UTC).isoformat()
    if run_id is None:
        # THE ROW'S SCOPE IS "all" ON THIS PATH, AND WRITING NO KEY WAS THE DEFECT. boot, the CLI
        # and the nightly sweep are called with no run_id and no allowed_branch_ids: they sweep
        # every branch, so "all" is the true value. The key was simply absent - a field missing
        # where it had a value - and once the reader started failing closed on an absent scope,
        # every branch user lost the result of the sweep that runs on their own stock at 02:00. A
        # branch manager is entitled to that row, and the honest fix is the value, not an
        # exception in the reader.
        session.add(
            MaintenanceRun(
                job=EXPIRY_SWEEP_JOB,
                trigger=trigger,
                outcome={
                    "state": "finished",
                    "scope": _scope_word(allowed_branch_ids),
                    "swept": swept,
                    "finished_at": finished_at,
                },
            )
        )
    else:
        row = await session.get(MaintenanceRun, run_id)
        if row is not None:
            row.outcome = {
                **(row.outcome or {}),
                "state": "finished",
                "swept": swept,
                "finished_at": finished_at,
            }
    if commit:
        await session.commit()
    else:
        await session.flush()
    return {"swept": swept}


# ------------------------------ sale stock variances ------------------------------


async def boot_check_and_heal(session: AsyncSession) -> dict[str, dict[str, object]]:
    """At app boot: sweep past-expiry batches, then verify
    cached_quantity == SUM(active batches) for every branch and self-heal any
    drift by rebuilding from batch truth (the cache is derived, so a rebuild is
    always safe). Returns a per-branch summary for the boot log."""
    swept = await expiry_sweep(session, trigger="boot")
    summary = await heal_cache_drift(session)
    summary["_expiry_sweep"] = {"swept": swept["swept"]}
    return summary


async def shelf_history(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_id: uuid.UUID,
    limit: int = 20,
) -> list[dict[str, object]]:
    """Every recorded shelf move for one medication in one branch, newest first.

    The moves already exist: both writers record SETTINGS_CHANGED with
    shelf_location_old / shelf_location (first receipt in receive_batch, every later
    move through update_stock_settings). Reading them back from the audit trail is the
    point of the history: a slot that changes with no name and no date attached is a
    slot two people will disagree about, and the row on the screen only ever shows the
    current answer.

    Empty list is a real answer here - it means the slot has never moved since it was
    first written, not that the read failed. The caller renders nothing in that case.
    """
    rows = (
        (
            await session.execute(
                text(
                    "SELECT created_at, actor_username, "
                    "metadata->>'shelf_location_old' AS shelf_old, "
                    "metadata->>'shelf_location' AS shelf_new, "
                    "metadata->>'source' AS source "
                    "FROM audit_logs "
                    "WHERE branch_id = :b AND entity_type = 'medication' AND entity_id = :m "
                    "AND metadata ? 'shelf_location' "
                    "ORDER BY created_at DESC, id DESC LIMIT :n"
                ).bindparams(b=branch_id, m=medication_id, n=limit)
            )
        )
        .mappings()
        .all()
    )
    # LITERAL KEYS, ONE ROW AT A TIME. `[dict(r) for r in rows]` handed back whatever the query
    # selected, so the response-model audit could not compare this return path with the model the
    # route declares - the shape was the query's, not the contract's. The keys below are the five
    # the query selects, and ShelfHistoryRowData declares the same five.
    return [
        {
            "created_at": r["created_at"],
            "actor_username": r["actor_username"],
            "shelf_old": r["shelf_old"],
            "shelf_new": r["shelf_new"],
            "source": r["source"],
        }
        for r in rows
    ]


async def shelf_contents(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    shelf: str,
    limit: int = 200,
) -> dict[str, object]:
    """What is recorded on one shelf, at BATCH grain - the question the stock list cannot answer.

    The shelf lives on branch_inventory, one row per (branch, medicine), and a batch carries no
    shelf. So this is a join, not a column: the slot names the medicines, and their batches supply
    the quantity, the expiry and the status that a person standing at the shelf actually needs.

    The answer is honest about that gap in its own shape: every row is a BATCH of a medicine that is
    RECORDED on this slot, which is not the same as this batch being on this slot. The screen says
    so
    in words, and the field is named `basis` so a caller cannot mistake the grain.
    """
    code = normalize_shelf_location(shelf)
    if code is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A shelf code is required.")
    rows = (
        (
            await session.execute(
                text(
                    "SELECT m.id AS medication_id, m.trade_name_ar, m.trade_name, "
                    "mb.id AS batch_id, mb.batch_number, mb.expiry_date, mb.quantity, mb.status, "
                    "bi.shelf_location "
                    "FROM branch_inventory bi "
                    "JOIN medications m ON m.id = bi.medication_id AND NOT m.is_deleted "
                    "LEFT JOIN medication_batches mb ON mb.medication_id = m.id "
                    "  AND mb.branch_id = bi.branch_id AND NOT mb.is_deleted "
                    "WHERE bi.branch_id = :b AND NOT bi.is_deleted AND bi.shelf_location = :s "
                    "ORDER BY mb.expiry_date NULLS LAST, m.trade_name_ar, mb.id "
                    "LIMIT :n"
                ).bindparams(b=branch_id, s=code, n=min(max(limit, 1), 500))
            )
        )
        .mappings()
        .all()
    )
    medicines = {r["medication_id"] for r in rows}
    return {
        "shelf": code,
        "basis": "batches of medicines recorded on this shelf; a batch carries no shelf of its own",
        "medicines": len(medicines),
        "rows": [dict(r) for r in rows],
    }


# THE HALF OF TRACEABILITY THAT WAS MISSING. Every batch route in this product asks about the batch
# ON THE SHELF: list it, adjust it, change its status, write it off, report its value. None of them
# answers the question a recall asks - where did the SOLD units go - so on the night a lot is
# withdrawn the answer needs somebody who can open the database, and a pharmacy does not have one.
# The rows are already there: invoice_items.batch_id names the batch each sold slice came from, and
# invoices carries the number, the day and the customer when there is one.
async def trace_batch_forward(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    batch_id: uuid.UUID,
    limit: int = 500,
) -> dict[str, object] | None:
    """The invoices that carried this batch, newest first, with what the record can honestly say.

    A walk-in sale carries no customer: `invoices.customer_id` is nullable and most invoices in a
    real database have none. The answer says so as a count rather than leaving an empty column that
    reads as a broken screen - "these receipts went out at these times" is the true sentence for a
    walk-in.
    """
    batch = (
        await session.execute(
            select(
                MedicationBatch.id,
                MedicationBatch.batch_number,
                MedicationBatch.expiry_date,
                MedicationBatch.status,
                MedicationBatch.quantity,
                MedicationBatch.medication_id,
                Medication.trade_name_ar,
                Medication.trade_name,
            )
            .join(Medication, Medication.id == MedicationBatch.medication_id)
            .where(
                MedicationBatch.id == batch_id,
                MedicationBatch.branch_id == branch_id,
                MedicationBatch.is_deleted.is_(False),
            )
        )
    ).first()
    if batch is None:
        return None

    rows = (
        await session.execute(
            select(
                Invoice.id,
                Invoice.invoice_number,
                Invoice.business_day,
                Invoice.created_at,
                Invoice.status,
                Invoice.customer_id,
                DataSubject.full_name,
                InvoiceItem.quantity,
                InvoiceItem.qty_smallest,
            )
            .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
            .outerjoin(Customer, Customer.id == Invoice.customer_id)
            .outerjoin(DataSubject, DataSubject.id == Customer.subject_id)
            .where(
                InvoiceItem.batch_id == batch_id,
                Invoice.branch_id == branch_id,
                Invoice.is_deleted.is_(False),
            )
            .order_by(Invoice.created_at.desc(), Invoice.id.desc())
            .limit(min(max(limit, 1), 2000))
        )
    ).all()

    invoices = [
        {
            # THE NUMBER IS WHAT A PERSON READS ALOUD; THE ID IS WHAT OPENS THE RECEIPT. A row that
            # carried only the number would need a second lookup to link anywhere, and a row that
            # carried only the id would be unreadable on the phone.
            "invoice_id": str(r.id),
            "invoice_number": r.invoice_number,
            "business_day": r.business_day,
            "sold_at": r.created_at,
            "status": r.status,
            "quantity": r.quantity,
            "qty_smallest": r.qty_smallest,
            # THE NAME ONLY WHERE THE RECORD HAS ONE. A blank string here would be indistinguishable
            # from a customer whose name was never filled in.
            "customer_name": r.full_name,
        }
        for r in rows
    ]
    with_customer = sum(1 for i in invoices if i["customer_name"])
    return {
        "batch": {
            "id": str(batch.id),
            "batch_number": batch.batch_number,
            "expiry_date": batch.expiry_date,
            "status": batch.status,
            "on_hand": batch.quantity,
            "medication_id": str(batch.medication_id),
            "medication_name": batch.trade_name_ar or batch.trade_name,
        },
        "invoices": invoices,
        "totals": {
            "invoices": len(invoices),
            "with_customer": with_customer,
            # THE TRUE SENTENCE ABOUT PATIENTS, COUNTED. A walk-in sale names nobody, so the view
            # says how many receipts cannot name a person rather than drawing an empty column and
            # letting the reader conclude the screen is broken.
            "walk_in": len(invoices) - with_customer,
        },
    }


# A RECALL NAMES A LOT, NOT AN ID. Two deliveries of the same lot can be two batches - same number
# on the box, possibly different expiry - so the person holding the notice cannot be asked for a
# batch id. This resolves every batch in the branch carrying that number and returns the union of
# their invoices.
#
# THE SAME INVOICE CAN CARRY TWO BATCHES WITH THE SAME NUMBER (a split line), so it appears ONCE
# with its quantities summed. A recall answer that says "17 receipts" when it means 17 lines is the
# kind of number that gets repeated on a phone call, so the totals count invoices.
async def trace_lot_forward(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    batch_number: str,
    limit: int = 500,
) -> dict[str, object] | None:
    """Every invoice that carried any batch in this branch with this lot number."""
    number = (batch_number or "").strip()
    if not number:
        return None
    batches = (
        await session.execute(
            select(
                MedicationBatch.id,
                MedicationBatch.batch_number,
                MedicationBatch.expiry_date,
                MedicationBatch.status,
                MedicationBatch.quantity,
                Medication.trade_name_ar,
                Medication.trade_name,
            )
            .join(Medication, Medication.id == MedicationBatch.medication_id)
            .where(
                MedicationBatch.branch_id == branch_id,
                MedicationBatch.batch_number == number,
                MedicationBatch.is_deleted.is_(False),
            )
            .order_by(MedicationBatch.expiry_date.asc().nulls_last(), MedicationBatch.id)
        )
    ).all()
    if not batches:
        # NONE RATHER THAN AN EMPTY ANSWER. "No batches with this number" and "the batches sold
        # nothing" are different sentences, and the first one means the person mistyped the notice.
        return None

    batch_ids = [b.id for b in batches]
    rows = (
        await session.execute(
            select(
                Invoice.id,
                Invoice.invoice_number,
                Invoice.business_day,
                Invoice.created_at,
                Invoice.status,
                Invoice.customer_id,
                DataSubject.full_name,
                func.sum(InvoiceItem.quantity).label("quantity"),
                func.sum(InvoiceItem.qty_smallest).label("qty_smallest"),
            )
            .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
            .outerjoin(Customer, Customer.id == Invoice.customer_id)
            .outerjoin(DataSubject, DataSubject.id == Customer.subject_id)
            .where(
                InvoiceItem.batch_id.in_(batch_ids),
                Invoice.branch_id == branch_id,
                Invoice.is_deleted.is_(False),
            )
            .group_by(
                Invoice.id,
                Invoice.invoice_number,
                Invoice.business_day,
                Invoice.created_at,
                Invoice.status,
                Invoice.customer_id,
                DataSubject.full_name,
            )
            .order_by(Invoice.created_at.desc(), Invoice.id.desc())
            .limit(min(max(limit, 1), 2000))
        )
    ).all()

    invoices = [
        {
            "invoice_id": str(r.id),
            "invoice_number": r.invoice_number,
            "business_day": r.business_day,
            "sold_at": r.created_at,
            "status": r.status,
            "quantity": r.quantity,
            "qty_smallest": r.qty_smallest,
            "customer_name": r.full_name,
        }
        for r in rows
    ]
    with_customer = sum(1 for i in invoices if i["customer_name"])
    return {
        "lot": number,
        "batches": [
            {
                "id": str(b.id),
                "batch_number": b.batch_number,
                "expiry_date": b.expiry_date,
                "status": b.status,
                "on_hand": b.quantity,
                "medication_name": b.trade_name_ar or b.trade_name,
            }
            for b in batches
        ],
        "invoices": invoices,
        "totals": {
            "batches": len(batches),
            # INVOICES, NOT LINES. One receipt that carried two batches of this lot is one receipt.
            "invoices": len(invoices),
            "with_customer": with_customer,
            "walk_in": len(invoices) - with_customer,
        },
    }
