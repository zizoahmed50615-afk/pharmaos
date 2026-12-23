"""The packaging-level arithmetic, without a database.

These are the figures that carry the product-liability line, so they are tested where
they cannot be hidden behind a fixture: the pack is the only priced level, a lower
level's figure is an exact, floored division of the pack price, and a whole pack's
worth of unit sales can never cost more than the pack (EDA decision 480/2026 Art. 12
prices the registered pack; Art. 14 forbids selling at any other price).

The companion database tests (tests/test_packaging_levels_release.py) prove the same
rules are enforced by the schema rather than only by this module.
"""

from decimal import Decimal

import pytest

from pharmaos_api.services import packaging_levels as pl

# --------------------------- the allocation -------------------------------


def test_an_exact_division_sums_to_the_pack_price() -> None:
    """45.00 across 3 strips is 15.00 each, and 3 x 15.00 IS 45.00."""
    allocation = pl.derive_unit_allocation(Decimal("45.00"), Decimal("3"))
    assert allocation.unit_price == Decimal("15.00")
    assert allocation.allocated_total == Decimal("45.00")
    assert allocation.unallocated_remainder == Decimal("0.00")
    assert allocation.within_cap


def test_an_inexact_division_is_floored_and_never_exceeds_the_pack() -> None:
    """45.00 across 24 tablets: 1.875 rounds UP to 1.88, which would cost 45.12.

    The allocation is floored to 1.87 so a pack's worth is 44.88, and the 0.12 the
    floor leaves behind is recorded rather than dropped.
    """
    allocation = pl.derive_unit_allocation(Decimal("45.00"), Decimal("24"))
    assert allocation.unit_price == Decimal("1.87")
    assert allocation.allocated_total == Decimal("44.88")
    assert allocation.unallocated_remainder == Decimal("0.12")
    assert allocation.allocated_total <= allocation.pack_price


@pytest.mark.parametrize(
    ("pack_price", "content"),
    [
        ("45.00", "24"),
        ("12.50", "20"),
        ("7.99", "3"),
        ("0.99", "7"),
        ("100.00", "13"),
        ("1.00", "6"),
        ("0.01", "2"),
    ],
)
def test_no_quantity_of_units_ever_costs_more_than_one_pack(
    pack_price: str, content: str
) -> None:
    """The cap holds for every whole number of units up to a full pack.

    This is the assertion the rule exists for: a pharmacy that sells the whole pack
    tablet by tablet must not take more money than the pack is registered at.
    """
    allocation = pl.derive_unit_allocation(Decimal(pack_price), Decimal(content))
    for quantity in range(1, int(content) + 1):
        assert Decimal(quantity) * allocation.unit_price <= allocation.pack_price


def test_a_pack_of_one_has_nothing_to_split() -> None:
    with pytest.raises(ValueError):
        pl.derive_unit_allocation(Decimal("10.00"), Decimal("1"))
    with pytest.raises(ValueError):
        pl.derive_unit_allocation(Decimal("10.00"), Decimal("0"))


# ----------------------------- the plan ----------------------------------


def test_a_counted_pack_becomes_a_pack_and_a_base_unit() -> None:
    """'20 tablets' gives the pack at the pack price and the tablet at the allocation."""
    plan = pl.plan_pack_levels(
        hint=(Decimal("20"), "tablet"), pack_price=Decimal("12.00")
    )
    assert not plan.is_single_level
    assert plan.single_level_reason is None
    pack, tablet = plan.levels
    assert (pack.level, pack.unit_code, pack.price_kind) == (1, "box", pl.REGISTERED_PACK)
    assert pack.selling_price == Decimal("12.00")
    assert pack.content_in_base_units == Decimal("20")
    assert (tablet.level, tablet.unit_code, tablet.price_kind) == (
        2,
        "tablet",
        pl.DERIVED_ALLOCATION,
    )
    assert tablet.qty_in_parent == Decimal("20")
    assert tablet.content_in_base_units == Decimal(1)
    assert tablet.selling_price == Decimal("0.60")
    assert plan.allocation is not None
    assert plan.allocation.allocated_total == Decimal("12.00")
    assert plan.content_source == pl.CONTENT_FROM_HINT


def test_a_strip_pack_names_the_gap_it_cannot_fill() -> None:
    """'3 strips' makes the strip the base unit, and says the tablets are unknown."""
    plan = pl.plan_pack_levels(hint=(Decimal("3"), "strip"), pack_price=Decimal("30.00"))
    assert [level.unit_code for level in plan.levels] == ["box", "strip"]
    assert plan.base_unit == "strip"
    assert "how many tablets one holds is not in the file" in plan.note


def test_no_pack_size_keeps_one_level_and_says_why() -> None:
    plan = pl.plan_pack_levels(hint=None, pack_price=Decimal("12.50"))
    assert plan.is_single_level
    assert plan.single_level_reason == "no_pack_size_in_source"
    assert plan.allocation is None
    assert plan.pack_content is None
    assert plan.levels[0].price_kind == pl.REGISTERED_PACK
    assert plan.levels[0].selling_price == Decimal("12.50")


@pytest.mark.parametrize(
    ("hint", "reason"),
    [
        ((Decimal("100"), "ml"), "measured_product"),
        ((Decimal("1"), "tablet"), "pack_size_ambiguous"),
        ((Decimal("30"), "bottle"), "sealed_container"),
        ((Decimal("1"), "box"), "pack_is_the_smallest_unit"),
    ],
)
def test_a_pack_that_cannot_be_split_says_which_reason_applies(
    hint: tuple[Decimal, str], reason: str
) -> None:
    plan = pl.plan_pack_levels(hint=hint, pack_price=Decimal("10.00"))
    assert plan.is_single_level
    assert plan.single_level_reason == reason
    # The pack keeps the price; nothing pretends a millilitre or a tablet costs 10.00.
    assert plan.levels[0].unit_code == "box"
    assert plan.levels[0].selling_price == Decimal("10.00")


def test_the_pack_is_never_named_after_the_unit_inside_it() -> None:
    """The defect this replaces: one level named «قرص» carrying the box price."""
    plan = pl.plan_pack_levels(hint=(Decimal("20"), "tablet"), pack_price=Decimal("12.00"))
    priced = plan.levels[0]
    assert priced.unit_code == "box"
    assert priced.name_ar == "علبة"
    assert priced.selling_price == Decimal("12.00")
    tablet = plan.levels[1]
    assert tablet.name_ar == "قرص"
    assert tablet.selling_price < priced.selling_price


def test_a_repriced_pack_can_recompute_its_allocation() -> None:
    """A price cut must move the allocation with it, or units would cost more than the pack."""
    allocation = pl.allocation_for_content(Decimal("9.00"), Decimal("20"))
    assert allocation is not None
    assert allocation.unit_price == Decimal("0.45")
    assert allocation.allocated_total <= Decimal("9.00")
    assert pl.allocation_for_content(Decimal("9.00"), Decimal("1")) is None
