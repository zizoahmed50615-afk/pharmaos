"""Exchange (WAVE 2 / B19) — "الاستبدال": a return and its replacement in one movement.

Without this, an exchange is a manual return (cash out of the drawer) followed by
a new sale (cash back in). The customer leaves holding a refund, the drawer is
counted twice, and the two halves can be rung up by different cashiers on
different shifts. Here both halves are one transaction:

    credit note  (stock back, loyalty reversed, audited)
      + replacement invoice (stock out, priced by the server, audited)
      + the trade-in as a payment pair: -exchange on the credit note,
        +exchange on the invoice
      + the difference settled once (cash / card / store credit)

so only the DIFFERENCE moves money, and the Z report shows gross sales, the
refund, and the drawer's real cash.

Rules enforced here (each with its own error code):
- the original sale must have been paid AT THE COUNTER: a sale with a `credit`
  tender is refused (E-EXC-001). Its return has to cancel debt first, which is
  the receivables flow's job, not a trade-in's;
- both sides are required: returned lines and replacement lines (E-EXC-002);
- the difference must be settled: when the replacement costs more, `payments`
  must cover it exactly (E-EXC-003 when they do not);
- a returned value of zero (a fully discounted sale) cannot be traded in
  (E-EXC-001) — there is no credit to apply.

The whole exchange is ONE transaction: a refused replacement line leaves no
credit note, no stock movement and no money behind.
"""

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import cast as t_cast

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Exchange, Invoice, Return, User
from pharmaos_api.services import audit_service, idempotency, return_service, sales_service

_CENT = Decimal("0.01")
_SETTLE_METHODS = {"cash", "card", "store_credit"}


