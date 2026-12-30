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

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from typing import cast as t_cast

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import (
    Branch,
    Customer,
    CustomerBranch,
    CustomerLedgerEntry,
    CustomerPaymentAllocation,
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
#: How a customer can pay off a debt. Every method that is money ARRIVING; store
#: credit and credit are not here because neither is money the pharmacy receives.
COLLECTION_METHODS = ("cash", "card", "wallet", "bank_transfer")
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


async def balance(
    session: AsyncSession, customer_id: uuid.UUID, *, branch_id: uuid.UUID | None = None
) -> Decimal:
    """What the customer owes now (never negative in normal flows).

    `branch_id` narrows the debt to ONE branch, and that is not cosmetic: a customer can be a member
    of several branches, so the customer-wide number answers "what does this person owe us
    anywhere", while a collection answers "how much of that debt does the branch taking the money
    actually hold".
    Money taken at one counter may only settle that counter's debt; the customer-wide figure is for
    statements and credit limits, which are customer-level facts.

    Omitting `branch_id` keeps the customer-wide reading that `statement` and the credit-limit check
    use.
    """
    where = [
        CustomerLedgerEntry.customer_id == customer_id,
        CustomerLedgerEntry.is_deleted.is_(False),
    ]
    if branch_id is not None:
        where.append(CustomerLedgerEntry.branch_id == branch_id)
    total = (
        await session.execute(
            select(func.coalesce(func.sum(CustomerLedgerEntry.amount), 0)).where(*where)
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


async def outstanding_by_invoice(
    session: AsyncSession, invoice_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    """What is still owed on each of these invoices, by the rule the ageing read uses.

    The sales list has to say, per row, how much of THIS sale the customer still owes.
    That figure already exists for the receivables page, and a second formula would be a
    second answer: two screens disagreeing about one invoice is the defect this codebase
    keeps writing tests against. So the walk is the same walk (`_walk_ledger`, which
    places a return relief on its own invoice first and a collection where it says it
    went), run for the customers the requested rows belong to.

    Cost: one ledger read per customer on the page, not one per row, and no read at all
    for a page of walk-in sales - an invoice with no customer can owe nothing.
    """
    if not invoice_ids:
        return {}
    owners = (
        await session.execute(
            select(Invoice.id, Invoice.customer_id).where(Invoice.id.in_(invoice_ids))
        )
    ).all()
    customers = {customer_id for _invoice_id, customer_id in owners if customer_id is not None}
    if not customers:
        return {}
    outstanding: dict[uuid.UUID, Decimal] = {}
    for customer_id in customers:
        entries = await _ledger_rows(session, customer_id)
        recorded = await _recorded_allocations(session, customer_id)
        documents, _unapplied, _by_rule = _walk_ledger(entries, recorded)
        for doc in documents:
            if doc["invoice_id"] is not None and doc["outstanding"] > 0:
                outstanding[doc["invoice_id"]] = _q2(doc["outstanding"])
    return {iid: outstanding[iid] for iid in invoice_ids if iid in outstanding}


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


async def _record_collection_allocations(
    session: AsyncSession,
    *,
    actor: User,
    entry: CustomerLedgerEntry,
    invoice_ids: list[uuid.UUID] | None,
) -> None:
    """Write which invoices this collection settles (NO commit).

    Named invoices first, in the order given; then the oldest open document. Only
    INVOICES are recorded - an opening balance carried over from a converted system
    has no invoice to name - so any part that lands there is re-derived by the same
    rule the report uses, and the report says which of the two happened.
    """
    entries = await _ledger_rows(session, entry.customer_id, exclude_entry_id=entry.id)
    recorded = await _recorded_allocations(session, entry.customer_id)
    documents, _unapplied, _ = _walk_ledger(entries, recorded)
    remaining = _q2(-entry.amount)

    def apply(doc: dict[str, Any], wanted: Decimal) -> None:
        nonlocal remaining
        take = min(wanted, doc["outstanding"], remaining)
        if take <= 0:
            return
        session.add(
            CustomerPaymentAllocation(
                branch_id=entry.branch_id,
                collection_entry_id=entry.id,
                invoice_id=doc["invoice_id"],
                amount=_q2(take),
                created_by=actor.id,
            )
        )
        doc["outstanding"] = _q2(doc["outstanding"] - take)
        remaining = _q2(remaining - take)

    if invoice_ids:
        for invoice_id in invoice_ids:
            if remaining <= 0:
                break
            doc = next(
                (d for d in documents if d["invoice_id"] == invoice_id and d["outstanding"] > 0),
                None,
            )
            if doc is not None:
                apply(doc, remaining)
    for doc in documents:
        if remaining <= 0:
            break
        if doc["outstanding"] <= 0:
            continue
        if doc.get("branch_id") != entry.branch_id:
            # The default walk settles THIS branch's documents only. Naming the invoice by
            # hand is refused a few lines above; the walk that chooses one for the cashier
            # has to obey the same rule, or the money reaches another branch's sale by rule
            # instead of by name.
            continue
        if doc["invoice_id"] is None:
            # An opening balance carried over from a converted system has no invoice
            # to name, so it takes its share of the money in the same oldest-first
            # order WITHOUT a row. Skipping it instead would send the whole payment
            # to a newer invoice and leave the oldest debt looking unpaid forever -
            # exactly the failure this table exists to end.
            take = min(remaining, doc["outstanding"])
            doc["outstanding"] = _q2(doc["outstanding"] - take)
            remaining = _q2(remaining - take)
            continue
        apply(doc, doc["outstanding"])
    await session.flush()


async def _assert_invoices_are_the_collecting_branchs(
    session: AsyncSession, *, invoice_ids: list[uuid.UUID], branch_id: uuid.UUID
) -> None:
    """Refuse a collection that names an invoice of another branch (NO commit).

    A collection is money taken at a counter, and the invoice it settles is a fact about
    the branch that sold the goods. Letting a cashier at branch A settle branch B's
    invoice moved one branch's debt with another branch's cash: A's report showed the
    debt as paid, B's showed it as still owed, and the money sat in A's drawer against
    nothing. Both branches have to be named in the refusal, because the person at the
    counter needs to know where the invoice belongs, not only that it is not theirs.
    """
    rows = (
        await session.execute(
            select(Invoice.id, Invoice.branch_id).where(Invoice.id.in_(invoice_ids))
        )
    ).all()
    found = {row[0]: row[1] for row in rows}
    if any(iid not in found for iid in invoice_ids):
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    foreign = sorted({b for b in found.values() if b != branch_id})
    if not foreign:
        return
    names = (
        await session.execute(
            select(Branch.id, Branch.name).where(Branch.id.in_([branch_id, *foreign]))
        )
    ).all()
    by_id = {row[0]: row[1] for row in names}
    here = by_id.get(branch_id, str(branch_id))
    there = ", ".join(by_id.get(b, str(b)) for b in foreign)
    raise ApiError(
        ErrorCode.VALIDATION_FAILED,
        422,
        message=(
            f"This collection is taken at {here}, and invoice(s) named for it belong to "
            f"{there}. Collect the invoice at the branch that sold it."
        ),
        details={
            "collecting_branch": here,
            "invoice_branch": there,
        },
    )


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
    invoice_ids: list[uuid.UUID] | None = None,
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
    if invoice_ids:
        # THE SAME PREDICATE AS THE WALK BELOW, applied where a cashier names the invoice
        # by hand: a refusal they can act on, rather than money landing in the wrong branch.
        await _assert_invoices_are_the_collecting_branchs(
            session, invoice_ids=invoice_ids, branch_id=branch_id
        )

    # The money is received in THIS branch, so it may only settle debt THIS branch holds. Without
    # the scope a cashier here could collect a debt that belongs to another branch: the drawer would
    # show cash this branch never earned, and the other branch's receivable would vanish without a
    # payment ever reaching it. Membership of the customer is not the same permission as holding
    # the debt.
    owed = await balance(session, customer_id, branch_id=branch_id)
    owed_anywhere = await balance(session, customer_id)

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

    customer = await lock_customer(session, customer_id)
    # A MERGED ACCOUNT TAKES NO MONEY, AND SAYS SO. Without this the collection was refused by
    # the balance check ("larger than the customer's balance") - true, and the wrong reason: the
    # money is on the surviving account, and the person at the counter needs to be sent there,
    # not told the customer owes less than they think.
    from pharmaos_api.services.customer_merge_service import assert_not_merged

    await assert_not_merged(customer, action="a collection")
    # THE MONEY IS RECEIVED IN THIS BRANCH, SO IT MAY ONLY SETTLE DEBT THIS BRANCH HOLDS. Without
    # the scope a cashier here could collect a debt that belongs to another branch: this drawer
    # would show cash the branch never earned, and the other branch's receivable would vanish
    # without a payment ever reaching it. Membership of the customer is not the same permission as
    # holding the debt.
    owed = await balance(session, customer_id, branch_id=branch_id)
    owed_anywhere = await balance(session, customer_id)
    if amount > owed:
        raise ApiError(
            ErrorCode.COLLECTION_EXCEEDS_BALANCE,
            422,
            message=(
                f"This branch is owed {owed}; the customer owes {owed_anywhere} in total across "
                "branches. A collection settles only the debt of the branch that receives it."
            ),
            details={"balance": str(owed), "balance_all_branches": str(owed_anywhere)},
        )
    open_session = await cashier_service.get_open_session(
        session, branch_id=branch_id, cashier_id=actor.id
    )
    # CASH WITH NO DRAWER OPEN IS REFUSED, the same way a cash movement is. Cash that arrives with
    # nowhere to be counted is, at close, either short by exactly that amount or invisible, and
    # both are worse than a refusal at the moment it happens: a refusal is a sentence the cashier
    # can act on, and a shortage is a reason they have to invent later. It also removes the "booked
    # against no session" state entirely rather than needing a report to compensate for it.
    if method == "cash" and open_session is None:
        raise ApiError(
            ErrorCode.SESSION_NOT_OPEN,
            409,
            message=(
                "A cash collection needs an open drawer: the cash has to be counted somewhere. "
                "Open the till and take the collection again."
            ),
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
    await _record_collection_allocations(session, actor=actor, entry=entry, invoice_ids=invoice_ids)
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


async def reverse_collection(
    session: AsyncSession,
    *,
    actor: User,
    entry_id: uuid.UUID,
    reason: str,
) -> dict[str, Any]:
    """Undo a collection with a movement of its own (commits).

    The original row is never touched: `customer_ledger_entries` is append-only and
    a financial record says what happened. The correction is a positive entry of
    type `collection_reversal` pointing at the collection it undoes, plus a negative
    payment row so the drawer and the terminal see the money going back out. The
    unique index on `reverses_entry_id` makes a second reversal of the same
    collection a database error rather than a double refund.

    The debt comes back in full: a PARTIAL reversal is not this - it is a new
    collection in the other direction, and pretending otherwise would make the
    remaining debt a figure nobody recorded.
    """
    entry = (
        await session.execute(
            select(CustomerLedgerEntry).where(
                CustomerLedgerEntry.id == entry_id,
                CustomerLedgerEntry.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    if entry.entry_type != "collection":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="Only a collection can be reversed.",
        )
    already = (
        await session.execute(
            select(CustomerLedgerEntry.id).where(
                CustomerLedgerEntry.reverses_entry_id == entry.id,
                CustomerLedgerEntry.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if already is not None:
        # A RETRY OF A REVERSAL THAT LANDED IS NOT A MISTAKE, IT IS THE SAME ACT (the stocktake,
        # opening, purchase-return and write-off shape). The money went back once, the reversal row
        # exists, and "already been reversed" leaves the caller unable to tell "I did this" from "I
        # did something wrong" - which is how a cashier reverses by hand a second time in another
        # form. It names the reversal and says there is nothing to retry.
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message=(
                f"This collection was reversed already (entry {already}); the money went back "
                "once. There is nothing to retry."
            ),
            details={"reversal_entry_id": str(already), "collection_entry_id": str(entry.id)},
        )

    await lock_customer(session, entry.customer_id)
    open_session = await cashier_service.get_open_session(
        session, branch_id=entry.branch_id, cashier_id=actor.id
    )
    # A REVERSAL IS A FOURTH CASH OUTFLOW, and it takes the same pair every other one takes: the
    # drawer's row lock, then the balance check inside that lock. A drawer movement
    # (cashier_service.py:630), a cash refund (return_service.py:1199) and a cash expense
    # (expense_service.py:205) all do it, and cashier_service's own module docstring states the rule
    # as absolute. This path did neither, so a customer handing the cash back could drive the drawer
    # to -60.00 while the same 60.00 leaving the same drawer as a movement was refused E-CSH-003:
    # the difference was the check, not the money, and at close the shortage had no pay-out line to
    # explain it - so a cashier wrote a reason for a shortage that was really a reversal.
    if open_session is not None and (entry.method or "cash") == "cash":
        locked = await cashier_service.lock_session(session, open_session.id)
        if locked is not None and locked.status == "open":
            open_session = locked
            # THE MAGNITUDE, NOT THE LEDGER SIGN. A collection's ledger amount is negative - it
            # reduces what the customer owes - and the money leaving the drawer is the reversal's
            # positive 60.00. Passing the entry's own sign would ask whether a drawer covers minus
            # sixty, which every drawer does, and the check would pass while the cash left.
            await cashier_service.require_drawer_covers(
                session, drawer=locked, amount=_q2(-entry.amount), outflow="collection reversal"
            )
    reversal = CustomerLedgerEntry(
        branch_id=entry.branch_id,
        customer_id=entry.customer_id,
        entry_type="collection_reversal",
        amount=_q2(-entry.amount),
        method=entry.method,
        reverses_entry_id=entry.id,
        cash_session_id=open_session.id if open_session is not None else None,
        business_day=pharmacy_today(),
        note=(reason.strip()[:200] if reason and reason.strip() else None),
        # THE REASON GOES IN TWO FIELDS AND THEY ARE NOT COPIES OF ONE FACT. `note` is the ledger's
        # human line that every entry type carries and the customer timeline renders;
        # `reversal_reason` is the structured field chk_customer_reversal_reason governs and a
        # report can query. Writing only the note left the constraint to refuse every reversal with
        # a 500 on the screen (20261230007000), so both are set from the same value here - and the
        # test asserts they agree, because a value written twice can drift.
        reversal_reason=(reason.strip()[:200] if reason and reason.strip() else None),
        created_by=actor.id,
    )
    session.add(reversal)
    await session.flush()
    # The money leaves the same way it came in: a wallet collection is reversed to
    # the wallet, never out of a drawer that never held it.
    payment = await payment_service.record(
        session,
        actor=actor,
        branch_id=entry.branch_id,
        amount=_q2(entry.amount),
        method=entry.method or "cash",
        cash_session_id=reversal.cash_session_id,
        reference=f"reversal:{entry.id}",
    )
    payment.ledger_entry_id = reversal.id
    await audit_service.record(
        session,
        AuditAction.RECEIVABLE_COLLECTED,
        actor=actor,
        branch_id=entry.branch_id,
        entity_type="customer",
        entity_id=entry.customer_id,
        metadata={
            "reversal_of": str(entry.id),
            "amount": str(_q2(-entry.amount)),
            "method": entry.method,
            "reason": reason.strip()[:200] if reason and reason.strip() else None,
            "balance_after": str(await balance(session, entry.customer_id)),
        },
    )
    await session.flush()
    return {
        "entry_id": str(reversal.id),
        "reverses": str(entry.id),
        "customer_id": str(entry.customer_id),
        "amount": str(_q2(-entry.amount)),
        "method": entry.method,
        "balance": str(await balance(session, entry.customer_id)),
        "cash_session_id": str(reversal.cash_session_id) if reversal.cash_session_id else None,
    }


async def collection_result(session: AsyncSession, entry: CustomerLedgerEntry) -> dict[str, Any]:
    """The response shape for a collection - first attempt and replay alike.

    `balance` is what the branch that took the money is still owed, because that is the number the
    next collection at this counter may settle. `balance_all_branches` is the customer's total,
    which is the statement's and the credit limit's number. Both travel so the screen can say which
    it means instead of showing one and implying the other.
    """
    return {
        "entry_id": str(entry.id),
        "customer_id": str(entry.customer_id),
        "amount": str(-entry.amount),
        "method": entry.method,
        "balance": str(await balance(session, entry.customer_id, branch_id=entry.branch_id)),
        "balance_all_branches": str(await balance(session, entry.customer_id)),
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
    """Customers who owe money AT THIS BRANCH, largest debt first.

    The balance is the customer's debt incurred in this branch, not their debt
    everywhere: a shared customer's debt appears under the branch that sold the
    goods, and their total is the sum across branches."""
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    bal = func.coalesce(func.sum(CustomerLedgerEntry.amount), 0).label("balance")
    # THE BRANCH COMES FROM THE LEDGER ENTRY, NOT FROM THE CUSTOMER (decided 22 Dec).
    # A receivable is a fact about an invoice: the debt was incurred at the branch that
    # sold the goods, so that is the branch that is owed it. Joining customer_branches
    # instead asked "which branches may this person be served at" and answered it as
    # "who owes me" - and in a chain, a customer who is a member of two branches showed
    # their whole debt in both reports, so two branches each claimed the same money.
    # Their total across the chain is the sum of these rows, which is the same number a
    # single-branch pharmacy sees today.
    base = (
        select(Customer.id, DataSubject.full_name, DataSubject.phone, Customer.credit_limit, bal)
        .join(DataSubject, DataSubject.id == Customer.subject_id)
        .join(CustomerLedgerEntry, CustomerLedgerEntry.customer_id == Customer.id)
        .where(
            Customer.is_deleted.is_(False),
            CustomerLedgerEntry.is_deleted.is_(False),
            CustomerLedgerEntry.branch_id == branch_id,
        )
        .group_by(Customer.id, DataSubject.full_name, DataSubject.phone, Customer.credit_limit)
        # NO `having sum > 0` HERE. That was the report answering with a raw sum, and it is the
        # same instrument one layer down: a pre-filter on movement can only hide a customer whose
        # documents are still open, never reveal one, because the two totals are not the same
        # number. The walk below decides who is a debtor, and it decides for the whole population.
    )
    # THE BALANCE IS WHAT THE WALK SAYS IS STILL OWED, NOT A RAW SUM OF THE LEDGER. A sum
    # of the entries answers "what moved", and this report asks "what is owed": they part
    # company the moment a collection says which invoice it settled, because a collection
    # taken against one document leaves another document untouched even though the account's
    # total fell. A customer whose documents are all settled was then listed as a debtor on
    # the strength of movement alone, and the list carried people who owed nothing. The walk
    # is the same one the ageing read and the sales list use, so all three answer together.
    candidates = (await session.execute(base.order_by(DataSubject.full_name))).all()
    living: list[dict[str, Any]] = []
    for r in candidates:
        # THE WHOLE ACCOUNT, THEN THIS BRANCH'S DOCUMENTS. The customer's ledger is walked
        # in full because a collection may have been taken at another branch and named one
        # of this branch's invoices: reading only this branch's entries would leave that
        # invoice looking open, which is the defect - a settled balance presented as
        # outstanding. What is reported is the outstanding of the documents that belong
        # here, and only those.
        entries = await _ledger_rows(session, r[0])
        recorded = await _recorded_allocations(session, r[0])
        documents, _unapplied, _ = _walk_ledger(entries, recorded)
        owed = _q2(
            sum((d["outstanding"] for d in documents if d.get("branch_id") == branch_id), _ZERO)
        )
        if owed <= 0:
            # The ledger moved and the account is square: not a debtor, and not counted.
            continue
        living.append(
            {
                "customer_id": str(r[0]),
                "name": r[1],
                "phone": r[2],
                "credit_limit": str(r[3]) if r[3] is not None else None,
                "balance": str(owed),
            }
        )
    living.sort(key=lambda d: (-Decimal(d["balance"]), d["name"] or ""))
    start = max(skip, 0)
    return {
        "total": len(living),
        "total_outstanding": str(_q2(sum((Decimal(d["balance"]) for d in living), _ZERO))),
        "debtors": living[start : start + capped],
    }


async def _ledger_rows(
    session: AsyncSession,
    customer_id: uuid.UUID,
    *,
    exclude_entry_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
) -> list[CustomerLedgerEntry]:
    """The customer's ledger in the order it happened - the one order every read uses.

    `branch_id` narrows it to one branch's entries, for the reads that answer "what does
    this customer owe HERE". The ordering is unchanged, so a branch slice walks the same
    way the whole account does.
    """
    conditions = [
        CustomerLedgerEntry.customer_id == customer_id,
        CustomerLedgerEntry.is_deleted.is_(False),
    ]
    if branch_id is not None:
        conditions.append(CustomerLedgerEntry.branch_id == branch_id)
    rows = (
        (
            await session.execute(
                select(CustomerLedgerEntry).where(*conditions)
                # ONE ORDER, AND IT IS THE ONE THE ROWS WERE WRITTEN IN (20261223001100). Ordering
                # by created_at could not express it: NOW() is the transaction's start time, so
                # entries written by one request tie, and the tie was broken by a random uuid - the
                # oldest-first rule then settled a different document on a different run.
                .order_by(CustomerLedgerEntry.seq)
            )
        )
        .scalars()
        .all()
    )
    if exclude_entry_id is None:
        return list(rows)
    return [row for row in rows if row.id != exclude_entry_id]


async def _recorded_allocations(
    session: AsyncSession, customer_id: uuid.UUID
) -> dict[uuid.UUID, list[tuple[uuid.UUID, Decimal]]]:
    """What each collection says it settled, for the collections that said anything.

    A collection written before 20261222000400 has no rows here and is allocated by
    the oldest-first rule at read time; the response says which of the two happened
    so a reader never has to guess why two customers' figures are derived differently.
    """
    rows = (
        await session.execute(
            select(
                CustomerPaymentAllocation.collection_entry_id,
                CustomerPaymentAllocation.invoice_id,
                CustomerPaymentAllocation.amount,
            )
            .join(
                CustomerLedgerEntry,
                CustomerLedgerEntry.id == CustomerPaymentAllocation.collection_entry_id,
            )
            .where(
                CustomerLedgerEntry.customer_id == customer_id,
                CustomerLedgerEntry.is_deleted.is_(False),
                CustomerPaymentAllocation.is_deleted.is_(False),
            )
            .order_by(
                CustomerPaymentAllocation.collection_entry_id,
                CustomerPaymentAllocation.created_at,
                CustomerPaymentAllocation.id,
            )
        )
    ).all()
    out: dict[uuid.UUID, list[tuple[uuid.UUID, Decimal]]] = {}
    for entry_id, invoice_id, amount in rows:
        out.setdefault(entry_id, []).append((invoice_id, Decimal(amount)))
    return out


def _walk_ledger(
    entries: list[CustomerLedgerEntry],
    recorded: dict[uuid.UUID, list[tuple[uuid.UUID, Decimal]]],
) -> tuple[list[dict[str, Any]], Decimal, bool]:
    """Apply the ledger to the documents it created, oldest document first.

    Returns the documents, the credit that found nothing to settle, and whether any
    collection had to be allocated by rule because it recorded no allocation.
    """
    documents: list[dict[str, Any]] = []
    unapplied = _ZERO
    allocated_by_rule = False

    def pay_oldest(amount: Decimal, branch_id: uuid.UUID | None = None) -> None:
        """Settle the oldest open documents, of ONE BRANCH when a branch is named.

        The default oldest-document walk used to cross branches: a collection taken at
        branch A could settle branch B's oldest invoice because it happened to be older.
        The money then sat in A's drawer against B's sale, A's report showed the customer
        square and B's still showed the debt - the same defect as naming another branch's
        invoice by hand, reached by the walk instead. The predicate belongs at the point
        the walk CHOOSES a document, not only at the point a person names one.
        """
        nonlocal unapplied
        remaining = amount
        for doc in documents:
            if remaining <= 0:
                break
            if doc["outstanding"] <= 0:
                continue
            if branch_id is not None and doc.get("branch_id") != branch_id:
                continue
            take = min(remaining, doc["outstanding"])
            doc["outstanding"] = _q2(doc["outstanding"] - take)
            doc["collected"] = _q2(doc["collected"] + take)
            remaining = _q2(remaining - take)
        if remaining > 0:
            unapplied = _q2(unapplied + remaining)

    def open_document(invoice_id: uuid.UUID | None) -> dict[str, Any] | None:
        for doc in documents:
            if doc["invoice_id"] == invoice_id and doc["outstanding"] > 0:
                return doc
        return None

    # A collection that has been reversed and the reversal that undid it cancel out,
    # so both are skipped: the documents then read exactly as they did before the
    # money was taken, which is what a full reversal means. (A PARTIAL reversal is
    # not a reversal; it is a new collection in the other direction, and this table
    # only allows the whole one - uq_ledger_one_reversal.)
    reversed_collections = {
        entry.reverses_entry_id
        for entry in entries
        if entry.entry_type == "collection_reversal" and entry.reverses_entry_id is not None
    }
    for entry in entries:
        if entry.entry_type == "collection_reversal" or entry.id in reversed_collections:
            continue
        if entry.entry_type == "credit_sale":
            documents.append(
                {
                    "kind": "invoice",
                    "branch_id": entry.branch_id,
                    "invoice_id": entry.invoice_id,
                    "invoice_number": None,
                    "business_day": entry.business_day,
                    "charged": _q2(entry.amount),
                    "relief": _ZERO,
                    "collected": _ZERO,
                    "outstanding": _q2(entry.amount),
                    "seller_id": None,
                    "seller_name": None,
                }
            )
        elif entry.entry_type == "opening_balance":
            if entry.amount > 0:
                documents.append(
                    {
                        "kind": "opening_balance",
                        "branch_id": entry.branch_id,
                        "invoice_id": None,
                        "invoice_number": None,
                        "business_day": entry.business_day,
                        "charged": _q2(entry.amount),
                        "relief": _ZERO,
                        "collected": _ZERO,
                        "outstanding": _q2(entry.amount),
                        "seller_id": None,
                        "seller_name": None,
                    }
                )
            else:
                # A negative opening balance is the pharmacy holding the customer's
                # money on the day the books opened: a credit, like a collection.
                pay_oldest(_q2(-entry.amount), entry.branch_id)
        elif entry.entry_type == "return_relief":
            remaining = _q2(-entry.amount)
            doc = open_document(entry.invoice_id)
            if doc is not None:
                take = min(remaining, doc["outstanding"])
                doc["outstanding"] = _q2(doc["outstanding"] - take)
                doc["relief"] = _q2(doc["relief"] + take)
                remaining = _q2(remaining - take)
            if remaining > 0:
                # The debt it was cancelling is already settled, so the credit has
                # nothing left to cancel on that invoice: it pays the rest of the
                # account like any other credit.
                pay_oldest(remaining, entry.branch_id)
        elif entry.entry_type == "collection":
            said = recorded.get(entry.id)
            remaining = _q2(-entry.amount)
            if said:
                for invoice_id, applied in said:
                    doc = open_document(invoice_id)
                    if doc is None:
                        continue
                    take = min(applied, doc["outstanding"], remaining)
                    if take <= 0:
                        continue
                    doc["outstanding"] = _q2(doc["outstanding"] - take)
                    doc["collected"] = _q2(doc["collected"] + take)
                    remaining = _q2(remaining - take)
            if remaining > 0:
                # Whatever the recorded rows could not place (an opening balance has
                # no invoice to name, and a stale allocation can be short) is placed
                # by the rule, and the response says so.
                allocated_by_rule = True
                pay_oldest(remaining, entry.branch_id)
        else:  # pragma: no cover - a new entry type must be taught to this read
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                500,
                message=f"Unknown ledger entry type {entry.entry_type!r}.",
            )
    return documents, unapplied, allocated_by_rule


async def ageing(
    session: AsyncSession, *, customer_id: uuid.UUID, as_of: dt.date | None = None
) -> dict[str, Any]:
    """Who owes what, since when, and who sold it to them - per document.

    The balance is one number (``balance()``), and one number cannot answer "since
    when": a customer who owes 300 could owe it on one invoice from March or on
    three invoices from last week, and the pharmacy chases those differently.

    Each document's remaining debt comes from the ledger applied in the order it
    happened: a credit sale or a posted opening balance opens a document, a return
    relief settles its OWN invoice first, and a collection settles the invoices it
    says it settled (``customer_payment_allocations``, written when the money was
    taken). A collection written before that table existed recorded nothing, so it
    is applied oldest-document-first - the rule this read used before - and
    ``allocation`` says which happened rather than leaving the reader to wonder.

    THE INVARIANT, which is what makes this checkable rather than plausible: the
    documents' outstanding amounts minus any unapplied credit equal the customer's
    balance, to the piastre (a customer in credit has no documents and a positive
    unapplied credit, and their balance is negative by exactly that).
    """
    customer = (
        await session.execute(
            select(Customer).where(Customer.id == customer_id, Customer.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if customer is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404)

    entries = await _ledger_rows(session, customer_id)
    recorded = await _recorded_allocations(session, customer_id)
    documents, unapplied, allocated_by_rule = _walk_ledger(entries, recorded)

    # The invoice number and the seller live on the invoice, not on the ledger row.
    invoice_ids = [d["invoice_id"] for d in documents if d["invoice_id"] is not None]
    if invoice_ids:
        found = (
            await session.execute(
                select(
                    Invoice.id,
                    Invoice.invoice_number,
                    Invoice.created_by,
                    User.full_name,
                    User.username,
                )
                .join(User, User.id == Invoice.created_by, isouter=True)
                .where(Invoice.id.in_(invoice_ids))
            )
        ).all()
        facts = {
            row[0]: {
                "invoice_number": row[1],
                "seller_id": row[2],
                "seller_name": row[3] or row[4],
            }
            for row in found
        }
        for doc in documents:
            fact = facts.get(doc["invoice_id"])
            if fact is not None:
                doc["invoice_number"] = fact["invoice_number"]
                doc["seller_id"] = fact["seller_id"]
                doc["seller_name"] = fact["seller_name"]

    day = as_of or pharmacy_today()
    rows = [
        {
            "kind": doc["kind"],
            "invoice_id": str(doc["invoice_id"]) if doc["invoice_id"] else None,
            "invoice_number": doc["invoice_number"],
            "business_day": doc["business_day"].isoformat(),
            "age_days": max(0, (day - doc["business_day"]).days),
            "charged": str(doc["charged"]),
            "relief": str(doc["relief"]),
            "collected": str(doc["collected"]),
            "outstanding": str(doc["outstanding"]),
            "seller_id": str(doc["seller_id"]) if doc["seller_id"] else None,
            "seller_name": doc["seller_name"],
        }
        for doc in documents
    ]
    # Oldest debt first: the order the money would settle in, and the order a
    # pharmacy chases in.
    rows.sort(key=lambda r: (r["business_day"], r["invoice_number"] or ""))

    outstanding_total = _q2(sum((d["outstanding"] for d in documents), _ZERO))
    return {
        "customer_id": str(customer.id),
        "name": customer.subject.full_name,
        "as_of": day.isoformat(),
        "balance": str(await balance(session, customer_id)),
        "outstanding_total": str(outstanding_total),
        "unapplied_credit": str(unapplied),
        "allocation": "recorded" if recorded and not allocated_by_rule else "oldest_document_first",
        "documents": rows,
    }


__all__ = [
    "COLLECTION_METHODS",
    "ageing",
    "balance",
    "book_credit_sale",
    "collect",
    "credit_charged_on_invoice",
    "credit_position",
    "debtors",
    "lock_customer",
    "outstanding_by_invoice",
    "relief_for_return",
    "reverse_collection",
    "set_credit_limit",
    "statement",
    "unapproved_opening",
]
