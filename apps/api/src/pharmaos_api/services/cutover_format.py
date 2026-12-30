"""The export a pharmacy's old system hands over, read into typed rows.

This module is the FORMAT: which sheets, which columns, what each cell means,
and what makes a row unreadable. It opens the workbook and turns every data row
into either a typed value or a rejection that names the spreadsheet row. It
writes nothing and knows nothing about the database, so the dry run and the live
import cannot disagree about what a row says - the same reason
``pilot_import.classify_rows`` is pure.

WHY THIS SHAPE. A pharmacy leaving a Windows-era system arrives with an Excel
workbook, not JSON: one sheet per thing they keep a list of (items, customers,
distributors), a header row on row 1, and quantities counted in PACKS because
that is how a shelf is counted ("3 boxes of Augmentin 1g"). The column names
below are the ones those systems print, aliases included, because the second
pharmacy's file will spell "Trade Name" where the first wrote "TradeName".

WHAT THIS MODULE REFUSES TO DO. It does not guess. A quantity cell reading
"12 pcs" is a rejection with its row number, not 12 and not a skip: a row that
silently becomes zero stock is a pharmacy that thinks it has twelve and sells
nothing. The full written spec is docs/cutover-export-format.md.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from pharmaos_api.services import cutover_maps
from pharmaos_api.services.cutover_maps import LEGACY_V1, CutoverMap
from pharmaos_api.services.workbook_sheets import CUTOVER_ITEM_SHEET

# Sheet names, in the order the spec lists them. Only ITEMS is required.
SHEET_ITEMS = CUTOVER_ITEM_SHEET
SHEET_CUSTOMERS = "Customers"
SHEET_SUPPLIERS = "Suppliers"
SHEET_INVOICES = "SupplierInvoices"
SHEET_INFO = "ExportInfo"
#: THE BRANCH'S OWN FIGURES (plan ٥.١٤). Cash in the safe, stock on the shelves and the capital
#: behind them are operational balances, not party balances: they name nobody, they carry one figure
#: each, and approving them posts no ledger entry (their entries are row ١١.٩). They had no place in
#: this format, so a branch could be exported and re-imported with its customers and suppliers
#: intact
#: and its cash, stock and capital silently gone.
SHEET_BALANCES = "OpeningBalances"

REQUIRED_SHEETS = (SHEET_ITEMS,)
OPTIONAL_SHEETS = (
    SHEET_CUSTOMERS,
    SHEET_SUPPLIERS,
    SHEET_INVOICES,
    SHEET_BALANCES,
    SHEET_INFO,
)

#: Column name aliases and required columns, per sheet, for the DOCUMENTED format.
#:
#: These are views of the built-in map (services/cutover_maps.py), not a second
#: copy of it. The documented format IS a map; the second pharmacy's exporter is
#: another map, loaded with `--map` (plan task 7.5). Keeping one copy is what stops
#: the spec, the reader and an operator's saved map from drifting into three
#: vocabularies for the same column.
ITEM_COLUMNS: Mapping[str, tuple[str, ...]] = LEGACY_V1.sheet(SHEET_ITEMS).columns
CUSTOMER_COLUMNS: Mapping[str, tuple[str, ...]] = LEGACY_V1.sheet(SHEET_CUSTOMERS).columns
SUPPLIER_COLUMNS: Mapping[str, tuple[str, ...]] = LEGACY_V1.sheet(SHEET_SUPPLIERS).columns
INVOICE_COLUMNS: Mapping[str, tuple[str, ...]] = LEGACY_V1.sheet(SHEET_INVOICES).columns
INFO_COLUMNS: Mapping[str, tuple[str, ...]] = LEGACY_V1.sheet(SHEET_INFO).columns

#: One row per side of the books. `Side` is the word the product uses (`customer`, `supplier`,
#: `cash`, `stock`, `capital`) because this sheet is PharmaOS's own export and re-import, not a
#: translation of somebody else's spreadsheet - a pharmacy reading it sees the same five words the
#: screen shows. `Status` is `approved` or `draft`; only approved rows are facts, and a draft is
#: carried so a half-entered opening is not lost in the handover.
BALANCE_COLUMNS: Mapping[str, tuple[str, ...]] = {
    "Side": ("Side", "Kind", "Type"),
    "Amount": ("Amount", "Total", "Balance", "Value"),
    "Status": ("Status", "State"),
    "ApprovedAt": ("ApprovedAt", "Approved At", "SignedAt"),
    "Note": ("Note", "Notes", "Comment"),
}

#: The keys an ExportInfo sheet may carry. Only System and ExportedAt are read;
#: the rest are recorded as provenance and never acted on.
INFO_KEYS = cutover_maps.INFO_KEYS

#: Columns a row cannot be read without, per sheet. A sheet whose header lacks
#: one of these is not a file we can import: that is a whole-file refusal, not a
#: per-row rejection, because every row would fail for the same reason.
ITEM_REQUIRED_COLUMNS: tuple[str, ...] = LEGACY_V1.sheet(SHEET_ITEMS).required
CUSTOMER_REQUIRED_COLUMNS: tuple[str, ...] = LEGACY_V1.sheet(SHEET_CUSTOMERS).required
SUPPLIER_REQUIRED_COLUMNS: tuple[str, ...] = LEGACY_V1.sheet(SHEET_SUPPLIERS).required
INVOICE_REQUIRED_COLUMNS: tuple[str, ...] = LEGACY_V1.sheet(SHEET_INVOICES).required
BALANCE_REQUIRED_COLUMNS = ("Side", "Amount")

#: Markers a spreadsheet uses to say "this cell is empty". Excel writes nothing
#: for a blank cell; a CSV round trip writes these.
_BLANK = {"", "-", "--", "n/a", "na", "none", "null", "#n/a"}

#: Quantities and money are stored at these scales (CLAUDE.md: DECIMAL, never
#: float). A cell carrying more precision than the column can hold is rounded
#: once, here, and the row is still imported - a pharmacy's cost cell reading
#: 12.3456 is a spreadsheet, not a defect.
#: THE WINDOW AN EXPIRY MAY FALL IN, and why it is a window and not "any date".
#: A lot on a pharmacy shelf cannot expire before 2000: nothing that old is still
#: being dispensed, and the product's own data starts there. And a date past 2100 is
#: not a typo we should interpret, it is a cell we could not read.
#:
#: THE CASE THIS EXISTS FOR: a Hijri date read as Gregorian. "30/05/1447" parses as
#: the year 1447 and lands as a lot expired six centuries ago, and it RECONCILES
#: CLEANLY, because the file and the shelf agree on the wrong date. Every check we
#: own then says the import is fine. So an out-of-window year is a rejection with
#: its row, never a date we interpret.
_EXPIRY_FLOOR = dt.date(2000, 1, 1)
_EXPIRY_CEILING = dt.date(2100, 12, 31)

#: Markers a cell uses to say it is Hijri. Named in the rejection when present, so
#: the pharmacist reads "this is a Hijri date" rather than "this file is corrupt".
_HIJRI_MARKERS = re.compile(
    r"هـ|هجري|هجرية|hijri|um\s*al|أم\s*القرى|\bah\b"
    # The month names, because "30 رجب 1447" carries no other marker and a month
    # name is the clearest statement there is that this is not a Gregorian date.
    r"|رجب|شعبان|رمضان|شوال|محرم|ربيع|جمادى|القعدة|الحجة",
    re.IGNORECASE,
)

_QTY_SCALE = Decimal("0.001")
_MONEY_SCALE = Decimal("0.01")
_COST_SCALE = Decimal("0.0001")


class CutoverFormatError(Exception):
    """The workbook is not this format at all. Names the sheet and the column.

    Distinct from a rejected row on purpose: a rejected row is one line the
    operator can fix, while a missing column means no row could be read, and
    importing what is left would silently drop a whole field.
    """

    def __init__(self, message: str, *, sheet: str = "", column: str = "") -> None:
        self.sheet = sheet
        self.column = column
        self.detail = message
        super().__init__(message)


@dataclass(frozen=True)
class RejectedRow:
    """One line the importer will not load, with the row number Excel shows."""

    sheet: str
    row: int
    reason: str
    detail: str = ""
    name: str = ""
    # THE CELLS AS THEY ARRIVED. Two call sites already passed this and the field did not exist, so
    # the one thing the person fixing the file needs - what the sheet actually said - was either a
    # TypeError or silently absent. It is part of the record now, and it is in as_dict.
    raw: dict[str, object] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "sheet": self.sheet,
            "row": self.row,
            "reason": self.reason,
            "detail": self.detail,
            "name": self.name,
            "raw": self.raw,
        }


@dataclass(frozen=True)
class StockRow:
    """One line of the Items sheet, with every cell already typed.

    ``qty_packs`` and ``cost_per_pack`` are in the pharmacy's own units: the
    pack as they count it. Converting to the item's smallest unit needs the
    catalogue, so it happens in cutover_import, not here.
    """

    row: int
    item_code: str
    trade_name: str
    trade_name_ar: str
    barcode: str
    pack_size: Decimal | None
    pack_unit: str
    qty_packs: Decimal
    cost_per_pack: Decimal | None
    retail_price: Decimal | None
    batch_number: str
    expiry: dt.date | None
    shelf: str
    supplier: str

    @property
    def carries_stock(self) -> bool:
        """A row that lands a batch. Zero is a catalogue row: the item exists,
        the shelf holds none, and there is no lot to record."""
        return self.qty_packs > 0


@dataclass(frozen=True)
class CustomerRow:
    row: int
    name: str
    phone: str
    balance: Decimal | None
    notes: str


@dataclass(frozen=True)
class BalanceRow:
    """One side of the books: the branch's own figure, or a party's total.

    The party sides carry a total here rather than a list of lines: this sheet is the branch's
    handover document, and the lines behind a customer total are already the Customers sheet.
    """

    row: int
    side: str
    amount: Decimal | None
    status: str
    approved_at: str
    note: str


@dataclass(frozen=True)
class SupplierRow:
    row: int
    name: str
    phone: str
    balance: Decimal | None
    notes: str


@dataclass(frozen=True)
class InvoiceRow:
    row: int
    supplier: str
    invoice_no: str
    invoice_date: dt.date | None
    due_date: dt.date | None
    amount: Decimal


@dataclass
class WorkbookRows:
    """Everything the file says, already typed, plus what could not be read.

    A rejection lives here rather than being raised, because one bad line in a
    30,000-row export is the operator's typo and not a reason to refuse the
    other 29,999.
    """

    items: list[StockRow] = field(default_factory=list)
    customers: list[CustomerRow] = field(default_factory=list)
    suppliers: list[SupplierRow] = field(default_factory=list)
    invoices: list[InvoiceRow] = field(default_factory=list)
    balances: list[BalanceRow] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)
    info: dict[str, str] = field(default_factory=dict)
    sheet_rows: dict[str, int] = field(default_factory=dict)
    #: Which column map read this file. The report carries it, because "the same
    #: system, imported twice with two maps" is a question the operator asks.
    map_slug: str = LEGACY_V1.slug
    map_name: str = ""

    @property
    def source_system(self) -> str:
        return self.info.get("System", "")


def _norm_header(value: object) -> str:
    """A header cell reduced to letters and digits: 'Trade Name' -> 'tradename'."""
    text = unicodedata.normalize("NFKC", str(value or ""))
    return re.sub(r"[^0-9a-z]", "", text.casefold())


def _cell(value: object) -> str:
    """A cell as stripped text, with the spreadsheet's blanks mapped to ''."""
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        # A date cell Excel typed as a datetime: keep the date part only.
        return value.date().isoformat() if value.time() == dt.time(0) else value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        # 12.0 in a numeric cell is 12; a float repr would print 12.0.
        return str(int(value))
    text = str(value).strip()
    if text.casefold() in _BLANK:
        return ""
    return text


