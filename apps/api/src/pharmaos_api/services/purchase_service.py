"""Purchase orders (P2-M2): request -> approve -> receive.

Lifecycle (status): draft -> pending_approval -> approved -> partially_received
-> received; cancel from draft/pending_approval/approved. Receiving a line
REUSES inventory_service.receive_batch (batch + purchase_in movement + derived
-cache delta) linked via reference_type='purchase_order' — goods-in flows
through the one inventory ledger, and a whole multi-line receipt is ONE atomic
transaction (receive_batch does not commit; this service commits once).

PO-line quantities are AT THE ORDERED PACKAGING LEVEL (the packaging_id level
the line was written in — box/strip/tablet), like invoice_items store the
sale-level display quantity; unit_cost is per that level. The BATCH LEDGER
stays in the smallest unit (CLAUDE.md): receiving converts via
catalog_service.smallest_unit_factor (qty x factor into the batch,
unit_cost / factor as the per-smallest purchase price). The PO lifecycle is
audited (purchase_order.created/submitted/approved/received/cancelled): a
status column alone cannot say who did what, and receiving writes stock value. Permissions (router):
create/submit/cancel = purchases.create, approve = purchases.approve, receive = purchases.receive.
"""

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import ColumnElement, bindparam, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import money
from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationPackaging,
    PurchaseItem,
    PurchaseOrder,
    PurchaseReceipt,
    PurchaseReceiptKey,
    PurchaseReceiptLine,
    Supplier,
    User,
)
from pharmaos_api.services import (
    audit_service,
    catalog_service,
    idempotency,
    inventory_service,
    numbering,
    purchase_cost_service,
    receipt_price_service,
)
from pharmaos_api.timeutil import pharmacy_today

MAX_PAGE_SIZE = 100
_OPEN_FOR_RECEIVE = {"approved", "partially_received"}
# Review D4: a partially_received PO can be CANCELLED to close out the
# undelivered remainder — already-received stock stays booked (it is real
# inventory); cancelling just stops expecting the rest.
_CANCELLABLE = {"draft", "pending_approval", "approved", "partially_received"}


@dataclass(frozen=True)
class PurchaseLineIn:
    medication_id: uuid.UUID
    packaging_id: uuid.UUID
    qty_ordered: Decimal
    unit_cost: Decimal


@dataclass(frozen=True)
class ReceiptLineIn:
    purchase_item_id: uuid.UUID
    batch_number: str
    expiry_date: dt.date
    quantity: Decimal
    gtin: str | None = None
    serials: list[str] | None = None
    # The public price printed on the supplier's invoice for this line, when the
    # operator read one off it. Optional: it is evidence, and a guessed one is
    # worse than an empty one.
    public_price: Decimal | None = None
    # WHAT THIS DELIVERY ACTUALLY CONTAINED, beyond the units being paid for
    # (20261225000100). All optional and all at this line's own packaging level, so a
    # receiving screen that knows nothing about them sends nothing and books exactly what
    # it booked before.
    #
    # `bonus_quantity` is free stock: it goes into the batch quantity, never into the
    # payable. `discount_amount` and `discount_percent` are the SAME money stated two
    # ways, and a line may carry one of them, not both: the service refuses both at once
    # rather than picking one and silently ignoring the other. `freight_amount` is what the
    # distributor charged to deliver these goods.
    bonus_quantity: Decimal = Decimal("0")
    discount_amount: Decimal | None = None
    discount_percent: Decimal | None = None
    freight_amount: Decimal = Decimal("0")
    # WHAT THE DRIVER TOOK BACK (20261226000100), at this line's own packaging level. `quantity`
    # above is what was ACCEPTED - the units that go on the shelf and that the pharmacy pays for -
    # and this is what never entered stock, with the reason it did not. A line may be entirely
    # refused: `quantity` 0 with a refused quantity is a delivery that happened and brought
    # nothing, which is a fact worth recording rather than a request to ignore.
    refused_quantity: Decimal = Decimal("0")
    refusal_reason: str | None = None


@dataclass(frozen=True)
class GoodsIn:
    """What one goods-in produced: the order as it now stands, its lines, and the delivery document.

    A dataclass rather than a third tuple element because a caller that wants the order must not
    have to remember which position the receipt is in, and because the receipt is the point of
    20261226000100: a goods-in is a document, not a set of figures accumulated on a purchase line.
    """

    po: PurchaseOrder
    items: list[PurchaseItem]
    # THE ANNOTATION WAS THE LIE, NOT THE VALUE. `_receipt_for_key` answers None for a key written
    # before receipts were documents, and the two call sites passed that None into this field.
    # Dataclasses do not validate, and the consumer (hide_cost_fields) returns a non-dict unchanged,
    # so the response carried `receipt: null` and nothing raised - the historical case the docstring
    # already describes. Declaring the union is what makes the reader see that case instead of a
    # promise the code does not keep.
    receipt: dict[str, object] | None


def _po_dict(po: PurchaseOrder) -> dict[str, object]:
    return {
        "id": str(po.id),
        "branch_id": str(po.branch_id),
        "supplier_id": str(po.supplier_id),
        "po_number": po.po_number,
        "status": po.status,
        "order_date": po.order_date.isoformat(),
        "expected_date": po.expected_date.isoformat() if po.expected_date else None,
        "currency_code": po.currency_code,
        "subtotal": str(po.subtotal),
        "tax_amount": str(po.tax_amount),
        "total": str(po.total),
        "notes": po.notes,
        "approved_by": str(po.approved_by) if po.approved_by else None,
        "approved_at": po.approved_at.isoformat() if po.approved_at else None,
        "created_at": po.created_at.isoformat(),
    }


def _item_dict(
    item: PurchaseItem,
    pkg: MedicationPackaging | None = None,
    med: Medication | None = None,
) -> dict[str, object]:
    """One order line. `medication_name_ar` / `medication_name` are carried on
    the line so a receiving screen can name the product without a follow-up
    request per product (UI slice, Dec 2026)."""
    d: dict[str, object] = {
        "id": str(item.id),
        "medication_id": str(item.medication_id),
        "packaging_id": str(item.packaging_id),
        "qty_ordered": str(item.qty_ordered),
        "qty_received": str(item.qty_received),
        "unit_cost": str(item.unit_cost),
        "line_total": str(item.line_total),
        # What was actually supplied on this line, so a receiving screen can show the
        # operator the terms already recorded instead of asking for them twice
        # (20261225000100). The bonus is a quantity and is always shown; the two money
        # figures are nulled for a caller without the financial permission, like the rest
        # of the line's money.
        "bonus_quantity": str(item.bonus_quantity),
        "discount_amount": str(item.discount_amount),
        "freight_amount": str(item.freight_amount),
        "packaging_name_ar": None,
        "packaging_level": None,
        "medication_name_ar": None,
        "medication_name": None,
    }
    if pkg is not None:
        d["packaging_name_ar"] = pkg.name_ar
        d["packaging_level"] = pkg.level
    if med is not None:
        d["medication_name_ar"] = med.trade_name_ar
        d["medication_name"] = med.trade_name
    return d


