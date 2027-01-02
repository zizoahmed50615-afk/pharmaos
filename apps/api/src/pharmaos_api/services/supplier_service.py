"""Supplier management (P2-M1): full CRUD over the suppliers master.

Phase 1 shipped a name-only supplier (migration 0900, still used by the
inventory receiving picker). P2-M1 extends the table (migration 1100) and adds
full management: contacts, tax registration, payment terms, active flag, notes.
 Notes:
- Suppliers are GLOBAL (no branch scope).
- CLAUDE.md's AUDITED_OPERATIONS defines no supplier.* action, so supplier
  changes are intentionally NOT audited (suppliers are not a critical /
  append-only entity). Deactivate via is_active rather than deleting; there is
  no suppliers.delete permission in the matrix.
"""

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Supplier, User
from pharmaos_api.services import idempotency

MAX_PAGE_SIZE = 100

# Fields a client may set on create/update (name handled explicitly).
_EDITABLE = frozenset(
    {
        "name",
        "contact_name",
        "phone",
        "email",
        "address",
        "tax_registration_no",
        "payment_terms",
        "is_active",
        "notes",
    }
)


def to_dict(s: Supplier) -> dict[str, object]:
    return {
        "id": str(s.id),
        "name": s.name,
        "contact_name": s.contact_name,
        "phone": s.phone,
        "email": s.email,
        "address": s.address,
        "tax_registration_no": s.tax_registration_no,
        "payment_terms": s.payment_terms,
        "is_active": s.is_active,
        "notes": s.notes,
    }