def _decimal_cell(value: object) -> tuple[Decimal | None, str]:
    """A number cell, or (None, the text we could not read).

    The text comes back so the rejection can say what the cell actually held:
    "12 pcs" is a different instruction to the operator than "twelve".
    """
    if value is None:
        return None, ""
    if isinstance(value, bool):
        return None, _cell(value)
    if isinstance(value, int | float | Decimal):
        amount = Decimal(str(value))
        return (amount, "") if amount.is_finite() else (None, _cell(value))
    text = _cell(value)
    if not text:
        return None, ""
    # A NUMBER WRITTEN THE OTHER WAY ROUND IS REFUSED, NOT GUESSED (2026-12-30).
    # "1.234,50" is 1234.50 in a European locale and reads as 1.2345 once the comma
    # is stripped as a thousands separator: a cost a thousand times too small, on a
    # shelf that reconciles cleanly against the file because both sides came from
    # it. So a cell where the last comma comes after the last dot is refused with
    # its row. The same care the other way: "1,234.50" must still import, and a
    # comma followed by three digits is still thousands, or a correct Egyptian file
    # would be refused for being correct.
    if "," in text and "." in text and text.rfind(",") > text.rfind("."):
        return None, f"{text} (decimal comma after a thousands dot: a European-format number)"
    if "," in text and "." not in text:
        for match in re.finditer(r",(\d+)", text):
            if len(match.group(1)) != 3:
                # "12,5" is 12.5 in one convention and 125 in another. Refusing it is
                # the only answer that cannot be silently wrong.
                return None, f"{text} (a decimal comma, not a thousands separator)"
    # Arabic decimal separator, thousands separators, a currency suffix and a
    # parenthesised negative are all things a spreadsheet produces.
    cleaned = text.replace("\u066b", ".").replace(",", "").replace("\u066c", "")
    cleaned = re.sub(r"^(egp|ج\.م|le)\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*(egp|ج\.م|le)$", "", cleaned, flags=re.IGNORECASE)
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    if negative:
        cleaned = cleaned[1:-1]
    try:
        amount = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None, text
    if not amount.is_finite():
        return None, text
    return (-amount if negative else amount), ""


