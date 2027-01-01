"""Medications catalog (P1-M5).

Search (CLAUDE.md Arabic-search rules):
- The user's query passes through the SAME normalize_arabic as the index —
  we call the DB function so the rules can never drift.
- Layered fallbacks live in services/catalog_search.py: FTS, then prefix,
  substring, similarity and a bounded edit-distance sweep, each ranked by the
  layer that found it. The Arabic variants (hamza seats, taa marbuta, alef
  maqsura, optional spaces, Arabic-Indic digits) come from
  services/arabic_search.py and the generated search_fold/search_squash
  columns added in migration 20261210001200.

Prices: every price change on a packaging level writes a
medication_price_history row (old -> new, with provenance) and stamps
price_updated_at — Egyptian prices are government-set (CLAUDE.md).

Deletion is SOFT only; medication.deleted is an audited operation.
"""

import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, bindparam, column, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.medication_names import medication_name_key
from pharmaos_api.models import (
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    MedicationPriceHistory,
    User,
)
from pharmaos_api.services import audit_service, catalog_search, ddi_service, inventory_service
from pharmaos_api.services.pilot_import import is_placeholder_barcode

MAX_PAGE_SIZE = 100

_MED_FIELDS = (
    "trade_name",
    "trade_name_ar",
    "scientific_name",
    "manufacturer",
    "strength",
    "dosage_form",
    "drug_class",
    "route",
    "requires_prescription",
    "controlled_substance",
    "requires_serial",
    "storage_conditions",
    "eda_registration_no",
    "gtin",
    "is_medicine",
    "is_active",
)


@dataclass(frozen=True)
class PackagingLevelIn:
    level: int
    unit_id: uuid.UUID
    name_ar: str
    qty_in_parent: Decimal | None
    selling_price: Decimal
    is_sellable: bool
    is_default_sale: bool


@dataclass(frozen=True)
class SaleFacts:
    """The facts the catalogue list shows beside a row, all optional.

    `packaging_id` is the level `selling_price` was read from. The sheet's price cell writes a new
    price version against that level, so the cell has to name the record it edits: without it a
    write
    would have to re-read the whole packaging list first and guess which level the column showed.
    """

    selling_price: Decimal | None
    primary_barcode: str | None
    packaging_id: str | None = None


def default_sale_price_subquery(*, medication_ids: Collection[uuid.UUID] | None = None) -> Any:
    """(medication_id, selling_price): the level the POS would sell, per medication.

    The default-sale level first, then the shallowest sellable one - the same
    ORDER BY as `services/catalog_alternatives._CANDIDATE_COLUMNS`, so "the price"
    cannot mean two different things on two screens.

    TWO READERS, ONE RULE. `sale_facts_map` prints this price beside a row; the
    catalogue list joins this subquery to ORDER BY the same price. Ordering by a
    second copy of the rule is how a list would sort by a price it does not show.

    DISTINCT ON, not a Python setdefault: the page needs one row per medication,
    and the database is the only place that can pick it without reading every
    packaging row of every medication into the process.
    """
    stmt = (
        select(
            MedicationPackaging.medication_id.label("medication_id"),
            MedicationPackaging.selling_price.label("selling_price"),
            # The level the price came from travels with the price. A caller that edits a price
            # needs the
            # row it is editing, and re-deriving it from the same ORDER BY in a second place is how
            # the
            # price a screen shows and the price it writes come to be two different levels.
            MedicationPackaging.id.label("packaging_id"),
        )
        .where(
            MedicationPackaging.is_deleted.is_(False),
            MedicationPackaging.is_sellable.is_(True),
        )
        .distinct(MedicationPackaging.medication_id)
        .order_by(
            MedicationPackaging.medication_id,
            MedicationPackaging.is_default_sale.desc(),
            MedicationPackaging.level.asc(),
        )
    )
    if medication_ids is not None:
        stmt = stmt.where(MedicationPackaging.medication_id.in_(list(medication_ids)))
    return stmt.subquery()