async def list_suppliers(
    session: AsyncSession,
    *,
    search: str | None = None,
    active_only: bool = False,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[dict[str, object]], int]:
    """Suppliers, active first then by name. Search matches name / contact /
    phone / tax registration (parameterized ILIKE)."""
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    conditions: list[ColumnElement[bool]] = [Supplier.is_deleted.is_(False)]
    if active_only:
        conditions.append(Supplier.is_active.is_(True))
    if search and search.strip():
        like = f"%{search.strip()}%"
        conditions.append(
            or_(
                Supplier.name.ilike(like),
                Supplier.contact_name.ilike(like),
                Supplier.phone.ilike(like),
                Supplier.tax_registration_no.ilike(like),
            )
        )
    total = (await session.execute(select(func.count(Supplier.id)).where(*conditions))).scalar_one()
    rows = (
        (
            await session.execute(
                select(Supplier)
                .where(*conditions)
                .order_by(Supplier.is_active.desc(), Supplier.name)
                .offset(max(skip, 0))
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    return [to_dict(s) for s in rows], int(total)


async def get_supplier(session: AsyncSession, supplier_id: uuid.UUID) -> Supplier:
    supplier = (
        await session.execute(
            select(Supplier).where(Supplier.id == supplier_id, Supplier.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if supplier is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Supplier not found.")
    return supplier


async def create_supplier(
    session: AsyncSession, *, actor: User, name: str, **fields: object
) -> Supplier:
    clean = name.strip()
    if not clean:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Supplier name is required.")
    supplier = Supplier(name=clean, created_by=actor.id, updated_by=actor.id)
    for key, value in fields.items():
        if key in _EDITABLE and key != "name":
            setattr(supplier, key, value)
    session.add(supplier)
    await session.flush()
    await session.refresh(supplier)
    return supplier


async def update_supplier(
    session: AsyncSession, *, actor: User, supplier: Supplier, changes: dict[str, object]
) -> Supplier:
    """Apply only the provided fields (PATCH semantics). Blank name is rejected."""
    if "name" in changes:
        name = str(changes["name"] or "").strip()
        if not name:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Supplier name is required.")
        supplier.name = name
    for key, value in changes.items():
        if key in _EDITABLE and key != "name":
            setattr(supplier, key, value)
    supplier.updated_by = actor.id
    await session.flush()
    await session.refresh(supplier)
    return supplier


# --------------------------- paying a distributor ---------------------------
#
# ONE PAYMENT IS ONE CASH MOVEMENT AND ONE LEDGER ROW, OR IT IS NOTHING.
#
# The defect this closes (20261225000400): post_supplier_payment wrote the ledger row and nothing
# else, so a cash payment to a distributor left the drawer's expected cash untouched. The shift then
# closed short by exactly the payment and the shortfall was frozen against the cashier - a person
# accused of taking money they handed to a supplier's rep. There is no reporting fix for that: the
# number the drawer is compared against has to include the money that left it.
#
# Both rows are written in the caller's transaction, so a refusal anywhere (no drawer open, the
# drawer does not hold that much) leaves neither behind. The database holds the same rule from the
# other side: chk_cash_movement_supplier_link refuses a supplier_payment movement with no ledger
# row and a ledger-linked movement with any other reason, and uq_cash_movements_supplier_entry
# refuses two movements for one payment.

PAYMENT_METHODS = ("cash", "bank", "cheque")


async def pay_supplier(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: Decimal,
    method: str,
    note: str = "",
    reference: str = "",
    till_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> dict[str, object]:
    """Record money paid to a distributor, and take it out of the drawer when it was cash.

    The order is drawer first, ledger second, movement third, and it is deliberate: the drawer is
    the only thing here that can refuse for a reason the operator can fix (no shift open, not
    enough cash), so asking it before writing anything means the refusal arrives with nothing to
    undo. A bank transfer or a cheque touches no drawer and is the ledger row alone.
    """
    from sqlalchemy import text

    from pharmaos_api.services import cashier_service, pilot_import

    if method not in PAYMENT_METHODS:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="A supplier payment is cash, bank or cheque."
        )
    value = Decimal(str(amount))
    if value <= 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Amount must be positive.")

    # A PAYMENT IS MONEY OUT, SO A RETRY MUST LAND ON THE ROW THE FIRST ATTEMPT WROTE. The client
    # has sent an Idempotency-Key on every mutating request since e0e1f568 and this endpoint threw
    # it away: two POSTs made two payments, the payable fell twice and a cash payment took the notes
    # out of the drawer twice. The key is read at the router (idempotency.normalize_key, the same
    # path the expense, collection and drawer routes use) and answered here, because this is where
    # the row and the drawer movement are written in one transaction. THE REPLAY IS A RAW QUERY ON
    # PURPOSE. supplier_ledger_entries has no mapped class - the ledger is written in SQL by this
    # module and pilot_import - so idempotency.replay, which takes a model, cannot answer for it.
    # The rule it enforces is the same one: the same key returns the row it already produced, a
    # different request under that key is a conflict, and the unique index (20261227000400) makes a
    # concurrent second attempt impossible rather than unlikely.
    idem_fingerprint: str | None = None
    if idempotency_key is not None:
        idem_fingerprint = idempotency.fingerprint(
            {
                "branch_id": str(branch_id),
                "supplier_id": str(supplier_id),
                "amount": str(value),
                "method": method,
                "note": note,
                "reference": reference,
            }
        )
        await idempotency.lock(session, branch_id=branch_id, actor_id=actor.id, key=idempotency_key)
        prior = (
            await session.execute(
                text(
                    "SELECT e.id, e.idempotency_fingerprint, m.id AS movement_id,"
                    " m.cash_session_id"
                    " FROM supplier_ledger_entries e"
                    " LEFT JOIN cash_movements m ON m.supplier_ledger_entry_id = e.id"
                    "  AND NOT m.is_deleted"
                    " WHERE e.branch_id = :b AND e.created_by = :u"
                    "  AND e.idempotency_key = :k AND NOT e.is_deleted"
                    " LIMIT 1"
                ).bindparams(b=branch_id, u=actor.id, k=idempotency_key)
            )
        ).first()
        if prior is not None:
            if prior.idempotency_fingerprint != idem_fingerprint:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED,
                    409,
                    message=(
                        "This retry key was used for a different payment. Start a new payment "
                        "rather than retrying this one."
                    ),
                )
            balance = (
                await session.execute(
                    text(
                        "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                        " WHERE supplier_id = :s AND NOT is_deleted"
                    ).bindparams(s=supplier_id)
                )
            ).scalar_one()
            return {
                "supplier_id": str(supplier_id),
                "balance": str(balance),
                "ledger_entry_id": str(prior.id),
                "cash_session_id": str(prior.cash_session_id) if prior.cash_session_id else None,
                "movement_id": str(prior.movement_id) if prior.movement_id else None,
            }

    # A CHEQUE IS NOT MONEY YET (20261229001500). It is recorded here and nowhere in the ledger: the
    # payable stays exactly where it was, the statement carries it as a cheque under collection, and
    # the money only moves on the day clear_cheque runs. The old path wrote a supplier_payment row
    # the moment the paper changed hands, so a post-dated cheque settled a debt nobody had paid.
    if method == "cheque":
        return await _record_cheque(
            session,
            actor=actor,
            branch_id=branch_id,
            supplier_id=supplier_id,
            amount=value,
            cheque_number=reference,
            note=note,
            idempotency_key=idempotency_key,
            idempotency_fingerprint=idem_fingerprint,
        )

    drawer = None
    if method == "cash":
        drawer = await cashier_service.drawer_for_supplier_payment(
            session, branch_id=branch_id, cashier_id=actor.id, till_id=till_id
        )

    entry_id = await pilot_import.post_supplier_payment(
        session,
        actor=actor,
        branch_id=branch_id,
        supplier_id=supplier_id,
        amount=value,
        method=method,
        note=note,
        reference=reference,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=idem_fingerprint,
    )

    # WHICH ORDER THIS MONEY SETTLES IS RECORDED HERE, NOT GUESSED LATER (20261230005000). The
    # payable is chain-wide - one account with the distributor - but a per-order "settled" figure
    # has to come from somewhere a person can point at, and the rule that produced it before was
    # "oldest debt first, in any branch". That let a payment taken in branch A settle branch B's
    # older invoice and leave A's own order reading unpaid. The pass below never leaves the branch
    # that paid.
    await allocate_payment_to_orders(
        session,
        actor=actor,
        branch_id=branch_id,
        supplier_id=supplier_id,
        payment_entry_id=entry_id,
        amount=value,
    )

    movement_id: str | None = None
    if drawer is not None:
        movement = await cashier_service.record_movement(
            session,
            actor=actor,
            cash_session=drawer,
            direction="out",
            amount=value,
            reason_code=cashier_service.SUPPLIER_PAYMENT_REASON,
            note=note.strip() or None,
            supplier_ledger_entry_id=entry_id,
        )
        movement_id = str(movement.id)

    balance = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE supplier_id = :s AND NOT is_deleted"
            ).bindparams(s=supplier_id)
        )
    ).scalar_one()
    return {
        "supplier_id": str(supplier_id),
        "balance": str(balance),
        "ledger_entry_id": str(entry_id),
        "cash_session_id": str(drawer.id) if drawer is not None else None,
        "movement_id": movement_id,
    }


async def allocate_payment_to_orders(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    payment_entry_id: uuid.UUID,
    amount: Decimal,
) -> list[dict[str, object]]:
    """Record which of THIS BRANCH's orders a payment settles, oldest debt first.

    THE BRANCH IS THE RULE AND THE ORDERING IS ONLY A TIE-BREAK. The supplier account stays
    chain-wide - an Egyptian chain buys from one distributor and receives into branches - so the
    balance is the ledger's sum across the chain and this table does not change it. What changes is
    the per-order figure: before this, `attach_settlement` pooled every payment of the supplier and
    applied it oldest-first with no branch predicate, so money taken in branch A could settle branch
    B's older invoice while A's own order still read unpaid. Nobody chose that; an ordering rule
    did.

    WHAT IS NOT ALLOCATED: an opening balance carries no order, and a payment larger than everything
    this branch owes stays unallocated as a credit on the account - which is what it is. Nothing
    here crosses a branch; a cross-branch settlement would have to be named by the person taking the
    money, and there is no such request in the product yet.
    """
    from sqlalchemy import text

    items = (
        await session.execute(
            text(
                "SELECT e.purchase_order_id, e.amount - COALESCE(a.allocated, 0) AS outstanding"
                " FROM supplier_ledger_entries e"
                " JOIN purchase_orders po ON po.id = e.purchase_order_id AND po.branch_id = :b"
                " LEFT JOIN ("
                "   SELECT purchase_order_id, SUM(amount) AS allocated"
                "   FROM supplier_payment_allocations"
                "   WHERE NOT is_deleted GROUP BY purchase_order_id"
                " ) a ON a.purchase_order_id = e.purchase_order_id"
                " WHERE e.supplier_id = :s AND e.entry_type = 'purchase_invoice'"
                "   AND NOT e.is_deleted"
                " ORDER BY po.order_date NULLS FIRST, e.created_at, e.id"
            ).bindparams(b=branch_id, s=supplier_id)
        )
    ).all()

    remaining = Decimal(str(amount))
    written: list[dict[str, object]] = []
    for po_id, outstanding in items:
        if remaining <= 0:
            break
        owed = Decimal(str(outstanding))
        if owed <= 0:
            continue
        take = min(remaining, owed)
        await session.execute(
            text(
                "INSERT INTO supplier_payment_allocations"
                " (branch_id, settling_branch_id, payment_entry_id, purchase_order_id, amount,"
                "  created_by)"
                " VALUES (:b, :b, :p, :o, :a, :u)"
            ).bindparams(
                b=branch_id,
                p=payment_entry_id,
                o=po_id,
                a=take,
                u=getattr(actor, "id", None),
            )
        )
        written.append({"purchase_order_id": str(po_id), "amount": str(take)})
        remaining -= take
    return written


async def reverse_payment(
    session: AsyncSession,
    *,
    actor: User,
    supplier_id: uuid.UUID,
    entry_id: uuid.UUID,
    reason: str,
) -> dict[str, object]:
    """Undo a supplier payment with a movement of its own, and put the cash back in the drawer.

    NEVER A DELETE. `supplier_ledger_entries` is append-only, so the correction is a POSITIVE entry
    of type `supplier_payment_reversal` that names the payment it undoes (20261230006000), and the
    original row is left exactly as it was. The unique index on `reverses_entry_id` is what makes a
    second reversal a database error rather than a second correction.

    ONE WRITER FOR ONE FACT. The cheque bounce path (`bounce_cheque`) calls this function rather
    than writing the row itself: before, a reversal was a pointer-less row that only a cheque could
    explain, and a cash reversal written beside it would have made one entry type mean two things.
    The cheque keeps its own link (`supplier_cheques.bounce_entry_id`) to the row this returns.

    THE DRAWER HALF IS CONDITIONAL, AND THE CONDITION IS A FACT ABOUT THE ORIGINAL. A cash payment
    took money out of a drawer; reversing it has to put the same money back, or the payable returns
    while the till stays short by the amount. A bank or cheque payment touched no drawer, so its
    reversal must not grow one. The rule is read from the original's own movement rather than
    assumed from the method, because a cheque that cleared wrote a payment with no movement.
    """
    from sqlalchemy import text

    from pharmaos_api.services import cashier_service
    from pharmaos_api.timeutil import pharmacy_today

    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "A reversal needs a reason. It is what the next person reads when a distributor's "
                "balance moved without a sale behind it."
            ),
        )

    payment = (
        (
            await session.execute(
                text(
                    "SELECT id, branch_id, supplier_id, entry_type, amount, method"
                    " FROM supplier_ledger_entries"
                    " WHERE id = :i AND NOT is_deleted"
                    " FOR UPDATE"
                ).bindparams(i=entry_id)
            )
        )
        .mappings()
        .one_or_none()
    )
    if payment is None or str(payment["supplier_id"]) != str(supplier_id):
        # The supplier in the path and the row's own supplier have to agree: a reversal addressed to
        # the wrong supplier would move another distributor's balance.
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    if payment["entry_type"] != "supplier_payment":
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "Only a supplier payment can be reversed. A purchase invoice is corrected by a "
                "purchase return, and a reversal of a reversal is a new payment."
            ),
        )
    already = (
        await session.execute(
            text(
                "SELECT 1 FROM supplier_ledger_entries"
                " WHERE reverses_entry_id = :i AND NOT is_deleted"
            ).bindparams(i=entry_id)
        )
    ).scalar_one_or_none()
    if already is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "This payment has already been reversed. Record a new payment if the money went "
                "out again."
            ),
        )

    had_movement = (
        await session.execute(
            text(
                "SELECT 1 FROM cash_movements"
                " WHERE supplier_ledger_entry_id = :i AND NOT is_deleted"
            ).bindparams(i=entry_id)
        )
    ).scalar_one_or_none() is not None

    drawer = None
    if had_movement:
        drawer = await cashier_service.drawer_for_supplier_payment(
            session,
            branch_id=payment["branch_id"],
            cashier_id=actor.id,
            till_id=None,
        )

    amount = -Decimal(payment["amount"])
    reversal_id = (
        await session.execute(
            text(
                "INSERT INTO supplier_ledger_entries"
                " (branch_id, supplier_id, entry_type, amount, method, note, reverses_entry_id,"
                "  reversal_reason, business_day, created_by)"
                " VALUES (:b, :s, 'supplier_payment_reversal', :a, :m, :note, :r, :reason, :d, :u)"
                " RETURNING id"
            ).bindparams(
                b=payment["branch_id"],
                s=payment["supplier_id"],
                a=amount,
                m=payment["method"],
                # The ledger's human line and the structured reason are written from the same value,
                # as they are on the customer side: one fact in two places, asserted by the tests
                # rather than assumed to stay equal.
                note=clean_reason[:200],
                r=entry_id,
                reason=clean_reason[:200],
                d=pharmacy_today(),
                u=getattr(actor, "id", None),
            )
        )
    ).scalar_one()

    movement_id: str | None = None
    if drawer is not None:
        movement = await cashier_service.record_movement(
            session,
            actor=actor,
            cash_session=drawer,
            direction="in",
            amount=amount,
            reason_code=cashier_service.SUPPLIER_REVERSAL_REASON,
            note=clean_reason[:300],
            supplier_ledger_entry_id=reversal_id,
        )
        movement_id = str(movement.id)

    return {
        "supplier_id": str(supplier_id),
        "balance": str(await _balance_of(session, supplier_id)),
        "reversed_entry_id": str(entry_id),
        "reversal_entry_id": str(reversal_id),
        "movement_id": movement_id,
    }