def _date_cell(value: object, extra_formats: Sequence[str] = ()) -> dt.date | None:
    """A date cell in any of the shapes these exports use.

    ``MM/YYYY`` is a real expiry format (a box printed "05/2027") and resolves to
    the LAST day of the month: the medicine is good until the end of it. Resolving
    it to the first would expire stock a month early and hide it from the shelf.
    """
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = _cell(value)
    if not text:
        return None
    # A map's own formats come first: a system that writes 14/2/26 is stating its
    # convention, and the documented formats are what we fall back to.
    for fmt in tuple(extra_formats) + (
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%Y/%m/%d",
    ):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    match = re.fullmatch(r"(\d{1,2})[/-](\d{4})", text)
    if match:
        month, year = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12:
            first_next = dt.date(year + (month == 12), month % 12 + 1, 1)
            return first_next - dt.timedelta(days=1)
    return None


def _date_cell_checked(
    value: object, extra_formats: Sequence[str] = ()
) -> tuple[dt.date | None, str]:
    """A date cell, or (None, the reason it is not one).

    Two refusals beyond "unreadable", both of them dates that would otherwise be
    ACCEPTED with the wrong meaning:

    * ``expiry_hijri`` - the cell carries a Hijri marker, so the year is not a
      Gregorian year and reading it as one is an invention;
    * ``expiry_implausible`` - the year is outside 2000..2100. A Hijri year read as
      Gregorian lands here, and so does a typo that produced the year 4712.
    """
    text = _cell(value)
    # The marker is checked before the parse, because a cell that says "هـ" cannot be
    # read by any Gregorian format anyway, and "unreadable" would hide the reason.
    if text and _HIJRI_MARKERS.search(text):
        return None, "hijri"
    parsed = _date_cell(value, extra_formats)
    if parsed is None:
        return None, ""
    if parsed.year < _EXPIRY_FLOOR.year or parsed.year > _EXPIRY_CEILING.year:
        return None, "implausible"
    return parsed, ""