async def sale_facts_map(
    session: AsyncSession, *, medication_ids: Collection[uuid.UUID]
) -> dict[str, SaleFacts]:
    """Default sale price and primary barcode for one page of medications.

    Two statements for the whole page, not two per row: the list already runs one
    query for the rows, one for branch stock and these two, whatever the page
    size.

    The price is the level the POS would sell: the default-sale level first, then
    the shallowest sellable one - the same ORDER BY as
    `services/catalog_alternatives._CANDIDATE_COLUMNS`, so "the price" cannot
    mean two different things on two screens.

    The barcode is the one marked primary, else the first recorded. A medication
    with no barcode keeps None and the column stays out of the table, rather than
    printing an empty box that looks like missing data.
    """
    ids = list(dict.fromkeys(medication_ids))
    if not ids:
        return {}

    price_sq = default_sale_price_subquery(medication_ids=ids)
    price_rows = (
        await session.execute(
            select(price_sq.c.medication_id, price_sq.c.selling_price, price_sq.c.packaging_id)
        )
    ).all()
    prices: dict[str, Decimal] = {}
    levels: dict[str, str] = {}
    for med_id, price, packaging_id in price_rows:
        prices[str(med_id)] = price
        if packaging_id is not None:
            levels[str(med_id)] = str(packaging_id)

    barcode_rows = (
        await session.execute(
            select(MedicationBarcode.medication_id, MedicationBarcode.barcode)
            .where(
                MedicationBarcode.medication_id.in_(ids),
                MedicationBarcode.is_deleted.is_(False),
            )
            .order_by(
                MedicationBarcode.medication_id,
                MedicationBarcode.is_primary.desc(),
                MedicationBarcode.barcode.asc(),
            )
        )
    ).all()
    barcodes: dict[str, str] = {}
    for med_id, barcode in barcode_rows:
        barcodes.setdefault(str(med_id), barcode)

    return {
        str(med_id): SaleFacts(
            selling_price=prices.get(str(med_id)),
            primary_barcode=barcodes.get(str(med_id)),
            packaging_id=levels.get(str(med_id)),
        )
        for med_id in ids
    }


