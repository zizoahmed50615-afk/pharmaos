"""Shortages (النواقص) — pharmacy + market shortage lists.

Pharmacy rows are auto-fed (idempotent sync_auto) from the SAME shared
low-stock threshold the stock list and alerts use; market rows come from the
POS "customer asked" flow and quantify lost demand via ask_count.

Anti-resurrection (owner rule): auto-sync NEVER re-adds an item the staff
closed. Closed auto rows carry suppress_auto_resync (set on manual
cancel/unavailable); it is cleared when stock actually ARRIVES and passes the
threshold (close_on_receive) — i.e. "recovered, then dropped again" re-alerts,
"staff said stop" does not re-alert.

Lifecycle: open → ordered (optionally via a purchase order) → received
(auto-closed by the receiving hook when the threshold is passed) /
unavailable (supplier can't provide; last_checked_at) / cancelled.
"""

import csv
import datetime as dt
import io
import uuid
from decimal import Decimal
from typing import cast as t_cast

from sqlalchemy import CursorResult, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.medication_names import medication_name_key
from pharmaos_api.models import Medication, ShortageItem, User
from pharmaos_api.services import audit_service, catalog_service
from pharmaos_api.services.csv_safe import csv_safe
from pharmaos_api.services.inventory_service import LOW_STOCK_THRESHOLD_SQL
from pharmaos_api.services.stock_rules import (
    IS_LOW_STOCK_SQL,
    IS_OUT_OF_STOCK_SQL,
    TRACKED_SQL,
)

KINDS = ("pharmacy", "market")
SOURCES = ("auto_out_of_stock", "auto_low_stock", "manual", "customer_request")
_STATUSES = ("open", "ordered", "received", "unavailable", "cancelled")
_CLOSED = ("received", "unavailable", "cancelled")


# ------------------------------ helpers ------------------------------

# HOW CLOSE THE CUSTOMER'S WORDS ARE TO THE CATALOGUE'S NAME. Not equality: Arabic spelling variants
# (أ/ا, ة/ه, ى/ي), a brand next to its generic, and a customer's shorthand all fail a strict compare
# on
# rows that are right. Below this floor the link needs the pharmacist to say so out loud.
_LINK_MATCH_FLOOR = 0.6