def _date_detail(value: object, problem: str) -> str:
    """What a rejection says about a date cell, in the reader's own voice.

    One function for the shelf and for the supplier invoices, so the two messages
    cannot drift into saying different things about the same defect.
    """
    text = _cell(value)
    if problem == "hijri":
        return (
            f"{text} (a Hijri date: its year is not a Gregorian year, and reading it"
            " as one would place the date centuries away)"
        )
    if problem == "implausible":
        return (
            f"{text} (the year is outside {_EXPIRY_FLOOR.year}-{_EXPIRY_CEILING.year},"
            " so this is not a date we interpret)"
        )
    return text


def _column_map(header: Sequence[object], aliases: Mapping[str, tuple[str, ...]]) -> dict[str, int]:
    """Canonical column -> 0-based position, matched through the alias table.

    First match wins and a later duplicate of the same canonical column is
    ignored, so a file that carries both "Price" and "SellingPrice" is read from
    the first one rather than from whichever happened to be found last.
    """
    by_norm = {_norm_header(name): position for position, name in enumerate(header)}
    found: dict[str, int] = {}
    for canonical, names in aliases.items():
        for name in names:
            position = by_norm.get(_norm_header(name))
            if position is not None:
                found.setdefault(canonical, position)
                break
    return found


def _require_columns(sheet: str, found: Mapping[str, int], required: Iterable[str]) -> None:
    missing = [column for column in required if column not in found]
    if missing:
        raise CutoverFormatError(
            f"sheet {sheet!r} has no column for {', '.join(missing)}",
            sheet=sheet,
            column=missing[0],
        )


