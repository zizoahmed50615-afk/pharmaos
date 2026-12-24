"""The purchasing engine's arithmetic, without a database.

The exception rules and the days-of-cover figure are the part a reviewer argues
about, so they are pure functions and this file argues with them directly: no
fixture, no branch, no PostgreSQL. Every case here is one the engine has to get
right on a pharmacy that has never sold anything - which is the state the first
real install will be in.

The companion file `test_purchasing_engine.py` runs the same rules through the
reads against a real database; that one has never been executed on this machine.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from pharmaos_api.services import purchasing_engine as eng

TODAY = dt.date(2026, 12, 24)


def _facts(**overrides: object) -> eng.ItemFacts:
    """One product with nothing recorded, then whatever the case changes.

    The default is deliberately empty: no stock, no policy, no demand, no orders.
    A case that forgets to say something is a case about an item nobody has touched,
    which is the honest starting point rather than a rich fixture that hides it.
    """
    base: dict[str, object] = {
        "medication_id": "med-1",
        "trade_name": "Panadol",
        "trade_name_ar": "بنادول",
        "shelf_location": "A1",
        "reorder_point": None,
        "min_stock_level": None,
        "max_stock_level": None,
        "sellable_units": Decimal(0),
        "expired_units": Decimal(0),
        "expiring_units": Decimal(0),
        "next_expiry_date": None,
        "on_order_units": Decimal(0),
        "awaiting_approval_units": Decimal(0),
        "open_order_count": 0,
        "next_expected_date": None,
        "sold_units": Decimal(0),
        "returned_units": Decimal(0),
        "sold_days": 0,
        "first_sold_day": None,
    }
    base.update(overrides)
    return eng.ItemFacts(**base)  # type: ignore[arg-type]


# ------------------------------- days of cover -------------------------------


def test_a_branch_with_no_sales_history_reports_unknown_not_zero() -> None:
    """The case this pharmacy is actually in: nothing has ever been sold.

    A zero would read as "no cover left" and put every product on the order list; a
    number built from nothing would be worse. The basis says which silence this is.
    """
    cover, basis = eng.days_of_cover(
        sellable_units=Decimal(40),
        demand_units=Decimal(0),
        window_days=28,
        first_sold_day=None,
        today=TODAY,
    )
    assert cover is None
    assert basis == eng.BASIS_NO_SALES


def test_cover_is_stock_over_the_daily_rate_the_window_recorded() -> None:
    """42 units, 14 sold over the 28 days that were asked for: half a unit a day."""
    cover, basis = eng.days_of_cover(
        sellable_units=Decimal(42),
        demand_units=Decimal(14),
        window_days=28,
        first_sold_day=TODAY - dt.timedelta(days=27),
        today=TODAY,
    )
    assert basis == eng.BASIS_SALES
    assert cover == Decimal("84.0")


def test_a_product_first_sold_inside_the_window_is_divided_by_its_own_days() -> None:
    """Six units over the four days since its first sale, not over the 28-day window.

    Dividing by the window would report a quarter of the real rate and a cover four
    times too long - the specific way a new product gets under-ordered.
    """
    cover, basis = eng.days_of_cover(
        sellable_units=Decimal(3),
        demand_units=Decimal(6),
        window_days=28,
        first_sold_day=TODAY - dt.timedelta(days=3),
        today=TODAY,
    )
    assert basis == eng.BASIS_SALES
    assert cover == Decimal("2.0")


def test_returns_that_cancel_the_sales_are_no_net_demand_not_an_infinite_cover() -> None:
    cover, basis = eng.days_of_cover(
        sellable_units=Decimal(10),
        demand_units=eng.net_demand(Decimal(10), Decimal(10)),
        window_days=28,
        first_sold_day=TODAY - dt.timedelta(days=20),
        today=TODAY,
    )
    assert cover is None
    assert basis == eng.BASIS_NO_NET_DEMAND


# --------------------------------- the reasons ---------------------------------


def test_out_of_stock_with_recorded_demand_is_the_first_exception() -> None:
    plan = eng.classify(
        _facts(sellable_units=Decimal(0), sold_units=Decimal(30), first_sold_day=TODAY),
        today=TODAY,
        window_days=28,
    )
    assert plan.reasons == (eng.OUT_OF_STOCK_WITH_DEMAND,)
    assert plan.severity == 0


def test_an_item_with_nothing_left_and_no_demand_is_listed_last() -> None:
    """Dead stock still shows up - the buyer should see it - but it never outranks a
    product customers are actually asking for."""
    plan = eng.classify(_facts(sellable_units=Decimal(0)), today=TODAY, window_days=28)
    assert plan.reasons == (eng.OUT_OF_STOCK_NO_DEMAND,)
    assert plan.severity == eng.SEVERITY[eng.OUT_OF_STOCK_NO_DEMAND]
    assert plan.severity > eng.SEVERITY[eng.EXPIRING]


def test_stock_on_order_is_part_of_the_position_and_can_clear_the_reorder_reason() -> None:
    """Under the threshold with a delivery on the way is not a purchase, it is a wait.

    Without this the engine proposes a second order for goods already bought - the
    double-buy the on-order read exists to prevent.
    """
    waiting = eng.classify(
        _facts(
            sellable_units=Decimal(2),
            on_order_units=Decimal(20),
            reorder_point=Decimal(10),
            sold_units=Decimal(5),
            first_sold_day=TODAY,
        ),
        today=TODAY,
        window_days=28,
    )
    assert waiting.reasons == ()
    assert waiting.severity is None

    short = eng.classify(
        _facts(
            sellable_units=Decimal(2),
            on_order_units=Decimal(1),
            reorder_point=Decimal(10),
            sold_units=Decimal(5),
            first_sold_day=TODAY,
        ),
        today=TODAY,
        window_days=28,
    )
    assert short.reasons == (eng.BELOW_REORDER,)
    assert short.units_to_reorder_point == Decimal(7)


def test_an_item_with_no_policy_has_no_reorder_exception_and_no_quantity() -> None:
    """Zero means "no policy", not "reorder everything" - the same rule the stock list
    uses. An item nobody set a level for is unmanaged, and inventing a level here
    would be the engine deciding a business question it was not asked."""
    plan = eng.classify(
        _facts(sellable_units=Decimal(0), sold_units=Decimal(4)), today=TODAY, window_days=28
    )
    assert eng.BELOW_REORDER not in plan.reasons
    assert plan.threshold == Decimal(0)
    assert plan.units_to_reorder_point is None


def test_the_minimum_level_is_the_threshold_when_no_reorder_point_is_set() -> None:
    plan = eng.classify(
        _facts(sellable_units=Decimal(3), min_stock_level=Decimal(8), sold_units=Decimal(2)),
        today=TODAY,
        window_days=28,
    )
    assert plan.threshold == Decimal(8)
    assert eng.BELOW_REORDER in plan.reasons
    assert plan.units_to_reorder_point == Decimal(5)


def test_expiry_and_overstock_are_separate_reasons_that_can_share_a_row() -> None:
    plan = eng.classify(
        _facts(
            sellable_units=Decimal(90),
            expiring_units=Decimal(12),
            next_expiry_date=TODAY + dt.timedelta(days=9),
            max_stock_level=Decimal(60),
        ),
        today=TODAY,
        window_days=28,
    )
    assert plan.reasons == (eng.EXPIRING, eng.OVERSTOCKED)
    assert plan.days_to_expiry == 9
    # The row is ranked by its worst reason, not by the order the reasons were found.
    assert plan.severity == eng.SEVERITY[eng.EXPIRING]


# --------------------------------- the ranking ---------------------------------


def test_lost_sales_outrank_money_on_the_shelf() -> None:
    """The owner's own rule, as a test: availability before margin.

    Both rows are real losses. The one where a customer left empty-handed comes
    first, even though the expiring lot is the one with money already spent on it.
    """
    lost_sale = eng.classify(
        _facts(sellable_units=Decimal(0), sold_units=Decimal(12), first_sold_day=TODAY),
        today=TODAY,
        window_days=28,
    )
    expiring = eng.classify(
        _facts(
            sellable_units=Decimal(30),
            expiring_units=Decimal(30),
            next_expiry_date=TODAY + dt.timedelta(days=3),
        ),
        today=TODAY,
        window_days=28,
    )
    assert sorted([expiring, lost_sale], key=eng.rank_key) == [lost_sale, expiring]


def test_the_ranking_is_a_total_order_so_pagination_cannot_repeat_a_row() -> None:
    first = eng.classify(
        _facts(medication_id="a", trade_name="A", sellable_units=Decimal(0), sold_units=Decimal(9)),
        today=TODAY,
        window_days=28,
    )
    second = eng.classify(
        _facts(medication_id="b", trade_name="B", sellable_units=Decimal(0), sold_units=Decimal(9)),
        today=TODAY,
        window_days=28,
    )
    assert eng.rank_key(first) != eng.rank_key(second)
    assert [p.facts.medication_id for p in sorted([second, first], key=eng.rank_key)] == ["a", "b"]


def test_the_severity_map_is_the_reason_order_and_nothing_else() -> None:
    """The order the docstring promises, pinned: a future reason inserted in the middle
    of REASONS must change what the screen shows first, and this is where that shows."""
    assert eng.REASONS == (
        "out_of_stock_with_demand",
        "below_reorder",
        "expiring",
        "overstocked",
        "out_of_stock_no_demand",
    )
    assert [eng.SEVERITY[reason] for reason in eng.REASONS] == [0, 1, 2, 3, 4]


# ------------------------------- the wire row -------------------------------


def test_the_row_carries_the_arithmetic_that_produced_its_own_number() -> None:
    plan = eng.classify(
        _facts(
            sellable_units=Decimal(6),
            sold_units=Decimal(20),
            returned_units=Decimal(6),
            reorder_point=Decimal(9),
            first_sold_day=TODAY - dt.timedelta(days=27),
            sold_days=11,
        ),
        today=TODAY,
        window_days=28,
    )
    row = eng.plan_row(plan, window_days=28)
    assert row["demand_units"] == "14"
    assert row["sold_units"] == "20"
    assert row["returned_units"] == "6"
    assert row["demand_days"] == 11
    assert row["demand_window_days"] == 28
    assert row["days_of_cover"] == "12"
    assert row["days_of_cover_basis"] == eng.BASIS_SALES
    assert row["position_quantity"] == "6"
    assert row["units_to_reorder_point"] == "3"


@pytest.mark.parametrize("value", [Decimal("100"), Decimal("12.500"), Decimal("0")])
def test_a_quantity_is_never_sent_in_exponent_form(value: Decimal) -> None:
    """`str(Decimal("1E+2"))` is "1E+2", and a screen that reads that is a screen nobody
    trusts. Every quantity on the wire is written in plain decimal."""
    rendered = eng._quantity(value)  # noqa: SLF001 - the formatter is the thing under test
    assert "E" not in rendered
    assert rendered == format(value.normalize(), "f")