async def cash_payments_without_a_drawer(
    session: AsyncSession, *, branch_id: uuid.UUID, limit: int = 50
) -> dict[str, object]:
    """Cash paid to distributors BEFORE this fix, which no drawer ever saw. Named, not corrected.

    HISTORY IS NOT MIGRATED, AND THE REASON IS THAT THE MISSING HALF CANNOT BE DERIVED. A
    cash_movements row must name the session that held the cash, and nothing on the old row says
    which one it was: supplier_ledger_entries carries a business_day and a created_at, and a branch
    can have several sessions in one day. Worse, the session that would receive it is CLOSED, and a
    close is a record - record_movement refuses a closed drawer, expected_cash and discrepancy are
    frozen on the row, and the financial guard refuses to edit it. A backfill would therefore have
    to invent a session or rewrite a frozen one, which is the same thing as inventing history.

    What is left is the honest figure: how much cash was paid to distributors that never appeared in
    a drawer, with the rows behind it. The owner can see the size of the hole and decide what to do
    about the shifts it touched - that decision is theirs, and it is about money already counted.
    """
    from sqlalchemy import text

    base = (
        " WHERE e.branch_id = :b AND NOT e.is_deleted"
        "   AND e.entry_type = 'supplier_payment' AND e.method = 'cash'"
        "   AND NOT EXISTS (SELECT 1 FROM cash_movements m"
        "                    WHERE m.supplier_ledger_entry_id = e.id)"
    )
    params = {"b": branch_id}
    totals = (
        await session.execute(text(f"""
                SELECT COUNT(*), COALESCE(-SUM(e.amount), 0), MIN(e.business_day),
                       MAX(e.business_day)
                FROM supplier_ledger_entries e
                {base}
                """).bindparams(**params))  # noqa: S608 (fragments are constant; values are bound)
    ).one()
    rows = (await session.execute(text(f"""
                SELECT e.id, e.supplier_id, s.name, e.amount, e.business_day, e.reference
                FROM supplier_ledger_entries e
                JOIN suppliers s ON s.id = e.supplier_id
                {base}
                ORDER BY e.created_at DESC, e.id DESC
                LIMIT :n
                """).bindparams(n=limit, **params))).all()  # noqa: S608 (fragments are constant)
    return {
        "count": int(totals[0]),
        # THE MODE IS NAMED BECAUSE THE DEFAULT IS HALF-EVEN, which docs/money-rounding.md
        # forbids by name and which charges 5.02 where a receipt expects 5.03. This figure is
        # money the pharmacy paid out of a drawer with no movement behind it - the number the
        # owner reads to size the hole - so it rounds half-up like every other money amount.
        # The sum of stored piastre amounts is exact, which makes the mode a statement rather
        # than a decision; an inherited default is the thing nobody can audit later.
        "total": str(Decimal(str(totals[1])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "first_day": totals[2].isoformat() if totals[2] is not None else None,
        "last_day": totals[3].isoformat() if totals[3] is not None else None,
        "rows": [
            {
                "ledger_entry_id": str(r[0]),
                "supplier_id": str(r[1]),
                "supplier_name": r[2],
                "amount": str(abs(Decimal(str(r[3])))),
                "business_day": r[4].isoformat(),
                "reference": r[5],
            }
            for r in rows
        ],
    }


async def statement(
    session: AsyncSession,
    *,
    supplier_id: uuid.UUID,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
) -> dict[str, object]:
    """Everything the pharmacy owes this distributor, line by line, with a running balance.

    5.10's first half. Until now the API answered one number - the sum of every entry - and a
    payment count (`routers/purchases.py:367-398`), so a distributor's statement could only be
    compared by its total. Since 20261229001100 and 20261229001200 each row also carries the
    distributor's own invoice number, its date and the agreed due date, which is what makes a line
    by line comparison possible at all.

    THE RUNNING BALANCE IS THE LEDGER'S, IN DATE ORDER. A payable adds, a payment subtracts, and the
    balance after each row is what the owner reads down the page. Entries are ordered by business
    day and then by creation, so two entries on one day keep the order they were written in rather
    than an order the report invented.
    """
    from sqlalchemy import text

    rows = (await session.execute(text("""
                SELECT id, business_day, entry_type, amount, method, note, reference,
                       purchase_order_id, supplier_invoice_number, supplier_invoice_date, due_date
                FROM supplier_ledger_entries
                WHERE supplier_id = :s AND NOT is_deleted
                  AND (CAST(:f AS date) IS NULL OR business_day >= CAST(:f AS date))
                  AND (CAST(:t AS date) IS NULL OR business_day <= CAST(:t AS date))
                ORDER BY business_day, created_at, id
                """).bindparams(s=supplier_id, f=date_from, t=date_to))).all()

    running = Decimal("0")
    lines: list[dict[str, object]] = []
    for row in rows:
        running += Decimal(str(row.amount))
        lines.append(
            {
                "id": str(row.id),
                "business_day": row.business_day.isoformat(),
                "entry_type": row.entry_type,
                "amount": str(row.amount),
                "balance": str(running),
                "method": row.method,
                "note": row.note,
                "reference": row.reference,
                "purchase_order_id": str(row.purchase_order_id) if row.purchase_order_id else None,
                # The distributor's own paper, when the delivery named it (20261229001100/1200).
                "supplier_invoice_number": row.supplier_invoice_number,
                "supplier_invoice_date": (
                    row.supplier_invoice_date.isoformat() if row.supplier_invoice_date else None
                ),
                "due_date": row.due_date.isoformat() if row.due_date else None,
            }
        )

    # AGEING, ON THE OPEN BALANCE (5.10's second half). Payments are applied to the OLDEST open
    # payable first - the convention `purchase_service.outstanding_orders` already states out loud -
    # and what is left is bucketed by the due date 20261229001200 records at issue. An entry with no
    # due date is its own bucket, `no_due_date`, rather than being guessed into one: it means the
    # terms were never recorded, which is a fact the owner should see.
    from pharmaos_api.timeutil import pharmacy_today

    today = pharmacy_today()
    # A pair, not a two-cell list: `list[object]` made every read of it an `object`, which is what
    # the ignores below were papering over. Payments hit the oldest payable first, so the list is
    # walked in order and a partly-paid payable is replaced in place rather than mutated.
    open_payables: list[tuple[dt.date | None, Decimal]] = []
    for row in rows:
        amount = Decimal(str(row.amount))
        if amount > 0:
            open_payables.append((row.due_date, amount))
            continue
        paying = -amount
        while paying > 0 and open_payables:
            due, remaining = open_payables[0]
            take = min(paying, remaining)
            remaining -= take
            paying -= take
            if remaining == 0:
                open_payables.pop(0)
            else:
                open_payables[0] = (due, remaining)

    buckets = {
        "not_due": Decimal("0"),
        "1_30": Decimal("0"),
        "31_60": Decimal("0"),
        "61_90": Decimal("0"),
        "over_90": Decimal("0"),
        "no_due_date": Decimal("0"),
    }
    for due, remaining in open_payables:
        if due is None:
            buckets["no_due_date"] += remaining
            continue
        days = (today - due).days
        if days <= 0:
            buckets["not_due"] += remaining
        elif days <= 30:
            buckets["1_30"] += remaining
        elif days <= 60:
            buckets["31_60"] += remaining
        elif days <= 90:
            buckets["61_90"] += remaining
        else:
            buckets["over_90"] += remaining

    # BOTH NUMBERS, FROM THEIR OWN SOURCES (20261229001500). The balance is the ledger's sum and the
    # cheques are the cheque table's; the third figure is computed here and stored nowhere, so it
    # cannot drift from the two it is made of. A cheque that has been out for a month moves neither
    # of the first two - it sits in this list, as itself.
    under_collection = await cheques_under_collection(session, supplier_id=supplier_id)

    return {
        "supplier_id": str(supplier_id),
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "ageing": {k: str(v) for k, v in buckets.items()},
        "cheques_under_collection": under_collection["cheques"],
        "cheques_under_collection_total": under_collection["cheques_under_collection_total"],
        "balance_once_cheques_clear": under_collection["balance_once_cleared"],
        "balance_basis": (
            "the ledger's sum; a cheque under collection is not money and does not move it"
        ),
        "ageing_basis": "payments applied to the oldest open payable first; buckets by due date",
        "lines": lines,
        # The last running balance IS the balance: one figure computed once, not a second sum that
        # could disagree with the column the owner just read.
        "balance": str(running),
        "entry_count": len(lines),
    }


# --------------------------------------------------------------------------------------------------
# CHEQUES UNDER COLLECTION (Part 5, row 5.10, third part; migration 20261229001500)
# --------------------------------------------------------------------------------------------------
#
# The state lives in supplier_cheques and the money lives in supplier_ledger_entries. A cheque in
# hand writes no ledger row at all, so the payable is the ledger's sum and nothing else; clearing
# writes the payment row and links it; a bounce before clearing writes nothing (nothing was taken
# off), and a bounce after clearing writes a reversing row and keeps both.

CHEQUE_UNDER_COLLECTION = "under_collection"
CHEQUE_CLEARED = "cleared"
CHEQUE_BOUNCED = "bounced"


async def _balance_of(session: AsyncSession, supplier_id: uuid.UUID) -> Decimal:
    """The supplier's balance, as the ledger computes it - one sum, no second source.

    Decimal(str(...)) rather than the driver's value straight through: the sum arrives untyped, and
    returning it unchanged is the no-any-return the typing ratchet named here.
    """
    from sqlalchemy import text

    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM supplier_ledger_entries"
                " WHERE supplier_id = :s AND NOT is_deleted"
            ).bindparams(s=supplier_id)
        )
    ).scalar_one()
    return Decimal(str(total))