def _records(
    sheet: Any, aliases: Mapping[str, tuple[str, ...]], *, sheet_name: str
) -> tuple[dict[str, int], list[tuple[int, dict[str, object]]]]:
    """The sheet's data rows as (Excel row number, {canonical column: value}).

    The row number is the one Excel prints in the gutter - header is row 1, so
    the first data row is 2. That is the number the operator will look for, and
    the number ``medications.source_row`` stores.
    """
    iterator = sheet.iter_rows(values_only=True)
    header = next(iterator, None)
    if header is None:
        raise CutoverFormatError(f"sheet {sheet_name!r} is empty", sheet=sheet_name)
    columns = _column_map(header, aliases)
    rows: list[tuple[int, dict[str, object]]] = []
    for offset, values in enumerate(iterator, start=2):
        if values is None or all(value is None or _cell(value) == "" for value in values):
            continue
        record = {
            canonical: values[position] if position < len(values) else None
            for canonical, position in columns.items()
        }
        rows.append((offset, record))
    return columns, rows


def read_workbook(path: str | Path, mapping: CutoverMap | None = None) -> WorkbookRows:
    """Open the workbook and read every sheet the map names.

    Raises CutoverFormatError when the file is not this format. Everything else
    that goes wrong per row comes back as a RejectedRow.

    ``mapping`` is the column map to read with: the documented format by default,
    or the map saved for this pharmacy's old system (services/cutover_maps.py).
    The map renames sheets and columns; it cannot change what a row means.
    """
    from openpyxl import load_workbook

    selected = mapping or LEGACY_V1
    workbook = load_workbook(str(path), read_only=True, data_only=True)
    try:
        names = {_norm_header(name): name for name in workbook.sheetnames}
        present: dict[str, str | None] = {}
        for canonical in REQUIRED_SHEETS + OPTIONAL_SHEETS:
            actual = None
            if canonical in selected.sheets:
                for candidate in selected.sheet(canonical).names:
                    actual = names.get(_norm_header(candidate))
                    if actual is not None:
                        break
            present[canonical] = actual
        missing = [sheet for sheet in REQUIRED_SHEETS if present[sheet] is None]
        if missing:
            wanted = selected.sheet(missing[0]).names
            raise CutoverFormatError(
                "the workbook has no "
                + " or ".join(repr(sheet) for sheet in wanted)
                + f" sheet (map {selected.slug!r}); the sheets found were "
                + ", ".join(repr(name) for name in workbook.sheetnames),
                sheet=missing[0],
            )

        result = WorkbookRows(map_slug=selected.slug, map_name=selected.name)
        for canonical in (SHEET_ITEMS, SHEET_CUSTOMERS, SHEET_SUPPLIERS, SHEET_INVOICES):
            actual = present[canonical]
            if actual is None:
                continue
            sheet_map = selected.sheet(canonical)
            columns, rows = _records(workbook[actual], sheet_map.columns, sheet_name=canonical)
            _require_columns(canonical, columns, sheet_map.required)
            result.sheet_rows[canonical] = len(rows)
            if canonical == SHEET_ITEMS:
                _read_items(rows, result, date_formats=selected.date_formats)
            elif canonical == SHEET_CUSTOMERS:
                _read_customers(rows, result)
            elif canonical == SHEET_SUPPLIERS:
                _read_suppliers(rows, result)
            else:
                _read_invoices(rows, result)

        # THE BALANCES SHEET IS NOT A SAVED MAP. OpeningBalances is PharmaOS's own export and
        # re-import (plan ٥.١٤): its five sides are the product's words, not an exporter's column
        # names, so it is read with the one table this file owns rather than through `selected`. A
        # saved map describes somebody else's spreadsheet; this sheet describes ours. It is found by
        # name here because the map never names it, which is also why `present` holds None for it.
        balance_sheet = None
        for candidate in (SHEET_BALANCES,):
            balance_sheet = names.get(_norm_header(candidate))
            if balance_sheet is not None:
                break
        if balance_sheet is not None:
            columns, rows = _records(
                workbook[balance_sheet], BALANCE_COLUMNS, sheet_name=SHEET_BALANCES
            )
            _require_columns(SHEET_BALANCES, columns, BALANCE_REQUIRED_COLUMNS)
            result.sheet_rows[SHEET_BALANCES] = len(rows)
            _read_balances(rows, result)

        if present[SHEET_INFO] is not None:
            result.info = _read_info(
                workbook[present[SHEET_INFO]], selected.sheet(SHEET_INFO).columns
            )
        return result
    finally:
        workbook.close()