async def to_dict(
    session: AsyncSession, po: PurchaseOrder, items: list[PurchaseItem]
) -> dict[str, object]:
    body = _po_dict(po)
    packaging: dict[uuid.UUID, MedicationPackaging] = {}
    medications: dict[uuid.UUID, Medication] = {}
    if items:
        rows = await session.execute(
            select(MedicationPackaging).where(
                MedicationPackaging.id.in_([i.packaging_id for i in items])
            )
        )
        packaging = {p.id: p for p in rows.scalars().all()}
        med_rows = await session.execute(
            select(Medication).where(Medication.id.in_({i.medication_id for i in items}))
        )
        medications = {m.id: m for m in med_rows.scalars().all()}
    body["items"] = [
        _item_dict(i, packaging.get(i.packaging_id), medications.get(i.medication_id))
        for i in items
    ]
    return body


async def get_items(session: AsyncSession, po_id: uuid.UUID) -> list[PurchaseItem]:
    return list(
        (
            await session.execute(
                select(PurchaseItem)
                .where(PurchaseItem.purchase_order_id == po_id, PurchaseItem.is_deleted.is_(False))
                .order_by(PurchaseItem.line_no, PurchaseItem.created_at, PurchaseItem.id)
            )
        )
        .scalars()
        .all()
    )


