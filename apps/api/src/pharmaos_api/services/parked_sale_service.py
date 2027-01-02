"""Park / hold a sale (WAVE 2 / B18) — "تعليق البيع".

An interrupted counter is normal: the customer goes back for the rest of the
list, a card does not read, someone asks for a price on something else. The cart
has to wait somewhere that is not the cashier's memory.

Parking books NOTHING. No stock is reserved, no money moves, no invoice exists —
so a parked cart can never make the drawer or the Z report disagree with reality,
and an item sold from the shelf while a cart was parked simply fails at resume
time with the ordinary stock error. The cart is stored exactly as the POS built
it, so resuming is "give me that cart back", not a re-entry.

Lifecycle: parked -> resumed (CLAIMED by a till, optionally linked to the invoice
it became), resumed -> parked (requeued: a claim nobody finished) or
parked -> cancelled (abandoned). Rows are never deleted, and every transition is
audited (parked_sale.parked / .resumed / .requeued / .cancelled).

The claim happens at RESUME, not at sale completion: the POS restores the cart
client-side and only called resume when the sale finished, so two tills could
pull the same cart and ring it twice. A double-sold held cart is a money defect;
an abandoned resume is only an annoyance — hence the claim at resume, the
same-actor idempotent re-resume (a reloaded tab must not lose the cart) and the
requeue that releases a claim nobody finished.
"""

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from typing import cast as t_cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Invoice, MedicationPackaging, ParkedSale, Role, User
from pharmaos_api.services import audit_service, cashier_service, idempotency


def _affected(result: Any) -> int:
    """Rows the UPDATE touched.

    session.execute() is typed as Result[Any], but a DML statement always
    returns a CursorResult — that is where rowcount lives. Same idiom as
    shortage_service, kept local so the four claim paths read plainly."""
    return int(t_cast(CursorResult[Any], result).rowcount or 0)


MAX_LINES = 200
MAX_LABEL = 120

#: Roles that may release a cart another till claimed (the manager tier).
_MANAGER_ROLES = frozenset({"super_admin", "branch_manager"})


def _validated_cart(cart: object) -> tuple[dict[str, object], int]:
    """The cart as the POS built it, or E-PRK-002 (nothing is stored half-checked)."""
    if not isinstance(cart, dict):
        raise ApiError(ErrorCode.PARKED_SALE_EMPTY, 422)
    lines = cart.get("lines")
    if not isinstance(lines, list) or not lines:
        raise ApiError(ErrorCode.PARKED_SALE_EMPTY, 422)
    if len(lines) > MAX_LINES:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="Too many lines to park in one cart."
        )
    for line in lines:
        if not isinstance(line, dict):
            raise ApiError(ErrorCode.PARKED_SALE_EMPTY, 422)
        quantity = line.get("quantity")
        try:
            parsed = Decimal(str(quantity))
        except (InvalidOperation, TypeError, ValueError):
            raise ApiError(
                ErrorCode.PARKED_SALE_EMPTY,
                422,
                message="Every parked line needs a quantity.",
            ) from None
        if parsed <= 0:
            raise ApiError(
                ErrorCode.PARKED_SALE_EMPTY,
                422,
                message="Every parked line needs a positive quantity.",
            )
    return cart, len(lines)


async def display_names(session: AsyncSession, ids: set[uuid.UUID | None]) -> dict[str, str]:
    """The names behind the two user ids a parked row carries.

    The row stores WHO parked it and WHO is holding it as ids, and the till cannot turn an id into a
    name: /api/v1/users needs settings.users, which a cashier does not hold. So the fact the screen
    most needs to say out loud - «علقها أحمد» - was not drawable at any width, and a cashier
    standing
    at a held cart had no way to know which colleague to ask. The name is resolved here, where the
    session that may read the users table already exists, and it travels with the row.
    """
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = (await session.execute(select(User.id, User.full_name).where(User.id.in_(wanted)))).all()
    return {str(uid): name for uid, name in rows}