def _read_info(sheet: Any, aliases: Mapping[str, tuple[str, ...]] = INFO_COLUMNS) -> dict[str, str]:
    """The cover sheet as a key/value map. Unknown keys are kept, not acted on."""
    info: dict[str, str] = {}
    _, rows = _records(sheet, aliases, sheet_name=SHEET_INFO)
    for _row, record in rows:
        key = _cell(record.get("Key"))
        if not key:
            continue
        info[key] = _cell(record.get("Value"))
    return info


def _read_items(
    rows: Iterable[tuple[int, dict[str, object]]],
    out: WorkbookRows,
    *,
    date_formats: Sequence[str] = (),
) -> None:
    for row, record in rows:
        name = _cell(record.get("TradeName"))
        qty, qty_text = _decimal_cell(record.get("Qty"))
        cost, cost_text = _decimal_cell(record.get("CostPrice"))
        pack_size, pack_text = _decimal_cell(record.get("PackSize"))
        retail, _retail_text = _decimal_cell(record.get("RetailPrice"))
        expiry_raw = record.get("Expiry")
        expiry, expiry_problem = _date_cell_checked(expiry_raw, date_formats)
        batch = _cell(record.get("BatchNo"))

        if not name:
            out.rejected.append(RejectedRow(SHEET_ITEMS, row, "no_name"))
            continue
        if qty is None:
            # "12 pcs" and an empty cell are the same defect: the shelf quantity
            # is unknown, and importing the row as zero stock would be a lie.
            out.rejected.append(
                RejectedRow(
                    SHEET_ITEMS,
                    row,
                    "quantity_unreadable" if qty_text else "quantity_missing",
                    detail=qty_text,
                    name=name,
                )
            )
            continue
        if qty < 0:
            # A negative count is the old system's book being wrong (sold more
            # than it recorded). It is reported, never received: a negative batch
            # is not stock, and the operator has to fix the line in their system.
            out.rejected.append(
                RejectedRow(SHEET_ITEMS, row, "negative_quantity", detail=str(qty), name=name)
            )
            continue
        if pack_size is not None and pack_size <= 0:
            out.rejected.append(
                RejectedRow(SHEET_ITEMS, row, "pack_size_invalid", detail=pack_text, name=name)
            )
            continue
        if qty > 0:
            # Only a row that lands a batch needs a lot, a cost and an expiry. A
            # zero-quantity row is the item list, and an item with nothing on the
            # shelf has no lot to record.
            if not batch:
                out.rejected.append(RejectedRow(SHEET_ITEMS, row, "batch_missing", name=name))
                continue
            if expiry is None:
                if expiry_problem in {"hijri", "implausible"}:
                    out.rejected.append(
                        RejectedRow(
                            SHEET_ITEMS,
                            row,
                            f"expiry_{expiry_problem}",
                            detail=_date_detail(expiry_raw, expiry_problem),
                            name=name,
                        )
                    )
                    continue
                out.rejected.append(
                    RejectedRow(
                        SHEET_ITEMS,
                        row,
                        "expiry_unreadable" if _cell(expiry_raw) else "expiry_missing",
                        detail=_cell(expiry_raw),
                        name=name,
                    )
                )
                continue
            if cost is None:
                out.rejected.append(
                    RejectedRow(
                        SHEET_ITEMS,
                        row,
                        "cost_unreadable" if cost_text else "cost_missing",
                        detail=cost_text,
                        name=name,
                    )
                )
                continue
            if cost < 0:
                out.rejected.append(
                    RejectedRow(SHEET_ITEMS, row, "negative_cost", detail=str(cost), name=name)
                )
                continue
        elif cost is not None and cost < 0:
            out.rejected.append(
                RejectedRow(SHEET_ITEMS, row, "negative_cost", detail=str(cost), name=name)
            )
            continue

        out.items.append(
            StockRow(
                row=row,
                item_code=_cell(record.get("ItemCode")),
                trade_name=name,
                trade_name_ar=_cell(record.get("TradeNameAr")),
                barcode=_cell(record.get("Barcode")),
                pack_size=pack_size,
                pack_unit=_cell(record.get("PackUnit")),
                qty_packs=qty,
                cost_per_pack=cost,
                retail_price=retail,
                batch_number=batch,
                expiry=expiry,
                shelf=_cell(record.get("Shelf")),
                supplier=_cell(record.get("Supplier")),
            )
        )