async def get_purchase_order(session: AsyncSession, po_id: uuid.UUID) -> PurchaseOrder:
    po = (
        await session.execute(
            select(PurchaseOrder).where(
                PurchaseOrder.id == po_id, PurchaseOrder.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if po is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Purchase order not found.")
    return po


async def _next_po_number(session: AsyncSession, branch_id: uuid.UUID) -> str:
    """PO-YYYYMMDD-NNNN, allocated from the same branch-day counter as a sale.

    One numbering rule for every document (services/numbering.py); the purchase
    order used to keep a fourth copy of it.
    """
    return await numbering.next_number(
        session, branch_id=branch_id, doc_type=numbering.PURCHASE_ORDER
    )


async def create_purchase_order(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    lines: list[PurchaseLineIn],
    expected_date: dt.date | None = None,
    notes: str | None = None,
    tax_amount: Decimal | None = None,
) -> tuple[PurchaseOrder, list[PurchaseItem]]:
    """Create a DRAFT purchase order with its lines; amounts computed server-side.

    INPUT VAT IS CAPTURED, NOT COMPUTED (plan ٣.٨ / ٥.٧, the same work stated twice). This
    function wrote `tax_amount = Decimal("0")` on every order, so the tax bundle declared zero
    input VAT for a year of purchases - the largest number in the inspection file was the one
    nobody had entered. The number is now typed in from the distributor's invoice at entry,
    stored as given, and shown; the product takes no position on whether it is deductible,
    because that is the pharmacy's tax position and its accountant's call, not a rule this tree
    can encode. `subtotal` stays the cost basis (purchase_price is net of it), and the order's
    `total` is what the distributor billed, which is also the debt the ledger posts.
    """
    if not lines:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="At least one line is required.")

    branch = await session.get(Branch, branch_id)
    if branch is None or branch.is_deleted or not branch.is_active:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")
    supplier = (
        await session.execute(
            select(Supplier).where(Supplier.id == supplier_id, Supplier.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if supplier is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown supplier.")

    for line in lines:
        if line.qty_ordered <= 0 or line.unit_cost < 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid line qty/cost.")
        pkg = (
            await session.execute(
                select(MedicationPackaging).where(
                    MedicationPackaging.id == line.packaging_id,
                    MedicationPackaging.medication_id == line.medication_id,
                    MedicationPackaging.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if pkg is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="Unknown medication/packaging."
            )
        # Fail fast: the level chain below the ordered level must be complete,
        # otherwise receiving could not convert this line into smallest-unit
        # batches (batches are the smallest-unit ledger — CLAUDE.md).
        await catalog_service.smallest_unit_factor(session, line.medication_id, pkg.level)

    # The distributor's invoice tax, as typed. Absent means zero: an order entered before this
    # field existed carries none, and defaulting to zero is the honest reading of "nobody wrote
    # one down" - the defect was that the code could not be told otherwise.
    tax = Decimal(tax_amount or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if tax < 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Tax cannot be negative.")

    # unit_cost keeps 4 dp; money TOTALS round once, per line, to the cent.
    subtotal = sum(
        (
            (line.qty_ordered * line.unit_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            for line in lines
        ),
        Decimal("0.00"),
    )
    po = await numbering.insert_numbered(
        session,
        branch_id=branch_id,
        doc_type=numbering.PURCHASE_ORDER,
        constraint="uq_purchase_orders_number",
        allocate=lambda: _next_po_number(session, branch_id),
        build=lambda number: PurchaseOrder(
            branch_id=branch_id,
            supplier_id=supplier_id,
            po_number=number,
            status="draft",
            expected_date=expected_date,
            currency_code=branch.currency_code,
            subtotal=subtotal,
            tax_amount=tax,
            # WHAT THE DISTRIBUTOR BILLED, tax included - the payable the ledger posts.
            total=(subtotal + tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            notes=notes,
            created_by=actor.id,
            updated_by=actor.id,
        ),
        conflict_message="PO number collision — retry the purchase order.",
    )

    for line_no, line in enumerate(lines, start=1):
        session.add(
            PurchaseItem(
                line_no=line_no,
                branch_id=branch_id,
                purchase_order_id=po.id,
                medication_id=line.medication_id,
                packaging_id=line.packaging_id,
                qty_ordered=line.qty_ordered,
                qty_received=Decimal("0"),
                unit_cost=line.unit_cost,
                line_total=(line.qty_ordered * line.unit_cost).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                ),
                created_by=actor.id,
            )
        )
    await audit_service.record(
        session,
        AuditAction.PURCHASE_ORDER_CREATED,
        actor=actor,
        branch_id=po.branch_id,
        entity_type="purchase_order",
        entity_id=po.id,
        metadata={"po_number": po.po_number, "status": po.status},
    )
    await session.flush()
    await session.refresh(po)
    return po, await get_items(session, po.id)


async def list_purchase_orders(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID | None = None,
    status: str | None = None,
    supplier_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 50,
    allowed_branch_ids: Collection[uuid.UUID] | None = None,
) -> tuple[list[dict[str, object]], int]:
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions: list[ColumnElement[bool]] = [PurchaseOrder.is_deleted.is_(False)]
    if branch_id is not None:
        conditions.append(PurchaseOrder.branch_id == branch_id)
    elif allowed_branch_ids is not None:  # F-001: non-global caller, roll-up
        conditions.append(PurchaseOrder.branch_id.in_(list(allowed_branch_ids)))
    if status is not None:
        conditions.append(PurchaseOrder.status == status)
    if supplier_id is not None:
        conditions.append(PurchaseOrder.supplier_id == supplier_id)
    total = (
        await session.execute(select(func.count(PurchaseOrder.id)).where(*conditions))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(PurchaseOrder)
                .where(*conditions)
                .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id)
                .offset(max(skip, 0))
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return [_po_dict(po) for po in rows], int(total)


# ---------------------- what is still owed on an order ----------------------
#
# The orders list is the screen a pharmacy owner opens to answer "what do I owe
# this distributor". An order's status says where it is in its life (draft,
# approved, received) and nothing about money; the money lives in the supplier
# ledger, and the row reads it there rather than carrying a second copy of it.

_MONEY = Decimal("0.01")


def _money(value: Decimal) -> str:
    return str(value.quantize(_MONEY, rounding=ROUND_HALF_UP))


@dataclass
class _OpenItem:
    """One thing the distributor is owed, as the ledger recorded it."""

    entry_id: uuid.UUID
    purchase_order_id: uuid.UUID | None
    amount: Decimal
    applied: Decimal = Decimal("0")


async def attach_settlement(
    session: AsyncSession, rows: list[dict[str, object]]
) -> list[dict[str, object]]:
    """Add `settlement` to each order row: what the ledger billed on it, and how
    much of that has been paid.

    WHERE THE NUMBERS COME FROM. Nothing here is typed in and nothing is stored.
    The billed figure is the sum of this order's `purchase_invoice` entries; the
    paid figure is the part of the supplier's recorded `supplier_payment` entries
    that this order carries after allocation. The ledger stays the only truth, so
    correcting the ledger corrects the row — there is no second version of it to fall out of step.

    HOW A PAYMENT LANDS ON AN ORDER. A supplier payment is recorded against the
    SUPPLIER, not against an invoice: the payment screen has no order field, and
    `supplier_ledger_entries.purchase_order_id` is written for invoices only. So
    the allocation is the ordinary open-item rule — money paid settles the OLDEST
    thing owed first, which is the switch-day opening balance and then invoices in
    order-date order. That rule is a CONVENTION, not a recorded fact, and it is
    stated here so nobody reads a per-order figure as something the pharmacy
    asserted. The day payments are recorded against specific invoices, that
    record is what this function reads and the convention stops applying.

    WHAT IT DOES NOT SAY: nothing about overdue. `suppliers.payment_terms` is free
    text ("30 يوم") and a purchase order has no due date, so there is no number to
    compare a date against. A guessed due date would be a debt the pharmacy does
    not actually owe on the day it says.

    An order that has not been billed yet is `uninvoiced`: nothing is owed on it,
    which is a different fact from "unpaid" and must not print as one.
    """
    if not rows:
        return rows
    supplier_ids = sorted({uuid.UUID(str(row["supplier_id"])) for row in rows}, key=str)
    entries = (
        await session.execute(
            text(
                "SELECT e.id, e.supplier_id, e.entry_type, e.amount, e.purchase_order_id"
                " FROM supplier_ledger_entries e"
                " LEFT JOIN purchase_orders po ON po.id = e.purchase_order_id"
                " WHERE NOT e.is_deleted"
                "   AND e.supplier_id IN :suppliers"
                # The oldest debt first: an opening balance has no order, so it
                # sorts before every invoice. Ties fall back to the write order.
                " ORDER BY e.supplier_id,"
                "          COALESCE(po.order_date, DATE '0001-01-01'),"
                "          e.created_at, e.id"
            ).bindparams(bindparam("suppliers", expanding=True)),
            {"suppliers": supplier_ids},
        )
    ).all()

    # THE RECORDED ALLOCATIONS COME FIRST (20261230005000). A payment now names the orders it
    # settles, and that record is what a per-order figure reads. The pool below is what remains for
    # payments recorded before the table existed: NO BACKFILL was the owner's decision, so those
    # rows keep the old oldest-first answer and every new payment answers from its own allocation.
    allocated: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0"))
    allocated_by_supplier: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0"))
    for po_id, entry_supplier, alloc_amount in (
        await session.execute(
            text(
                "SELECT a.purchase_order_id, e.supplier_id, a.amount"
                " FROM supplier_payment_allocations a"
                " JOIN supplier_ledger_entries e ON e.id = a.payment_entry_id"
                " WHERE NOT a.is_deleted AND e.supplier_id IN :suppliers"
                # A REVERSED PAYMENT'S ALLOCATIONS STOP COUNTING. The allocation is the record of
                # what the money settled while it was paid; once the payment is undone, the order
                # it settled is owed again, and the reversal is already in the pool below. Without
                # this the record outlived the fact it describes and the order kept reading paid
                # after the money came back (20261230006000).
                "   AND NOT EXISTS ("
                "     SELECT 1 FROM supplier_ledger_entries r"
                "     WHERE r.reverses_entry_id = a.payment_entry_id AND NOT r.is_deleted"
                "   )"
            ).bindparams(bindparam("suppliers", expanding=True)),
            {"suppliers": supplier_ids},
        )
    ).all():
        allocated[po_id] += Decimal(alloc_amount)
        allocated_by_supplier[entry_supplier] += Decimal(alloc_amount)

    # One supplier's ledger at a time: a payment settles that supplier's own
    # items and never another's.
    paid_pool: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0"))
    open_items: dict[uuid.UUID, list[_OpenItem]] = defaultdict(list)
    billed: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0"))
    for entry_id, supplier_id, entry_type, amount, po_id in entries:
        amount = Decimal(amount)
        if entry_type in ("supplier_payment", "supplier_payment_reversal"):
            # A reversal is a payment with its sign flipped: the money came back, so it stops
            # counting as paid and the order it settled reads as owed again. Both types are one
            # figure here because they are one fact - how much of this supplier's debt has been
            # settled. Reading only `supplier_payment` left the order showing "paid" after a
            # cleared cheque bounced (20261229001500): the balance endpoint restored the payable
            # and the orders list did not, so the operator paid the distributor twice.
            paid_pool[supplier_id] += -amount
        elif entry_type == "opening_balance":
            # A negative opening balance is money the pharmacy already had with
            # the distributor. It is not a payment against an invoice and does
            # not close one: it stays a credit on the supplier's own balance,
            # where it is a fact about the account rather than about an order.
            if amount > 0:
                open_items[supplier_id].append(_OpenItem(entry_id, None, amount))
        elif entry_type == "purchase_invoice":
            # An invoice with a recorded allocation is already answered; only the ones without one
            # go into the pool, so a recorded fact is never re-derived and then overridden.
            if po_id is None or po_id not in allocated:
                open_items[supplier_id].append(_OpenItem(entry_id, po_id, amount))
            if po_id is not None:
                billed[po_id] += amount

    for supplier_id, items in open_items.items():
        # What is left of the pool once the recorded allocations have taken their share. A payment
        # that allocated everything leaves nothing here; a payment from before the table leaves all
        # of itself.
        remaining = paid_pool[supplier_id] - allocated_by_supplier[supplier_id]
        for item in items:
            if remaining <= 0:
                break
            item.applied = min(remaining, item.amount)
            remaining -= item.applied

    # Seeded with the recorded allocations and then added to by the pool pass below, so an order
    # with both a recorded allocation and a legacy payment gets both.
    settled: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0"))
    settled.update(allocated)
    for items in open_items.values():
        for item in items:
            if item.purchase_order_id is not None:
                settled[item.purchase_order_id] += item.applied

    for row in rows:
        po_id = uuid.UUID(str(row["id"]))
        invoiced = billed.get(po_id, Decimal("0"))
        applied = settled.get(po_id, Decimal("0"))
        if invoiced <= 0:
            state = "uninvoiced"
        elif applied <= 0:
            state = "unpaid"
        elif applied < invoiced:
            state = "part_paid"
        else:
            state = "paid"
        row["settlement"] = {
            "state": state,
            "invoiced": _money(invoiced),
            "settled": _money(applied),
            "outstanding": _money(max(invoiced - applied, Decimal("0"))),
        }
    return rows


def _require_status(po: PurchaseOrder, allowed: set[str]) -> None:
    if po.status not in allowed:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"Invalid state '{po.status}' for this action.",
        )


async def submit(session: AsyncSession, *, actor: User, po: PurchaseOrder) -> PurchaseOrder:
    _require_status(po, {"draft"})
    po.status = "pending_approval"
    po.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.PURCHASE_ORDER_SUBMITTED,
        actor=actor,
        branch_id=po.branch_id,
        entity_type="purchase_order",
        entity_id=po.id,
        metadata={"po_number": po.po_number, "status": po.status},
    )
    await session.flush()
    await session.refresh(po)
    return po


async def approve(session: AsyncSession, *, actor: User, po: PurchaseOrder) -> PurchaseOrder:
    _require_status(po, {"pending_approval"})
    po.status = "approved"
    po.approved_by = actor.id
    po.approved_at = dt.datetime.now(dt.UTC)
    po.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.PURCHASE_ORDER_APPROVED,
        actor=actor,
        branch_id=po.branch_id,
        entity_type="purchase_order",
        entity_id=po.id,
        metadata={"po_number": po.po_number, "status": po.status},
    )
    await session.flush()
    await session.refresh(po)
    return po


async def cancel(session: AsyncSession, *, actor: User, po: PurchaseOrder) -> PurchaseOrder:
    _require_status(po, _CANCELLABLE)
    po.status = "cancelled"
    po.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.PURCHASE_ORDER_CANCELLED,
        actor=actor,
        branch_id=po.branch_id,
        entity_type="purchase_order",
        entity_id=po.id,
        metadata={"po_number": po.po_number, "status": po.status},
    )
    await session.flush()
    await session.refresh(po)
    return po


async def _lock_for_receive(session: AsyncSession, po_id: uuid.UUID) -> PurchaseOrder:
    """The order, held until this transaction ends.

    SELECT ... FOR UPDATE, because the cumulative cap below is a read-then-write. Without
    it two receives of one order both read the same qty_received, both pass the check and
    both write their own absolute sum, so the batches double while the line records one
    receipt - and the CHECK constraint cannot see it, because each stored value is inside
    the bound. Measured on the unfixed path on 2026-12-23: two concurrent full receipts of
    a 15-unit order answered [200, 200] and left 30 units in two batches against 15.000
    recorded. The lock is what makes the second request read what the first committed.
    """
    po = (
        await session.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == po_id, PurchaseOrder.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if po is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Purchase order not found.")
    return po


def _canonical_decimal(value: Decimal) -> str:
    """One spelling per quantity, so 5, 5.0 and 5.000 are the same receipt line."""
    return format(Decimal(value).normalize(), "f")


def _line_discount(line: ReceiptLineIn, *, gross: Decimal) -> Decimal:
    """The money this receipt line's discount takes off, from whichever way it was stated.

    A line carries its discount as an amount OR as a percent, never both: two statements of
    one discount is a request whose author disagreed with themselves, and picking one would
    silently drop the other. A percent is converted here and only the money is stored, which
    is what the payable and the cost basis use (services/purchase_cost_service.py).

    Every refusal is a 422 that names the line and the figures, and it is raised before the
    first batch is written, so a receipt is refused whole rather than half booked.
    """
    if line.bonus_quantity < 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Bonus units cannot be negative.",
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    if line.freight_amount < 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Freight cannot be negative.",
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    if line.discount_amount is not None and line.discount_percent is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "A receipt line carries its discount as an amount or as a percent, not both: "
                "send one of them and the server computes the money."
            ),
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    if line.discount_percent is not None:
        if line.discount_percent < 0 or line.discount_percent > 100:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="A discount percent must be between 0 and 100.",
                details={
                    "purchase_item_id": str(line.purchase_item_id),
                    "discount_percent": str(line.discount_percent),
                },
            )
        return purchase_cost_service.discount_from_percent(gross, line.discount_percent)

    amount = money.to_piastre(line.discount_amount or Decimal("0"))
    if amount < 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A discount cannot be negative.",
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    if amount > gross:
        # Not a discount, a negative price: the payable would go down for stock that arrived,
        # and the supplier would owe the pharmacy for the goods. chk_po_item_discount_cap holds
        # the same rule in the database, for a write that does not come through here.
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "A discount cannot be larger than the line it discounts: "
                f"{amount} off {gross} of goods. Record the difference as a separate credit note."
            ),
            details={
                "purchase_item_id": str(line.purchase_item_id),
                "discount_amount": str(amount),
                "line_gross": str(gross),
            },
        )
    return amount


def _receipt_payload(
    po_id: uuid.UUID,
    receipts: list[ReceiptLineIn],
    *,
    delivery_note_ref: str | None,
    received_on: dt.date | None,
) -> str:
    """Canonical digest of everything the client controls in a goods-in request.

    The same encoding as every other keyed movement (services/idempotency.fingerprint),
    over the order, the delivery's own reference and the lines the request named. Lines are
    sorted, so a request that reorders its own lines is still the same request; a changed
    quantity, batch, expiry, serial set or public price is not.

    THE SUPPLY TERMS ARE PART OF THE PAYLOAD (20261225000100). A retry that keeps the key
    and changes the bonus, the discount or the freight is a DIFFERENT receipt: if the
    digest ignored them, the second request would be answered as a no-op with the order as
    it stands, and the money it named would never be booked - the same silence the
    quantity field was added to close. `discount_percent` is in the digest as well as the
    amount it produces, because two different percentages can round to the same money on a
    small line and the request the client sent is what the key is supposed to remember.

    SO ARE THE DELIVERY'S OWN FACTS (20261226000100): what the driver refused and why, the
    delivery-note reference and the day the goods arrived. A retry that adds a refusal is a
    different delivery from the one that landed, and answering it as a no-op would report a
    refusal as recorded when nothing holds it.

    `received_on` enters the digest AS THE CLIENT SENT IT, NULL included. The server's default
    (the pharmacy's today) is deliberately not in it: a retry that crosses midnight would then
    look like a different delivery and be refused with a 409, when it is the same receipt
    arriving twice - which is the one case the key exists for.
    """
    lines = sorted(
        (
            {
                "purchase_item_id": str(line.purchase_item_id),
                "quantity": _canonical_decimal(line.quantity),
                "batch_number": line.batch_number,
                "expiry_date": line.expiry_date.isoformat(),
                "gtin": line.gtin,
                "serials": sorted(line.serials),
                "public_price": (
                    None if line.public_price is None else _canonical_decimal(line.public_price)
                ),
                "bonus_quantity": _canonical_decimal(line.bonus_quantity),
                "discount_amount": (
                    None
                    if line.discount_amount is None
                    else _canonical_decimal(line.discount_amount)
                ),
                "discount_percent": (
                    None
                    if line.discount_percent is None
                    else _canonical_decimal(line.discount_percent)
                ),
                "freight_amount": _canonical_decimal(line.freight_amount),
                "refused_quantity": _canonical_decimal(line.refused_quantity),
                "refusal_reason": line.refusal_reason,
            }
            for line in receipts
        ),
        key=lambda line: (line["purchase_item_id"], line["batch_number"]),
    )
    return idempotency.fingerprint(
        {
            "purchase_order_id": str(po_id),
            "delivery_note_ref": delivery_note_ref,
            "received_on": None if received_on is None else received_on.isoformat(),
            "receipts": lines,
        }
    )


def _refusal(line: ReceiptLineIn) -> tuple[Decimal, str | None]:
    """What this line says the driver refused, or a 422 naming the line and why it cannot.

    A refusal is a fact about the delivery, and a fact nobody can state is worse than no field at
    all: the receipt would carry a number a pharmacist cannot answer a distributor with. So the
    rules are checked here, before anything is written, exactly like the terms:

      * a refused quantity cannot be negative;
      * a line records what arrived - an accepted quantity, a refused one with its reason, or both;
      * a refusal says why. A blank or whitespace reason is a field somebody tabbed past;
      * a reason with no refusal is a client that always sends the field, and storing it would put
        a refusal on the receipt that never happened;
      * terms on a fully refused line would be money owed for goods the pharmacy does not have, so
        a line with nothing accepted cannot carry a bonus, a discount or freight.

    The database holds the same rules (chk_receipt_line_*), for a write that does not come
    through here.
    """
    refused = Decimal(line.refused_quantity)
    reason = (line.refusal_reason or "").strip() or None
    if refused < 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A refused quantity cannot be negative.",
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    if Decimal(line.quantity) + refused <= 0:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "A receipt line records what arrived: send the accepted units, the refused units "
                "with the reason, or both."
            ),
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    if refused > 0 and reason is None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "A refused quantity must say why it was refused: the reason is what the pharmacy "
                "answers the distributor with."
            ),
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    if refused == 0 and reason is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A refusal reason without a refused quantity describes nothing.",
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    if Decimal(line.quantity) == 0 and (
        Decimal(line.bonus_quantity) > 0
        or Decimal(line.discount_amount or 0) > 0
        or Decimal(line.freight_amount) > 0
    ):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "A line with nothing accepted cannot carry a bonus, a discount or freight: there "
                "are no goods for them to be supplied with."
            ),
            details={"purchase_item_id": str(line.purchase_item_id)},
        )
    return refused, reason