async def shelf_map(
    session: AsyncSession, *, branch_id: uuid.UUID, medication_ids: Collection[uuid.UUID]
) -> dict[str, str | None]:
    """Each medication's shelf slot at one branch, for one page of the catalogue.

    `branch_inventory` has no ORM model - it is read and written by raw SQL in inventory_service -
    so
    this is one statement for the whole page rather than a query per row, and it is scoped to the
    branch
    whose stock the same page is showing. A product with no row keeps None and the column says the
    slot
    is not recorded; a slot is a physical place, and "we do not know where this is" is not "it is
    nowhere".
    """
    ids = list(dict.fromkeys(medication_ids))
    if not ids:
        return {}
    rows = (
        await session.execute(
            text(
                "SELECT medication_id, shelf_location FROM branch_inventory "
                "WHERE branch_id = :branch_id AND NOT is_deleted AND medication_id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"branch_id": branch_id, "ids": ids},
        )
    ).all()
    return {str(med_id): slot for med_id, slot in rows}


def _quantity_text(value: Decimal | None) -> str:
    """`12` not `12.000`: the column prints what a pharmacist would write."""
    quantity = Decimal(0) if value is None else Decimal(value)
    return format(quantity.normalize(), "f")


def with_sale_facts(
    rows: list[dict[str, object]],
    *,
    stock: Mapping[str, Decimal],
    facts: Mapping[str, SaleFacts],
    shelf: Mapping[str, str | None] | None = None,
    received: Collection[str] | None = None,
) -> list[dict[str, object]]:
    """Add on_hand / selling_price / primary_barcode to serialised rows.

    A medication with no batch at this branch is 0, not missing: "how many do we
    have here" has an answer and the answer is none. A price nobody recorded
    stays None, because 0.00 is a claim about money and this is not one.

    Pure on purpose - it is the half of the overlay that can be checked without a
    database.
    """
    out: list[dict[str, object]] = []
    for row in rows:
        med_id = str(row["id"])
        merged = dict(row)
        merged["on_hand"] = _quantity_text(stock.get(med_id))
        found = facts.get(med_id)
        price = found.selling_price if found is not None else None
        merged["selling_price"] = None if price is None else str(price)
        merged["primary_barcode"] = None if found is None else found.primary_barcode
        merged["selling_packaging_id"] = None if found is None else found.packaging_id
        # THE SHELF IS THIS BRANCH'S SLOT, and absent is not empty: a product with no
        # branch_inventory row
        # has no slot recorded, which the screen says in words. A None here is "not recorded"; a
        # slot that
        # was cleared is also None, and the two read the same to a pharmacist who has to put the box
        # somewhere, so the column states the absence either way.
        merged["shelf_location"] = None if shelf is None else shelf.get(med_id)
        # NEVER RECEIVED IS NOT ZERO ON HAND. A product with no batch row and no cache row at this
        # branch has not been received yet; a product received and sold out has batch rows at 0
        # and a cache row, and is empty. Both print 0 in a quantity column, and a pharmacist who
        # reads "0" on a product they have never received goes looking for stock that was never
        # ordered. None means the caller did not ask (the pure-function tests), so the key is
        # absent rather than false.
        if received is not None:
            merged["received"] = med_id in received
            merged["never_received"] = med_id not in received
        out.append(merged)
    return out


def _base_query() -> Select[tuple[Medication]]:
    return select(Medication).where(Medication.is_deleted.is_(False))


#: The columns the catalogue list may be ordered by. The screen's own headers,
#: in the order the screen shows them - not an alphabetical list of column names.
SORT_KEYS = ("name", "manufacturer", "on_hand", "selling_price")
DEFAULT_SORT = "name"
SORT_DIRECTIONS = ("asc", "desc")


def _sort_key_expression(sort: str) -> Any:
    """The SQL key for one sortable column, or a ValueError for anything else.

    `name` is the identity column: the Arabic trade name, falling back to the
    trade name for the rows that have none - the same string the cell renders, so
    the order is of what a reader sees.
    """
    if sort == "name":
        return column("name_sort_key")
    if sort == "manufacturer":
        return func.arabic_search_fold(func.coalesce(Medication.manufacturer, ""))
    raise ValueError(f"no sort key expression for {sort!r}")


def _apply_sort(
    stmt: Select[tuple[Medication]],
    *,
    sort: str | None,
    direction: str,
    branch_id: uuid.UUID | None,
) -> Select[tuple[Medication]]:
    """Order the unfiltered catalogue by a column the screen actually shows.

    Every key falls back to the name key, so two rows with the same maker or the
    same price still have one stable order instead of the database's whim - which
    is what makes paging through a catalogue consistent rather than re-shuffling
    at every boundary.

    Stock and price are joins, not post-sorts in the page: a post-sort can only
    order the 51 rows that arrived, so "cheapest" would mean "cheapest of this
    page" and the pager would walk through a list that is not ordered at all.
    """
    key = sort or DEFAULT_SORT
    descending = direction == "desc"
    # ARABIC-NAMED ROWS FIRST, ALWAYS. A row with no Arabic name renders its Latin
    # trade name, and Latin sorts before Arabic in every collation the product can
    # rely on - so without this bucket the top of a 27,617-row Arabic catalogue is
    # the 1,712 rows whose names the reader cannot scan in the order they are
    # reading. Inside each bucket the order is the displayed string, folded.
    # THE SAME PREDICATE AS THE COVERAGE COUNT, ONE DEFINITION. This bucket decides which rows
    # sort first as "Arabic-named", and it tested a filled field - so a Latin placeholder typed
    # into the Arabic field sorted into the Arabic bucket, and the list would lead with rows a
    # reader cannot scan in the order they are reading. `_NO_ARABIC_NAME` requires an Arabic
    # letter, and a count and an order that disagree about the same rule is the defect this
    # single definition prevents.
    no_arabic_name = _NO_ARABIC_NAME
    tie = [no_arabic_name.asc(), column("name_sort_key").asc(), Medication.trade_name.asc()]
    if key == "on_hand":
        if branch_id is None:
            # No branch resolves for this caller, so there is no stock figure to
            # order by; the name order is the honest fallback rather than a
            # column of zeroes pretending to be a sort.
            return stmt.order_by(*tie)
        stock = inventory_service.sellable_stock_subquery(branch_id)
        on_hand = func.coalesce(stock.c.on_hand, 0)
        return stmt.outerjoin(stock, stock.c.medication_id == Medication.id).order_by(
            on_hand.desc() if descending else on_hand.asc(), *tie
        )
    if key == "selling_price":
        price = default_sale_price_subquery()
        selling = price.c.selling_price
        # A price nobody recorded is not zero: it goes last in both directions,
        # because "no price" is not the cheapest thing on the shelf.
        return stmt.outerjoin(price, price.c.medication_id == Medication.id).order_by(
            selling.is_(None).asc(),
            selling.desc() if descending else selling.asc(),
            *tie,
        )
    if key == "manufacturer":
        # Rows with no maker go last in both directions, for the same reason.
        maker = _sort_key_expression("manufacturer")
        return stmt.order_by(
            Medication.manufacturer.is_(None).asc(),
            maker.desc() if descending else maker.asc(),
            *tie,
        )
    name = _sort_key_expression("name")
    return stmt.order_by(
        no_arabic_name.asc(),
        name.desc() if descending else name.asc(),
        Medication.trade_name.desc() if descending else Medication.trade_name.asc(),
    )


async def list_medications(
    session: AsyncSession,
    *,
    search: str | None,
    skip: int,
    limit: int,
    sort: str | None = None,
    direction: str = "asc",
    branch_id: uuid.UUID | None = None,
) -> tuple[list[Medication], int]:
    """One page of the catalogue.

    `sort` applies to the UNFILTERED list only. A search is ordered by how well it
    matched - the layers in catalog_search decide that, and re-ordering the hits
    by name would throw away the ranking that made the search useful. The router
    reports that to the screen rather than silently ignoring the parameter.
    """
    capped = min(max(limit, 1), MAX_PAGE_SIZE)
    if not search:
        total = (
            await session.execute(
                select(func.count(Medication.id)).where(Medication.is_deleted.is_(False))
            )
        ).scalar_one()
        stmt = _apply_sort(_base_query(), sort=sort, direction=direction, branch_id=branch_id)
        rows = (await session.execute(stmt.offset(max(skip, 0)).limit(capped))).scalars().all()
        return list(rows), total

    # --- Layered search (catalog_search): FTS first, then prefix, substring,
    # similarity and a bounded edit-distance sweep. Each layer is its own
    # indexed statement and the layer is the primary rank, so a real name match
    # can never be pushed below an alphabetic coincidence. The list endpoint
    # keeps inactive items findable (a catalog manager searches them too); the
    # POS overlay passes active_only=True.
    hits = await catalog_search.search_medication_ids(
        session, query=search, limit=capped, active_only=False
    )
    if not hits:
        return [], 0
    order = {hit.medication_id: position for position, hit in enumerate(hits)}
    rows = list(
        (await session.execute(_base_query().where(Medication.id.in_(order.keys()))))
        .scalars()
        .all()
    )
    rows.sort(key=lambda med: order[med.id])
    return rows, len(rows)


# «أسماء عربية» COUNTS ARABIC, NOT A FILLED FIELD. Measured while answering a question about the
# coverage line after an import: the count was `trade_name_ar IS NOT NULL`, so a row whose Arabic
# field held Latin text counted as having an Arabic name, and the line above the table would report
# a catalogue that reads Arabic when it does not. A name counts only if it contains an Arabic
# letter; anything else - NULL, an empty string, a Latin placeholder typed into the wrong field -
# counts as no Arabic name, which is the fact the line is claiming.
_ARABIC_LETTER = "[ء-ي]"
_HAS_ARABIC_NAME = Medication.trade_name_ar.op("~")(_ARABIC_LETTER)
_NO_ARABIC_NAME = or_(
    Medication.trade_name_ar.is_(None), ~Medication.trade_name_ar.op("~")(_ARABIC_LETTER)
)


async def arabic_coverage(
    session: AsyncSession, *, search: str | None = None, limit: int = MAX_PAGE_SIZE
) -> tuple[int, int]:
    """How many items carry an Arabic name, and how many do not.

    Counted over the SAME filter the list is showing: with a search active it
    counts the hits that search produced, and with none it counts the catalogue.
    A separate count with its own filter would drift from the table above it, and
    a number that disagrees with the rows on screen is worse than no number.
    """

    if not search:
        rows = (
            await session.execute(
                select(
                    func.count(Medication.id).filter(_HAS_ARABIC_NAME),
                    func.count(Medication.id).filter(_NO_ARABIC_NAME),
                ).where(Medication.is_deleted.is_(False))
            )
        ).one()
        return int(rows[0]), int(rows[1])

    hits = await catalog_search.search_medication_ids(
        session, query=search, limit=limit, active_only=False
    )
    if not hits:
        return 0, 0
    ids = [hit.medication_id for hit in hits]
    rows = (
        await session.execute(
            select(
                func.count(Medication.id).filter(_HAS_ARABIC_NAME),
                func.count(Medication.id).filter(_NO_ARABIC_NAME),
            ).where(Medication.id.in_(ids), Medication.is_deleted.is_(False))
        )
    ).one()
    return int(rows[0]), int(rows[1])


async def get_medication(session: AsyncSession, medication_id: uuid.UUID) -> Medication:
    med = (
        await session.execute(_base_query().where(Medication.id == medication_id))
    ).scalar_one_or_none()
    if med is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Medication not found.")
    return med


async def get_packaging(
    session: AsyncSession, medication_id: uuid.UUID
) -> list[MedicationPackaging]:
    return list(
        (
            await session.execute(
                select(MedicationPackaging)
                .where(
                    MedicationPackaging.medication_id == medication_id,
                    MedicationPackaging.is_deleted.is_(False),
                )
                .order_by(MedicationPackaging.level)
            )
        )
        .scalars()
        .all()
    )


async def get_barcodes(session: AsyncSession, medication_id: uuid.UUID) -> list[MedicationBarcode]:
    return list(
        (
            await session.execute(
                select(MedicationBarcode)
                .where(
                    MedicationBarcode.medication_id == medication_id,
                    MedicationBarcode.is_deleted.is_(False),
                )
                .order_by(MedicationBarcode.created_at, MedicationBarcode.id)
            )
        )
        .scalars()
        .all()
    )


def pack_factor(levels: dict[int, Decimal | None], level: int) -> Decimal | None:
    """How many smallest units one unit of `level` holds, from a medication's own level map.

    The pure form of :func:`smallest_unit_factor`: the product of ``qty_in_parent`` over every
    DEEPER level, or None when a pack size on the way down is not recorded. Two copies of this rule
    is a defect waiting for the day they disagree, so the SQL-shaped reader below and every caller
    that already holds a level map come through here.

    THE COLUMN IT REPLACES. ``medication_packaging.content_in_base_units`` looks like this number
    and is not: it was backfilled once (20261223001400) for the rows that existed then, so a
    packaging row created afterwards carries 1.000 whatever its chain says. Anything that reads it
    multiplies a quantity by one and looks plausible. Derive, do not read.
    """
    total = Decimal(1)
    for deeper in sorted(levels):
        if deeper <= level:
            continue
        parent = levels[deeper]
        if parent is None:
            return None
        total *= Decimal(parent)
    return total


async def levels_by_medication(
    session: AsyncSession, medication_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, dict[int, Decimal | None]]:
    """``medication_id -> {level: qty_in_parent}`` for the medications asked for, in one query."""
    ids = set(medication_ids)
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(
                MedicationPackaging.medication_id,
                MedicationPackaging.level,
                MedicationPackaging.qty_in_parent,
            ).where(
                MedicationPackaging.medication_id.in_(ids),
                MedicationPackaging.is_deleted.is_(False),
            )
        )
    ).all()
    levels: dict[uuid.UUID, dict[int, Decimal | None]] = {}
    for medication_id, level, qty_in_parent in rows:
        levels.setdefault(medication_id, {})[level] = qty_in_parent
    return levels