async def _record_cheque(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: Decimal,
    cheque_number: str,
    note: str,
    idempotency_key: str | None,
    idempotency_fingerprint: str | None,
) -> dict[str, object]:
    """Record a cheque the pharmacy holds. The payable does not move."""
    from sqlalchemy import text

    number = (cheque_number or "").strip()
    if not number:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="A cheque payment needs the cheque's own number: send it as the reference.",
        )

    if idempotency_key is not None:
        prior = (
            await session.execute(
                text(
                    "SELECT id, status, idempotency_fingerprint FROM supplier_cheques"
                    " WHERE branch_id = :b AND created_by = :u AND idempotency_key = :k LIMIT 1"
                ).bindparams(b=branch_id, u=actor.id, k=idempotency_key)
            )
        ).first()
        if prior is not None:
            if prior.idempotency_fingerprint != idempotency_fingerprint:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED,
                    409,
                    message=(
                        "This retry key was used for a different cheque. Start a new one rather "
                        "than retrying this."
                    ),
                )
            return {
                "supplier_id": str(supplier_id),
                "balance": str(await _balance_of(session, supplier_id)),
                "cheque_id": str(prior.id),
                "cheque_status": prior.status,
                "ledger_entry_id": None,
                "cash_session_id": None,
                "movement_id": None,
            }

    # The paper is the key: two rows for one cheque would be counted twice, once now and once when
    # it clears. uq_supplier_cheques_number holds the same rule from the other side.
    already = (
        await session.execute(
            text(
                "SELECT id FROM supplier_cheques"
                " WHERE branch_id = :b AND supplier_id = :s AND cheque_number = :n"
            ).bindparams(b=branch_id, s=supplier_id, n=number)
        )
    ).first()
    if already is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="This cheque is already on the supplier's record, and one cheque is one row.",
        )

    row = (
        await session.execute(
            text(
                "INSERT INTO supplier_cheques"
                " (branch_id, supplier_id, cheque_number, amount, note, idempotency_key,"
                "  idempotency_fingerprint, created_by, updated_by)"
                " VALUES (:b, :s, :n, :a, :note, :k, :f, :u, :u)"
                " RETURNING id, status"
            ).bindparams(
                b=branch_id,
                s=supplier_id,
                n=number,
                a=amount,
                note=note.strip() or None,
                k=idempotency_key,
                f=idempotency_fingerprint,
                u=actor.id,
            )
        )
    ).one()
    return {
        "supplier_id": str(supplier_id),
        # The figure the owner reads is the SAME sum it was before the cheque arrived, and it is
        # reported as such: a cheque that moved the balance would be the defect this row removes.
        "balance": str(await _balance_of(session, supplier_id)),
        "cheque_id": str(row.id),
        "cheque_status": row.status,
        "ledger_entry_id": None,
        "cash_session_id": None,
        "movement_id": None,
    }


