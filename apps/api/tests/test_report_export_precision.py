"""The CSV keeps its two decimals now that the API sends rates as numbers.

This is the test that matters for the percentage change, because it is the exact failure that
reverted the first attempt: with rates as floats, a supplier export printed 100.0 where the column
had always carried 100.00, and a column that silently loses a decimal is worse than a column that
never had one. An assertion that the export "does not crash" would have passed on the broken
version, so this asserts the literal text.

The report is stubbed rather than built from a database: the formatter is what is under test, and a
stub is the only way to state "this row's fill rate is exactly 100" without arranging a branch,
suppliers and received purchase orders first.
"""

from __future__ import annotations

import datetime as dt

import pytest

from pharmaos_api.services import reporting_service


async def test_the_supplier_export_prints_two_decimals(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _stub(  # noqa: ANN202
        session: object, *, branch_id: object, date_from: object, date_to: object
    ):
        return {
            "suppliers": [
                {
                    "name": "Nile Distributors",
                    "po_count": 2,
                    "ordered_value": "1000.00",
                    "received_value": "1000.00",
                    "fill_rate_percent": 100.0,
                    "full_supply_rate_percent": 33.33,
                    "avg_lead_time_days": "2.5",
                },
                {
                    "name": "Delta Pharma",
                    "po_count": 0,
                    "ordered_value": "0.00",
                    "received_value": "0.00",
                    "fill_rate_percent": None,
                    "full_supply_rate_percent": None,
                    "avg_lead_time_days": None,
                },
            ]
        }

    monkeypatch.setattr(reporting_service, "supplier_performance_report", _stub)
    csv_text = await reporting_service.supplier_performance_csv(
        None,  # type: ignore[arg-type]
        branch_id=None,  # type: ignore[arg-type]
        date_from=dt.date(2026, 12, 1),
        date_to=dt.date(2026, 12, 17),
    )
    lines = csv_text.strip().splitlines()
    assert lines[0].endswith(
        "fill_rate_percent,full_supply_rate_percent,avg_lead_time_days"
    ), f"the export header changed: {lines[0]}"
    # 100.0 would mean the column lost a decimal, and 100 would mean it lost both.
    assert ",100.00,33.33,2.5" in lines[1], f"expected two decimals, got: {lines[1]}"
    # An unknown rate is an empty cell, not 0.00 - the two mean different things.
    assert lines[2].endswith(",,,,,,") or ",,," in lines[2], f"unknown rate rendered as: {lines[2]}"


def test_a_missing_rate_is_an_empty_cell_not_zero() -> None:
    assert reporting_service._csv_pct(None) == ""
    assert reporting_service._csv_pct(0.0) == "0.00"
    assert reporting_service._csv_pct(100.0) == "100.00"
    # The rate is rounded to two places in Decimal before it becomes a float, so the formatter
    # receives an already-quantized number and never has to round a float's representation.
    assert reporting_service._csv_pct(33.33) == "33.33"
