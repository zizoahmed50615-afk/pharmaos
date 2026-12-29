"""Classifying a pharmacy's export before anything is written.

The numbers here are the ones a pharmacist will judge the switch by, so the
tests are about the classification rules rather than about a parser: an
unmatched well-formed row is a NEW ITEM (the normal path on a real export), a
placeholder barcode identifies nothing and is stored as absent, and only rows
that cannot become a valid item are rejected.
"""

import datetime as dt
from decimal import Decimal

import pytest

from pharmaos_api.services import pilot_import as pi


def _row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "trade_name_en": "ADWIFLAM 75 MG 6 AMP",
        "trade_name_ar": "ادويفلام 75 مجم 6 امبول",
        "gtin": "6223002972005",
        "quantity": "10",
        "purchase_price": "50",
        "batch_number": "B1",
        "expiry_date": dt.datetime(2028, 12, 31),
    }
    row.update(overrides)
    return row


def _classify(rows: list[dict[str, object]], **kwargs: object):
    return pi.classify_rows(
        [(i + 2, row) for i, row in enumerate(rows)],
        pi.PHARMAOS_WORKBOOK_V1,
        **kwargs,  # type: ignore[arg-type]
    )


def test_a_placeholder_barcode_identifies_nothing() -> None:
    assert pi.usable_barcode("12345678") is None
    assert pi.usable_barcode("0000000000000") is None
    assert pi.usable_barcode("6223002972005") == "6223002972005"
    assert pi.usable_barcode("") is None


def test_an_unmatched_well_formed_row_is_a_new_item_not_a_reject() -> None:
    outcomes, totals = _classify([_row(gtin="12345678")])

    assert outcomes[0].kind == pi.CREATE
    assert outcomes[0].reason == "new_item"
    assert totals.created == 1
    assert totals.rejected == 0
    assert totals.without_barcode == 1


def test_a_matching_barcode_links_and_says_which_route_did_it() -> None:
    outcomes, totals = _classify([_row()], by_barcode={"6223002972005": "egmed_000001"})

    assert outcomes[0].kind == pi.LINK
    assert outcomes[0].reason == "matched_barcode"
    assert outcomes[0].medication_id == "egmed_000001"
    assert totals.linked == 1


def test_a_name_match_links_by_name_when_the_barcode_cannot() -> None:
    outcomes, _ = _classify(
        [_row(gtin="12345678")],
        by_name={pi.medication_name_key("adwiflam 75 mg 6 amp"): "egmed_000002"},
    )

    assert outcomes[0].kind == pi.LINK
    assert outcomes[0].reason == "matched_name"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"trade_name_en": "", "trade_name_ar": ""}, "no_name"),
        ({"expiry_date": None}, "expiry_unreadable"),
        ({"expiry_date": "not a date"}, "expiry_unreadable"),
        ({"quantity": "-5"}, "negative_quantity"),
        ({"purchase_price": "-1"}, "negative_cost"),
    ],
)
def test_only_rows_that_cannot_be_an_item_are_rejected(overrides, reason) -> None:
    outcomes, totals = _classify([_row(**overrides)])

    assert outcomes[0].kind == pi.REJECT
    assert outcomes[0].reason == reason
    assert totals.rejected == 1
    assert totals.reject_reasons == {reason: 1}


def test_the_same_batch_twice_for_one_item_is_rejected() -> None:
    outcomes, totals = _classify([_row(), _row()])

    assert [o.kind for o in outcomes] == [pi.CREATE, pi.REJECT]
    assert outcomes[1].reason == "duplicate_batch"
    assert totals.created == 1 and totals.rejected == 1


def test_totals_are_the_numbers_the_reconciliation_gate_compares() -> None:
    _, totals = _classify(
        [
            _row(quantity="10", purchase_price="50"),
            _row(batch_number="B2", quantity="2.5", purchase_price="100"),
            _row(batch_number="B3", trade_name_en="", trade_name_ar=""),
        ]
    )

    # 10*50 + 2.5*100 = 750; the rejected row contributes nothing to stock.
    assert totals.stock_at_cost == Decimal("750.0")
    assert totals.rows == 3
    assert totals.items == 1
    assert totals.rejected == 1