def _normalise_name(value: str | None) -> str:
    if not value:
        return ""
    table = str.maketrans(
        {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ئ": "ي", "ؤ": "و"}
    )
    text = value.translate(table)
    text = "".join(c for c in text if c.isalnum() or ("\u0600" <= c <= "\u06ff") or c.isspace())
    return " ".join(text.lower().split())


def _name_match(asked: str | None, catalogue: str | None) -> float:
    """1.0 when one name contains the other, else a character-level ratio.

    Deterministic and cheap.
    """
    import difflib

    a, b = _normalise_name(asked), _normalise_name(catalogue)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _shortage_dict(s: ShortageItem, *, redact_pii: bool = False) -> dict[str, object]:
    """redact_pii (review of #5): customer name/phone are PII — the list and
    CSV export blank them for roles below inventory.edit (a cashier records a
    customer request from the POS but must never browse or export the
    collected phone numbers; staff read them freely)."""
    return {
        "id": str(s.id),
        "branch_id": str(s.branch_id),
        "kind": s.kind,
        "source": s.source,
        "medication_id": str(s.medication_id) if s.medication_id else None,
        "name_text": s.name_text,
        "qty_needed": str(s.qty_needed),
        "status": s.status,
        "supplier_id": str(s.supplier_id) if s.supplier_id else None,
        "purchase_order_id": str(s.purchase_order_id) if s.purchase_order_id else None,
        "customer_name": None if redact_pii else s.customer_name,
        "customer_phone": None if redact_pii else s.customer_phone,
        "ask_count": s.ask_count,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "created_by": str(s.created_by) if s.created_by else None,
        "last_asked_at": s.last_asked_at.isoformat() if s.last_asked_at else None,
        "ordered_at": s.ordered_at.isoformat() if s.ordered_at else None,
        "received_at": s.received_at.isoformat() if s.received_at else None,
        "last_checked_at": s.last_checked_at.isoformat() if s.last_checked_at else None,
        "suppress_auto_resync": s.suppress_auto_resync,
        "notes": s.notes,
        # THE CATALOGUE ITEM THIS ROW POINTS AT, when there is one. A pharmacist reading a row that
        # was typed from a customer's words needs to see which product it was linked to - the row's
        # own name_text is what was said, not what it became, and the two are only the same string
        # by
        # accident. Filled by _attach_medication_names; None means "not looked up", not "unlinked".
        "medication_name": None,
    }


async def _load(
    session: AsyncSession, branch_id: uuid.UUID, shortage_id: uuid.UUID
) -> ShortageItem:
    s = (
        await session.execute(
            select(ShortageItem).where(
                ShortageItem.id == shortage_id,
                ShortageItem.branch_id == branch_id,
                ShortageItem.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if s is None:
        raise ApiError(ErrorCode.SHORTAGE_INVALID_STATE, 404, message="Shortage item not found.")
    return s


# ------------------------------ reads ------------------------------


async def list_shortages(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    kind: str | None = None,
    status: str | None = None,
    search: str | None = None,
    skip: int = 0,
    limit: int = 50,
    redact_pii: bool = False,
) -> tuple[list[dict[str, object]], int]:
    where = ["si.branch_id = :b", "NOT si.is_deleted"]
    params: dict[str, object] = {"b": branch_id}
    if kind:
        if kind not in KINDS:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown kind.")
        where.append("si.kind = :k")
        params["k"] = kind
    if status:
        if status not in _STATUSES:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown status.")
        where.append("si.status = :st")
        params["st"] = status
    if search and search.strip():
        where.append("si.name_text ILIKE '%' || :q || '%'")
        params["q"] = search.strip()
    where_sql = " AND ".join(where)
    total = (
        await session.execute(
            text(
                f"SELECT COUNT(*) FROM shortage_items si WHERE {where_sql}"  # noqa: S608 (fragments are constant)
            ).bindparams(**params)
        )
    ).scalar_one()
    rows = (
        (
            await session.execute(
                text(f"""
                SELECT si.id FROM shortage_items si WHERE {where_sql}
                ORDER BY si.updated_at DESC, si.id
                OFFSET :skip LIMIT :lim
                """).bindparams(  # noqa: S608 (fragments are constant; values are bound)
                    **params, skip=max(skip, 0), lim=min(max(limit, 1), 200)
                )
            )
        )
        .scalars()
        .all()
    )
    out = []
    for sid in rows:
        item = await session.get(ShortageItem, sid)
        if item is not None:
            out.append(_shortage_dict(item, redact_pii=redact_pii))
    # One query for the names, not one per row: a fifty-row list must not cost fifty lookups.
    creators = sorted({str(r["created_by"]) for r in out if r.get("created_by")})
    names: dict[str, str] = {}
    if creators:
        for uid, name in (
            await session.execute(
                text(
                    "SELECT id::text, COALESCE(full_name, username) FROM users WHERE id::text = "
                    "ANY(:ids)"
                ).bindparams(ids=creators)
            )
        ).all():
            names[uid] = name
    for r in out:
        r["created_by_name"] = names.get(str(r.get("created_by"))) if r.get("created_by") else None
    await _attach_medication_names(session, out)
    return out, total


async def _attach_medication_names(
    session: AsyncSession, rows: list[dict[str, object]]
) -> list[dict[str, object]]:
    """Fill `medication_name` on a page of rows with ONE query.

    The alternative - a lazy load per row - is a fifty-row list costing fifty lookups, and the join
    the list already does is a raw one that does not carry the name. A row whose item was deleted
    from
    the catalogue keeps its id and gets None here: the link is still the fact, the name is not.
    """
    ids = sorted({str(r["medication_id"]) for r in rows if r.get("medication_id")})
    names: dict[str, str] = {}
    if ids:
        for mid, name in (
            await session.execute(
                text(
                    "SELECT id::text, COALESCE(trade_name_ar, trade_name) FROM medications "
                    "WHERE id::text = ANY(:ids)"
                ).bindparams(ids=ids)
            )
        ).all():
            names[mid] = name
    for r in rows:
        mid = r.get("medication_id")
        r["medication_name"] = names.get(str(mid)) if mid else None
    return rows


# ------------------------------ mutations ------------------------------


async def create_shortage(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    kind: str,
    source: str,
    medication_id: uuid.UUID | None = None,
    name_text: str | None = None,
    qty_needed: Decimal = Decimal(1),
    customer_name: str | None = None,
    customer_phone: str | None = None,
    notes: str | None = None,
) -> dict[str, object]:
    if kind not in KINDS or source not in SOURCES:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown kind/source.")
    if qty_needed <= 0:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
    if medication_id is None and not (name_text and name_text.strip()):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="A medication or a name is required."
        )
    if medication_id is not None:
        name = (await session.execute(text("""
                    SELECT COALESCE(trade_name_ar, trade_name) FROM medications
                    WHERE id = :m AND NOT is_deleted
                    """).bindparams(m=medication_id))).scalar_one_or_none()
        if name is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown medication.")
        name_text = name
    display_name = (name_text or "").strip()
    if not display_name:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="A medication or a name is required."
        )

    item = ShortageItem(
        branch_id=branch_id,
        kind=kind,
        source=source,
        medication_id=medication_id,
        name_text=display_name,
        qty_needed=qty_needed,
        customer_name=customer_name,
        customer_phone=customer_phone,
        ask_count=1,
        last_asked_at=dt_now() if source == "customer_request" else None,
        notes=notes,
        created_by=actor.id,
    )
    session.add(item)
    try:
        await session.flush()
    except Exception as e:  # the partial unique indexes are the dedupe spine
        raise ApiError(
            ErrorCode.SHORTAGE_DUPLICATE, 422, message="Already on the shortage list."
        ) from e
    await audit_service.record(
        session,
        AuditAction.SHORTAGE_CREATED,
        actor=actor,
        branch_id=branch_id,
        entity_type="shortage_item",
        entity_id=item.id,
        metadata={"kind": kind, "source": source, "name": item.name_text},
    )
    await session.flush()
    out = _shortage_dict(item)
    await _attach_medication_names(session, [out])
    return out


def dt_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


async def patch_shortage(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    shortage_id: uuid.UUID,
    status: str | None = None,
    medication_id: uuid.UUID | None = None,
    medication_sent: bool = False,
    override_name_mismatch: bool = False,
    supplier_id: uuid.UUID | None = None,
    qty_needed: Decimal | None = None,
    customer_name: str | None = None,
    customer_phone: str | None = None,
    notes: str | None = None,
) -> dict[str, object]:
    """Field updates + status transitions. Manual cancel/unavailable set
    suppress_auto_resync (auto-sync must not resurrect); received clears it."""
    item = await _load(session, branch_id, shortage_id)
    previous_medication_id = item.medication_id
    link_score: float | None = None
    if medication_sent and medication_id is None:
        # An explicit null is an UNLINK, and only an explicit null is. The wrong link a pharmacist
        # makes
        # in the picker has to be reversible, or the first mistake is permanent.
        item.medication_id = None
    elif medication_id is not None:
        # LINKING, NOT RE-POINTING. The row was written from a name the catalogue did not have; the
        # pharmacist has now found the item. name_text stays the customer's words - that is what was
        # asked for - and the link is what makes the row countable.
        if item.medication_id is not None and item.medication_id != medication_id:
            raise ApiError(
                ErrorCode.SHORTAGE_INVALID_STATE,
                422,
                message="This shortage is already linked to a catalogue item.",
            )
        chosen = (await session.execute(text("""
                    SELECT trade_name, trade_name_ar FROM medications
                    WHERE id = :m AND NOT is_deleted
                    """).bindparams(m=medication_id))).first()
        if chosen is None:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown medication.")
        names = [n for n in (chosen[0], chosen[1]) if n]
        link_score = max((_name_match(item.name_text, n) for n in names), default=0.0)
        if link_score < _LINK_MATCH_FLOOR and not override_name_mismatch:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=(
                    "The chosen item's name does not match what was asked for. "
                    "Link it anyway only if you are sure it is the same medicine."
                ),
                details={
                    "reason": "medication_name_mismatch",
                    "score": round(link_score, 3),
                    "catalogue_names": names,
                    "name_text": item.name_text,
                },
            )
        item.medication_id = medication_id
    if qty_needed is not None:
        if qty_needed <= 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Quantity must be positive.")
        item.qty_needed = qty_needed
    if supplier_id is not None:
        item.supplier_id = supplier_id
    if customer_name is not None:
        item.customer_name = customer_name
    if customer_phone is not None:
        item.customer_phone = customer_phone
    if notes is not None:
        item.notes = notes

    if status is not None and status != item.status:
        if status not in _STATUSES:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown status.")
        if status == "ordered":
            if item.status != "open":
                raise ApiError(
                    ErrorCode.SHORTAGE_INVALID_STATE,
                    422,
                    message=f"Cannot mark ordered from {item.status}.",
                )
            if item.supplier_id is None:
                raise ApiError(
                    ErrorCode.VALIDATION_FAILED, 422, message="A supplier is required to order."
                )
            item.ordered_at = dt_now()
        elif status == "unavailable":
            item.last_checked_at = dt_now()
            item.suppress_auto_resync = True  # staff said stop — do not resurrect
        elif status == "cancelled":
            item.suppress_auto_resync = True
        elif status == "received":
            item.received_at = dt_now()
            item.suppress_auto_resync = False
        item.status = status
    item.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.SHORTAGE_UPDATED,
        actor=actor,
        branch_id=branch_id,
        entity_type="shortage_item",
        entity_id=item.id,
        metadata={
            "status": item.status,
            "supplier": str(supplier_id) if supplier_id else None,
            "medication_id": str(medication_id) if medication_id else None,
            # THE OLD VALUE TOO. "Who linked this row to this medicine" is the question a pharmacist
            # asks when a shortage points at a product they never ordered, and an audit row that
            # records only the new value cannot answer it.
            "previous_medication_id": (
                str(previous_medication_id) if previous_medication_id else None
            ),
            "name_text": item.name_text,
            "link_score": None if link_score is None else round(link_score, 3),
            "override_name_mismatch": bool(override_name_mismatch),
        },
    )
    await session.flush()
    out = _shortage_dict(item)
    await _attach_medication_names(session, [out])
    return out