async def smallest_unit_factor(
    session: AsyncSession, medication_id: uuid.UUID, level: int
) -> Decimal:
    """How many smallest units one unit of `level` contains.

    factor(level) = product of qty_in_parent over all DEEPER levels
    (box=1: strips/box x tablets/strip; tablet=deepest: 1). Shared by every
    flow that touches the batch ledger (sales & purchase receiving) — batches
    are always stored in the smallest unit (CLAUDE.md inventory rules).
    """
    stmt = (
        select(MedicationPackaging.level, MedicationPackaging.qty_in_parent)
        .where(
            MedicationPackaging.medication_id == medication_id,
            MedicationPackaging.is_deleted.is_(False),
            MedicationPackaging.level > level,
        )
        .order_by(MedicationPackaging.level)
    )
    factor = Decimal(1)
    for deeper_level, qty_in_parent in (await session.execute(stmt)).all():
        if qty_in_parent is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=f"qty_in_parent missing for packaging level {deeper_level}.",
            )
        factor *= Decimal(qty_in_parent)
    return factor


def _apply_fields(med: Medication, values: dict[str, Any]) -> list[str]:
    changed = []
    for field in _MED_FIELDS:
        if field in values and values[field] is not None and getattr(med, field) != values[field]:
            setattr(med, field, values[field])
            changed.append(field)
    return changed