class _ChequeRow(NamedTuple):
    """The six fields the two transitions read, named rather than reached for on a Row.

    A bare `object` return made every `row.amount` an attribute on an object, which is what the
    typing ratchet named on this row's first run. The fields are listed once, here.
    """

    id: uuid.UUID
    branch_id: uuid.UUID
    supplier_id: uuid.UUID
    cheque_number: str
    amount: Decimal
    status: str
    #: The payment row this cheque wrote when it cleared, NULL until then. The bounce needs it:
    #: the reversal names the payment it undoes, and that pointer is the whole difference between a
    #: reversal a reader can follow and one that only the cheque can explain (20261230006000).
    ledger_entry_id: uuid.UUID | None


async def _cheque_for_update(session: AsyncSession, cheque_id: uuid.UUID) -> _ChequeRow:
    from sqlalchemy import text

    row = (
        await session.execute(
            text(
                "SELECT id, branch_id, supplier_id, cheque_number, amount, status, ledger_entry_id"
                " FROM supplier_cheques WHERE id = :c FOR UPDATE"
            ).bindparams(c=cheque_id)
        )
    ).first()
    if row is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, message="No such cheque on this branch.")
    return _ChequeRow(
        id=row.id,
        branch_id=row.branch_id,
        supplier_id=row.supplier_id,
        cheque_number=row.cheque_number,
        amount=row.amount,
        status=row.status,
        ledger_entry_id=row.ledger_entry_id,
    )


