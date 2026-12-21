"""Customer receivables — credit sales, collections, return relief (WAVE 2 / D-03).

`customer_ledger_entries` is the truth (signed, append-only, DB-trigger
protected): + credit_sale, - collection, - return_relief. A customer's balance
is SUM(amount) and is never stored, so it cannot drift.

Money still reconciles through the `payments` ledger:
  * a credit sale books a `credit` tender line (the part left on account);
  * a collection books the cash/card actually received (drawer + Z-report see it);
  * a return of a credit sale first cancels debt (a `credit` refund line) and
    only the rest is paid back as cash/card — a shop must never pay out money it
    never took.

Writers here are NO-COMMIT except `collect` (its own use case); sales and returns
own their transaction so debt, payments and invoice persist or roll back together.
This is a customer sub-ledger, not a general ledger (CLAUDE.md Non-Goals).
"""

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from typing import cast as t_cast

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Customer,
    CustomerBranch,
    CustomerLedgerEntry,
    Invoice,
    User,
)
from pharmaos_api.models.privacy import DataSubject
from pharmaos_api.services import (
    audit_service,
    cashier_service,
    idempotency,
    payment_service,
)
from pharmaos_api.timeutil import pharmacy_today

_CENT = Decimal("0.01")
_ZERO = Decimal("0.00")
COLLECTION_METHODS = ("cash", "card")
MAX_PAGE_SIZE = 100


def _q2(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


async def lock_customer(session: AsyncSession, customer_id: uuid.UUID) -> Customer:
    """Row-lock the customer so concurrent credit sales / collections serialise
    (the credit-limit check reads the balance after this lock)."""
    customer = (
        await session.execute(
            select(Customer)
            .where(Customer.id == customer_id, Customer.is_deleted.is_(False))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if customer is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown customer.")
    return customer


async def balance(session: AsyncSession, customer_id: uuid.UUID) -> Decimal:
    """What the customer owes now (never negative in normal flows)."""
    total = (
        await session.execute(
            select(func.coalesce(func.sum(CustomerLedgerEntry.amount), 0)).where(
                CustomerLedgerEntry.customer_id == customer_id,
                CustomerLedgerEntry.is_deleted.is_(False),
            )
        )
    ).scalar_one()
    return _q2(Decimal(total))


async def _authorize_customer_branch(
    session: AsyncSession, actor: User, customer_id: uuid.UUID, branch_id: uuid.UUID
) -> None:
    """Service-level scope (the CLI/desktop never pass the HTTP guard)."""
    if actor.role is not None and actor.role.code == "super_admin":
        return
    member = (
        await session.execute(
            select(CustomerBranch.id).where(
                CustomerBranch.customer_id == customer_id,
                CustomerBranch.branch_id == branch_id,
                CustomerBranch.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403)


async def unapproved_opening(session: AsyncSession, customer_id: uuid.UUID) -> Decimal:
    """The part of a customer's debt that rests on an opening balance nobody approved.

    A draft never reaches the ledger, so it is invisible to every balance - which is
    right for the books and wrong for a credit decision: a customer who already owes
    five thousand would look like they owe nothing, and the pharmacy lends again at
    the moment its records are least verified.

    So the credit check counts it, and says that it did. Counting it silently would
    make the product trust a figure nobody signed; ignoring it would hide a debt.
    """
    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM((line->>'amount')::numeric), 0)"
                " FROM opening_balances ob, jsonb_array_elements(ob.lines) AS line"
                " WHERE ob.side = 'customer' AND ob.status = 'draft' AND NOT ob.is_deleted"
                "   AND line->>'party_id' = :c"
            ).bindparams(c=str(customer_id))
        )
    ).scalar_one()
    return _q2(Decimal(str(total)))


async def credit_position(
    session: AsyncSession, customer_id: uuid.UUID, credit_limit: Decimal | None
) -> dict[str, str | None]:
    """What this customer can still be given, and what the number rests on.

    One place computes it, so the ceiling the sale is checked against and the figure
    a screen shows can never disagree. `available` counts an unapproved opening
    balance; `available_on_posted_only` is what it would be if the draft were
    ignored. Both are returned, because a cashier told only the first number cannot
    tell how much of it is unverified, and one told only the second lends against a
    debt that exists.
    """
    owed = await balance(session, customer_id)
    pending = await unapproved_opening(session, customer_id)
    if credit_limit is None:
        return {
            "balance": str(owed),
            "unapproved_opening": str(pending),
            "available": None,
            "available_on_posted_only": None,
        }
    return {
        "balance": str(owed),
        "unapproved_opening": str(pending),
        "available": str(max(_ZERO, credit_limit - owed - pending)),
        "available_on_posted_only": str(max(_ZERO, credit_limit - owed)),
    }


async def book_credit_sale(
    session: AsyncSession,
    *,
    actor: User,
    customer_id: uuid.UUID | None,
    branch_id: uuid.UUID,
    invoice: Invoice,
    amount: Decimal,
) -> CustomerLedgerEntry:
    """Validate the credit rules and append the debt (NO commit).

    Rules: a customer is required; the customer must have a credit limit set
    (NULL = credit not allowed); balance + amount must not exceed the limit."""
    if customer_id is None:
        raise ApiError(ErrorCode.CREDIT_CUSTOMER_REQUIRED, 422)
    customer = await lock_customer(session, customer_id)
    if customer.credit_limit is None or not customer.is_active:
        raise ApiError(ErrorCode.CREDIT_NOT_ALLOWED, 422)
    # An unapproved opening balance is a claim, not a debt - and it is still money
    # this customer already owes, so the ceiling counts it and the refusal says so.
    # A figure whose basis is hidden is an absence wearing a number.
    position = await credit_position(session, customer_id, customer.credit_limit)
    owed = Decimal(str(position["balance"]))
    pending = Decimal(str(position["unapproved_opening"]))
    if owed + pending + amount > customer.credit_limit:
        raise ApiError(
            ErrorCode.CREDIT_LIMIT_EXCEEDED,
            422,
            details={
                **position,
                "limit": str(customer.credit_limit),
            },
        )
    entry = CustomerLedgerEntry(
        branch_id=branch_id,
        customer_id=customer_id,
        entry_type="credit_sale",
        amount=_q2(amount),
        invoice_id=invoice.id,
        cash_session_id=invoice.cash_session_id,
        business_day=pharmacy_today(),
        created_by=actor.id,
    )
    session.add(entry)
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.CREDIT_SALE_BOOKED,
        actor=actor,
        branch_id=branch_id,
        entity_type="invoice",
        entity_id=invoice.id,
        metadata={
            "customer_id": str(customer_id),
            "amount": str(_q2(amount)),
            "balance_after": str(owed + _q2(amount)),
        },
    )
    return entry