async def current_pricing(
    session: AsyncSession, rows: list[ParkedSale]
) -> dict[str, dict[str, str]]:
    """What each line would cost NOW, keyed by packaging id.

    A parked cart is a snapshot of a cart, not a reservation of a price: the sale prices from the
    catalogue when it is rung. So the number on the panel and the number on the invoice can disagree
    the moment a shelf price moves, and the cashier reads one figure and charges another. The panel
    could not see the current price at all - the cart carries the price it was parked at - so the
    server answers the question the screen cannot: what will this ring up?
    """
    ids: set[str] = set()
    for row in rows:
        lines = (row.cart or {}).get("lines")
        if not isinstance(lines, list):
            continue
        for line in lines:
            if not isinstance(line, dict):
                continue
            pid = line.get("packagingId") or line.get("packaging_id")
            if isinstance(pid, str) and pid:
                ids.add(pid)
    if not ids:
        return {}
    wanted = []
    for pid in ids:
        try:
            wanted.append(uuid.UUID(pid))
        except ValueError:
            continue
    if not wanted:
        return {}
    found = (
        await session.execute(
            select(MedicationPackaging.id, MedicationPackaging.selling_price).where(
                MedicationPackaging.id.in_(wanted)
            )
        )
    ).all()
    return {str(pid): str(price) for pid, price in found}