async def clear_cheque(
    session: AsyncSession, *, actor: User, cheque_id: uuid.UUID
) -> dict[str, object]:
    """The bank paid it: the payment row is written now, and the payable falls now.

    The date on the ledger row is the day it cleared, which is what the statement should show, and
    the cheque keeps the link to it for ever: one cleared cheque, exactly one payment row.
    """
    from sqlalchemy import text

    from pharmaos_api.services import pilot_import

    row = await _cheque_for_update(session, cheque_id)
    if row.status == CHEQUE_CLEARED:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 409, message="This cheque has already cleared.")
    if row.status == CHEQUE_BOUNCED:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="This cheque came back unpaid; there is nothing to clear.",
        )

    entry_id = await pilot_import.post_supplier_payment(
        session,
        actor=actor,
        branch_id=row.branch_id,
        supplier_id=row.supplier_id,
        amount=Decimal(str(row.amount)),
        method="cheque",
        note=f"cheque {row.cheque_number} cleared",
        reference=row.cheque_number,
    )
    await session.execute(
        text(
            "UPDATE supplier_cheques"
            " SET status = :cleared, ledger_entry_id = :e, cleared_at = NOW(), cleared_by = :u,"
            "     updated_by = :u"
            " WHERE id = :c"
        ).bindparams(cleared=CHEQUE_CLEARED, e=entry_id, u=actor.id, c=cheque_id)
    )
    return {
        "cheque_id": str(cheque_id),
        "status": CHEQUE_CLEARED,
        "ledger_entry_id": str(entry_id),
        "balance": str(await _balance_of(session, row.supplier_id)),
    }