async def create_catalogue_item_for_shortage(
    session: AsyncSession, *, actor: User, branch_id: uuid.UUID, shortage_id: uuid.UUID
) -> dict[str, object]:
    """Make an uncountable shortage countable: put the requested name in the catalogue, then link
    it.

    A shortage written from a free-text name is the pharmacy saying "a customer asked for something
    we
    do not stock". Until now the only route out of that state was to leave the screen, create the
    item
    on the inventory screen, come back, and search for it - which is the screen admitting the row is
    someone else's job. This does both acts in one, from the row that holds the evidence: the name
    the customer actually said.

    THE NAME IS THE CUSTOMER'S WORDS, not a normalised version. «فيتامين د» typed at the counter is
    data - it is what the next customer will ask for - so it goes into the catalogue exactly as it
    was
    recorded, in both name fields, and nothing is invented to fill them. The item therefore has no
    pack size, no price and no stock, and a medicine with no stock cannot be sold: the till has
    nothing
    to add to a cart. That is the "held" state this product already has for an incomplete item, and
    it
    is why this route must never default a pack size - an invented pack size is a catalogue entry
    that will be sold.

    A NAME ALREADY IN THE CATALOGUE IS LINKED, NOT DUPLICATED. The comparison is the catalogue's own
    identity function (name_key, maintained by the ORM from trade_name) plus the folded Arabic name,
    so the same medicine entered twice becomes one item and the pharmacist completes one row instead
    of four drafts. Linking still runs the ordinary mismatch check: a link made from a typed name is
    a
    guess until the check agrees, and when it does not agree this route has done the wrong thing and
    must say so rather than override it.
    """
    item = await _load(session, branch_id, shortage_id)
    if item.medication_id is not None:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            409,
            message="This shortage is already linked to a catalogue item.",
        )
    name = " ".join((item.name_text or "").split())
    if not name:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message="This shortage has no requested name to add to the catalogue.",
        )

    key = medication_name_key(name)
    found = (
        await session.execute(
            select(Medication)
            .where(
                Medication.is_deleted.is_(False),
                or_(
                    Medication.name_key == key,
                    func.pharmaos_search_key(func.coalesce(Medication.trade_name_ar, ""))
                    == func.pharmaos_search_key(name),
                ),
            )
            .order_by(Medication.is_active.desc(), Medication.created_at.asc(), Medication.id.asc())
            .limit(1)
        )
    ).scalar_one_or_none()

    created = False
    if found is None:
        med = await catalog_service.create_medication(
            session,
            actor=actor,
            values={"trade_name": name, "trade_name_ar": name, "is_medicine": True},
        )
        created = True
    else:
        med = found

    # ONE MEDICINE, ONE SHORTAGE. `uq_shortage_linked (branch_id, medication_id, kind)` is not an
    # obstacle to this route, it is the rule the route has to obey: a pharmacy does not have two
    # shortages of the same medicine, it has one shortage and two people waiting for it. So when a
    # second customer's request resolves to a medicine this branch already has a live shortage for,
    # the two rows are merged - the demand is added to the surviving row, the second row is closed
    # with a note naming where it went, and the count of shortages stays what it was while the count
    # of people waiting rises. Changing the constraint instead would make every shortage count on
    # every screen a count of requests rather than a count of medicines.
    survivor = (
        await session.execute(
            select(ShortageItem)
            .where(
                ShortageItem.branch_id == branch_id,
                ShortageItem.kind == item.kind,
                ShortageItem.medication_id == med.id,
                ShortageItem.id != item.id,
                ShortageItem.is_deleted.is_(False),
                ShortageItem.status.in_(("open", "ordered")),
            )
            .order_by(ShortageItem.created_at.asc(), ShortageItem.id.asc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if survivor is not None:
        merged = await _merge_into(
            session, actor=actor, branch_id=branch_id, survivor=survivor, absorbed=item
        )
        return {
            "row": merged,
            "created": created,
            "linked_existing": True,
            "medication_id": str(med.id),
            "medication_name": med.trade_name_ar or med.trade_name,
            "merged_shortage_id": str(item.id),
        }

    # The same link a pharmacist would make by hand: the mismatch check runs, the audit row records
    # the previous value and the score, and an explicit refusal here means the catalogue entry and
    # the
    # customer's words disagree - which the caller has to see, not have overridden for it.
    row = await patch_shortage(
        session,
        actor=actor,
        branch_id=branch_id,
        shortage_id=shortage_id,
        medication_id=med.id,
        medication_sent=True,
    )
    return {
        "row": row,
        "created": created,
        "linked_existing": not created,
        "medication_id": str(med.id),
        "medication_name": med.trade_name_ar or med.trade_name,
        "merged_shortage_id": None,
    }


async def _merge_into(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    survivor: ShortageItem,
    absorbed: ShortageItem,
) -> dict[str, object]:
    """Fold one live shortage into another: demand adds, medicine count does not.

    The absorbed row is CLOSED, not deleted. A merge a pharmacist cannot see is indistinguishable
    from a request that vanished, and the audit trail is not where a pharmacist looks. It keeps its
    own words, its requester and a note naming the row it became, so "where did this customer's
    request go" has an answer on the screen rather than only in the log.

    `suppress_auto_resync` is set on the absorbed row for the same reason a manual close sets it:
    the
    auto-sync must not resurrect a row that was deliberately folded into another.
    """
    survivor.ask_count = (survivor.ask_count or 1) + (absorbed.ask_count or 1)
    stamps = [t for t in (survivor.last_asked_at, absorbed.last_asked_at, absorbed.created_at) if t]
    if stamps:
        survivor.last_asked_at = max(stamps)
    who = " ".join(
        part for part in (absorbed.customer_name, absorbed.customer_phone) if part
    ).strip()
    line = "دُمج في نقص آخر: «{name}»{who}".format(
        name=absorbed.name_text, who=f" — {who}" if who else ""
    )
    survivor.notes = f"{survivor.notes}\n{line}" if survivor.notes else line
    survivor.updated_by = actor.id

    absorbed.status = "cancelled"
    absorbed.suppress_auto_resync = True
    absorbed.notes = (
        f"{absorbed.notes}\nدُمج في النقص {survivor.id}"
        if absorbed.notes
        else f"دُمج في النقص {survivor.id}"
    )
    absorbed.updated_by = actor.id

    await audit_service.record(
        session,
        AuditAction.SHORTAGE_UPDATED,
        actor=actor,
        branch_id=branch_id,
        entity_type="shortage_item",
        entity_id=survivor.id,
        metadata={
            "merged_from": str(absorbed.id),
            "absorbed_name_text": absorbed.name_text,
            "absorbed_requester": who or None,
            "ask_count": survivor.ask_count,
            "medication_id": str(survivor.medication_id) if survivor.medication_id else None,
        },
    )
    await session.flush()
    out = _shortage_dict(survivor)
    await _attach_medication_names(session, [out])
    return out


async def ask_again(
    session: AsyncSession, *, actor: User, branch_id: uuid.UUID, shortage_id: uuid.UUID
) -> dict[str, object]:
    """A customer asked again: bump the lost-demand counter; a closed
    'unavailable' item reopens (a human re-confirmed demand — not auto-sync)."""
    item = await _load(session, branch_id, shortage_id)
    item.ask_count += 1
    item.last_asked_at = dt_now()
    if item.status == "unavailable":
        item.status = "open"
    item.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.SHORTAGE_UPDATED,
        actor=actor,
        branch_id=branch_id,
        entity_type="shortage_item",
        entity_id=item.id,
        metadata={"ask_count": item.ask_count, "reopened": item.status == "open"},
    )
    await session.flush()
    out = _shortage_dict(item)
    await _attach_medication_names(session, [out])
    return out


# ------------------------------ auto sync ------------------------------


async def sync_auto(session: AsyncSession, *, branch_id: uuid.UUID) -> dict[str, int]:
    """Idempotent upsert of pharmacy shortage rows from the CURRENT tracked
    low/out-of-stock cache state (same shared threshold as the list/alerts).

    Re-add rule (owner): an open row is refreshed; a closed auto row with
    suppress_auto_resync blocks re-adding until stock RECOVERED (the receiving
    hook clears the flag when the threshold is passed)."""
    sql = text(f"""
        WITH candidates AS (
            SELECT bi.medication_id,
                   COALESCE(m.trade_name_ar, m.trade_name) AS name,
                   CASE WHEN {IS_OUT_OF_STOCK_SQL} THEN 'auto_out_of_stock'
                        ELSE 'auto_low_stock' END AS src,
                   GREATEST({LOW_STOCK_THRESHOLD_SQL} - bi.cached_quantity, 1) AS need
            FROM branch_inventory bi
            JOIN medications m ON m.id = bi.medication_id
            WHERE bi.branch_id = :b AND NOT bi.is_deleted AND NOT m.is_deleted
              AND {TRACKED_SQL}
              AND ({IS_OUT_OF_STOCK_SQL} OR ({IS_LOW_STOCK_SQL}))
        )
        INSERT INTO shortage_items (branch_id, kind, source, medication_id, name_text,
                                    qty_needed)
        SELECT :b, 'pharmacy', c.src, c.medication_id, c.name, c.need
        FROM candidates c
        WHERE NOT EXISTS (
            SELECT 1 FROM shortage_items s
            WHERE s.branch_id = :b AND s.medication_id = c.medication_id
              AND s.kind = 'pharmacy' AND s.status IN ('open', 'ordered')
              AND NOT s.is_deleted
        )
          AND NOT EXISTS (
            SELECT 1 FROM shortage_items s
            WHERE s.branch_id = :b AND s.medication_id = c.medication_id
              AND s.kind = 'pharmacy' AND s.source LIKE 'auto\\_%'
              AND s.suppress_auto_resync AND NOT s.is_deleted
          )
        ON CONFLICT (branch_id, medication_id, kind)
            WHERE medication_id IS NOT NULL AND status IN ('open', 'ordered')
              AND NOT is_deleted
        DO UPDATE SET qty_needed = EXCLUDED.qty_needed
        WHERE shortage_items.source LIKE 'auto\\_%'
        """)  # noqa: S608 (fragments are module constants; values are bound)
    result = await session.execute(sql.bindparams(b=branch_id))
    await session.flush()
    return {"rows_affected": t_cast(CursorResult[object], result).rowcount or 0}


async def close_on_receive(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    medication_id: uuid.UUID,
    new_total: Decimal,
) -> int:
    """Receiving hook (called from inventory_service.receive_batch INSIDE the
    caller's transaction — NO commit). When the cached total passes the shared
    threshold (any quantity for untracked items), open/ordered pharmacy rows
    close as received (re-armed), the suppression flags clear (recovered), and
    customer-request rows trigger an in-app notification. Returns the number of closed rows."""
    # NO BRANCH ROW IS NOT "NOT PASSING". This read used `scalar_one_or_none()` and treated None as
    # "the threshold was not passed", so a receive for a medication the branch has no inventory row
    # for returned 0 and left every shortage row open - silently. A receive that closed nothing then
    # looked exactly like a receive that had nothing to close, in the one path where a person has
    # just done real work. The two cases are now different: no row means the branch does not track
    # this medication, and any received quantity satisfies a shortage that was opened for it.
    tracked = (
        await session.execute(
            text(f"""
                SELECT CASE
                    WHEN {LOW_STOCK_THRESHOLD_SQL} > 0 THEN :new_total >= {LOW_STOCK_THRESHOLD_SQL}
                    ELSE :new_total > 0
                END
                FROM branch_inventory bi
                WHERE bi.branch_id = :b AND bi.medication_id = :m AND NOT bi.is_deleted
                """).bindparams(  # noqa: S608 (fragments are module constants; values are bound)
                b=branch_id, m=medication_id, new_total=new_total
            )
        )
    ).scalar_one_or_none()
    passed = (new_total > 0) if tracked is None else bool(tracked)
    if not passed:
        return 0

    closed = (
        t_cast(
            CursorResult[object],
            await session.execute(text("""
                UPDATE shortage_items
                SET status = 'received', received_at = NOW(),
                    suppress_auto_resync = FALSE, updated_at = NOW()
                WHERE branch_id = :b AND medication_id = :m
                  AND kind = 'pharmacy' AND status IN ('open', 'ordered')
                  AND NOT is_deleted
                """).bindparams(b=branch_id, m=medication_id)),
        ).rowcount
        or 0
    )
    # re-arm: recovery happened (threshold passed) — future drops may re-alert.
    # NOT gated on `closed`: a CANCELLED auto row must also re-arm when stock
    # actually arrives — that is exactly the "recovered" signal.
    await session.execute(text("""
            UPDATE shortage_items SET suppress_auto_resync = FALSE, updated_at = NOW()
            WHERE branch_id = :b AND medication_id = :m AND kind = 'pharmacy'
              AND source LIKE 'auto\\_%' AND status IN ('received', 'cancelled', 'unavailable')
              AND NOT is_deleted
            """).bindparams(b=branch_id, m=medication_id))
    if closed == 0:
        return 0
    # in-app "your item arrived" for customer rows (no email — provider gate)
    customers = (await session.execute(text("""
                SELECT id, customer_name FROM shortage_items
                WHERE branch_id = :b AND medication_id = :m
                  AND customer_name IS NOT NULL AND status = 'received'
                  AND NOT is_deleted
                ORDER BY updated_at DESC, id LIMIT 5
                """).bindparams(b=branch_id, m=medication_id))).all()
    if customers:
        from pharmaos_api.services import notification_service

        for sid, cname in customers:
            await notification_service.notify(
                session,
                branch_id=branch_id,
                channel="in_app",
                priority="medium",
                title_key="shortages.arrived.title",
                body_key="shortages.arrived.body",
                params={"customer": cname, "shortage_id": str(sid)},
            )
    return int(closed)


# ------------------------------ purchase order ------------------------------


async def bulk_transition(
    session: AsyncSession,
    *,
    actor: User,
    ids: list[uuid.UUID],
    action: str,
    supplier_id: uuid.UUID | None = None,
) -> dict[str, int]:
    """Bulk status transition over selected rows (mixed branches allowed —
    each row keeps its own branch scope). action: mark_ordered (supplier
    required) | mark_unavailable | cancel | mark_received."""

    if not ids:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="No items selected.")
    if action not in ("mark_ordered", "mark_unavailable", "cancel", "mark_received"):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown bulk action.")
    done = 0
    for sid in ids:
        item = (
            await session.execute(select(ShortageItem).where(ShortageItem.id == sid))
        ).scalar_one_or_none()
        if item is None or item.is_deleted:
            continue
        if action == "mark_ordered":
            await patch_shortage(
                session,
                actor=actor,
                branch_id=item.branch_id,
                shortage_id=sid,
                status="ordered",
                supplier_id=supplier_id,
            )
        elif action == "mark_unavailable":
            await patch_shortage(
                session,
                actor=actor,
                branch_id=item.branch_id,
                shortage_id=sid,
                status="unavailable",
            )
        elif action == "cancel":
            await patch_shortage(
                session,
                actor=actor,
                branch_id=item.branch_id,
                shortage_id=sid,
                status="cancelled",
            )
        else:
            await patch_shortage(
                session,
                actor=actor,
                branch_id=item.branch_id,
                shortage_id=sid,
                status="received",
            )
        done += 1
    return {"updated": done}


async def create_purchase_order_from_shortages(
    session: AsyncSession,
    *,
    actor: User,
    branch_id: uuid.UUID,
    shortage_ids: list[uuid.UUID],
    supplier_id: uuid.UUID,
    notes: str | None = None,
) -> dict[str, object]:
    """Turn selected pharmacy shortage rows into ONE purchase order (draft) via
    purchase_service, then mark them ordered and link the PO id."""
    from pharmaos_api.services import purchase_service
    from pharmaos_api.services.purchase_service import PurchaseLineIn

    if not shortage_ids:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="No items selected.")
    items: list[ShortageItem] = []
    for sid in shortage_ids:
        item = await _load(session, branch_id, sid)
        if item.kind != "pharmacy" or item.medication_id is None:
            raise ApiError(
                ErrorCode.SHORTAGE_INVALID_STATE,
                422,
                message="Only catalog pharmacy items can be ordered.",
            )
        if item.status != "open":
            raise ApiError(
                ErrorCode.SHORTAGE_INVALID_STATE, 422, message=f"{item.name_text}: not open."
            )
        items.append(item)

    lines: list[PurchaseLineIn] = []
    for item in items:
        med_uuid = item.medication_id
        if med_uuid is None:  # filtered above — defensive
            raise ApiError(
                ErrorCode.SHORTAGE_INVALID_STATE,
                422,
                message=f"{item.name_text}: not a catalog item.",
            )
        packaging_id = (await session.execute(text("""
                    SELECT id FROM medication_packaging
                    WHERE medication_id = :m AND NOT is_deleted
                    ORDER BY level DESC LIMIT 1
                    """).bindparams(m=med_uuid))).scalar_one_or_none()
        if packaging_id is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=f"{item.name_text}: no packaging level to order.",
            )
        last_cost = (await session.execute(text("""
                    SELECT purchase_price FROM medication_batches
                    WHERE medication_id = :m AND purchase_price IS NOT NULL
                    ORDER BY received_at DESC, id LIMIT 1
                    """).bindparams(m=med_uuid))).scalar_one_or_none()
        lines.append(
            PurchaseLineIn(
                medication_id=med_uuid,
                packaging_id=packaging_id,
                qty_ordered=item.qty_needed,
                unit_cost=Decimal(str(last_cost)) if last_cost else Decimal(0),
            )
        )

    po, _ = await purchase_service.create_purchase_order(
        session,
        actor=actor,
        branch_id=branch_id,
        supplier_id=supplier_id,
        lines=lines,
        notes=notes or "أمر شراء من قائمة النواقص",
    )
    now = dt_now()
    for item in items:
        item.status = "ordered"
        item.ordered_at = now
        item.purchase_order_id = po.id
        item.supplier_id = supplier_id
        item.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.SHORTAGE_UPDATED,
        actor=actor,
        branch_id=branch_id,
        entity_type="purchase_order",
        entity_id=po.id,
        metadata={"from_shortages": len(items)},
    )
    await session.flush()
    return {"po_id": str(po.id), "po_number": po.po_number, "items": len(items)}