async def credit_charged_on_invoice(session: AsyncSession, invoice_id: uuid.UUID) -> Decimal:
    """Debt still attributable to an invoice: credit tendered minus relief already
    given by earlier returns (collections are customer-level, not per invoice)."""
    total = (
        await session.execute(
            select(func.coalesce(func.sum(CustomerLedgerEntry.amount), 0)).where(
                CustomerLedgerEntry.invoice_id == invoice_id,
                CustomerLedgerEntry.entry_type.in_(("credit_sale", "return_relief")),
                CustomerLedgerEntry.is_deleted.is_(False),
            )
        )
    ).scalar_one()
    return max(_ZERO, _q2(Decimal(total)))


async def relief_for_return(
    session: AsyncSession,
    *,
    actor: User,
    invoice: Invoice,
    return_id: uuid.UUID,
    branch_id: uuid.UUID,
    refund_total: Decimal,
    cash_session_id: uuid.UUID | None,
) -> Decimal:
    """Cancel debt for a return of a credit sale (NO commit); returns the relief.

    relief = min(refund, debt left on this invoice, the customer's current
    balance). The relief is booked as a negative ledger entry and a negative
    `credit` payment line; the caller pays only `refund - relief` as cash/card.
    Returns 0 for invoices without credit or customers who already settled."""
    if invoice.customer_id is None:
        return _ZERO
    on_invoice = await credit_charged_on_invoice(session, invoice.id)
    if on_invoice <= 0:
        return _ZERO
    await lock_customer(session, invoice.customer_id)
    owed = await balance(session, invoice.customer_id)
    relief = _q2(min(refund_total, on_invoice, max(_ZERO, owed)))
    if relief <= 0:
        return _ZERO
    entry = CustomerLedgerEntry(
        branch_id=branch_id,
        customer_id=invoice.customer_id,
        entry_type="return_relief",
        amount=-relief,
        invoice_id=invoice.id,
        return_id=return_id,
        cash_session_id=cash_session_id,
        business_day=pharmacy_today(),
        created_by=actor.id,
    )
    session.add(entry)
    await session.flush()
    await payment_service.record(
        session,
        actor=actor,
        branch_id=branch_id,
        amount=-relief,
        method="credit",
        return_id=return_id,
        cash_session_id=cash_session_id,
    )
    return relief