def _receipt_line_dict(line: PurchaseReceiptLine) -> dict[str, object]:
    """One receipt line as the receiving screen and the printed receipt read it."""
    return {
        "id": str(line.id),
        "purchase_item_id": str(line.purchase_item_id),
        "accepted_quantity": str(line.accepted_quantity),
        "bonus_quantity": str(line.bonus_quantity),
        "refused_quantity": str(line.refused_quantity),
        "refusal_reason": line.refusal_reason,
        "unit_cost": str(line.unit_cost),
        "pack_factor": None if line.pack_factor is None else str(line.pack_factor),
        "gross_amount": str(line.gross_amount),
        "discount_amount": str(line.discount_amount),
        "freight_amount": str(line.freight_amount),
        "payable_amount": str(line.payable_amount),
        "cost_per_smallest_unit": (
            None if line.cost_per_smallest_unit is None else str(line.cost_per_smallest_unit)
        ),
        "batch_id": None if line.batch_id is None else str(line.batch_id),
        "is_backfilled": line.is_backfilled,
    }


def _receipt_dict(receipt: PurchaseReceipt, lines: list[PurchaseReceiptLine]) -> dict[str, object]:
    """One delivery as a document: its number, its note, its day, who received it, its lines.

    `payable_amount` is the SUM of the lines rather than a stored total, so the figure on the
    document cannot disagree with the lines printed beside it.
    """
    total = sum((line.payable_amount for line in lines), Decimal("0"))
    return {
        "id": str(receipt.id),
        "purchase_order_id": str(receipt.purchase_order_id),
        "branch_id": str(receipt.branch_id),
        "supplier_id": None if receipt.supplier_id is None else str(receipt.supplier_id),
        "receipt_number": receipt.receipt_number,
        "delivery_note_ref": receipt.delivery_note_ref,
        "received_on": receipt.received_on.isoformat(),
        "received_by": None if receipt.received_by is None else str(receipt.received_by),
        "note": receipt.note,
        "is_backfilled": receipt.is_backfilled,
        "payable_amount": str(total),
        "lines": [_receipt_line_dict(line) for line in lines],
    }