# ------------------------------ substitutes ------------------------------

# WAVE 1 (R-02): a shared active ingredient is NOT enough to call two products
# interchangeable. Candidates must also agree on strength and dosage form.
#   - strength or form KNOWN on both sides and DIFFERENT  -> not offered at all
#   - strength or form UNKNOWN on either side              -> offered, flagged
#                                                             needs_review
#   - both known and equal                                 -> offered as
#                                                             same_strength_and_form
# Even the last case is only a candidate: substitution stays a pharmacist
# decision and is never auto-added to a sale.

SUBSTITUTE_MATCH_SAME = "same_strength_and_form"
SUBSTITUTE_MATCH_REVIEW = "needs_review"


def _norm_attr(value: str | None) -> str | None:
    """Normalise a pack-printed strength / form for comparison (None = unknown)."""
    if value is None:
        return None
    text_value = value.strip().casefold()
    if not text_value:
        return None
    for src, dst in (("\u00b5g", "mcg"), ("\u03bcg", "mcg")):
        text_value = text_value.replace(src, dst)
    return "".join(text_value.split()).rstrip(".")


def classify_substitute(
    src_strength: str | None,
    src_form: str | None,
    alt_strength: str | None,
    alt_form: str | None,
) -> tuple[str, str] | None:
    """Return (match, reason_key) for an offered candidate, or None to exclude it."""
    s_str, a_str = _norm_attr(src_strength), _norm_attr(alt_strength)
    s_form, a_form = _norm_attr(src_form), _norm_attr(alt_form)
    if s_str is not None and a_str is not None and s_str != a_str:
        return None
    if s_form is not None and a_form is not None and s_form != a_form:
        return None
    if s_str is None or a_str is None:
        return SUBSTITUTE_MATCH_REVIEW, "shortages.substitute_reason_strength_unknown"
    if s_form is None or a_form is None:
        return SUBSTITUTE_MATCH_REVIEW, "shortages.substitute_reason_form_unknown"
    return SUBSTITUTE_MATCH_SAME, "shortages.substitute_reason_match"