async def _ensure_name_free(
    session: AsyncSession, *, name_key: str, exclude_id: uuid.UUID | None = None
) -> None:
    """Refuse a trade name another live medication already owns.

    The partial unique index on name_key is the last line of defence; this check
    is what turns the collision into a named error instead of a raw unique
    violation. Both run: the check alone cannot survive two concurrent writers,
    and the index alone cannot say what went wrong.
    """
    stmt = select(Medication.id).where(
        Medication.name_key == name_key, Medication.is_deleted.is_(False)
    )
    if exclude_id is not None:
        stmt = stmt.where(Medication.id != exclude_id)
    if (await session.execute(stmt)).scalar_one_or_none() is not None:
        raise ApiError(
            ErrorCode.TRADE_NAME_TAKEN,
            409,
            message="Another medication already uses this trade name.",
        )


def _is_name_key_violation(exc: IntegrityError) -> bool:
    """True when the unique violation came from the name_key index."""
    return "uq_medications_name_key" in str(exc.orig)


async def create_medication(
    session: AsyncSession, *, actor: User, values: dict[str, Any]
) -> Medication:
    if not values.get("trade_name"):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="trade_name is required.")
    name_key = medication_name_key(values["trade_name"])
    await _ensure_name_free(session, name_key=name_key)
    med = Medication(
        trade_name=values["trade_name"],
        name_key=name_key,
        created_by=actor.id,
        updated_by=actor.id,
    )
    _apply_fields(med, values)
    session.add(med)
    try:
        await session.flush()
    except IntegrityError as exc:
        if _is_name_key_violation(exc):
            raise ApiError(
                ErrorCode.TRADE_NAME_TAKEN,
                409,
                message="Another medication already uses this trade name.",
            ) from exc
        raise
    await ddi_service.sync_medication_ingredients_from_catalog(session, med, actor_id=actor.id)
    await session.flush()
    await session.refresh(med)
    return med