def test_the_dry_run_and_a_live_run_would_use_the_same_totals_object() -> None:
    """One computation, not two: the totals are what the gate compares."""

    _, first = _classify([_row()])
    _, second = _classify([_row()])

    assert first.as_dict() == second.as_dict()
    assert set(first.as_dict()) == {
        "rows",
        "created",
        "linked",
        "rejected",
        "without_barcode",
        "stock_at_cost",
        "barcode_conflicts",
        "shelf_dropped",
        "expired_rows",
        "expired_stock_at_cost",
        "items",
        "reject_reasons",
    }


def test_expired_opening_stock_is_imported_and_counted_not_dropped() -> None:
    """A pharmacy switching over is holding expired stock right now.

    Dropping those rows would leave the reconciliation short by exactly the
    amount they need to write off, and hide it from the expiry screen that
    exists to show them. They are imported, dated as they are, and counted.
    """

    today = dt.date(2026, 12, 16)
    outcomes, totals = _classify(
        [
            _row(
                batch_number="EXPIRED",
                expiry_date=dt.datetime(2025, 1, 31),
                quantity="4",
                purchase_price="25",
            ),
            _row(
                batch_number="FRESH",
                expiry_date=dt.datetime(2028, 1, 31),
                quantity="6",
                purchase_price="25",
            ),
        ],
        today=today,
    )

    assert [o.kind for o in outcomes] == [pi.CREATE, pi.CREATE]
    assert totals.rejected == 0
    assert totals.expired_rows == 1
    assert totals.expired_stock_at_cost == Decimal("100")
    assert totals.stock_at_cost == Decimal("250")


def test_expiry_today_is_not_yet_expired() -> None:
    today = dt.date(2026, 12, 16)
    _, totals = _classify([_row(expiry_date=dt.datetime(2026, 12, 16))], today=today)

    assert totals.expired_rows == 0


def test_the_expired_numbers_are_in_the_totals_the_gate_reads() -> None:
    _, totals = _classify([_row(expiry_date=dt.datetime(2025, 1, 31))], today=dt.date(2026, 12, 16))

    assert "expired_rows" in totals.as_dict()
    assert "expired_stock_at_cost" in totals.as_dict()


# A pharmacy's shelf is not one row per item. These are the cases his workbook
# barely exercises - it has 33,374 rows for 30,509 items - and they are the ones
# that decide FEFO and valuation on day one.
MULTI_BATCH_EXPORT = [
    # the second-earliest expiry is the FIRST row: order must not matter
    {
        "trade_name_en": "CONCOR 5 MG",
        "gtin": "6223002972005",
        "quantity": "5",
        "purchase_price": "60",
        "batch_number": "B-MID",
        "expiry_date": dt.datetime(2027, 6, 30),
    },
    {
        "trade_name_en": "CONCOR 5 MG",
        "gtin": "",
        "quantity": "10",
        "purchase_price": "50",
        "batch_number": "B-LATE",
        "expiry_date": dt.datetime(2028, 12, 31),
    },
    {
        "trade_name_en": "CONCOR 5 MG",
        "gtin": "",
        "quantity": "2",
        "purchase_price": "45",
        "batch_number": "B-EARLY",
        "expiry_date": dt.datetime(2025, 3, 31),
    },
    # the same item again with a different cost, same expiry as B-MID
    {
        "trade_name_en": "CONCOR 5 MG",
        "gtin": "",
        "quantity": "3",
        "purchase_price": "55",
        "batch_number": "B-MID2",
        "expiry_date": dt.datetime(2027, 6, 30),
    },
]


def test_multi_batch_stock_at_cost_is_per_batch_not_quantity_times_one_price() -> None:
    outcomes, totals = _classify(MULTI_BATCH_EXPORT, today=dt.date(2026, 12, 16))

    assert all(o.kind == pi.CREATE for o in outcomes)
    assert totals.items == 1
    # 5*60 + 10*50 + 2*45 + 3*55 = 300 + 500 + 90 + 165
    assert totals.stock_at_cost == Decimal("1055")


def test_the_expired_batch_is_found_by_expiry_not_by_row_order() -> None:
    _, totals = _classify(MULTI_BATCH_EXPORT, today=dt.date(2026, 12, 16))

    # only B-EARLY is expired, and it is the third row
    assert totals.expired_rows == 1
    assert totals.expired_stock_at_cost == Decimal("90")


def test_four_batches_of_one_item_stay_four_rows() -> None:
    """The write path must not collapse them: FEFO is decided by the batches."""

    outcomes, _ = _classify(MULTI_BATCH_EXPORT, today=dt.date(2026, 12, 16))

    assert len(outcomes) == 4
    assert {o.kind for o in outcomes} == {pi.CREATE}