def _read_customers(rows: Iterable[tuple[int, dict[str, object]]], out: WorkbookRows) -> None:
    for row, record in rows:
        name = _cell(record.get("Name"))
        balance, balance_text = _decimal_cell(record.get("Balance"))
        if not name:
            out.rejected.append(RejectedRow(SHEET_CUSTOMERS, row, "no_name"))
            continue
        if balance is None and balance_text:
            out.rejected.append(
                RejectedRow(
                    SHEET_CUSTOMERS, row, "balance_unreadable", detail=balance_text, name=name
                )
            )
            continue
        out.customers.append(
            CustomerRow(
                row=row,
                name=name,
                phone=_cell(record.get("Phone")),
                balance=balance,
                notes=_cell(record.get("Notes")),
            )
        )


def _read_suppliers(rows: Iterable[tuple[int, dict[str, object]]], out: WorkbookRows) -> None:
    for row, record in rows:
        name = _cell(record.get("Name"))
        balance, balance_text = _decimal_cell(record.get("Balance"))
        if not name:
            out.rejected.append(RejectedRow(SHEET_SUPPLIERS, row, "no_name"))
            continue
        if balance is None and balance_text:
            out.rejected.append(
                RejectedRow(
                    SHEET_SUPPLIERS, row, "balance_unreadable", detail=balance_text, name=name
                )
            )
            continue
        out.suppliers.append(
            SupplierRow(
                row=row,
                name=name,
                phone=_cell(record.get("Phone")),
                balance=balance,
                notes=_cell(record.get("Notes")),
            )
        )


#: The five sides the product knows. A sheet row naming anything else is rejected by name rather
#: than silently dropped: an opening balance that vanished in a handover is the kind of gap nobody
#: finds until a reconciliation, months later.
BALANCE_SIDES = ("customer", "supplier", "cash", "stock", "capital")