async def bounce_cheque(
    session: AsyncSession, *, actor: User, cheque_id: uuid.UUID, reason: str
) -> dict[str, object]:
    """The bank sent it back. A correction is a second row, never an erasure.

    Uncollected: nothing was ever taken off the payable, so nothing is put back, and the cheque
    leaves the under-collection list with a time and a reason on it. Cleared: the payment that
    clearing wrote stays on the record and a reversing row of its own kind is written beside it, so
    the statement says the money left and came back rather than pretending it never left.
    """
    from sqlalchemy import text

    row = await _cheque_for_update(session, cheque_id)
    if row.status == CHEQUE_BOUNCED:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 409, message="This cheque is already marked bounced."
        )

    bounce_entry_id: uuid.UUID | None = None
    if row.status == CHEQUE_CLEARED:
        # ONE WRITER FOR ONE FACT (20261230006000). This used to INSERT the reversal itself, with
        # no pointer to the payment it undid and no reason of its own: the only account of which
        # payment came back lived on this cheque row. The reversal writer now records both, and the
        # cheque keeps its own link to the row it returns.
        # A CLEARED CHEQUE ALWAYS NAMES ITS PAYMENT. `ledger_entry_id` is nullable on the row
        # because a cheque that never cleared has no payment to name, and the branch above is
        # exactly the cleared case - so a NULL here is a broken cheque, not a reversal without a
        # subject, and saying so is better than handing it to the writer for the trigger to refuse.
        if row.ledger_entry_id is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message="This cheque is marked cleared but names no payment to reverse.",
            )
        reversed_ = await reverse_payment(
            session,
            actor=actor,
            supplier_id=row.supplier_id,
            entry_id=row.ledger_entry_id,
            reason=(reason or "").strip()[:200] or f"cheque {row.cheque_number} came back unpaid",
        )
        bounce_entry_id = uuid.UUID(str(reversed_["reversal_entry_id"]))

    await session.execute(
        text(
            "UPDATE supplier_cheques"
            " SET status = :bounced, bounce_entry_id = :rev, bounced_at = NOW(), bounced_by = :u,"
            "     bounce_reason = :r, updated_by = :u"
            " WHERE id = :c"
        ).bindparams(
            bounced=CHEQUE_BOUNCED,
            rev=bounce_entry_id,
            u=actor.id,
            r=(reason or "").strip()[:200] or None,
            c=cheque_id,
        )
    )
    return {
        "cheque_id": str(cheque_id),
        "status": CHEQUE_BOUNCED,
        "reversal_entry_id": str(bounce_entry_id) if bounce_entry_id else None,
        "balance": str(await _balance_of(session, row.supplier_id)),
    }


