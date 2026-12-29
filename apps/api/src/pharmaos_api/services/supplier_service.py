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

import uuid
from decimal import ROUND_HALF_UP, Decimal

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
