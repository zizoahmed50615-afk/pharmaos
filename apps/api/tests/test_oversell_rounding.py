"""The oversold summary must equal the cells it summarises, in every rounding regime.

The adversarial lane found a real one here: ten rows of one unit at a unit cost of 4.1650 each
printed 4.16 in the column (Python's Decimal rounds half EVEN by default) under a total of 41.70
(the SQL aggregate rounded half AWAY FROM ZERO). Ten cells of 4.16 are 41.60. The screen whose
whole job is to be the number somebody trusts was a tenth of a pound over its own column, on an
ordinary price, with no caveat printed.

These are the two functions the row and the summary now share, tested without a database because
the defect was never in the data: it was in two rounding conventions living in two languages.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharmaos_api.services.inventory_service import _piasters, _sum_piasters


def test_a_row_rounds_the_way_the_reader_multiplies_it() -> None:
    """1 unit at 4.1650 is 4.17 in the cell, because that is what the reader gets.

    This is the assertion that fails on the old row: Decimal's default quantize is HALF EVEN, so
    the old cell printed 4.16 and the multiplication on the page contradicted the cell.
    """
    assert _piasters(Decimal("1") * Decimal("4.1650")) == Decimal("4.17")
    assert _piasters(Decimal("1") * Decimal("2.5050")) == Decimal("2.51")
    assert _piasters(Decimal("1") * Decimal("0.1250")) == Decimal("0.13")


def test_the_total_is_the_sum_of_the_cells_and_never_a_rounded_sum_of_products() -> None:
    """Ten rows of 4.1650 total 41.70, and 41.70 is ten times the cell that is printed.

    The old pair was 4.16 per cell against a 41.70 total: a total that is not made of its cells.
    Summing the products and rounding once is the same arithmetic in a different convention, and
    it is what produced the mismatch - so the total is built from the printed values instead.
    """
    products = [Decimal("1") * Decimal("4.1650") for _ in range(10)]
    cells = [_piasters(p) for p in products]
    total = _sum_piasters(products)
    assert total == Decimal("41.70")
    assert total == sum(
        cells, Decimal("0.00")
    ), "the total is not the sum of the cells it sits under"
    # The old convention, written out, so the failure is visible rather than described.
    half_even_cells = [p.quantize(Decimal("0.01")) for p in products]
    assert sum(half_even_cells, Decimal("0.00")) == Decimal("41.60") != total


def test_a_total_of_priced_rows_that_round_the_same_way_is_unchanged() -> None:
    """The fix must not move a total that was already right: 2 x 18.5000 ten times is 370.00."""
    products = [Decimal("2") * Decimal("18.5000") for _ in range(10)]
    assert _sum_piasters(products) == Decimal("370.00")
    assert _sum_piasters([]) == Decimal("0.00")