def _current_total(row: ParkedSale, prices: dict[str, str]) -> str | None:
    """The sum this cart would ring up at today's prices, or None when a line cannot be priced."""
    lines = (row.cart or {}).get("lines")
    if not isinstance(lines, list) or not lines:
        return None
    total = Decimal("0")
    for line in lines:
        if not isinstance(line, dict):
            return None
        pid = line.get("packagingId") or line.get("packaging_id")
        price = prices.get(str(pid)) if pid else None
        if price is None:
            return None
        try:
            total += Decimal(price) * Decimal(str(line.get("quantity") or "0"))
        except (InvalidOperation, TypeError, ValueError):
            return None
    return str(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def parked_json(
    row: ParkedSale,
    names: dict[str, str] | None = None,
    prices: dict[str, str] | None = None,
) -> dict[str, object]:
    names = names or {}
    prices = prices or {}
    lines = (row.cart or {}).get("lines")
    current_lines = [
        {
            "packaging_id": str(line.get("packagingId") or line.get("packaging_id")),
            "unit_price": prices[str(line.get("packagingId") or line.get("packaging_id"))],
        }
        for line in (lines if isinstance(lines, list) else [])
        if isinstance(line, dict)
        and prices.get(str(line.get("packagingId") or line.get("packaging_id"))) is not None
    ]
    return {
        "id": str(row.id),
        "branch_id": str(row.branch_id),
        "status": row.status,
        "label": row.label,
        "customer_id": str(row.customer_id) if row.customer_id else None,
        "cart": row.cart,
        "line_count": row.line_count,
        "expected_total": str(row.expected_total) if row.expected_total is not None else None,
        "currency_code": row.currency_code,
        "parked_at": row.parked_at.isoformat(),
        "resumed_at": row.resumed_at.isoformat() if row.resumed_at else None,
        "resumed_by": str(row.resumed_by) if row.resumed_by else None,
        "cancelled_at": row.cancelled_at.isoformat() if row.cancelled_at else None,
        "resumed_invoice_id": str(row.resumed_invoice_id) if row.resumed_invoice_id else None,
        "created_by": str(row.created_by) if row.created_by else None,
        "created_by_name": names.get(str(row.created_by)) if row.created_by else None,
        "resumed_by_name": names.get(str(row.resumed_by)) if row.resumed_by else None,
        # WHAT IT COSTS TODAY, beside what it cost when it was parked. The panel shows both when
        # they disagree, so the cashier reads the figure the invoice will carry.
        "current_total": _current_total(row, prices),
        "current_lines": current_lines,
    }


async def row_json(session: AsyncSession, row: ParkedSale) -> dict[str, object]:
    """One row, with the two names its ids stand for and today's prices."""
    return parked_json(
        row,
        await display_names(session, {row.created_by, row.resumed_by}),
        await current_pricing(session, [row]),
    )


async def _get(
    session: AsyncSession, *, parked_id: uuid.UUID, branch_id: uuid.UUID | None
) -> ParkedSale:
    conditions = [ParkedSale.id == parked_id, ParkedSale.is_deleted.is_(False)]
    if branch_id is not None:
        conditions.append(ParkedSale.branch_id == branch_id)
    row = (await session.execute(select(ParkedSale).where(*conditions))).scalar_one_or_none()
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Parked sale not found.")
    return row


async def park(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    cart: dict[str, object],
    label: str | None = None,
    customer_id: uuid.UUID | None = None,
    expected_total: Decimal | None = None,
    currency_code: str | None = None,
    idempotency_key: str | None = None,
) -> ParkedSale:
    """Hold a cart. Books nothing — see the module docstring."""
    stored_cart, line_count = _validated_cart(cart)
    clean_label = (label or "").strip() or None
    if clean_label is not None and len(clean_label) > MAX_LABEL:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Label is too long.")
    if expected_total is not None:
        expected_total = Decimal(expected_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if expected_total < 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative total.")
    if currency_code is not None and len(currency_code) != 3:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invalid currency code.")

    # F-05: parking twice by accident used to leave two identical carts on the
    # list. With a key the second call returns the cart the first one stored.
    idem_fingerprint: str | None = None
    if idempotency_key is not None:
        idem_fingerprint = idempotency.fingerprint(
            {
                "branch_id": str(branch_id),
                "cart": stored_cart,
                "label": clean_label,
                "customer_id": str(customer_id) if customer_id else None,
                "expected_total": str(expected_total) if expected_total is not None else None,
                "currency_code": currency_code,
            }
        )
        await idempotency.lock(session, branch_id=branch_id, actor_id=actor.id, key=idempotency_key)
        existing = await idempotency.replay(
            session,
            ParkedSale,
            branch_id=branch_id,
            actor_id=actor.id,
            key=idempotency_key,
            fingerprint_value=idem_fingerprint,
            conflict_message="Idempotency key was already used for a different cart.",
        )
        if existing is not None:
            return t_cast(ParkedSale, existing)

    open_session = await cashier_service.get_open_session(
        session, branch_id=branch_id, cashier_id=actor.id
    )
    row = ParkedSale(
        branch_id=branch_id,
        cash_session_id=open_session.id if open_session is not None else None,
        customer_id=customer_id,
        label=clean_label,
        cart=stored_cart,
        line_count=line_count,
        expected_total=expected_total,
        currency_code=currency_code,
        status="parked",
        parked_at=dt.datetime.now(dt.UTC),
        created_by=actor.id,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=idem_fingerprint,
    )
    session.add(row)
    await session.flush()
    await audit_service.record(
        session,
        AuditAction.PARKED_SALE_CREATED,
        actor=actor,
        branch_id=branch_id,
        entity_type="parked_sale",
        entity_id=row.id,
        metadata={
            "line_count": line_count,
            "label": clean_label,
            "expected_total": str(expected_total) if expected_total is not None else None,
            "customer_id": str(customer_id) if customer_id else None,
        },
    )
    await session.flush()
    await session.refresh(row)
    return row


async def list_parked(
    session: AsyncSession, *, branch_id: uuid.UUID, status: str = "parked", limit: int = 100
) -> list[dict[str, object]]:
    """The branch's parked carts, newest first (default: only the open ones)."""
    conditions = [ParkedSale.branch_id == branch_id, ParkedSale.is_deleted.is_(False)]
    if status != "all":
        conditions.append(ParkedSale.status == status)
    rows = (
        (
            await session.execute(
                select(ParkedSale)
                .where(*conditions)
                .order_by(ParkedSale.parked_at.desc())
                .limit(max(1, min(limit, 200)))
            )
        )
        .scalars()
        .all()
    )
    names = await display_names(
        session, {row.created_by for row in rows} | {row.resumed_by for row in rows}
    )
    prices = await current_pricing(session, rows)
    return [parked_json(row, names, prices) for row in rows]


async def get_parked(
    session: AsyncSession, *, parked_id: uuid.UUID, branch_id: uuid.UUID
) -> dict[str, object]:
    return await row_json(session, await _get(session, parked_id=parked_id, branch_id=branch_id))


async def _is_manager(session: AsyncSession, actor: User) -> bool:
    code = (
        await session.execute(select(Role.code).where(Role.id == actor.role_id))
    ).scalar_one_or_none()
    return code in _MANAGER_ROLES


async def _invoice_for_link(
    session: AsyncSession, *, invoice_id: uuid.UUID, branch_id: uuid.UUID
) -> Invoice:
    invoice = (
        await session.execute(
            select(Invoice).where(
                Invoice.id == invoice_id,
                Invoice.branch_id == branch_id,
                Invoice.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Invoice not found.")
    if invoice.status != "completed":
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Invoice is not completed.")
    return invoice


async def _link_invoice(
    session: AsyncSession,
    *,
    actor: User,
    row: ParkedSale,
    invoice_id: uuid.UUID,
    branch_id: uuid.UUID,
) -> bool:
    """Attach the invoice the cart became, on the row THIS actor claimed (no commit)."""
    linked = await session.execute(
        update(ParkedSale)
        .where(
            ParkedSale.id == row.id,
            ParkedSale.status == "resumed",
            ParkedSale.resumed_by == actor.id,
            ParkedSale.resumed_invoice_id.is_(None),
        )
        .values(resumed_invoice_id=invoice_id, updated_by=actor.id)
        .execution_options(synchronize_session=False)
    )
    if _affected(linked) != 1:
        return False
    # ITS OWN CODE, NOT A SECOND `parked_sale.resumed`. One "resume and link" is two acts -
    # the cart was claimed, then the claim was tied to the invoice it became - and writing
    # both under one code left two rows for one action, told apart only by a `linked` flag,
    # so an operator reading the trail saw a cart resumed twice.
    await audit_service.record(
        session,
        AuditAction.PARKED_SALE_LINKED,
        actor=actor,
        branch_id=branch_id,
        entity_type="parked_sale",
        entity_id=row.id,
        metadata={
            "line_count": row.line_count,
            "invoice_id": str(invoice_id),
        },
    )
    return True


async def resume(
    session: AsyncSession,
    *,
    actor: User,
    parked_id: uuid.UUID,
    branch_id: uuid.UUID,
    invoice_id: uuid.UUID | None = None,
) -> dict[str, object]:
    """CLAIM a parked cart for this counter (optionally linking the invoice it became).

    The claim is the whole point: the POS restores the cart client-side, so two
    tills could otherwise both pull the same cart and ring it. `UPDATE ... WHERE
    status = 'parked'` makes the database the arbiter — exactly one caller wins
    and every other till is refused with E-PRK-001.

    Re-resuming is idempotent for the SAME actor while the cart has not become an
    invoice yet: a reloaded tab, a lost response or a double tap must hand the
    cart back instead of stranding it. That is also the completion path the POS
    uses — it re-sends the resume with `invoice_id` once the sale is rung, and
    the invoice is linked on the row the actor claimed. A cart that is resumed
    by someone else, or already carries an invoice, is 409 for everybody.
    """
    row = await _get(session, parked_id=parked_id, branch_id=branch_id)

    claimed = await session.execute(
        update(ParkedSale)
        .where(
            ParkedSale.id == row.id,
            ParkedSale.status == "parked",
            ParkedSale.is_deleted.is_(False),
        )
        .values(
            status="resumed",
            resumed_at=dt.datetime.now(dt.UTC),
            resumed_by=actor.id,
            updated_by=actor.id,
        )
        .execution_options(synchronize_session=False)
    )
    if _affected(claimed) == 1:
        if invoice_id is not None:
            # Validate before the link: an unknown or unfinished invoice rolls the
            # whole claim back (the cart stays parked, nothing is half-linked).
            await _invoice_for_link(session, invoice_id=invoice_id, branch_id=branch_id)
            await _link_invoice(
                session, actor=actor, row=row, invoice_id=invoice_id, branch_id=branch_id
            )
        await audit_service.record(
            session,
            AuditAction.PARKED_SALE_RESUMED,
            actor=actor,
            branch_id=branch_id,
            entity_type="parked_sale",
            entity_id=row.id,
            metadata={
                "line_count": row.line_count,
                "invoice_id": str(invoice_id) if invoice_id else None,
            },
        )
        await session.flush()
        await session.refresh(row)
        return await row_json(session, row)

    # Rowcount 0: the cart is no longer parked. Only the actor who claimed it,
    # on a cart that has not become an invoice yet, may take it back.
    await session.refresh(row)
    if row.status == "resumed" and row.resumed_by == actor.id and row.resumed_invoice_id is None:
        if invoice_id is not None:
            await _invoice_for_link(session, invoice_id=invoice_id, branch_id=branch_id)
            if not await _link_invoice(
                session, actor=actor, row=row, invoice_id=invoice_id, branch_id=branch_id
            ):
                raise ApiError(ErrorCode.PARKED_SALE_NOT_OPEN, 409)
        await session.flush()
        await session.refresh(row)
        return await row_json(session, row)
    raise ApiError(ErrorCode.PARKED_SALE_NOT_OPEN, 409)


async def requeue(
    session: AsyncSession,
    *,
    actor: User,
    parked_id: uuid.UUID,
    branch_id: uuid.UUID,
    reason: str | None = None,
) -> dict[str, object]:
    """Put a claimed cart back in the queue (resumed -> parked).

    A resume claims the cart; if that till never finishes (the cashier walked
    away, the terminal died, the customer left to fetch the rest of the list),
    the cart must not be stranded. The till that claimed it, or a manager, can
    release it: the status goes back to 'parked' and resumed_at/resumed_by are
    cleared — the lifecycle CHECK constraint requires them empty while parked.
    A cart that already became an invoice is history: refused, not reopened.
    """
    row = await _get(session, parked_id=parked_id, branch_id=branch_id)
    if row.status != "resumed":
        raise ApiError(ErrorCode.PARKED_SALE_NOT_OPEN, 409)
    if row.resumed_invoice_id is not None:
        raise ApiError(ErrorCode.PARKED_SALE_NOT_OPEN, 409)
    if row.resumed_by != actor.id and not await _is_manager(session, actor):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            403,
            message="Only the till that resumed this cart, or a manager, can requeue it.",
        )
    clean_reason = (reason or "").strip() or None
    released = await session.execute(
        update(ParkedSale)
        .where(
            ParkedSale.id == row.id,
            ParkedSale.status == "resumed",
            ParkedSale.resumed_invoice_id.is_(None),
        )
        .values(
            status="parked",
            resumed_at=None,
            resumed_by=None,
            updated_by=actor.id,
        )
        .execution_options(synchronize_session=False)
    )
    if _affected(released) == 0:
        raise ApiError(ErrorCode.PARKED_SALE_NOT_OPEN, 409)
    await audit_service.record(
        session,
        AuditAction.PARKED_SALE_REQUEUED,
        actor=actor,
        branch_id=branch_id,
        entity_type="parked_sale",
        entity_id=row.id,
        metadata={"line_count": row.line_count, "reason": clean_reason},
    )
    await session.flush()
    await session.refresh(row)
    return await row_json(session, row)


async def cancel(
    session: AsyncSession,
    *,
    actor: User,
    parked_id: uuid.UUID,
    branch_id: uuid.UUID,
    reason: str | None = None,
) -> dict[str, object]:
    """Abandon a parked cart (it is history afterwards, never deleted).

    Same conditional UPDATE as resume: a cart can be cancelled exactly once, so
    two terminals cancelling at the same moment cannot both answer 200.
    """
    row = await _get(session, parked_id=parked_id, branch_id=branch_id)
    if row.status != "parked":
        raise ApiError(ErrorCode.PARKED_SALE_NOT_OPEN, 409)
    clean_reason = (reason or "").strip() or None
    cancelled = await session.execute(
        update(ParkedSale)
        .where(ParkedSale.id == row.id, ParkedSale.status == "parked")
        .values(
            status="cancelled",
            cancelled_at=dt.datetime.now(dt.UTC),
            updated_by=actor.id,
        )
        .execution_options(synchronize_session=False)
    )
    if _affected(cancelled) == 0:
        raise ApiError(ErrorCode.PARKED_SALE_NOT_OPEN, 409)
    await audit_service.record(
        session,
        AuditAction.PARKED_SALE_CANCELLED,
        actor=actor,
        branch_id=branch_id,
        entity_type="parked_sale",
        entity_id=row.id,
        metadata={"line_count": row.line_count, "reason": clean_reason},
    )
    await session.flush()
    await session.refresh(row)
    return await row_json(session, row)