async def update_medication(
    session: AsyncSession, *, actor: User, med: Medication, values: dict[str, Any]
) -> Medication:
    # The duplicate check runs BEFORE the rename is applied to the object: the
    # query inside it autoflushes, and a trade_name already set on the instance
    # would go out with the new key and hit the index as a raw IntegrityError
    # instead of the named error this is here to produce.
    if values.get("trade_name") is not None:
        new_key = medication_name_key(values["trade_name"])
        if new_key != med.name_key:
            await _ensure_name_free(session, name_key=new_key, exclude_id=med.id)
    changed = _apply_fields(med, values)
    if changed:
        med.updated_by = actor.id
    synced = await ddi_service.sync_medication_ingredients_from_catalog(
        session, med, actor_id=actor.id
    )
    if changed or synced:
        await session.flush()
        await session.refresh(med)
    return med


async def soft_delete_medication(session: AsyncSession, *, actor: User, med: Medication) -> None:
    med.is_deleted = True
    med.updated_by = actor.id
    await audit_service.record(
        session,
        AuditAction.MEDICATION_DELETED,
        actor=actor,
        entity_type="medication",
        entity_id=med.id,
        metadata={"trade_name": med.trade_name},
    )
    await session.flush()


def _validate_levels(levels: list[PackagingLevelIn]) -> None:
    if not levels:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="At least one level.")
    nums = [level.level for level in levels]
    if len(set(nums)) != len(nums):
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Duplicate level.")
    defaults = [level for level in levels if level.is_default_sale]
    if len(defaults) > 1:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="One default sale level only.")
    deepest = max(nums)
    for level in levels:
        if level.selling_price < 0:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Negative price.")
        # Conversion math needs qty_in_parent on every level below the top one.
        if level.level != min(nums) and level.qty_in_parent is None:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                422,
                message=f"qty_in_parent required for level {level.level}.",
            )
        if level.level == deepest and not level.is_sellable and len(levels) == 1:
            raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="No sellable level.")
    # A PACK'S WORTH CANNOT COST MORE THAN THE PACK. The database has enforced this since
    # 20261223001400 and its trigger message begins "E-PACK-003: ...", but nothing above it did: on
    # 28 Dec 2026 a PUT of 24 tablets at 1.10 against a 24.00 pack left this function clean, the
    # trigger refused, and the screen was shown 500 E-SYS-001 "Unexpected error." with an
    # incident id.
    # The owner correcting the price is the one person who can fix it. This is the pre-check, so the
    # ordinary case never reaches a DBAPIError; the trigger stays as the backstop for a write that
    # does not pass through here (an import, a repair, a direct UPDATE).
    # THE PACK IS THE SHALLOWEST LEVEL, not the deepest: level 1 holds the whole pack and level 2
    # is what it divides into. Measured the hard way - the first version of this check asked the
    # deepest level for its price and skipped it, so the database was still the one refusing.
    level_map = {level.level: level.qty_in_parent for level in levels}
    pack_level = min(level_map)
    pack_price = next(level.selling_price for level in levels if level.level == pack_level)
    pack_factor_total = pack_factor(level_map, pack_level)
    for level in levels:
        if level.level == pack_level or pack_factor_total is None:
            continue
        # HOW MANY OF THIS LEVEL MAKE ONE PACK. Derived through the same helper every other caller
        # uses, because a second copy of the conversion is a defect waiting for the day
        # they disagree.
        own_factor = pack_factor(level_map, level.level)
        if own_factor is None or own_factor == 0:
            continue
        per_pack = pack_factor_total / own_factor
        if level.selling_price * per_pack > pack_price:
            raise ApiError(
                ErrorCode.PACK_UNIT_PRICE_ABOVE_CAP,
                422,
                message=(
                    f"A pack at {level.selling_price} per unit of level {level.level} costs "
                    f"{level.selling_price * per_pack}, more than the pack's {pack_price}."
                ),
                details={
                    "level": level.level,
                    "unit_price": str(level.selling_price),
                    "units_in_pack": str(per_pack),
                    "pack_price": str(pack_price),
                },
            )


