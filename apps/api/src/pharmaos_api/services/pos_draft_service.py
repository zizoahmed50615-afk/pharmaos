"""The POS draft: the cart a till was building, kept where a reload cannot reach it.

What this service is for, in the words of the defect it closes: a cashier with a
patient at the counter refreshed, walked to another screen, closed the tab or
restarted the browser, and the whole cart was gone. The device copy
(``apps/web/src/lib/cart-persistence.ts``) answers the reload; the server row
answers everything else - a different machine, a wiped profile, a cashier who
signs in at the next counter - and it is the copy that wins when the two
disagree.

The four rules this module exists to hold, each one a way the naive version is
wrong:

1. A draft belongs to a TILL and a BRANCH. The cashier is recorded as data. Two
   cashiers across a shift change on one till is the normal case, and a cart
   that vanishes because someone else logged in is the same defect with a
   different trigger.
2. ONE draft per till (``uq_pos_draft_invoice_till``). Parking several carts is
   ``parked_sale_service``; a second live draft on one till is a cart nobody can
   name.
3. It is cleared by exactly three things: the sale completing, an explicit
   discard, or its TTL. Nothing else, and never silently - an expired draft is
   reported as expired, not quietly dropped.
4. A RESTORED DRAFT RE-PRICES. If a price moved or a line went out of stock
   while the cart sat, the restore says so per line. A cart silently restored at
   yesterday's price is a wrong sale with a confident total, and the cashier will
   not catch it because the number looks plausible.

The sale path calls :func:`clear_for_till` inside its own transaction, before it
commits (``services/sales_service.create_sale``): a completed sale that leaves
its draft behind is a cart that can be sold twice.
"""

import datetime as dt
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Medication, MedicationPackaging, PosDraftInvoice, User
from pharmaos_api.services import audit_service, catalog_service, inventory_service

#: A DRAFT DOES NOT SURVIVE THE DAY IT WAS LAST TOUCHED (18 December 2026).
#:
#: This was a sliding twelve hours from the last save, which is a rule with a hole in
#: it: a cart built at 23:00 stays live until 11:00 the next morning and comes back
#: looking like the cart the cashier just built, with yesterday's prices. A pharmacy
#: opens to whatever the night left, so the night's cart must be gone or it must say
#: what it is. Expiry is the END OF THE LOCAL DAY, and the local day is the session
#: timezone - the same clock CURRENT_DATE, the Z-report and the daily invoice sequence
#: already read (db.py forces it to settings.device_timezone). One definition of a day
#: in this product, and a change to it moves all of them together.
END_OF_DAY_SQL = "date_trunc('day', now()) + interval '1 day'"

#: Same ceiling as a parked cart. A counter cart with more than this is not a
#: counter cart, and an unbounded JSONB column is a denial-of-service surface.
MAX_LINES = 200

#: The fields the money and the stock depend on. A line missing one of these is
#: not a line this table can hold: the restore would have nothing to re-price.
#: camelCase because the payload IS the POS's own cart line, the same shape a
#: parked sale stores (apps/web/src/lib/parked-cart.ts), so one mapper serves both
#: and the restore is "give me that cart back" rather than a translation.
_REQUIRED_LINE_FIELDS = ("medicationId", "packagingId", "quantity")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


async def _end_of_local_day(session: AsyncSession) -> dt.datetime:
    """Midnight next, in the pharmacy's own timezone, as the database computes it.

    Deliberately SQL and not Python: the local day belongs to the session timezone, and a
    Python `now().replace(hour=0)` would be the UTC day wearing the word "local". The
    boundary this returns is the one every other local-day semantic in the app uses.
    """
    value = await session.scalar(text(f"SELECT {END_OF_DAY_SQL}"))  # noqa: S608 - a constant
    if not isinstance(value, dt.datetime):
        raise TypeError("END_OF_DAY_SQL must return a timestamp")
    return value


def _decimal(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _validated_lines(cart: object) -> list[dict[str, Any]]:
    """The cart as the POS built it, or a refusal (nothing is stored half-checked).

    The shape is the POS's own ``CartLine``: the server keeps it whole so the
    restore is "give me that cart back" rather than a re-entry. What is checked
    here is only what a later re-price and a later sale will read.
    """
    if not isinstance(cart, dict):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A draft needs a cart.")
    raw_lines = cart.get("lines")
    if not isinstance(raw_lines, list):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="A draft cart needs lines.")
    if len(raw_lines) > MAX_LINES:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=f"A draft holds at most {MAX_LINES} lines.",
        )
    lines: list[dict[str, Any]] = []
    for raw in raw_lines:
        if not isinstance(raw, dict):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED, 422, message="A draft line must be an object."
            )
        for field in _REQUIRED_LINE_FIELDS:
            if not isinstance(raw.get(field), str) or not raw.get(field):
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED,
                    422,
                    message=f"A draft line needs {field}.",
                )
        quantity = _decimal(raw.get("quantity"))
        if quantity is None or quantity <= 0:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message="Every draft line needs a positive quantity.",
            )
        lines.append(dict(raw))
    return lines


