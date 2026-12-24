"""Packaging levels and the derived unit allocation — pure arithmetic, no database.

WHY THIS MODULE EXISTS. An imported medicine used to get exactly ONE packaging level:
the release pipeline created a single row at level 1 and named it after whatever unit
the product's name mentioned. So a box of 20 tablets called "… 20 TAB" became one level
named «قرص» carrying the BOX price, which says one tablet costs the price of the box,
and the POS unit select rendered a one-option control because a level switch needs two.

THE MODEL THIS MODULE IMPLEMENTS, and the reason each part is not a preference:

  * The PACK is the only priced, registered and claimable level. EDA pricing decision
    480/2026 Art. 12 prices "per the registered pack" and Art. 14 forbids selling at a
    price that is not in the notice, so a strip or a tablet has no lawful price of its
    own. A lower level's figure is therefore a DERIVED ALLOCATION: exact division of
    the pack price, floored to the piastre so that a whole pack's worth of unit sales
    can never sum past the pack price, and it is never stored or shown as a price the
    authority set.
  * Quantity is held in BASE UNITS whatever level was sold, because the regulator's
    caps are written in treatment duration (one month's supply for misuse-prone
    products, 30-day ceilings for narcotics), and "3 boxes" cannot express "10 days".
  * The workbook carries no pack-size column. A size read out of a product name is a
    SUGGESTION a pharmacist confirms, never a fact, and a medicine whose name yields
    nothing keeps one level and says why.

Nothing here writes a row: `release.py` owns the transaction and the catalog services
own the records. This module decides the shape, so the arithmetic that carries the
product-liability line can be tested without a database.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Final

#: The smallest unit money is stored in (NUMERIC(12,2)). An allocation is a whole
#: number of piastres for the same reason every other price is (docs/money-rounding.md).
PIASTRE: Final = Decimal("0.01")

#: The unit a pack is named by when the file does not name a smaller one.
PACK_UNIT: Final = "box"

#: Units that count the things inside a pack. A name that says "20 tablets" means the
#: pack holds 20 of them, so the tablet is the base unit and the pack sits above it.
BASE_COUNT_UNITS: Final = frozenset({"tablet", "capsule", "piece", "sachet"})

#: Containers a pack is split into in a pharmacy, whose own content the file never
#: states. "3 strips" gives a pack of 3 strips; how many tablets a strip holds is not
#: in the row, so the strip becomes the base unit and the gap is named.
SPLITTABLE_CONTAINERS: Final = frozenset({"strip", "blister"})

#: Containers that ARE the pack: nothing is sold out of a sealed bottle, tube, vial or
#: ampoule by the piece, so the pack is the only level there can be.
SEALED_CONTAINERS: Final = frozenset({"bottle", "tube", "vial", "ampoule"})

#: Units that measure rather than count. "100 ml" is how much the pack holds, not how
#: many of anything, so it can never become a sellable level.
MEASURED_UNITS: Final = frozenset({"ml", "l", "mg", "g"})

#: Why a medicine carries a single level. Stored on the row, so the answer is in the
#: data rather than in a reader's assumption.
SINGLE_LEVEL_REASONS: Final[Mapping[str, str]] = {
    "no_pack_size_in_source": (
        "The source names no pack size or unit, so the pack is the only level that can be stated."
    ),
    "measured_product": (
        "The pack is measured (a volume or a mass), not counted, so it is sold whole."
    ),
    "sealed_container": (
        "The pack is a sealed container (bottle, tube, vial, ampoule); nothing is sold out of it."
    ),
    "pack_is_the_smallest_unit": "The pack is itself the smallest unit the source names.",
    "pack_size_ambiguous": (
        "The name gives a pack size of one or names two units, so no lower level can be derived."
    ),
}

#: Where a pack's content came from. A size read out of a name is a suggestion.
CONTENT_FROM_HINT: Final = "hint_from_name"
CONTENT_CONFIRMED: Final = "pharmacist_confirmed"

#: The two ways a level can carry a figure. `registered_pack` is a price the authority
#: set for the pack; `derived_allocation` is arithmetic over it and must never be read
#: as a price of its own.
REGISTERED_PACK: Final = "registered_pack"
DERIVED_ALLOCATION: Final = "derived_allocation"


def unit_name_ar(code: str) -> str:
    """The Arabic name of a unit code, as the unit dictionary spells it."""
    return {
        "tablet": "قرص",
        "capsule": "كبسولة",
        "strip": "شريط",
        "box": "علبة",
        "blister": "بليستر",
        "bottle": "زجاجة",
        "vial": "فيال",
        "ampoule": "أمبولة",
        "sachet": "أكياس",
        "tube": "أنبوب",
        "piece": "قطعة",
        "ml": "مل",
        "l": "لتر",
        "mg": "مج",
        "g": "جم",
    }.get(code, code)


def unit_name_en(code: str) -> str:
    """The English name of a unit code."""
    return {
        "tablet": "Tablet",
        "capsule": "Capsule",
        "strip": "Strip",
        "box": "Box",
        "blister": "Blister",
        "bottle": "Bottle",
        "vial": "Vial",
        "ampoule": "Ampoule",
        "sachet": "Sachet",
        "tube": "Tube",
        "piece": "Piece",
        "ml": "Millilitre",
        "l": "Litre",
        "mg": "Milligram",
        "g": "Gram",
    }.get(code, code.title())


@dataclass(frozen=True)
class UnitAllocation:
    """One lower level's share of a pack price. Arithmetic, not a price list.

    `unallocated_remainder` is what the floor leaves behind, stated rather than
    silently dropped: the sum of a whole pack's worth of unit sales is
    `allocated_total`, which is at most `pack_price` and never more.
    """

    pack_price: Decimal
    pack_content: Decimal
    unit_price: Decimal
    allocated_total: Decimal
    unallocated_remainder: Decimal

    @property
    def within_cap(self) -> bool:
        return self.allocated_total <= self.pack_price


def derive_unit_allocation(pack_price: Decimal, pack_content: Decimal) -> UnitAllocation:
    """Split a pack price across the units in the pack, capped at the pack price.

    Floored to the piastre, not rounded: rounding up can make a pack's worth of unit
    sales cost more than the pack, and 480/2026 Art. 14 makes a price above the notice
    a violation. When the division is exact the total IS the pack price (45.00 across
    3 strips is 15.00 each); when it is not, the remainder is recorded (45.00 across
    24 tablets is 1.87 each, 44.88 in total, 0.12 unallocated).

    A content of one or less is refused rather than answered: there is nothing to
    split, and a "unit price" equal to the pack price is the defect this replaces.
    """
    price = Decimal(pack_price)
    content = Decimal(pack_content)
    if price < 0:
        raise ValueError("A pack price cannot be negative.")
    if content <= 1:
        raise ValueError(
            "A pack holding one unit or less has no lower level to allocate a price to."
        )
    try:
        unit_price = (price / content).quantize(PIASTRE, rounding=ROUND_FLOOR)
    except InvalidOperation as exc:  # pragma: no cover - Decimal refuses only bad input
        raise ValueError(f"Cannot divide {price} across {content} units.") from exc
    # EVERY QUANTIZE HERE NAMES ITS MODE, because the default is half-even and half-even on a
    # piastre is not what a receipt expects (docs/money-rounding.md, and apps/api/scripts/
    # check-money-rounding.py enforces it). Two modes, deliberately:
    #
    #   the pack price is money the customer pays -> ROUND_HALF_UP, the repo's money convention;
    #   the allocation is DOWN -> ROUND_FLOOR, so unit prices can never add up to more than the
    #   pack price and the remainder below stays non-negative.
    #
    # The product and the difference are exact to the piastre already, so the mode on those two is
    # a statement rather than a decision - which is exactly what the check asks for.
    allocated = (unit_price * content).quantize(PIASTRE, rounding=ROUND_FLOOR)
    pack_price = price.quantize(PIASTRE, rounding=ROUND_HALF_UP)
    return UnitAllocation(
        pack_price=pack_price,
        pack_content=content,
        unit_price=unit_price,
        allocated_total=allocated,
        unallocated_remainder=(pack_price - allocated).quantize(PIASTRE, rounding=ROUND_HALF_UP),
    )


@dataclass(frozen=True)
class PlannedLevel:
    """One packaging level as the importer will write it."""

    level: int
    unit_code: str
    name_ar: str
    qty_in_parent: Decimal | None
    content_in_base_units: Decimal
    price_kind: str
    selling_price: Decimal


@dataclass(frozen=True)
class PackPlan:
    """The levels one imported row becomes, plus what could not be stated."""

    levels: tuple[PlannedLevel, ...]
    pack_unit: str
    base_unit: str
    pack_content: Decimal | None
    content_source: str | None
    single_level_reason: str | None
    allocation: UnitAllocation | None
    note: str

    @property
    def is_single_level(self) -> bool:
        return len(self.levels) == 1

    @property
    def base_level(self) -> PlannedLevel | None:
        """The level a quantity in base units is counted at."""
        return self.levels[-1] if len(self.levels) > 1 else None


def plan_pack_levels(
    *,
    hint: tuple[Decimal, str] | None,
    pack_price: Decimal,
    unit_names: Mapping[str, str] | None = None,
) -> PackPlan:
    """Turn one pack price and one name-derived hint into real packaging levels.

    `hint` is `(size, unit_code)` as `normalize.extract_pack_hint` reads it out of a
    product name, or None when the name yields nothing. The pack is ALWAYS the level
    that carries the price; a second level appears only when the hint states a count
    of things inside the pack, and then its price is a derived allocation.
    """
    names = unit_names or {}
    price = Decimal(pack_price).quantize(PIASTRE, rounding=ROUND_HALF_UP)
    pack_name = names.get(PACK_UNIT, unit_name_ar(PACK_UNIT))
    pack_level = PlannedLevel(
        level=1,
        unit_code=PACK_UNIT,
        name_ar=pack_name,
        qty_in_parent=None,
        content_in_base_units=Decimal(1),
        price_kind=REGISTERED_PACK,
        selling_price=price,
    )

    def single(reason: str, note: str, content: Decimal | None = None) -> PackPlan:
        return PackPlan(
            levels=(pack_level,),
            pack_unit=PACK_UNIT,
            base_unit=PACK_UNIT,
            pack_content=content,
            content_source=None,
            single_level_reason=reason,
            allocation=None,
            note=note,
        )

    if hint is None:
        return single(
            "no_pack_size_in_source",
            "The source names no pack size, so the medicine keeps one level: the pack.",
        )

    size, unit_code = hint
    size = Decimal(size)
    unit_code = str(unit_code)

    if unit_code in MEASURED_UNITS:
        # The pack holds 100 ml; how many of anything it holds is not a count, and
        # nothing is sold by the millilitre out of a bottle at the counter.
        return single(
            "measured_product",
            f"The pack is measured ({size} {unit_code}), not counted; it stays one level.",
            content=size,
        )
    if unit_code == PACK_UNIT:
        return single(
            "pack_is_the_smallest_unit",
            "The name's unit IS the pack, so there is no level below it.",
        )
    if unit_code in SEALED_CONTAINERS:
        return single(
            "sealed_container",
            f"The pack is a sealed {unit_code}; nothing is sold out of it by the piece.",
        )
    if size <= 1:
        return single(
            "pack_size_ambiguous",
            f"The name gives a pack size of {size}, so no lower level can be derived.",
        )
    if unit_code in SPLITTABLE_CONTAINERS:
        base_code = unit_code
        base_note = (
            f"The pack holds {size} {unit_code}s; how many tablets one holds is not in"
            " the file, so the base unit is the "
            f"{unit_code}."
        )
    elif unit_code in BASE_COUNT_UNITS:
        base_code = unit_code
        base_note = f"The pack holds {size} {unit_code}s, read from the product name."
    else:
        # An unknown count unit is not guessed into a level: the pack stays alone and
        # the reason is recorded, which is the honest answer.
        return single(
            "pack_size_ambiguous",
            f"The name counts the pack in {unit_code!r}, which the unit dictionary does"
            " not classify, so no lower level can be derived.",
        )

    allocation = derive_unit_allocation(price, size)
    base_name = names.get(base_code, unit_name_ar(base_code))
    levels = (
        PlannedLevel(
            level=1,
            unit_code=PACK_UNIT,
            name_ar=pack_name,
            qty_in_parent=None,
            content_in_base_units=size,
            price_kind=REGISTERED_PACK,
            selling_price=price,
        ),
        PlannedLevel(
            level=2,
            unit_code=base_code,
            name_ar=base_name,
            qty_in_parent=size,
            content_in_base_units=Decimal(1),
            price_kind=DERIVED_ALLOCATION,
            selling_price=allocation.unit_price,
        ),
    )
    return PackPlan(
        levels=levels,
        pack_unit=PACK_UNIT,
        base_unit=base_code,
        pack_content=size,
        content_source=CONTENT_FROM_HINT,
        single_level_reason=None,
        allocation=allocation,
        note=(
            f"{base_note} The {base_name} price is the pack price split {size} ways"
            f" ({allocation.unit_price} each, {allocation.unallocated_remainder}"
            " unallocated) and is not a price the authority set."
        ),
    )


def allocation_for_content(pack_price: Decimal, pack_content: Decimal) -> UnitAllocation | None:
    """The allocation a pack should carry now, or None when it can carry none.

    Used when a pack is repriced: the allocation has to follow the registered price,
    or a price cut would leave unit sales costing more than the pack.
    """
    content = Decimal(pack_content)
    if content <= 1:
        return None
    return derive_unit_allocation(pack_price, content)