async def upsert_packaging(
    session: AsyncSession,
    *,
    actor: User,
    med: Medication,
    levels: list[PackagingLevelIn],
    price_source: str = "manual",
    commit: bool = True,
) -> list[MedicationPackaging]:
    """Create/update the medication's levels; price changes write history rows.

    ``commit=False`` leaves the transaction to the caller, the same way
    ``catalog_price_service.record_price`` and ``sales_service.create_sale``
    already do. The cutover import needs it: the pack is part of the same unit of
    work as the stock it makes sellable, not a commit of its own.
    """
    _validate_levels(levels)
    existing = {p.level: p for p in await get_packaging(session, med.id)}

    for level_in in levels:
        row = existing.get(level_in.level)
        if row is None:
            row = MedicationPackaging(
                medication_id=med.id,
                level=level_in.level,
                unit_id=level_in.unit_id,
                name_ar=level_in.name_ar,
                qty_in_parent=level_in.qty_in_parent,
                selling_price=level_in.selling_price,
                is_sellable=level_in.is_sellable,
                is_default_sale=level_in.is_default_sale,
                price_source=price_source,
                created_by=actor.id,
            )
            session.add(row)
            await session.flush()
            session.add(
                MedicationPriceHistory(
                    medication_id=med.id,
                    packaging_id=row.id,
                    old_price=None,
                    new_price=level_in.selling_price,
                    price_source=price_source,
                    created_by=actor.id,
                )
            )
        else:
            if row.selling_price != level_in.selling_price:
                session.add(
                    MedicationPriceHistory(
                        medication_id=med.id,
                        packaging_id=row.id,
                        old_price=row.selling_price,
                        new_price=level_in.selling_price,
                        price_source=price_source,
                        created_by=actor.id,
                    )
                )
                row.selling_price = level_in.selling_price
                row.price_source = price_source
                row.price_updated_at = func.now()
            row.unit_id = level_in.unit_id
            row.name_ar = level_in.name_ar
            row.qty_in_parent = level_in.qty_in_parent
            row.is_sellable = level_in.is_sellable
            row.is_default_sale = level_in.is_default_sale
            row.updated_by = actor.id

    if commit:
        await session.flush()
    return await get_packaging(session, med.id)


