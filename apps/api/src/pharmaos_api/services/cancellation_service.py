"""Cancelling an invoice that should not have been issued.

WHAT A CANCELLATION IS. A sale that should not exist — the wrong customer, the wrong pack, a
double ring — undone on the same document, with the money and the stock put back and the reason
recorded. It is NOT a return: a return is a credit note for goods a customer brought back, and it
has its own document, its own number and its own ETA treatment.

THE LINE BETWEEN THE TWO IS DRAWN BY THE DATA, not by preference:

* an invoice that already has a credit note is corrected by a further credit note, because the
  credit note is a fiscal document already issued;
* an invoice sold on credit (آجل) or against store credit is corrected through the return flow,
  which already relieves debt and restores balances (`receivables_service.relief_for_return`,
  `store_credit_service`) — a cancellation that re-implemented either would be a second, untested
  money path;
* an invoice whose e-receipt has already gone to the tax authority is not cancellable locally:
  the authority has the document, and the fix is a credit note.

WHAT IT PUTS BACK, in one transaction: the stock (each line's units return to the lot they left,
with a `sale_cancelled` movement, never as an 'adjustment' — a counted correction and an undone
sale are different facts), the money (one negative payment per tender, naming the payment it
reverses, so the invoice's own tenders still equal its total), and the loyalty points (earned
points taken back, redeemed points returned).

WHO. The performer needs `sales.cancel` (enforced by the route). The seller of an invoice may NOT
approve its cancellation — a person who can erase their own sale can hide a cash difference — so
when the performer is the seller, a second holder of `sales.cancel` must be named. The database
holds the same rule (`ck_invoice_cancellation_not_self_approved`), so a future caller that forgets
it cannot write the row.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy import text as _text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.branch_access import authorize_branch
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    CashSession,
    EReceiptQueue,
    Invoice,
    InvoiceCancellation,
    InvoiceItem,
    MedicationBatch,
    Payment,
    Return,
    StockMovement,
    User,
)
from pharmaos_api.services import (
    cashier_service,
    customer_service,
    event_log,
    inventory_service,
    numbering,
    payment_service,
)
from pharmaos_api.timeutil import pharmacy_today

_CENTS = Decimal("0.01")

#: Tenders this path can undo by itself. A credit sale or a store-credit redemption is corrected
#: through the return flow, which owns the debt and the balance ledgers.
_SELF_REVERSIBLE_TENDERS = frozenset({"cash", "card", "wallet", "bank_transfer"})

#: E-receipt states in which the document has left the device (or is leaving it).
_SENT_TO_ETA = frozenset({"submitting", "submitted", "accepted"})


async def _lock_invoice(session: AsyncSession, invoice_id: uuid.UUID) -> Invoice:
    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None or invoice.is_deleted:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="Invoice not found.")
    return invoice


async def _approver(
    session: AsyncSession, *, actor: User, invoice: Invoice, approved_by_username: str | None
) -> User:
    """Who authorizes this cancellation, and the refusal when nobody does.

    The performer authorizes their own act when they did not sell the invoice: their permission is
    the pharmacy's delegation, and the row records them as the approver so the question has an
    answer. When they DID sell it, somebody else must.
    """
    seller_is_performer = invoice.created_by is not None and invoice.created_by == actor.id
    if not seller_is_performer:
        return actor
    if not approved_by_username:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "You sold this invoice, so a second person with sales.cancel has to approve "
                "cancelling it. Name them in approved_by_username."
            ),
        )
    from pharmaos_api.services.iam import authorization_service

    candidate = (
        await session.execute(
            select(User).where(
                User.username == approved_by_username.strip(),
                User.is_deleted.is_(False),
                User.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if candidate is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="Approver not found.")
    if candidate.id == actor.id:
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message="A cancellation cannot approve itself.",
        )
    if not await authorization_service.has_permission(session, candidate, "sales.cancel"):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message=f"{candidate.username} does not hold sales.cancel, so cannot approve this.",
        )
    return candidate


async def _restore_stock(
    session: AsyncSession, *, actor: User, invoice: Invoice
) -> list[dict[str, object]]:
    """Every sold unit back to the lot it came from, or an explanation when there is none."""
    items = list(
        (
            await session.execute(
                select(InvoiceItem).where(
                    InvoiceItem.invoice_id == invoice.id,
                    InvoiceItem.is_deleted.is_(False),
                )
            )
        ).scalars()
    )
    restored: list[dict[str, object]] = []
    touched_medications: set[uuid.UUID] = set()
    for item in items:
        if item.batch_id is None:
            # An oversold line has no lot: nothing left a batch, so nothing comes back to one.
            restored.append(
                {
                    "invoice_item_id": str(item.id),
                    "quantity": str(item.qty_smallest),
                    "batch_id": None,
                    "note": "unbatched (oversold) line: no lot to restore",
                }
            )
            continue
        batch = (
            await session.execute(
                select(MedicationBatch).where(MedicationBatch.id == item.batch_id).with_for_update()
            )
        ).scalar_one()
        batch.quantity = batch.quantity + item.qty_smallest
        # A depleted lot that gets units back is sellable again, unless its date has passed —
        # the same rule the adjustment path uses, so one shelf has one answer.
        if (
            batch.status == "depleted"
            and batch.quantity > 0
            and batch.expiry_date >= pharmacy_today()
        ):
            batch.status = "active"
        batch.updated_by = actor.id
        session.add(
            StockMovement(
                branch_id=invoice.branch_id,
                batch_id=batch.id,
                movement_type="sale_cancelled",
                # The units come back at what they cost when they went out: the batch's own cost,
                # with None when its provenance is unrecorded.
                unit_cost=inventory_service.movement_unit_cost(batch),
                quantity_delta=item.qty_smallest,
                reference_type="invoice",
                reference_id=invoice.id,
                reason="invoice cancelled",
                created_by=actor.id,
            )
        )
        touched_medications.add(item.medication_id)
        restored.append(
            {
                "invoice_item_id": str(item.id),
                "quantity": str(item.qty_smallest),
                "batch_id": str(batch.id),
            }
        )
    for medication_id in touched_medications:
        await inventory_service.recompute_cached_quantity(session, invoice.branch_id, medication_id)
    return restored


async def _reverse_tenders(
    session: AsyncSession, *, actor: User, invoice: Invoice
) -> list[dict[str, object]]:
    """One negative payment per tender, each naming the payment it reverses."""
    tenders = list(
        (
            await session.execute(
                select(Payment).where(
                    Payment.invoice_id == invoice.id,
                    Payment.is_deleted.is_(False),
                    Payment.reverses_payment_id.is_(None),
                )
            )
        ).scalars()
    )
    cash_total = sum((t.amount for t in tenders if t.method == "cash"), Decimal("0.00"))
    drawer: CashSession | None = None
    if cash_total > 0 and invoice.cash_session_id is not None:
        # CASH LEAVES THE DRAWER THAT TOOK IT, WHICH IS THE DOCUMENT'S DAY (plan ٣.٤/٣.٥).
        # This used to resolve the OPEN drawer, so a cancellation the morning after the count
        # took the cash out of a shift that never sold the item, while the shift that did was
        # already closed and reported nothing. The reversal now belongs to the invoice's own
        # session whether that session is open or closed - the same place a post-close refund
        # already lands (`cashier_service.post_close_refunds` names it on the closed drawer
        # rather than moving it). A sale rung up outside any drawer has no session, and the
        # reversal carries none either: money that was never in a drawer cannot leave one. The two
        # conditions are one statement for that reason: no cash, or no session, and there is no
        # drawer to take it from.
        drawer = (
            await session.execute(
                select(CashSession).where(CashSession.id == invoice.cash_session_id)
            )
        ).scalar_one_or_none()

    reversed_rows: list[dict[str, object]] = []
    for tender in tenders:
        payment = await payment_service.record(
            session,
            actor=actor,
            branch_id=invoice.branch_id,
            amount=-tender.amount,
            method=tender.method,
            invoice_id=invoice.id,
            cash_session_id=(drawer.id if drawer is not None and tender.method == "cash" else None),
            reference=f"cancel:{tender.id}",
        )
        payment.reverses_payment_id = tender.id
        reversed_rows.append(
            {
                "payment_id": str(tender.id),
                "reversal_id": str(payment.id) if payment.id else None,
                "method": tender.method,
                "amount": str(tender.amount),
            }
        )
    await session.flush()
    for row, tender in zip(reversed_rows, tenders, strict=True):
        row["reversal_id"] = str(
            (
                await session.execute(
                    select(Payment.id).where(Payment.reverses_payment_id == tender.id)
                )
            ).scalar_one()
        )
    return reversed_rows


async def cancel_invoice(
    session: AsyncSession,
    *,
    actor: User,
    invoice_id: uuid.UUID,
    reason: str,
    approved_by_username: str | None = None,
    commit: bool = True,
) -> dict[str, object]:
    """Undo a sale: stock back, money back, loyalty back, and the record of who and why."""
    cleaned = (reason or "").strip()
    if len(cleaned) < 3:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A cancellation needs a reason (at least 3 characters).",
        )

    invoice = await _lock_invoice(session, invoice_id)
    await authorize_branch(session, actor, invoice.branch_id)

    if invoice.status == "cancelled":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 409, message="This invoice is already cancelled."
        )
    if invoice.status != "completed":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=f"Only a completed invoice can be cancelled (this one is {invoice.status}).",
        )

    existing_return = (
        await session.execute(
            select(Return.id).where(
                Return.original_invoice_id == invoice.id, Return.is_deleted.is_(False)
            )
        )
    ).first()
    if existing_return is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "This invoice already has a credit note. Correct it with another credit note "
                "(a return), which is the document the customer and the tax authority have."
            ),
        )

    tenders = list(
        (
            await session.execute(
                select(Payment).where(
                    Payment.invoice_id == invoice.id,
                    Payment.is_deleted.is_(False),
                    Payment.reverses_payment_id.is_(None),
                )
            )
        ).scalars()
    )
    un_reversible = sorted({t.method for t in tenders} - _SELF_REVERSIBLE_TENDERS)
    if un_reversible:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                "This invoice was paid with "
                + ", ".join(un_reversible)
                + ". A sale on credit or against store credit is corrected with a return, which "
                "relieves the debt or restores the balance."
            ),
        )

    receipt = (
        await session.execute(
            select(EReceiptQueue.status).where(EReceiptQueue.invoice_id == invoice.id)
        )
    ).scalar_one_or_none()
    if receipt in _SENT_TO_ETA:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                f"This invoice's e-receipt is already {receipt} at the tax authority. Issue a "
                "credit note instead; a document the authority holds cannot be withdrawn here."
            ),
        )

    approver = await _approver(
        session, actor=actor, invoice=invoice, approved_by_username=approved_by_username
    )

    restored = await _restore_stock(session, actor=actor, invoice=invoice)
    reversed_tenders = await _reverse_tenders(session, actor=actor, invoice=invoice)

    loyalty_earned_reversed = 0
    loyalty_redeemed_restored = 0
    if invoice.customer_id is not None:
        loyalty_earned_reversed = await customer_service.reverse_earned_for_cancellation(
            session,
            actor=actor,
            customer_id=invoice.customer_id,
            invoice_id=invoice.id,
            total=invoice.total,
        )
        loyalty_redeemed_restored = await customer_service.restore_redeemed_for_cancellation(
            session, actor=actor, customer_id=invoice.customer_id, invoice_id=invoice.id
        )

    # THE INVOICE MOVES ONE COLUMN. `forbid_financial_update` allows `status` and bookkeeping to
    # move on an issued invoice and freezes everything else — the amounts, the lines, the seller —
    # so the cancellation record is its own append-only row and the invoice says only that the sale
    # no longer stands. `cancelled -> completed` is refused by the database (20261212000400).
    invoice.status = "cancelled"

    # A DAY THAT WAS ALREADY ANNOUNCED IS NOT REWRITTEN IN SILENCE (plan ٣.٤/٣.٥). The invoice
    # leaves every report the moment its status changes, so the day it belonged to would simply
    # read smaller than the number printed at its close. When that day is closed, the cancellation
    # is also a SETTLEMENT: numbered `CXL-...`, dated to the day it changes, carrying the amounts
    # it moved, and listed by every report that prints that day. While the day is still open
    # nothing has been announced yet, so nothing needs a document and `settlement_number` stays
    # NULL - a settlement of a number nobody has read is paperwork, not a record.
    day_closed = await cashier_service.document_day_is_closed(
        session,
        branch_id=invoice.branch_id,
        day=invoice.business_day,
        cash_session_id=invoice.cash_session_id,
    )
    cost_amount = Decimal(
        str(
            (
                await session.execute(
                    _text(
                        "SELECT COALESCE(SUM(qty_smallest * unit_cost), 0) FROM invoice_items"
                        " WHERE invoice_id = :i AND NOT is_deleted"
                    ),
                    {"i": invoice.id},
                )
            ).scalar_one()
        )
    )

    def _cancellation_row(settlement_number: str | None) -> InvoiceCancellation:
        return InvoiceCancellation(
            branch_id=invoice.branch_id,
            invoice_id=invoice.id,
            reason=cleaned,
            total=invoice.total,
            currency_code=invoice.currency_code,
            cancelled_by=actor.id,
            approved_by=approver.id,
            created_by=actor.id,
            settlement_number=settlement_number,
            business_day=invoice.business_day if settlement_number else None,
            subtotal=invoice.subtotal if settlement_number else None,
            tax_amount=invoice.tax_amount if settlement_number else None,
            cost_amount=cost_amount if settlement_number else None,
        )

    if day_closed:
        cancellation = await numbering.insert_numbered(
            session,
            branch_id=invoice.branch_id,
            doc_type=numbering.SETTLEMENT,
            constraint="uq_invoice_cancellations_settlement_number",
            allocate=lambda: numbering.next_number(
                session, branch_id=invoice.branch_id, doc_type=numbering.SETTLEMENT
            ),
            build=_cancellation_row,
            conflict_message="Settlement number collision — retry the cancellation.",
        )
    else:
        cancellation = _cancellation_row(None)
        session.add(cancellation)
    await session.flush()

    if receipt is not None:
        await session.execute(
            _text(
                "UPDATE ereceipt_queue SET status = 'cancelled' "
                "WHERE invoice_id = :i AND status NOT IN ('submitted', 'accepted', 'submitting')"
            ),
            {"i": invoice.id},
        )

    links = [event_log.EventLink("payment", tender.id, "result") for tender in tenders]
    if invoice.customer_id is not None:
        links.append(event_log.EventLink("customer", invoice.customer_id, "counterparty"))

    await event_log.record(
        session,
        AuditAction.INVOICE_CANCELLED,
        actor=actor,
        approved_by=approver if approver.id != actor.id else None,
        branch_id=invoice.branch_id,
        entity=("invoice", invoice.id),
        links=links,
        reason=cleaned,
        metadata={
            "invoice_number": invoice.invoice_number,
            "total": str(invoice.total),
            "currency_code": invoice.currency_code,
            "seller_id": str(invoice.created_by) if invoice.created_by else None,
            "approved_by": str(approver.id),
            "approved_by_username": approver.username,
            "settlement_number": cancellation.settlement_number,
            "settled_business_day": (
                cancellation.business_day.isoformat() if cancellation.business_day else None
            ),
            "stock_restored": restored,
            "payments_reversed": reversed_tenders,
            "loyalty_points_reversed": loyalty_earned_reversed,
            "loyalty_points_restored": loyalty_redeemed_restored,
        },
    )

    if commit:
        await session.commit()
    else:
        await session.flush()

    return {
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "status": invoice.status,
        "reason": cleaned,
        "cancelled_by": {"id": str(actor.id), "username": actor.username},
        "approved_by": {"id": str(approver.id), "username": approver.username},
        "stock_restored": restored,
        "payments_reversed": reversed_tenders,
        "loyalty_points_reversed": loyalty_earned_reversed,
        "loyalty_points_restored": loyalty_redeemed_restored,
        "total": str(invoice.total),
        "currency_code": invoice.currency_code,
        # The document that names the change, when the day it belongs to had already been
        # announced. NULL means the cancellation happened while the day was still open.
        "settlement_number": cancellation.settlement_number,
        "settled_business_day": (
            cancellation.business_day.isoformat() if cancellation.business_day else None
        ),
    }
