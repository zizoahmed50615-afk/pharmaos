"""Two cells the reader refuses instead of guessing.

Both defects were found by measuring the reader on 30 Dec 2026, not by a failing
test, and both share the same shape: the value would have been ACCEPTED with a
meaning nobody chose.

  * a number written the other way round ("1.234,50") read as 1.2345, a cost a
    thousand times too small;
  * a Hijri date ("30/05/1447") read as the Gregorian year 1447, a lot expired six
    centuries ago - which RECONCILES CLEANLY, because the file and the shelf then
    agree on the wrong date.

The rule for both: refuse, name the row, and say what the cell held. And the rule
for the tests: every refusal is paired with the cell that must still import, because
a check that fires on a correct Egyptian file is worse than the bug it fixes.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook

from pharmaos_api.services.cutover_format import (
    _date_cell_checked,
    _decimal_cell,
    read_workbook,
)


def _items_workbook(path: Path, rows: list[list[object]]) -> Path:
    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet("Items")
    sheet.append(["TradeName", "Qty", "CostPrice", "BatchNo", "Expiry", "PackSize"])
    for row in rows:
        sheet.append(row)
    workbook.save(str(path))
    return path


# ---------------------------------------------------------------------------
# The number written the other way round
# ---------------------------------------------------------------------------


def test_a_european_number_is_refused_with_the_pattern_named() -> None:
    """'1.234,50' is 1234.50 in that convention and 1.2345 once the comma is
    stripped: the wrong reading is silent, so the right answer is a rejection."""
    amount, detail = _decimal_cell("1.234,50")
    assert amount is None
    assert "1.234,50" in detail
    assert "European" in detail or "decimal comma" in detail


def test_a_lone_decimal_comma_is_refused_rather_than_guessed() -> None:
    """'12,5' is 12.5 in one convention and 125 in another, and both are plausible
    on a pharmacy's price list."""
    amount, detail = _decimal_cell("12,5")
    assert amount is None
    assert "12,5" in detail


def test_the_egyptian_thousands_form_still_imports() -> None:
    """The pair to the refusal above: a correct file must not be refused for being
    correct. This is the direction that makes the check usable."""
    assert _decimal_cell("1,234.50") == (Decimal("1234.50"), "")
    assert _decimal_cell("12,345,678.90") == (Decimal("12345678.90"), "")
    assert _decimal_cell("1,234") == (Decimal("1234"), "")
    assert _decimal_cell("1234.50") == (Decimal("1234.50"), "")
    assert _decimal_cell("84") == (Decimal("84"), "")
    assert _decimal_cell("84.00") == (Decimal("84.00"), "")
    assert _decimal_cell("١٢٣٤") == (Decimal("1234"), "")
    assert _decimal_cell("EGP 84.00") == (Decimal("84.00"), "")
    assert _decimal_cell("(84.00)") == (Decimal("-84.00"), "")


# ---------------------------------------------------------------------------
# The date that is not a Gregorian date
# ---------------------------------------------------------------------------


def test_a_hijri_year_is_refused_not_interpreted() -> None:
    """1447 as a Gregorian year is the past, so the lot lands expired and every
    check we own agrees with the file. It has to be a rejection."""
    for cell in ("1447-05-30", "30/05/1447"):
        parsed, problem = _date_cell_checked(cell)
        assert parsed is None, cell
        assert problem == "implausible", cell


def test_an_explicit_hijri_marker_is_named_in_the_rejection() -> None:
    """The pharmacist should read "this is a Hijri date", not "this file is
    corrupt". The marker is checked before the parse for exactly that reason."""
    for cell in ("1447-05-30هـ", "30/05/1447 هجري", "AH 1447-05-30", "30 رجب 1447"):
        parsed, problem = _date_cell_checked(cell)
        assert parsed is None, cell
        assert problem == "hijri", cell


def test_the_plausible_window_is_the_one_we_chose() -> None:
    """The window is a decision, so it is pinned: 2000-01-01 to 2100-12-31."""
    assert _date_cell_checked("2000-01-01") == (dt.date(2000, 1, 1), "")
    assert _date_cell_checked("2100-12-31") == (dt.date(2100, 12, 31), "")
    assert _date_cell_checked("1999-12-31")[1] == "implausible"
    assert _date_cell_checked("2101-01-01")[1] == "implausible"


def test_the_expiries_a_pharmacy_actually_writes_still_import() -> None:
    """The pair again: every documented format, including the box that says 05/2027."""
    assert _date_cell_checked("2027-08-31") == (dt.date(2027, 8, 31), "")
    assert _date_cell_checked("31/08/2027") == (dt.date(2027, 8, 31), "")
    assert _date_cell_checked("31-08-2027") == (dt.date(2027, 8, 31), "")
    assert _date_cell_checked("08/2027") == (dt.date(2027, 8, 31), "")
    assert _date_cell_checked(dt.date(2027, 8, 31)) == (dt.date(2027, 8, 31), "")
    # Arabic-Indic digits are not a format we read; the row is rejected as
    # unreadable rather than silently dropped, which is the existing behaviour.
    assert _date_cell_checked("٣١/٠٨/٢٠٢٧") == (None, "")


# ---------------------------------------------------------------------------
# The same two cells, inside a workbook, with their row numbers
# ---------------------------------------------------------------------------