async def receipts_for_order(session: AsyncSession, po_id: uuid.UUID) -> list[dict[str, object]]:
    """Every delivery recorded against this order, oldest first, each with its lines.

    The read a pharmacist opens when a distributor's statement disagrees: what arrived, when, on
    which delivery note, who signed for it and what the driver took back. Two queries, not one per
    receipt.
    """
    receipts = list(
        (
            await session.execute(
                select(PurchaseReceipt)
                .where(
                    PurchaseReceipt.purchase_order_id == po_id,
                    PurchaseReceipt.is_deleted.is_(False),
                )
                .order_by(
                    PurchaseReceipt.received_on,
                    PurchaseReceipt.receipt_number,
                    PurchaseReceipt.created_at,
                    PurchaseReceipt.id,
                )
            )
        )
        .scalars()
        .all()
    )
    if not receipts:
        return []
    lines = list(
        (
            await session.execute(
                select(PurchaseReceiptLine)
                .where(PurchaseReceiptLine.receipt_id.in_([r.id for r in receipts]))
                .order_by(PurchaseReceiptLine.created_at, PurchaseReceiptLine.id)
            )
        )
        .scalars()
        .all()
    )
    by_receipt: dict[uuid.UUID, list[PurchaseReceiptLine]] = defaultdict(list)
    for line in lines:
        by_receipt[line.receipt_id].append(line)
    return [_receipt_dict(receipt, by_receipt[receipt.id]) for receipt in receipts]