def draft_json(row: PosDraftInvoice) -> dict[str, object]:
    """The row as the POS reads it. Timestamps are UTC ISO: the screen formats
    them in the pharmacy's zone (``lib/format.ts``), never here."""
    return {
        "id": str(row.id),
        "branch_id": str(row.branch_id),
        "till_id": str(row.till_id),
        "cashier_id": str(row.cashier_id) if row.cashier_id else None,
        "cashier_name": row.cashier_name,
        "cart": row.cart,
        "line_count": row.line_count,
        "currency_code": row.currency_code,
        "last_modified_at": row.last_modified_at.isoformat(),
        "expires_at": row.expires_at.isoformat(),
    }


async def _live_row(session: AsyncSession, *, till_id: uuid.UUID) -> PosDraftInvoice | None:
    return (
        await session.execute(
            select(PosDraftInvoice).where(
                PosDraftInvoice.till_id == till_id,
                PosDraftInvoice.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()


async def _expire(session: AsyncSession, row: PosDraftInvoice) -> None:
    """The TTL is one of the three ways a draft dies. It is written, not implied:
    a row that vanished because a query filtered it out is a cart that
    disappeared silently, which is the thing this feature exists to stop."""
    row.is_deleted = True
    await audit_service.record(
        session,
        AuditAction.POS_DRAFT_EXPIRED,
        branch_id=row.branch_id,
        entity_type="pos_draft_invoice",
        entity_id=row.id,
        metadata={"till_id": str(row.till_id), "expires_at": row.expires_at.isoformat()},
    )


async def load(
    session: AsyncSession,
    *,
    till_id: uuid.UUID,
    now: dt.datetime | None = None,
) -> tuple[PosDraftInvoice | None, bool]:
    """The till's live draft, or (None, expired).

    ``expired`` is True when a draft was there and its TTL had passed: the screen
    says "the draft expired" rather than showing an empty till as if nothing had
    ever been rung on it.
    """
    moment = now or _now()
    row = await _live_row(session, till_id=till_id)
    if row is None:
        return None, False
    if row.expires_at <= moment:
        await _expire(session, row)
        # FLUSH, NOT COMMIT: this service runs inside a request, and the request owns the
        # transaction (626d922). RequestSession refuses a commit here outright, which is how
        # this fold first announced itself - six draft tests died with CommitOutsideBoundaryError.
        await session.flush()
        return None, True
    return row, False


async def save(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    till_id: uuid.UUID,
    cart: object,
    cashier: User,
    currency_code: str | None = None,
    now: dt.datetime | None = None,
) -> PosDraftInvoice:
    """Upsert this till's draft. One row per till, moved forward on every save."""
    moment = now or _now()
    lines = _validated_lines(cart)
    row = await _live_row(session, till_id=till_id)
    if row is None:
        row = PosDraftInvoice(
            branch_id=branch_id,
            till_id=till_id,
            cashier_id=cashier.id,
            cashier_name=_display_name(cashier),
            cart={"lines": lines},
            line_count=len(lines),
            currency_code=currency_code,
            last_modified_at=moment,
            expires_at=await _end_of_local_day(session),
        )
        session.add(row)
    else:
        # A different branch on the same till is not a draft to carry over: the
        # prices and the stock in it belong to the other branch.
        if row.branch_id != branch_id:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                409,
                message="This till holds a draft from another branch. Discard it first.",
            )
        row.cart = {"lines": lines}
        row.line_count = len(lines)
        row.currency_code = currency_code
        row.cashier_id = cashier.id
        row.cashier_name = _display_name(cashier)
        row.last_modified_at = moment
        row.expires_at = await _end_of_local_day(session)
        row.updated_by = cashier.id
    await session.flush()
    return row


def _display_name(user: User) -> str:
    """What the restore banner calls the cashier. The row keeps this snapshot:
    the banner must still name the person after the account is renamed."""
    name = (getattr(user, "full_name", None) or "").strip()
    return name or user.username


async def discard(
    session: AsyncSession,
    *,
    till_id: uuid.UUID,
    actor: User,
    reason: str | None = None,
) -> bool:
    """An explicit discard - one of the three ways a draft may die. Audited,
    because a cashier throwing away a colleague's cart is worth a record."""
    row = await _live_row(session, till_id=till_id)
    if row is None:
        return False
    row.is_deleted = True
    row.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.POS_DRAFT_DISCARDED,
        actor=actor,
        branch_id=row.branch_id,
        entity_type="pos_draft_invoice",
        entity_id=row.id,
        metadata={
            "till_id": str(row.till_id),
            "line_count": row.line_count,
            "cashier_id": str(row.cashier_id) if row.cashier_id else None,
            "reason": reason,
        },
    )
    await session.flush()
    return True


async def clear_for_till(
    session: AsyncSession,
    *,
    till_id: uuid.UUID | None,
    actor: User | None = None,
) -> int:
    """The sale completed: the draft dies in the SAME transaction.

    Called by ``sales_service.create_sale`` before it commits, with no commit of
    its own - that is the whole point. A completed sale that leaves its draft
    behind is a cart that can be sold twice, and the second sale is the one
    nobody notices until the stock is short.
    """
    if till_id is None:
        return 0
    row = await _live_row(session, till_id=till_id)
    if row is None:
        return 0
    row.is_deleted = True
    if actor is not None:
        row.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.POS_DRAFT_CLEARED_BY_SALE,
        actor=actor,
        branch_id=row.branch_id,
        entity_type="pos_draft_invoice",
        entity_id=row.id,
        metadata={"till_id": str(row.till_id), "line_count": row.line_count},
    )
    return 1