async def substitutes(
    session: AsyncSession, *, branch_id: uuid.UUID, shortage_id: uuid.UUID
) -> dict[str, object]:
    """Same ACTIVE ingredient (scientific_name) AND compatible strength / dosage
    form, in stock in this branch. Candidates with unknown strength or form are
    returned flagged `needs_review`; known-different ones are excluded. The payload
    carries the pharmacist warning; substitution is always a human decision."""
    item = await _load(session, branch_id, shortage_id)
    if item.medication_id is None:
        return {"warning_key": "shortages.substitute_warning", "items": []}
    rows = (await session.execute(text("""
                SELECT alt.id, COALESCE(alt.trade_name_ar, alt.trade_name) AS name,
                       alt.scientific_name,
                       COALESCE(SUM(b.quantity), 0) AS on_hand,
                       alt.strength, alt.dosage_form,
                       src.strength AS src_strength, src.dosage_form AS src_form
                FROM medications src
                JOIN medications alt
                    ON alt.scientific_name IS NOT NULL
                   AND alt.scientific_name = src.scientific_name
                   AND alt.id <> src.id AND alt.is_active AND NOT alt.is_deleted
                LEFT JOIN medication_batches b
                    ON b.medication_id = alt.id AND b.branch_id = :b
                   AND b.status = 'active' AND NOT b.is_deleted
                WHERE src.id = :m
                GROUP BY alt.id, name, alt.scientific_name, alt.strength, alt.dosage_form,
                         src.strength, src.dosage_form
                HAVING COALESCE(SUM(b.quantity), 0) > 0
                ORDER BY on_hand DESC
                """).bindparams(b=branch_id, m=item.medication_id))).all()
    items: list[dict[str, object]] = []
    for r in rows:
        verdict = classify_substitute(r[6], r[7], r[4], r[5])
        if verdict is None:
            continue
        match, reason_key = verdict
        items.append(
            {
                "medication_id": str(r[0]),
                "name": r[1],
                "scientific_name": r[2],
                "on_hand": str(r[3]),
                "strength": r[4],
                "dosage_form": r[5],
                "match": match,
                "reason_key": reason_key,
            }
        )
    return {"warning_key": "shortages.substitute_warning", "items": items}