def _read_balances(rows: Iterable[tuple[int, dict[str, object]]], out: WorkbookRows) -> None:
    for row, record in rows:
        side = _cell(record.get("Side")).strip().casefold()
        if side not in BALANCE_SIDES:
            out.rejected.append(
                RejectedRow(
                    sheet=SHEET_BALANCES,
                    row=row,
                    reason=f"unknown opening side {side or '(blank)'}",
                    raw={"Side": _cell(record.get("Side"))},
                )
            )
            continue
        amount, amount_text = _decimal_cell(record.get("Amount"))
        if amount is None and amount_text:
            out.rejected.append(
                RejectedRow(
                    sheet=SHEET_BALANCES,
                    row=row,
                    reason=f"amount {amount_text!r} is not a number",
                    raw={"Amount": amount_text},
                )
            )
            continue
        out.balances.append(
            BalanceRow(
                row=row,
                side=side,
                amount=amount,
                status=_cell(record.get("Status")).strip().casefold() or "approved",
                approved_at=_cell(record.get("ApprovedAt")),
                note=_cell(record.get("Note")),
            )
        )


def _read_invoices(rows: Iterable[tuple[int, dict[str, object]]], out: WorkbookRows) -> None:
    for row, record in rows:
        supplier = _cell(record.get("Supplier"))
        invoice_no = _cell(record.get("InvoiceNo"))
        amount, amount_text = _decimal_cell(record.get("Amount"))
        if not supplier:
            out.rejected.append(RejectedRow(SHEET_INVOICES, row, "no_supplier"))
            continue
        if not invoice_no:
            out.rejected.append(
                RejectedRow(SHEET_INVOICES, row, "no_invoice_number", name=supplier)
            )
            continue
        if amount is None:
            out.rejected.append(
                RejectedRow(
                    SHEET_INVOICES,
                    row,
                    "amount_unreadable" if amount_text else "amount_missing",
                    detail=amount_text,
                    name=supplier,
                )
            )
            continue
        if amount <= 0:
            # An invoice that is already paid has no opening balance to carry.
            # Reported rather than posted: a zero entry cannot exist in the
            # supplier ledger, and a negative one would read as a credit.
            out.rejected.append(
                RejectedRow(
                    SHEET_INVOICES,
                    row,
                    "invoice_not_outstanding",
                    detail=str(amount),
                    name=supplier,
                )
            )
            continue
        # THE INVOICE DATES ARE NOT DECORATION (2026-12-30). They go into the
        # opening-balance line's note ("carried over: dated ..., due ..."), and that
        # note is where a person later reads a date as fact: there is no per-invoice
        # due-date column, so ageing an old debt by due date means reading it. A
        # Hijri date parsed as the Gregorian year 1447 therefore does not lose a
        # detail, it plants a wrong fact in the only place the fact is kept. So a date
        # cell that is present but not a date we can read refuses the row and the
        # operator fixes their file. A BLANK cell is still fine: the column is
        # optional, and "the file gave no date" is not a date we invented.
        invoice_date, invoice_problem = _date_cell_checked(record.get("InvoiceDate"))
        if invoice_problem:
            out.rejected.append(
                RejectedRow(
                    SHEET_INVOICES,
                    row,
                    f"invoice_date_{invoice_problem}",
                    detail=_date_detail(record.get("InvoiceDate"), invoice_problem),
                    name=supplier,
                )
            )
            continue
        due_date, due_problem = _date_cell_checked(record.get("DueDate"))
        if due_problem:
            out.rejected.append(
                RejectedRow(
                    SHEET_INVOICES,
                    row,
                    f"due_date_{due_problem}",
                    detail=_date_detail(record.get("DueDate"), due_problem),
                    name=supplier,
                )
            )
            continue
        out.invoices.append(
            InvoiceRow(
                row=row,
                supplier=supplier,
                invoice_no=invoice_no,
                invoice_date=invoice_date,
                due_date=due_date,
                amount=amount,
            )
        )


def quantize_qty(value: Decimal) -> Decimal:
    return value.quantize(_QTY_SCALE, rounding=ROUND_HALF_UP)


def quantize_money(value: Decimal) -> Decimal:
    return value.quantize(_MONEY_SCALE, rounding=ROUND_HALF_UP)


def quantize_cost(value: Decimal) -> Decimal:
    return value.quantize(_COST_SCALE, rounding=ROUND_HALF_UP)