async def add_barcode(
    session: AsyncSession,
    *,
    actor: User,
    med: Medication,
    barcode: str,
    barcode_type: str,
    packaging_id: uuid.UUID | None,
    is_primary: bool,
) -> MedicationBarcode:
    """Attach a barcode to a product - unless it identifies nothing.

    THIS IS THE WRITE PATH, so the placeholder rule belongs here and not only in the importer.
    `pilot_import.usable_barcode` turned 12345678 into absence on the import path while this
    function stored whatever it was handed, so the same placeholder a pharmacist typed, or a
    workbook carried through another path, became a real barcode a scan would match. One
    definition (`is_placeholder_barcode`), asked here, means every path applies it.
    """
    if is_placeholder_barcode(barcode):
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            422,
            message=(
                "That barcode identifies nothing (12345678 and repeated digits are placeholders), "
                "so it is not stored: a scan would match the wrong medicine."
            ),
            details={"barcode": barcode},
        )
    taken = (
        await session.execute(
            select(MedicationBarcode.id).where(MedicationBarcode.barcode == barcode)
        )
    ).scalar_one_or_none()
    if taken is not None:
        raise ApiError(ErrorCode.BARCODE_TAKEN, 409)
    row = MedicationBarcode(
        medication_id=med.id,
        barcode=barcode,
        barcode_type=barcode_type,
        packaging_id=packaging_id,
        is_primary=is_primary,
        created_by=actor.id,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return row


async def remove_barcode(
    session: AsyncSession, *, actor: User, med: Medication, barcode_id: uuid.UUID
) -> None:
    row = (
        await session.execute(
            select(MedicationBarcode).where(
                MedicationBarcode.id == barcode_id,
                MedicationBarcode.medication_id == med.id,
                MedicationBarcode.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 404, message="Barcode not found.")
    row.is_deleted = True
    row.updated_by = actor.id
    await session.flush()


async def find_by_gtin(session: AsyncSession, gtin: str) -> Medication | None:
    """Resolve a medication by GTIN (2D code) — medications.gtin OR a stored barcode."""
    med = (await session.execute(_base_query().where(Medication.gtin == gtin))).scalar_one_or_none()
    if med is not None:
        return med
    via_barcode = (
        await session.execute(
            select(MedicationBarcode.medication_id).where(
                MedicationBarcode.barcode == gtin, MedicationBarcode.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if via_barcode is None:
        return None
    return await get_medication(session, via_barcode)