async def cheques_under_collection(
    session: AsyncSession, *, supplier_id: uuid.UUID
) -> dict[str, object]:
    """The cheques this supplier's money is still waiting on, and what the balance becomes.

    Read by the statement, which shows the ledger's balance, this list, and the figure that follows
    from both. The list is a query over the cheque table and the balance is the ledger's sum, so
    neither is derived from the other; the third number is the only computed one and it is not
    stored anywhere, which is why it cannot drift.
    """
    from sqlalchemy import text

    rows = (
        await session.execute(
            text(
                "SELECT id, cheque_number, bank_name, due_date, amount, note, created_at"
                " FROM supplier_cheques"
                " WHERE supplier_id = :s AND status = 'under_collection'"
                # created_at is a timestamp and two rows can share one; id is the tiebreak that
                # makes the order total (test_order_totality named this line).
                " ORDER BY due_date NULLS LAST, created_at, id"
            ).bindparams(s=supplier_id)
        )
    ).all()
    total = sum((Decimal(str(row.amount)) for row in rows), Decimal("0"))
    balance = await _balance_of(session, supplier_id)
    return {
        "cheques": [
            {
                "cheque_id": str(row.id),
                "cheque_number": row.cheque_number,
                "bank_name": row.bank_name,
                "due_date": row.due_date.isoformat() if row.due_date else None,
                "amount": str(row.amount),
                "note": row.note,
                "recorded_at": row.created_at.isoformat(),
            }
            for row in rows
        ],
        "cheques_under_collection_total": str(total),
        "balance": str(balance),
        "balance_once_cleared": str(balance - total),
    }