async def _load_invoice(
    session: AsyncSession, *, invoice_id: uuid.UUID, branch_id: uuid.UUID
) -> Invoice:
    invoice = (
        await session.execute(
            select(Invoice).where(Invoice.id == invoice_id, Invoice.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Invoice not found.")
    if invoice.branch_id != branch_id:
        # F-001: an exchange never crosses branches.
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
    if invoice.status != "completed" or invoice.invoice_type == "return":
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invoice cannot be exchanged.")
    return invoice


async def _has_credit_tender(session: AsyncSession, invoice_id: uuid.UUID) -> bool:
    found = (
        await session.execute(
            text(
                "SELECT 1 FROM payments "
                "WHERE invoice_id = :i AND method = 'credit' AND NOT is_deleted LIMIT 1"
            ),
            {"i": invoice_id},
        )
    ).first()
    return found is not None


async def _relief_on_return(session: AsyncSession, return_id: uuid.UUID) -> Decimal:
    """Debt cancelled by this credit note instead of paid out (0 for a cash sale)."""
    value = (await session.execute(text("""
                SELECT COALESCE(-SUM(amount), 0) FROM payments
                WHERE return_id = :r AND method = 'credit' AND NOT is_deleted
                """).bindparams(r=return_id))).scalar_one()
    return Decimal(value)


async def _exchange_tendered(session: AsyncSession, invoice_id: uuid.UUID) -> Decimal:
    value = (await session.execute(text("""
                SELECT COALESCE(SUM(amount), 0) FROM payments
                WHERE invoice_id = :i AND method = 'exchange' AND NOT is_deleted
                """).bindparams(i=invoice_id))).scalar_one()
    return Decimal(value)


def _settlement_method(
    difference: Decimal,
    payments: list[sales_service.PaymentLine] | None,
    refund_method: str,
) -> str:
    if difference == 0:
        return "none"
    if difference < 0:
        return refund_method
    methods = {line.method for line in payments or []}
    return next(iter(methods)) if len(methods) == 1 else "mixed"


async def create_exchange(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    original_invoice_id: uuid.UUID,
    return_lines: list[return_service.ReturnLine],
    new_lines: list[sales_service.SaleLine],
    payments: list[sales_service.PaymentLine],
    refund_method: str = "cash",
    reason: str | None = None,
    ddi_ack_token: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, object]:
    """Return + replacement as one atomic movement (see the module docstring)."""
    if not return_lines or not new_lines:
        raise ApiError(ErrorCode.EXCHANGE_EMPTY, 422)
    if refund_method not in _SETTLE_METHODS:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid refund method.")

    # F-05: an exchange is a credit note AND a sale in one transaction, so a
    # retry would refund twice and sell the replacement twice. The key is checked
    # before either half runs and stored on the exchange row.
    idem_fingerprint: str | None = None
    if idempotency_key is not None:
        idem_fingerprint = idempotency.fingerprint(
            {
                "branch_id": str(branch_id),
                "original_invoice_id": str(original_invoice_id),
                # THE CONDITION IS PART OF THE REQUEST, so it is part of its fingerprint.
                # Without it, a retry that changed a line's condition hashed identically to
                # the first attempt and replayed that exchange instead of being the new
                # request it is: the pharmacist corrected "sound" to "damaged", the screen
                # posted again, and the stored credit note still said sound (2026-12-22).
                "return_lines": sorted(
                    [
                        [str(line.invoice_item_id), str(line.quantity), line.condition]
                        for line in return_lines
                    ]
                ),
                "new_lines": [
                    [
                        str(line.barcode),
                        str(line.quantity),
                        str(line.medication_id) if line.medication_id else None,
                        str(line.packaging_id) if line.packaging_id else None,
                    ]
                    for line in new_lines
                ],
                "payments": [
                    [p.method, str(p.amount) if p.amount is not None else "rest"] for p in payments
                ],
                "refund_method": refund_method,
                "reason": (reason or "").strip() or None,
            }
        )
        await idempotency.lock(session, branch_id=branch_id, actor_id=actor.id, key=idempotency_key)
        existing = await idempotency.replay(
            session,
            Exchange,
            branch_id=branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=idem_fingerprint,
            conflict_message="Idempotency key was already used for a different exchange.",
        )
        if existing is not None:
            return await exchange_result(session, t_cast(Exchange, existing))

    invoice = await _load_invoice(session, invoice_id=original_invoice_id, branch_id=branch_id)
    if await _has_credit_tender(session, invoice.id):
        raise ApiError(ErrorCode.EXCHANGE_NOT_ALLOWED, 422)

    # 1) The credit note: stock back, loyalty reversed, audited — but the money
    #    stays unsettled until we know what the replacement costs.
    credit_note: Return = await return_service.create_return(
        session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=return_lines,
        reason=reason,
        refund_method=refund_method,
        defer_settlement=True,
        commit=False,
    )
    relief = await _relief_on_return(session, credit_note.id)
    available = (credit_note.total - relief).quantize(_CENT, rounding=ROUND_HALF_UP)
    if available <= 0:
        raise ApiError(
            ErrorCode.EXCHANGE_NOT_ALLOWED,
            422,
            message="The returned goods carry no value to apply to a replacement.",
        )

    # An exchange COMPLETES A SALE, so it needs an open drawer like any other sale
    # (17 Dec, cashier_service.resolve_sale_drawer): the customer hands over money
    # and goods move, and a till with no drawer open should not be doing it. This
    # refusal is correct and is not a regression to "fix" by letting an exchange
    # through without a session - the money would land in no drawer at all.

    # 2) The replacement: priced by the server, stock deducted FEFO, the trade-in
    #    applied first and `payments` only covering the difference.
    new_invoice: Invoice = await sales_service.create_sale(
        session,
        branch_id=branch_id,
        lines=new_lines,
        cashier=actor,
        payments=payments or None,
        customer_id=invoice.customer_id,
        ddi_ack_token=ddi_ack_token,
        exchange_credit_available=available,
        commit=False,
    )

    # 3) Settle the credit note against what the replacement actually took.
    applied = (await _exchange_tendered(session, new_invoice.id)).quantize(
        _CENT, rounding=ROUND_HALF_UP
    )
    await return_service.settle_refund(
        session,
        actor=actor,
        credit_note=credit_note,
        invoice=invoice,
        refund_method=refund_method,
        relief=relief,
        exchange_credit=applied,
    )

    difference = (new_invoice.total - credit_note.total).quantize(_CENT, rounding=ROUND_HALF_UP)
    row = Exchange(
        branch_id=branch_id,
        original_invoice_id=invoice.id,
        return_id=credit_note.id,
        new_invoice_id=new_invoice.id,
        return_total=credit_note.total,
        new_total=new_invoice.total,
        exchange_credit=applied,
        difference=difference,
        settlement_method=_settlement_method(difference, payments, refund_method),
        # Both halves are now guaranteed a drawer (17 Dec): the credit note took
        # one for its refund and the sale took one for its money, so the `or`
        # that used to pick whichever existed can no longer pick anything. It
        # is written as the sale's session because that is the one the cash
        # went into, and a fallback here would hide a sale that had none.
        cash_session_id=new_invoice.cash_session_id,
        reason=(reason.strip() or None) if reason else None,
        created_by=actor.id,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=idem_fingerprint,
    )
    session.add(row)
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.EXCHANGE_CREATED,
        actor=actor,
        branch_id=branch_id,
        entity_type="exchange",
        entity_id=row.id,
        metadata={
            "original_invoice": invoice.invoice_number,
            "return_number": credit_note.return_number,
            "new_invoice": new_invoice.invoice_number,
            "return_total": str(credit_note.total),
            "new_total": str(new_invoice.total),
            "exchange_credit": str(applied),
            "difference": str(difference),
            "settlement_method": row.settlement_method,
        },
    )
    await session.flush()
    await session.refresh(row)

    return await exchange_result(session, row)


async def exchange_result(session: AsyncSession, row: Exchange) -> dict[str, object]:
    """The response shape for an exchange row — first attempt and replay alike."""
    invoice = await session.get(Invoice, row.original_invoice_id)
    credit_note = await session.get(Return, row.return_id)
    new_invoice = await session.get(Invoice, row.new_invoice_id)
    if invoice is None or credit_note is None or new_invoice is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Exchange references are gone.")
    applied = row.exchange_credit
    difference = row.difference
    return {
        "exchange_id": str(row.id),
        "original_invoice_id": str(invoice.id),
        "original_invoice_number": invoice.invoice_number,
        "return_id": str(credit_note.id),
        "return_number": credit_note.return_number,
        "return_total": str(credit_note.total),
        "new_invoice_id": str(new_invoice.id),
        "new_invoice_number": new_invoice.invoice_number,
        "new_total": str(new_invoice.total),
        "exchange_credit": str(applied),
        "difference": str(difference),
        "settlement_method": row.settlement_method,
        "currency_code": new_invoice.currency_code,
        "customer_id": str(invoice.customer_id) if invoice.customer_id else None,
        "cash_session_id": str(row.cash_session_id) if row.cash_session_id else None,
    }