def test_a_hijri_row_is_rejected_by_its_row_and_the_rows_below_still_import(
    tmp_path: Path,
) -> None:
    """One bad line is the operator's typo, not a reason to refuse the file."""
    path = _items_workbook(
        tmp_path / "hijri.xlsx",
        [
            ["Augmentin 1g", 2, 84.00, "AU-1", "2027-08-31", 14],
            ["Brufen 600", 1, 66.00, "BR-1", "30/05/1447", 30],
            ["Concor 5mg", 3, 52.50, "CO-1", "2027-05-31", 30],
        ],
    )
    workbook = read_workbook(path)

    assert [row.batch_number for row in workbook.items] == ["AU-1", "CO-1"]
    rejection = next(row for row in workbook.rejected if row.row == 3)
    assert rejection.reason == "expiry_implausible"
    assert "30/05/1447" in rejection.detail


def test_a_marked_hijri_row_says_hijri_in_the_rejection(tmp_path: Path) -> None:
    path = _items_workbook(
        tmp_path / "hijri-marked.xlsx",
        [["Brufen 600", 1, 66.00, "BR-1", "30/05/1447 هجري", 30]],
    )
    workbook = read_workbook(path)
    rejection = workbook.rejected[0]
    assert rejection.reason == "expiry_hijri"
    assert "Hijri" in rejection.detail


def test_a_european_cost_is_rejected_by_its_row(tmp_path: Path) -> None:
    path = _items_workbook(
        tmp_path / "european.xlsx",
        [["Augmentin 1g", 2, "1.234,50", "AU-1", "2027-08-31", 14]],
    )
    workbook = read_workbook(path)
    rejection = workbook.rejected[0]
    assert rejection.reason == "cost_unreadable"
    assert "1.234,50" in rejection.detail
    assert "European" in rejection.detail


def test_a_thousands_separator_cost_still_lands_as_the_right_number(tmp_path: Path) -> None:
    """The other direction, inside a workbook: the correct file imports and the
    number is 1234.50, not 1.2345."""
    path = _items_workbook(
        tmp_path / "thousands.xlsx",
        [["Augmentin 1g", 2, "1,234.50", "AU-1", "2027-08-31", 14]],
    )
    workbook = read_workbook(path)
    assert workbook.rejected == []
    assert workbook.items[0].cost_per_pack == Decimal("1234.50")


# ---------------------------------------------------------------------------
# The same disease on the supplier invoices, where the date lands in a note
# ---------------------------------------------------------------------------


def _invoices_workbook(path: Path, rows: list[list[object]]) -> Path:
    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet("Items")
    sheet.append(["TradeName", "Qty", "CostPrice", "BatchNo", "Expiry"])
    sheet.append(["Augmentin 1g", 1, 84.00, "AU-1", "2027-08-31"])
    invoices = workbook.create_sheet("SupplierInvoices")
    invoices.append(["Supplier", "InvoiceNo", "InvoiceDate", "DueDate", "Amount"])
    for row in rows:
        invoices.append(row)
    workbook.save(str(path))
    return path


def test_a_hijri_invoice_date_refuses_the_row_instead_of_landing_in_a_note(
    tmp_path: Path,
) -> None:
    """The invoice date is kept in the opening-balance line's note, and the note is
    where somebody later reads a date as fact: there is no per-invoice due-date
    column, so ageing an old debt means reading it. A Hijri date must not become a
    wrong fact there."""
    path = _invoices_workbook(
        tmp_path / "hijri-invoice.xlsx",
        [
            ["Ibn Sina Pharma", "INV-1", "30/05/1447", "2027-01-01", 2500.00],
            ["Ibn Sina Pharma", "INV-2", "2026-11-20", "2027-01-01", 2000.00],
        ],
    )
    workbook = read_workbook(path)

    assert [row.invoice_no for row in workbook.invoices] == ["INV-2"]
    rejection = next(row for row in workbook.rejected if row.row == 2)
    assert rejection.sheet == "SupplierInvoices"
    assert rejection.reason == "invoice_date_implausible"
    assert "30/05/1447" in rejection.detail


def test_a_marked_hijri_due_date_says_hijri_and_names_the_row(tmp_path: Path) -> None:
    path = _invoices_workbook(
        tmp_path / "hijri-due.xlsx",
        [["Ibn Sina Pharma", "INV-3", "2026-11-20", "15/07/1447 هجري", 2500.00]],
    )
    workbook = read_workbook(path)
    assert workbook.invoices == []
    rejection = workbook.rejected[0]
    assert rejection.reason == "due_date_hijri"
    assert "Hijri" in rejection.detail


def test_an_invoice_with_no_dates_still_imports(tmp_path: Path) -> None:
    """The pair that keeps a real file importable: the columns are optional, and a
    blank cell is not a date we invented."""
    path = _invoices_workbook(
        tmp_path / "no-dates.xlsx", [["Multipharma", "INV-4", "", "", 1800.00]]
    )
    workbook = read_workbook(path)
    assert workbook.rejected == []
    assert workbook.invoices[0].invoice_date is None
    assert workbook.invoices[0].due_date is None


def test_the_invoice_dates_a_supplier_writes_still_import(tmp_path: Path) -> None:
    path = _invoices_workbook(
        tmp_path / "normal-dates.xlsx",
        [
            ["Ibn Sina Pharma", "INV-5", "2026-11-20", "2027-01-01", 2500.00],
            ["Ibn Sina Pharma", "INV-6", "20/11/2026", "01/01/2027", 2000.00],
        ],
    )
    workbook = read_workbook(path)
    assert workbook.rejected == []
    assert workbook.invoices[0].invoice_date == dt.date(2026, 11, 20)
    assert workbook.invoices[0].due_date == dt.date(2027, 1, 1)
    assert workbook.invoices[1].invoice_date == dt.date(2026, 11, 20)