async def _receipt_for_key(
    session: AsyncSession, key_row: PurchaseReceiptKey
) -> dict[str, object] | None:
    """The delivery a remembered receipt key wrote, when this tree knows which one it was.

    A retry answers with the order as it stands; it should also answer with the document the
    original request produced, because that is the number the pharmacist wrote down. NULL means the
    key was written before receipts were documents (or before the key learned the link), which is a
    fact about history and not an error.
    """
    if key_row.purchase_receipt_id is None:
        return None
    receipt = await session.get(PurchaseReceipt, key_row.purchase_receipt_id)
    if receipt is None:
        return None
    lines = list(
        (
            await session.execute(
                select(PurchaseReceiptLine)
                .where(PurchaseReceiptLine.receipt_id == receipt.id)
                .order_by(PurchaseReceiptLine.created_at, PurchaseReceiptLine.id)
            )
        )
        .scalars()
        .all()
    )
    return _receipt_dict(receipt, lines)


async def receive(
    session: AsyncSession,
    *,
    actor: User,
    po: PurchaseOrder,
    receipts: list[ReceiptLineIn],
    idempotency_key: str | None = None,
    delivery_note_ref: str | None = None,
    received_on: dt.date | None = None,
    supplier_invoice_number: str | None = None,
    supplier_invoice_date: dt.date | None = None,
) -> GoodsIn:
    """Receive one or more lines against an approved PO — ONE atomic transaction.

       Each line creates a batch through the inventory receiving primitive
       (reference_type='purchase_order'); the PO status is recomputed from the
       per-line received quantities (received when every line is fully received).

       Receipt quantities and the PO's unit_cost are at the line's ordered
       packaging level (e.g. boxes); the batch is written in the SMALLEST unit:
       quantity = qty x factor, purchase_price = unit_cost / factor (mirrors the
       sale flow's conversion through catalog_service.smallest_unit_factor).

       THE DELIVERY IS A DOCUMENT (20261226000100). Every goods-in writes one purchase_receipts row
       - its own number (RCP-YYYYMMDD-NNNN, per branch, numbered for the day the goods ARRIVED), the
       delivery-note reference off the driver's paper, the pharmacy's day, and who signed - and one
       purchase_receipt_lines row per line, carrying what was accepted, what was refused and why,
       and that delivery's own money. Before this, a delivery had no row of its own: N batches, N
       updated lines and one payable, and nothing to argue with a distributor about.

       WHAT THE DELIVERY ACTUALLY CONTAINED, and the two figures it produces
       (20261225000100). A distributor's invoice is rarely quantity x unit_cost: it carries
       free units, a discount, sometimes freight. Each receipt line may name them, and
       services/purchase_cost_service.py turns them into:

         payable      = unit_cost x quantity - discount + freight   (money owed)
         cost per unit = payable / ((quantity + bonus) x factor)      (what the stock cost)

       The payable is what the supplier_ledger_entries row carries and it must equal the
       invoice, so bonus units add nothing to it. The cost per unit is the batch's
       purchase_price, so margin, COGS, stock valuation and the below-cost guard read a true
       cost, and the batch quantity is (quantity + bonus) x factor because a free box is
       stock on the shelf. The terms are written once per delivery, on its receipt line; the
       purchase line keeps their SUM, which trg_purchase_receipt_line_totals enforces at commit.

       WHAT WAS REFUSED IS NOT STOCK AND NOT DEBT. A refused quantity never reaches the batch, never
       reaches qty_received and never reaches the payable: it is recorded on the receipt with the
       reason the driver gave, and qty_ordered is left alone, because the pharmacy still wants those
       units and closing the order short stays the pharmacist's decision (cancel exists for it).
    Four guards on the write:

       - The CUMULATIVE received quantity is capped at qty_ordered. Without it a PO
         for 20 could be received 15 + 15: the first receipt sets
         partially_received, which is still open for receiving, so the guard that
         protects a second full receipt never fired. That invented 120.00 of stock
         value and a batch the supplier never invoiced. Refused units are outside that cap: they
         were never received.
       - An idempotency key makes a repeated receipt (double-click, retried request
         after a lost response) a no-op answer instead of a second receipt.
       - The key remembers the payload it received (20261223001300), so a reuse with a
         different receipt is a 409 instead of a no-op that reported a corrected
         double-receive as success and never recorded the stock.
       - The order is locked for the rest of the transaction before the cumulative cap is
         read (_lock_for_receive), because the cap is a read-then-write and two tills
         receiving the same order is the race it could not survive. The database holds the
         same rule in chk_po_item_qty, which is what a direct write meets.
    """
    # ONE RECEIPT AT A TIME PER ORDER (see _lock_for_receive): the cumulative check below
    # is a read-then-write, and two tills receiving the same order is exactly the race it
    # could not survive without the row lock.
    po = await _lock_for_receive(session, po.id)
    if not receipts:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="No receipt lines.")

    # THE PHARMACY'S DAY, NOT THE HOST'S (20261226000100). `received_on` is the day the goods
    # arrived, which is what the receipt says and what its number is dated for. A client may send
    # an earlier day - goods that arrived last night and are being entered this morning - and the
    # server refuses one that has not happened yet rather than writing a document dated tomorrow.
    note_ref = (delivery_note_ref or "").strip() or None
    today = pharmacy_today()
    day = received_on if received_on is not None else today
    if day > today:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "Goods cannot arrive on a day that has not happened: received_on is "
                f"{day.isoformat()} and the pharmacy's day is {today.isoformat()}."
            ),
            details={"received_on": day.isoformat(), "pharmacy_today": today.isoformat()},
        )

    payload_hash: str | None = None
    if idempotency_key is not None:
        # THE SAME KEY IS THE SAME RECEIPT OR IT IS A CONFLICT, never a shrug. The key
        # remembers the payload it received (20261223001300), so a reuse with different
        # quantities is refused instead of being answered as a no-op - which reported a
        # corrected double-receive as success and never recorded the stock. This runs
        # BEFORE the status check so a retry of a receipt that filled the order answers
        # with the order as it stands, which is what the key is for.
        payload_hash = _receipt_payload(
            po.id, receipts, delivery_note_ref=note_ref, received_on=received_on
        )
        already = (
            await session.execute(
                select(PurchaseReceiptKey).where(
                    PurchaseReceiptKey.purchase_order_id == po.id,
                    PurchaseReceiptKey.key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if already is not None:
            if already.payload_hash is None:
                raise ApiError(
                    ErrorCode.SYNC_CONFLICT,
                    409,
                    message=(
                        "This receipt key was used by a receipt recorded before receipts "
                        "kept a fingerprint, so it cannot be matched to this request. "
                        "Check the order; if the goods are not on it, retry with a new key."
                    ),
                    details={"purchase_order_id": str(po.id), "key": idempotency_key},
                )
            if already.payload_hash != payload_hash:
                raise ApiError(
                    ErrorCode.SYNC_CONFLICT,
                    409,
                    message=(
                        "This receipt key was already used for a different receipt; "
                        "nothing was received by this request."
                    ),
                    details={"purchase_order_id": str(po.id), "key": idempotency_key},
                )
            # The same receipt already applied: answer with the PO as it stands, and with the
            # delivery it wrote when the key remembers which one that was.
            return GoodsIn(
                po=po,
                items=await get_items(session, po.id),
                receipt=await _receipt_for_key(session, already),
            )

    _require_status(po, _OPEN_FOR_RECEIVE)
    items = {item.id: item for item in await get_items(session, po.id)}

    # A request may name the same line twice; the cap is on the CUMULATIVE
    # received quantity, so aggregate the request first and check it once.
    #
    # THE SUPPLY TERMS AND THE REFUSALS ARE CHECKED HERE, before anything is written, for the same
    # reason the cap is: a receipt whose third line carries an impossible discount, or a refusal
    # with no reason, must refuse the whole delivery, not book two lines and then stop. The
    # discount money is computed once and carried into the write loop, so the figure that was
    # checked is the figure that books.
    requested: dict[uuid.UUID, Decimal] = {}
    discount_by_line: dict[int, Decimal] = {}
    refusal_by_line: dict[int, tuple[Decimal, str | None]] = {}
    for index, line in enumerate(receipts):
        item = items.get(line.purchase_item_id)
        if item is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Line is not on this PO.")
        refusal_by_line[index] = _refusal(line)
        if line.quantity > 0:
            requested[item.id] = requested.get(item.id, Decimal("0")) + line.quantity
            discount_by_line[index] = _line_discount(
                line, gross=money.to_piastre(item.unit_cost * line.quantity)
            )
        else:
            # Nothing accepted: there is no gross to discount, and _line_discount would refuse a
            # zero gross. A fully refused line carries no money at all (checked in _refusal).
            discount_by_line[index] = Decimal("0")

    for item_id, qty in requested.items():
        item = items[item_id]
        if item.qty_received + qty > item.qty_ordered:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    "Receiving more than was ordered: "
                    f"{item.qty_received} already received of {item.qty_ordered}, "
                    f"this receipt adds {qty}."
                ),
                details=[
                    {
                        "purchase_item_id": str(item_id),
                        "qty_ordered": str(item.qty_ordered),
                        "qty_received": str(item.qty_received),
                        "requested": str(qty),
                    }
                ],
            )

    key_row: PurchaseReceiptKey | None = None
    if idempotency_key is not None:
        # Claim the key BEFORE writing anything, inside a savepoint: two identical
        # requests in flight serialize on the unique index, and the loser falls
        # through to the no-op answer instead of receiving the goods twice.
        try:
            async with session.begin_nested():
                key_row = PurchaseReceiptKey(
                    purchase_order_id=po.id,
                    key=idempotency_key,
                    payload_hash=payload_hash,
                    created_by=actor.id,
                )
                session.add(key_row)
                await session.flush()
        except IntegrityError:
            # Two identical requests in flight: the loser reads the winner's row and answers
            # the way a retry would - the order as it stands, or a 409 when the payload it
            # carries is not the one that landed.
            winner = (
                await session.execute(
                    select(PurchaseReceiptKey).where(
                        PurchaseReceiptKey.purchase_order_id == po.id,
                        PurchaseReceiptKey.key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if winner is not None and winner.payload_hash not in (None, payload_hash):
                raise ApiError(
                    ErrorCode.SYNC_CONFLICT,
                    409,
                    message=(
                        "This receipt key was already used for a different receipt; "
                        "nothing was received by this request."
                    ),
                    details={"purchase_order_id": str(po.id), "key": idempotency_key},
                ) from None
            return GoodsIn(
                po=po,
                items=await get_items(session, po.id),
                receipt=None if winner is None else await _receipt_for_key(session, winner),
            )

    # THE DELIVERY ITSELF, before its lines: the number is allocated here, in this transaction,
    # for the day the goods arrived, and this row is what every line below belongs to. A collision
    # on the number is recovered once by numbering.insert_numbered (a restored counter), and the
    # savepoint it uses keeps a failed attempt from taking the key claim with it.
    receipt = await numbering.insert_numbered(
        session,
        branch_id=po.branch_id,
        doc_type=numbering.PURCHASE_RECEIPT,
        constraint="uq_purchase_receipt_number",
        allocate=lambda: numbering.next_number(
            session, branch_id=po.branch_id, doc_type=numbering.PURCHASE_RECEIPT, day=day
        ),
        build=lambda number: PurchaseReceipt(
            branch_id=po.branch_id,
            purchase_order_id=po.id,
            supplier_id=po.supplier_id,
            receipt_number=number,
            delivery_note_ref=note_ref,
            received_on=day,
            received_by=actor.id,
            created_by=actor.id,
        ),
        conflict_message=(
            "The receipt number this delivery was about to take is already used; nothing was "
            "received by this request."
        ),
    )

    # What this receipt adds to what we owe the supplier. Accumulated here
    # because the line costs are here, posted once after the loop so a delivery
    # is one payable rather than one per line.
    payable_total = Decimal("0")
    written: list[PurchaseReceiptLine] = []
    for index, line in enumerate(receipts):
        item = items[line.purchase_item_id]
        refused, refusal_reason = refusal_by_line[index]
        accepted = Decimal(line.quantity)
        batch_id: uuid.UUID | None = None
        pack_factor: Decimal | None = None
        cost: purchase_cost_service.LineCost | None = None

        if accepted > 0:
            pkg = (
                await session.execute(
                    select(MedicationPackaging).where(
                        MedicationPackaging.id == item.packaging_id,
                        MedicationPackaging.is_deleted.is_(False),
                    )
                )
            ).scalar_one_or_none()
            if pkg is None:
                # Soft-deleted between PO creation and receiving — no conversion
                # basis. A clean 422 (not a 500); the atomic transaction rolls back.
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED,
                    422,
                    message="Packaging level of this line is no longer available.",
                )
            factor = await catalog_service.smallest_unit_factor(
                session, item.medication_id, pkg.level
            )
            # THE TWO FIGURES, from the one place that computes them
            # (services/purchase_cost_service.py). `payable` is money owed and goes to the
            # supplier ledger; `cost_per_smallest_unit` is what the stock cost and is the
            # batch price, so margin, COGS, valuation and the below-cost guard read a true
            # number instead of the list price.
            cost = purchase_cost_service.assess_line(
                unit_cost=item.unit_cost,
                quantity=accepted,
                pack_factor=factor,
                bonus_quantity=line.bonus_quantity,
                discount_amount=discount_by_line[index],
                freight_amount=line.freight_amount,
            )
            batch = await inventory_service.receive_batch(
                session,
                actor=actor,
                branch_id=po.branch_id,
                medication_id=item.medication_id,
                batch_number=line.batch_number,
                expiry_date=line.expiry_date,
                # A bonus box is physically on the shelf, so it is in the batch quantity. Refused
                # units are not: they went back in the van, and the batch is what the shelf holds.
                quantity=(cost.sellable_quantity * factor).quantize(
                    Decimal("0.001"), rounding=ROUND_HALF_UP
                ),
                purchase_price=cost.cost_per_smallest_unit,
                # THE PRICE CAME OFF THE SUPPLIER'S LINE. cost_per_smallest_unit is the purchase
                # order's own cost for this receipt, so the batch can say so.
                cost_source="invoice",
                supplier_id=po.supplier_id,
                reference_type="purchase_order",
                reference_id=po.id,
                gtin=line.gtin,
                serials=line.serials,
            )
            # The same record the direct receipt writes: cost, margin and the
            # comparison with the approved price, frozen at this receipt. It reads
            # batch.purchase_price, which is now the effective cost of a sellable unit.
            await receipt_price_service.assess_receipt(
                session,
                actor=actor,
                batch=batch,
                packaging_id=pkg.id,
                pack_factor=factor,
                selling_price=pkg.selling_price,
                public_price_observed=line.public_price,
                purchase_order_id=po.id,
            )
            batch_id = batch.id
            pack_factor = factor
            # The line keeps the running actuals, the way qty_received does: one line can arrive
            # in several deliveries at different terms, and the line's own cost arithmetic is over
            # all of them. These are the SUM of the receipts, and the database refuses the commit
            # when they are anything else (trg_purchase_item_totals_are_receipts). qty_received
            # counts PAID units only, so the cap against qty_ordered still means what it says, and
            # refused units never enter it.
            item.qty_received = item.qty_received + accepted
            item.bonus_quantity = item.bonus_quantity + cost.bonus_quantity
            item.discount_amount = item.discount_amount + cost.discount
            item.freight_amount = item.freight_amount + cost.freight
            payable_total += cost.payable

        receipt_line = PurchaseReceiptLine(
            receipt_id=receipt.id,
            purchase_item_id=item.id,
            accepted_quantity=accepted,
            bonus_quantity=Decimal(line.bonus_quantity),
            refused_quantity=refused,
            refusal_reason=refusal_reason,
            unit_cost=item.unit_cost,
            pack_factor=pack_factor,
            gross_amount=Decimal("0") if cost is None else cost.gross,
            discount_amount=Decimal("0") if cost is None else cost.discount,
            freight_amount=Decimal("0") if cost is None else cost.freight,
            payable_amount=Decimal("0") if cost is None else cost.payable,
            cost_per_smallest_unit=None if cost is None else cost.cost_per_smallest_unit,
            batch_id=batch_id,
            created_by=actor.id,
        )
        session.add(receipt_line)
        written.append(receipt_line)

    if po.supplier_id is not None and payable_total > 0:
        # Stock arrived and so did a debt. Without this the product believes the
        # stock was free: purchase receiving created no payable, and a supplier
        # balance would only ever be the switch-day opening figure.
        from pharmaos_api.services import pilot_import

        await pilot_import.post_supplier_payable(
            session,
            actor=actor,
            branch_id=po.branch_id,
            supplier_id=po.supplier_id,
            amount=payable_total,
            purchase_order_id=po.id,
            note=f"PO {po.po_number}",
            # THE DISTRIBUTOR'S OWN PAPER (20261229001100): their invoice number and date, so the
            # statement they send can be matched to the row that owes it.
            supplier_invoice_number=supplier_invoice_number,
            supplier_invoice_date=supplier_invoice_date,
        )

    # A DELIVERY THAT BROUGHT NOTHING DOES NOT ADVANCE THE ORDER (20261226000100). Every line may
    # have been refused at the door: that is a delivery and it is recorded as one, but nothing
    # arrived, so the order is still waiting for its goods and must not read as partially received -
    # a status that would tell the buying plan some of this order is on the shelf.
    if any(row.accepted_quantity > 0 for row in written):
        fully = all(item.qty_received >= item.qty_ordered for item in items.values())
        po.status = "received" if fully else "partially_received"
    po.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.PURCHASE_ORDER_RECEIVED,
        actor=actor,
        branch_id=po.branch_id,
        entity_type="purchase_order",
        entity_id=po.id,
        metadata={
            "po_number": po.po_number,
            "lines": len(receipts),
            "status": po.status,
            "receipt_number": receipt.receipt_number,
        },
    )
    # The delivery document gets its own entry: "which delivery was this" is a different question
    # from "did the order arrive", and the answer is the number a pharmacist wrote on the paper.
    await audit_service.record(
        session,
        AuditAction.PURCHASE_RECEIPT_RECORDED,
        actor=actor,
        branch_id=po.branch_id,
        entity_type="purchase_receipt",
        entity_id=receipt.id,
        metadata={
            "receipt_number": receipt.receipt_number,
            "po_number": po.po_number,
            "delivery_note_ref": receipt.delivery_note_ref,
            "received_on": receipt.received_on.isoformat(),
            "lines": len(written),
            "refused_lines": sum(1 for row in written if row.refused_quantity > 0),
            "payable": str(payable_total),
        },
    )
    if key_row is not None:
        # The key now points at the document it produced, so a retry can answer with the number
        # the pharmacist wrote down rather than only with the order.
        key_row.purchase_receipt_id = receipt.id
    await session.flush()
    await session.refresh(po)
    return GoodsIn(
        po=po,
        items=await get_items(session, po.id),
        receipt=_receipt_dict(receipt, written),
    )