async def collect(
    session: AsyncSession,
    *,
    actor: User,
    customer_id: uuid.UUID,
    branch_id: uuid.UUID,
    amount: Decimal,
    method: str,
    note: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Receive money against a customer's debt (commits). Over-collection is
    refused — there is no customer credit balance in this slice (store credit
    is a later part), so a payment above the balance would be money with no
    owner."""
    if method not in COLLECTION_METHODS:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid collection method.")
    amount = _q2(amount)
    if amount <= 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Amount must be positive.")
    await _authorize_customer_branch(session, actor, customer_id, branch_id)

    # F-05: collecting a debt twice is money the customer did not owe.
    idem_fingerprint: str | None = None
    if idempotency_key is not None:
        idem_fingerprint = idempotency.fingerprint(
            {
                "customer_id": str(customer_id),
                "branch_id": str(branch_id),
                "amount": str(amount),
                "method": method,
                "note": (note.strip()[:200] if note and note.strip() else None),
            }
        )
        await idempotency.lock(session, branch_id=branch_id, actor_id=actor.id, key=idempotency_key)
        existing = await idempotency.replay(
            session,
            CustomerLedgerEntry,
            branch_id=branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=idem_fingerprint,
            conflict_message="Idempotency key was already used for a different collection.",
        )
        if existing is not None:
            return await collection_result(session, t_cast(CustomerLedgerEntry, existing))

    await lock_customer(session, customer_id)
    owed = await balance(session, customer_id)
    if amount > owed:
        raise ApiError(ErrorCode.COLLECTION_EXCEEDS_BALANCE, 422, details={"balance": str(owed)})
    open_session = await cashier_service.get_open_session(
        session, branch_id=branch_id, cashier_id=actor.id
    )
    entry = CustomerLedgerEntry(
        branch_id=branch_id,
        customer_id=customer_id,
        entry_type="collection",
        amount=-amount,
        cash_session_id=open_session.id if open_session is not None else None,
        method=method,
        note=(note.strip()[:200] if note and note.strip() else None),
        business_day=pharmacy_today(),
        created_by=actor.id,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=idem_fingerprint,
    )
    session.add(entry)
    await session.flush()
    payment = await payment_service.record(
        session,
        actor=actor,
        branch_id=branch_id,
        amount=amount,
        method=method,
        cash_session_id=entry.cash_session_id,
    )
    payment.ledger_entry_id = entry.id
    await audit_service.record(
        session,
        AuditAction.RECEIVABLE_COLLECTED,
        actor=actor,
        branch_id=branch_id,
        entity_type="customer",
        entity_id=customer_id,
        metadata={"amount": str(amount), "method": method, "balance_after": str(owed - amount)},
    )
    await session.flush()
    return await collection_result(session, entry)


async def collection_result(session: AsyncSession, entry: CustomerLedgerEntry) -> dict[str, Any]:
    """The response shape for a collection — first attempt and replay alike."""
    return {
        "entry_id": str(entry.id),
        "customer_id": str(entry.customer_id),
        "amount": str(-entry.amount),
        "method": entry.method,
        "balance": str(await balance(session, entry.customer_id)),
        "cash_session_id": str(entry.cash_session_id) if entry.cash_session_id else None,
    }


async def set_credit_limit(
    session: AsyncSession,
    *,
    actor: User,
    customer_id: uuid.UUID,
    limit: Decimal | None,
) -> dict[str, Any]:
    """Set/clear the credit limit (commits). Lowering it below the current
    balance is allowed (it only blocks NEW credit); clearing it (None) stops new
    credit but never erases existing debt."""
    if limit is not None:
        limit = _q2(limit)
        if limit < 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Limit cannot be negative.")
    customer = await lock_customer(session, customer_id)
    previous = customer.credit_limit
    customer.credit_limit = limit
    customer.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.CUSTOMER_CREDIT_LIMIT_CHANGED,
        actor=actor,
        branch_id=None,
        entity_type="customer",
        entity_id=customer_id,
        metadata={
            "previous": str(previous) if previous is not None else None,
            "new": str(limit) if limit is not None else None,
        },
    )
    await session.flush()
    return {
        "customer_id": str(customer_id),
        "credit_limit": str(limit) if limit is not None else None,
        "balance": str(await balance(session, customer_id)),
    }


async def statement(
    session: AsyncSession, *, customer_id: uuid.UUID, skip: int = 0, limit: int = 50
) -> dict[str, Any]:
    """Customer account: balance, limit and the ledger entries (newest first)."""
    customer = (
        await session.execute(
            select(Customer).where(Customer.id == customer_id, Customer.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if customer is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    where = (
        CustomerLedgerEntry.customer_id == customer_id,
        CustomerLedgerEntry.is_deleted.is_(False),
    )
    total = (
        await session.execute(select(func.count()).select_from(CustomerLedgerEntry).where(*where))
    ).scalar_one()
    position = await credit_position(session, customer_id, customer.credit_limit)
    rows = (
        (
            await session.execute(
                select(CustomerLedgerEntry)
                .where(*where)
                .order_by(CustomerLedgerEntry.created_at.desc(), CustomerLedgerEntry.id.desc())
                .offset(max(skip, 0))
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return {
        "customer_id": str(customer.id),
        "name": customer.subject.full_name,
        "credit_limit": str(customer.credit_limit) if customer.credit_limit is not None else None,
        **position,
        "total": int(total),
        "entries": [
            {
                "id": str(e.id),
                "entry_type": e.entry_type,
                "amount": str(e.amount),
                "invoice_id": str(e.invoice_id) if e.invoice_id else None,
                "return_id": str(e.return_id) if e.return_id else None,
                "method": e.method,
                "note": e.note,
                "created_at": e.created_at.isoformat(),
            }
            for e in rows
        ],
    }


async def debtors(
    session: AsyncSession, *, branch_id: uuid.UUID, skip: int = 0, limit: int = 50
) -> dict[str, Any]:
    """Customers of the branch who owe money, largest debt first."""
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    bal = func.coalesce(func.sum(CustomerLedgerEntry.amount), 0).label("balance")
    base = (
        select(Customer.id, DataSubject.full_name, DataSubject.phone, Customer.credit_limit, bal)
        .join(DataSubject, DataSubject.id == Customer.subject_id)
        .join(CustomerLedgerEntry, CustomerLedgerEntry.customer_id == Customer.id)
        .join(
            CustomerBranch,
            (CustomerBranch.customer_id == Customer.id)
            & (CustomerBranch.branch_id == branch_id)
            & (CustomerBranch.is_deleted.is_(False)),
        )
        .where(Customer.is_deleted.is_(False), CustomerLedgerEntry.is_deleted.is_(False))
        .group_by(Customer.id, DataSubject.full_name, DataSubject.phone, Customer.credit_limit)
        .having(func.sum(CustomerLedgerEntry.amount) > 0)
    )
    count = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    grand = (
        await session.execute(select(func.coalesce(func.sum(base.subquery().c.balance), 0)))
    ).scalar_one()
    rows = (
        await session.execute(
            base.order_by(bal.desc(), DataSubject.full_name).offset(max(skip, 0)).limit(capped)
        )
    ).all()
    return {
        "total": int(count),
        "total_outstanding": str(_q2(Decimal(grand))),
        "debtors": [
            {
                "customer_id": str(r[0]),
                "name": r[1],
                "phone": r[2],
                "credit_limit": str(r[3]) if r[3] is not None else None,
                "balance": str(_q2(Decimal(r[4]))),
            }
            for r in rows
        ],
    }


__all__ = [
    "COLLECTION_METHODS",
    "balance",
    "book_credit_sale",
    "collect",
    "credit_charged_on_invoice",
    "credit_position",
    "debtors",
    "lock_customer",
    "relief_for_return",
    "set_credit_limit",
    "statement",
    "unapproved_opening",
]