def test_the_same_file_has_the_same_fingerprint_and_a_different_one_does_not() -> None:
    """The double-apply guard: a slow screen and a second press must be caught."""

    raw = b"trade_name_en,quantity\nCONCOR 5 MG,10\n"

    assert pi.file_fingerprint(raw) == pi.file_fingerprint(bytes(raw))
    assert pi.file_fingerprint(raw) != pi.file_fingerprint(raw + b"CONCOR 10 MG,5\n")


def test_a_failure_names_the_row_in_the_files_own_numbering() -> None:
    """An all-or-nothing import that cannot say where it stopped is a support
    ticket with no answer in it."""

    error = pi.ImportRowError(30000, "expiry_unreadable", "value was 'نهاية الشهر'")

    assert error.row_number == 30000
    assert "row 30000" in str(error)
    assert "expiry_unreadable" in str(error)
    assert "نهاية الشهر" in str(error)


def test_an_unstorable_shelf_code_costs_the_shelf_not_the_stock() -> None:
    """Row 2108 of the real workbook carries a shelf the app cannot store.

    Failing the file over a label would be the wrong trade; dropping the stock
    would be worse. The stock lands without the shelf and the drop is counted.
    """

    outcomes, totals = _classify([_row(shelf_location="رف 12")])

    assert outcomes[0].kind == pi.CREATE
    assert totals.rejected == 0
    assert totals.shelf_dropped == 1


def test_reconciliation_shows_the_difference_per_line_rather_than_a_badge() -> None:
    _, totals = _classify(
        [
            _row(quantity="10", purchase_price="50"),
            _row(batch_number="B2", quantity="2", purchase_price="100"),
        ]
    )

    lines = pi.reconcile(
        totals,
        {
            "stock_at_cost": "650",
            "item_count": "1",
            "expired_stock_at_cost": "0",
            "customer_debt": "0",
            "supplier_debt": "0",
        },
    )
    by_key = {line.key: line for line in lines}

    # ours 700 against their 650: the difference is the screen's whole point
    assert by_key["stock_at_cost"].ours == Decimal("700")
    assert by_key["stock_at_cost"].theirs == Decimal("650")
    assert by_key["stock_at_cost"].difference == Decimal("50")
    assert by_key["stock_at_cost"].balanced is False
    assert by_key["item_count"].balanced is True
    assert len(lines) == 5


def test_a_figure_they_did_not_supply_is_not_a_zero() -> None:
    """Zero and "not told" are different facts, and the difference column must say so."""

    _, totals = _classify([_row(quantity="10", purchase_price="50")])

    lines = pi.reconcile(totals, {"stock_at_cost": "500", "item_count": "1"})
    by_key = {line.key: line for line in lines}

    customer = by_key["customer_debt"]
    assert customer.ours is None
    assert customer.theirs is None
    assert customer.difference is None
    assert customer.balanced is None
    assert customer.as_dict()["difference"] is None
    assert customer.supplied is False

    # a figure they did give us as zero is a real zero, and compares
    supplied_zero = pi.reconcile(totals, {"item_count": "0"})
    zero_line = next(line for line in supplied_zero if line.key == "item_count")
    assert zero_line.theirs == Decimal("0")
    assert zero_line.difference == Decimal("1")
    # a figure WE cannot compute yet is unanswered too, not our zero
    assert customer.ours is None


def test_a_supplied_but_unreadable_figure_is_its_own_state() -> None:
    _, totals = _classify([_row()])

    lines = pi.reconcile(totals, {"stock_at_cost": "خمسمية"})
    line = next(item for item in lines if item.key == "stock_at_cost")

    assert line.unreadable is True
    assert line.theirs is None
    assert line.difference is None


def test_the_import_report_carries_the_deliberate_losses() -> None:
    """Shelf codes and expired stock are known losses; the operator sees their size."""

    _, totals = _classify(
        [
            _row(shelf_location="رف 12", expiry_date=dt.datetime(2025, 1, 31)),
            _row(batch_number="B2", gtin="12345678"),
        ],
        today=dt.date(2026, 12, 16),
    )
    report = totals.as_dict()

    assert report["shelf_dropped"] == 1
    assert report["expired_rows"] == 1
    assert report["without_barcode"] == 1