async def sweep_expired(session: AsyncSession, *, now: dt.datetime | None = None) -> int:
    """Retire every draft whose TTL has passed. Idempotent; returns the count."""
    moment = now or _now()
    rows = list(
        (
            await session.execute(
                select(PosDraftInvoice).where(
                    PosDraftInvoice.is_deleted.is_(False),
                    PosDraftInvoice.expires_at <= moment,
                )
            )
        ).scalars()
    )
    for row in rows:
        row.is_deleted = True
        await audit_service.record(
            session,
            AuditAction.POS_DRAFT_EXPIRED,
            branch_id=row.branch_id,
            entity_type="pos_draft_invoice",
            entity_id=row.id,
            metadata={"till_id": str(row.till_id)},
        )
    if rows:
        await session.flush()
    return len(rows)


async def hard_delete_for_till(session: AsyncSession, *, till_id: uuid.UUID) -> None:
    """Only for tests and for a till being decommissioned: the normal path is a
    soft delete, because a draft that disappears leaves no record of why."""
    await session.execute(delete(PosDraftInvoice).where(PosDraftInvoice.till_id == till_id))
    await session.flush()


async def reprice(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    lines: list[dict[str, Any]],
) -> list[dict[str, object]]:
    """What changed since the cart was saved, line by line.

    Three facts per line, all read from the server and none from the client:
    the price now (``medication_packaging.selling_price`` for the level the line
    sells), whether that level can still be sold at all, and how many of those
    units the branch can actually hand over. The old price comes from the stored
    line, which is the price the cashier was shown when they picked it.

    Deliberately not a "recompute the total" function: the screen re-prices the
    cart it holds, line by line, so a line the server could not price stays
    visible and flagged instead of vanishing from a total.
    """
    medication_ids = [uuid.UUID(line["medicationId"]) for line in lines]
    stock = await inventory_service.get_sellable_stock_map(
        session, branch_id=branch_id, medication_ids=medication_ids
    )
    packaging_rows = (
        await session.execute(
            select(MedicationPackaging, Medication)
            .join(Medication, Medication.id == MedicationPackaging.medication_id)
            .where(MedicationPackaging.id.in_([uuid.UUID(entry["packagingId"]) for entry in lines]))
        )
    ).all()
    by_packaging = {packaging.id: (packaging, med) for packaging, med in packaging_rows}

    out: list[dict[str, object]] = []
    for index, line in enumerate(lines):
        packaging_id = uuid.UUID(line["packagingId"])
        medication_id = uuid.UUID(line["medicationId"])
        found = by_packaging.get(packaging_id)
        old_price = _decimal(line.get("unitPrice"))
        qty = _decimal(line.get("quantity")) or Decimal(0)
        entry: dict[str, object] = {
            "index": index,
            "medication_id": str(medication_id),
            "packaging_id": str(packaging_id),
            "name": line.get("name") or "",
            "old_price": str(old_price) if old_price is not None else None,
            "new_price": None,
            "price_changed": False,
            "available_units": None,
            "requested_qty": str(qty),
            "out_of_stock": False,
            "unavailable": False,
            "reason": None,
        }
        if found is None:
            entry["unavailable"] = True
            entry["reason"] = "packaging_gone"
            out.append(entry)
            continue
        packaging, medication = found
        if packaging.is_deleted or medication.is_deleted or not medication.is_active:
            entry["unavailable"] = True
            entry["reason"] = "not_sellable"
            out.append(entry)
            continue
        if not packaging.is_sellable:
            entry["unavailable"] = True
            entry["reason"] = "level_not_sellable"
            out.append(entry)
            continue
        new_price = Decimal(packaging.selling_price)
        entry["new_price"] = str(new_price)
        entry["price_changed"] = old_price is not None and old_price != new_price
        # Stock is held in smallest units; the line sells `packaging.level` units.
        # A factor that cannot be resolved is not zero stock - it is unknown, and
        # the line is left unflagged rather than refused on a guess.
        try:
            factor = await catalog_service.smallest_unit_factor(
                session, medication_id, packaging.level
            )
        except ApiError:
            factor = None
        available_smallest = stock.get(str(medication_id), Decimal(0))
        if factor is not None and factor > 0:
            available_units = (available_smallest / factor).to_integral_value(
                rounding="ROUND_FLOOR"
            )
            entry["available_units"] = str(available_units)
            if available_units < qty:
                entry["out_of_stock"] = True
                entry["reason"] = "insufficient_stock"
        out.append(entry)
    return out