# ------------------------------ export ------------------------------


async def export_csv(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    kind: str | None = None,
    redact_pii: bool = False,
) -> tuple[str, str]:
    """CSV export of the shortage list — customer_name/customer_phone are
    blanked when redact_pii (roles below inventory.edit; see _shortage_dict)."""
    where = ["branch_id = :b", "NOT is_deleted"]
    params: dict[str, object] = {"b": branch_id}
    if kind:
        where.append("kind = :k")
        params["k"] = kind
    rows = (
        await session.execute(text(f"""
                SELECT name_text, kind, status, qty_needed, ask_count, customer_name,
                       customer_phone, supplier_id, notes
                FROM shortage_items WHERE {" AND ".join(where)}
                ORDER BY kind, status, updated_at DESC, id
                """).bindparams(**params))  # noqa: S608 (fragments are constant; values are bound)
    ).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "name",
            "kind",
            "status",
            "qty_needed",
            "ask_count",
            "customer_name",
            "customer_phone",
            "supplier_id",
            "notes",
        ]
    )
    for r in rows:
        cells = list(r)
        if redact_pii:
            # positional: customer_name (5), customer_phone (6) — see the SELECT
            cells[5] = None
            cells[6] = None
        writer.writerow(
            [
                csv_safe(str(c)) if isinstance(c, str) else ("" if c is None else str(c))
                for c in cells
            ]
        )
    filename = f"shortages-{kind or 'all'}.csv"
    return filename, buf.getvalue()
