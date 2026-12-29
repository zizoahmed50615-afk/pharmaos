"""One column map per legacy system, saved as data so a new exporter is not code.

WHY THIS MODULE EXISTS (plan task 7.5). The reader in ``cutover_format`` knows how
to read a workbook; what it must not know is the vocabulary of every pharmacy
system in Egypt. The alias table that used to live inside the reader was code: the
second pharmacy whose exporter prints ``Stock`` where the first prints ``Qty``
cost a Python change, a review and a release - for a fact that is one line of
data. A map is that line, and this module is what loads it.

THREE THINGS, AND NOTHING ELSE:

  * ``LEGACY_V1`` - the documented format (docs/cutover-export-format.md), the
    default. It is a map like any other, which is what keeps the documented format
    and the operator's map from drifting into two vocabularies.
  * a saved map per system - JSON in the pharmacy's data directory, so the next
    pharmacy on the same system reuses it, and a corrected map travels with the
    installation it was written for.
  * a draft map read off a real workbook's headers - because the first file from a
    system nobody has seen yet is exactly when hand-writing a map is guesswork.
    The draft names every header it could not place, so the operator maps what is
    unknown instead of inventing what is.

WHAT A MAP CANNOT DO: change what a row MEANS. A map renames columns and sheets;
it does not turn a quantity into a price, make an expiry optional, or teach the
importer a new sheet. Those are format decisions with a spec and a test behind
them, and a JSON file that could change them would be a second importer.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pharmaos_api.services.workbook_sheets import ACCEPTED_ITEM_SHEETS, CUTOVER_ITEM_SHEET

#: The importer's own sheet keys. A map renames the FILE's sheets; these keys are
#: what the reader asks for, and they do not change per system.
SHEET_ITEMS = CUTOVER_ITEM_SHEET
SHEET_CUSTOMERS = "Customers"
SHEET_SUPPLIERS = "Suppliers"
SHEET_INVOICES = "SupplierInvoices"
SHEET_INFO = "ExportInfo"

#: Every canonical column the reader knows, per sheet. A map may only map these:
#: an unknown key in a map is a typo that would silently drop a column, so it is
#: refused with the list of what it could have meant.
KNOWN_COLUMNS: Mapping[str, tuple[str, ...]] = {
    SHEET_ITEMS: (
        "ItemCode",
        "TradeName",
        "TradeNameAr",
        "Barcode",
        "PackSize",
        "PackUnit",
        "Qty",
        "CostPrice",
        "RetailPrice",
        "BatchNo",
        "Expiry",
        "Shelf",
        "Supplier",
    ),
    SHEET_CUSTOMERS: ("Name", "Phone", "Balance", "Notes"),
    SHEET_SUPPLIERS: ("Name", "Phone", "Balance", "Notes"),
    SHEET_INVOICES: ("Supplier", "InvoiceNo", "InvoiceDate", "DueDate", "Amount"),
    SHEET_INFO: ("Key", "Value"),
}

#: Columns a row cannot be read without, per sheet. A map may not remove these.
REQUIRED_COLUMNS: Mapping[str, tuple[str, ...]] = {
    SHEET_ITEMS: ("TradeName", "Qty"),
    SHEET_CUSTOMERS: ("Name",),
    SHEET_SUPPLIERS: ("Name",),
    SHEET_INVOICES: ("Supplier", "InvoiceNo", "Amount"),
    SHEET_INFO: (),
}

#: The keys an ExportInfo sheet may carry. Only System and ExportedAt are read.
INFO_KEYS = ("System", "SystemVersion", "ExportedAt", "Branch", "Currency", "RowCount")


class CutoverMapError(Exception):
    """The map is not a map: names the file, the key and what it could have been."""


@dataclass(frozen=True)
class SheetMap:
    """What one exporter calls one sheet, and its columns.

    ``names`` is ordered by preference: a workbook carrying two of them is read
    from the first, so the map decides which wins when a system renamed its sheet
    mid-version and kept both.
    """

    names: tuple[str, ...]
    columns: Mapping[str, tuple[str, ...]]
    required: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "names": list(self.names),
            "columns": {key: list(value) for key, value in self.columns.items()},
            "required": list(self.required),
        }


@dataclass(frozen=True)
class CutoverMap:
    """One legacy system's vocabulary.

    ``date_formats`` are extra strptime formats tried before the documented ones,
    because a system that writes ``14/2/26`` is telling us its own convention and
    guessing at it is how a lot lands with the wrong expiry.
    """

    slug: str
    name: str
    sheets: Mapping[str, SheetMap]
    date_formats: tuple[str, ...] = ()
    notes: str = ""

    def sheet(self, canonical: str) -> SheetMap:
        try:
            return self.sheets[canonical]
        except KeyError:  # pragma: no cover - the builtin always carries every sheet
            raise CutoverMapError(f"map {self.slug!r} has no {canonical!r} sheet") from None

    def as_dict(self) -> dict[str, object]:
        return {
            "slug": self.slug,
            "name": self.name,
            "date_formats": list(self.date_formats),
            "notes": self.notes,
            "sheets": {key: value.as_dict() for key, value in self.sheets.items()},
        }


def _norm_header(value: object) -> str:
    """A header cell reduced to letters and digits: 'Trade Name' -> 'tradename'."""
    text = unicodedata.normalize("NFKC", str(value or ""))
    return re.sub(r"[^0-9a-z]", "", text.casefold())


# --------------------------------------------------------------------------- #
# The documented format, as a map.
# --------------------------------------------------------------------------- #

#: Column names the documented format writes, then the aliases real exporters have
#: been seen to print. The first name in each tuple is the canonical spelling the
#: spec documents; matching is on the normalised header, so "Trade Name",
#: "trade_name" and "TRADENAME" are one column.
_LEGACY_V1_ITEMS: Mapping[str, tuple[str, ...]] = {
    "ItemCode": ("ItemCode", "Item Code", "Code", "ItemNo"),
    "TradeName": ("TradeName", "Trade Name", "ItemName", "Item Name", "ProductName", "Name"),
    "TradeNameAr": ("TradeNameAr", "ArabicName", "NameAr", "Trade Name Ar"),
    "Barcode": ("Barcode", "Bar Code", "GTIN", "EAN"),
    "PackSize": ("PackSize", "Pack Size", "UnitsPerPack", "Units Per Pack", "Pack"),
    "PackUnit": ("PackUnit", "Pack Unit", "Unit", "BaseUnit"),
    "Qty": ("Qty", "Quantity", "QtyOnHand", "Stock", "OnHand"),
    "CostPrice": ("CostPrice", "Cost Price", "Cost", "PurchasePrice", "BuyPrice"),
    "RetailPrice": ("RetailPrice", "Retail Price", "Price", "SellingPrice", "SalePrice"),
    "BatchNo": ("BatchNo", "Batch No", "Batch", "Lot", "LotNo"),
    "Expiry": ("Expiry", "ExpiryDate", "Expiry Date", "Exp", "ExpireDate"),
    "Shelf": ("Shelf", "ShelfLocation", "Shelf Location", "Bin", "Location"),
    "Supplier": ("Supplier", "SupplierName", "Distributor", "Vendor"),
}

_LEGACY_V1_CUSTOMERS: Mapping[str, tuple[str, ...]] = {
    "Name": ("Name", "CustomerName", "Customer Name", "Customer"),
    "Phone": ("Phone", "Mobile", "Telephone", "PhoneNumber"),
    "Balance": ("Balance", "Debt", "Owed", "Outstanding", "AmountDue"),
    "Notes": ("Notes", "Note", "Comment"),
}

_LEGACY_V1_SUPPLIERS: Mapping[str, tuple[str, ...]] = {
    "Name": ("Name", "SupplierName", "Supplier Name", "Supplier", "Distributor"),
    "Phone": ("Phone", "Mobile", "Telephone", "PhoneNumber"),
    "Balance": ("Balance", "Debt", "Owed", "Outstanding", "AmountDue"),
    "Notes": ("Notes", "Note", "Comment"),
}

_LEGACY_V1_INVOICES: Mapping[str, tuple[str, ...]] = {
    "Supplier": ("Supplier", "SupplierName", "Distributor", "Vendor"),
    "InvoiceNo": ("InvoiceNo", "Invoice No", "InvoiceNumber", "Invoice Number", "Reference"),
    "InvoiceDate": ("InvoiceDate", "Invoice Date", "Date"),
    "DueDate": ("DueDate", "Due Date", "PaymentDue"),
    "Amount": ("Amount", "Outstanding", "Balance", "Total", "AmountDue"),
}

_LEGACY_V1_INFO: Mapping[str, tuple[str, ...]] = {
    "Key": ("Key", "Field", "Name"),
    "Value": ("Value", "Data"),
}

LEGACY_V1 = CutoverMap(
    slug="legacy-v1",
    name="The documented export format (v1)",
    notes=(
        "The format written in docs/cutover-export-format.md. Every other map is a"
        " difference from this one, which is why this one is not a JSON file: it is"
        " the spec."
    ),
    sheets={
        SHEET_ITEMS: SheetMap(
            # Both names the tree accepts, in its own order (workbook_sheets):
            # a workbook carrying either is read, and the first match wins.
            names=ACCEPTED_ITEM_SHEETS,
            columns=_LEGACY_V1_ITEMS,
            required=REQUIRED_COLUMNS[SHEET_ITEMS],
        ),
        SHEET_CUSTOMERS: SheetMap(
            names=("Customers",),
            columns=_LEGACY_V1_CUSTOMERS,
            required=REQUIRED_COLUMNS[SHEET_CUSTOMERS],
        ),
        SHEET_SUPPLIERS: SheetMap(
            names=("Suppliers",),
            columns=_LEGACY_V1_SUPPLIERS,
            required=REQUIRED_COLUMNS[SHEET_SUPPLIERS],
        ),
        SHEET_INVOICES: SheetMap(
            names=("SupplierInvoices",),
            columns=_LEGACY_V1_INVOICES,
            required=REQUIRED_COLUMNS[SHEET_INVOICES],
        ),
        SHEET_INFO: SheetMap(names=("ExportInfo",), columns=_LEGACY_V1_INFO),
    },
)

BUILTIN_MAPS: Mapping[str, CutoverMap] = {LEGACY_V1.slug: LEGACY_V1}


# --------------------------------------------------------------------------- #
# Reading a map written by an operator.
# --------------------------------------------------------------------------- #


def map_from_dict(data: Mapping[str, Any], *, origin: str = "<map>") -> CutoverMap:
    """Validate one map document. Refuses anything that would silently drop data.

    The refusals are the point. A map with a misspelled column key would import
    the file with that column missing and report success; a map that omits a
    required column would import a shelf of zeroes. Both are caught here, by name.
    """
    slug = str(data.get("slug") or "").strip()
    if not slug:
        raise CutoverMapError(f"{origin}: the map has no 'slug' (the name it is saved under)")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", slug):
        raise CutoverMapError(
            f"{origin}: slug {slug!r} must be lowercase letters, digits, dot, dash or"
            " underscore, and is what `--map` is given later"
        )
    name = str(data.get("name") or slug).strip()
    sheets_raw = data.get("sheets")
    if not isinstance(sheets_raw, Mapping):
        raise CutoverMapError(f"{origin}: the map has no 'sheets' object")

    sheets: dict[str, SheetMap] = {}
    for canonical in KNOWN_COLUMNS:
        raw = sheets_raw.get(canonical)
        if raw is None:
            if canonical == SHEET_ITEMS:
                raise CutoverMapError(
                    f"{origin}: the map has no {SHEET_ITEMS!r} sheet, and a workbook"
                    " without items has nothing to import"
                )
            continue
        if not isinstance(raw, Mapping):
            raise CutoverMapError(f"{origin}: sheet {canonical!r} is not an object")
        names_raw = raw.get("names") or ()
        names = tuple(str(item).strip() for item in names_raw if str(item).strip())
        if not names:
            raise CutoverMapError(
                f"{origin}: sheet {canonical!r} names no sheet; give the header row's"
                " sheet name in 'names'"
            )
        columns_raw = raw.get("columns") or {}
        if not isinstance(columns_raw, Mapping):
            raise CutoverMapError(f"{origin}: sheet {canonical!r} has no 'columns' object")
        columns: dict[str, tuple[str, ...]] = {}
        for key, aliases in columns_raw.items():
            canonical_column = str(key)
            if canonical_column not in KNOWN_COLUMNS[canonical]:
                raise CutoverMapError(
                    f"{origin}: sheet {canonical!r} maps an unknown column"
                    f" {canonical_column!r}; the columns the reader knows are"
                    f" {', '.join(KNOWN_COLUMNS[canonical])}"
                )
            alias_list: tuple[str, ...]
            if isinstance(aliases, str):
                alias_list = (aliases,)
            elif isinstance(aliases, Sequence):
                alias_list = tuple(str(alias).strip() for alias in aliases if str(alias).strip())
            else:
                raise CutoverMapError(
                    f"{origin}: column {canonical_column!r} of {canonical!r} must be a"
                    " string or a list of strings"
                )
            if not alias_list:
                raise CutoverMapError(
                    f"{origin}: column {canonical_column!r} of {canonical!r} names no"
                    " header to look for"
                )
            columns[canonical_column] = alias_list
        required = tuple(str(item) for item in (raw.get("required") or ()))
        missing_required = [item for item in REQUIRED_COLUMNS[canonical] if item not in columns]
        if missing_required:
            raise CutoverMapError(
                f"{origin}: sheet {canonical!r} does not map {', '.join(missing_required)},"
                " which no row can be read without"
            )
        unknown_required = [item for item in required if item not in columns]
        if unknown_required:
            raise CutoverMapError(
                f"{origin}: sheet {canonical!r} requires {', '.join(unknown_required)} but"
                " does not map it"
            )
        sheets[canonical] = SheetMap(
            names=names, columns=columns, required=required or REQUIRED_COLUMNS[canonical]
        )

    formats_raw = data.get("date_formats") or ()
    if isinstance(formats_raw, str):
        formats_raw = (formats_raw,)
    formats = tuple(str(item) for item in formats_raw if str(item).strip())
    for fmt in formats:
        # A format is checked by round-tripping a date through it: a bare '%' or a
        # directive the platform does not know fails here, at the map, instead of
        # turning every expiry in the file into "unreadable" three steps later.
        try:
            sample = dt.datetime(2000, 1, 1).strftime(fmt)
            _ = dt.datetime.strptime(sample, fmt)
        except ValueError as exc:
            raise CutoverMapError(
                f"{origin}: date format {fmt!r} is not a strptime format ({exc})"
            ) from None

    return CutoverMap(
        slug=slug,
        name=name,
        sheets=sheets,
        date_formats=formats,
        notes=str(data.get("notes") or ""),
    )


def maps_dir(data_dir: Path | str | None = None) -> Path:
    """Where saved maps live: the pharmacy's data directory, not the code tree.

    A map is a fact about a system this installation met. Keeping it beside the
    database means a reinstall of the app does not lose the mapping, and a support
    engineer can read it from a backup without a checkout.
    """
    if data_dir is None:
        import os

        raw = os.environ.get("PHARMAOS_DATA_DIR")
        base = Path(raw) if raw else Path(".")
    else:
        base = Path(data_dir)
    return base / "cutover-maps"


def drafts_dir(data_dir: Path | str | None = None) -> Path:
    """Where unfinished maps live: a draft is not a map until a person finishes it."""
    return maps_dir(data_dir) / "drafts"


def save_map(
    mapping: CutoverMap, *, data_dir: Path | str | None = None, draft: bool = False
) -> Path:
    """Write a map under its slug. The next pharmacy on that system passes --map <slug>.

    A DRAFT IS NOT SAVED AS A MAP. A map read off a file's headers that has not yet
    placed every header would be listed as usable and then refuse the file it was
    read from - the worst of both. Drafts live in a ``drafts`` subdirectory, which
    ``--list-maps`` does not list, and the operator moves the file up when it is
    finished.
    """
    if mapping.slug in BUILTIN_MAPS:
        raise CutoverMapError(
            f"{mapping.slug!r} is a built-in map and cannot be overwritten; save this one"
            " under its own slug"
        )
    directory = drafts_dir(data_dir) if draft else maps_dir(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{mapping.slug}.json"
    path.write_text(
        json.dumps(mapping.as_dict(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    return path


def load_map(ref: str, *, data_dir: Path | str | None = None) -> CutoverMap:
    """Resolve ``--map``: a built-in slug, a saved slug, or a path to a JSON file."""
    text = str(ref).strip()
    if not text:
        raise CutoverMapError("--map was given an empty name")
    if text in BUILTIN_MAPS:
        return BUILTIN_MAPS[text]
    candidate = Path(text)
    if candidate.suffix.lower() == ".json" or candidate.is_file():
        if not candidate.is_file():
            raise CutoverMapError(
                f"no map file at {candidate}; the saved maps are"
                f" {', '.join(sorted(_saved_slugs(data_dir))) or 'none'}"
            )
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CutoverMapError(f"{candidate} is not valid JSON: {exc}") from None
        return map_from_dict(data, origin=str(candidate))
    saved = maps_dir(data_dir) / f"{text}.json"
    if saved.is_file():
        try:
            data = json.loads(saved.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CutoverMapError(f"{saved} is not valid JSON: {exc}") from None
        return map_from_dict(data, origin=str(saved))
    known = sorted(set(BUILTIN_MAPS) | _saved_slugs(data_dir))
    raise CutoverMapError(
        f"no map called {text!r}. Known maps: {', '.join(known)}."
        f" Saved maps live in {maps_dir(data_dir)}; pass a path to use a map from anywhere."
    )


def _saved_slugs(data_dir: Path | str | None) -> set[str]:
    directory = maps_dir(data_dir)
    if not directory.is_dir():
        return set()
    return {path.stem for path in directory.glob("*.json")}


def available_maps(*, data_dir: Path | str | None = None) -> list[tuple[str, str, str]]:
    """(slug, name, where it came from) for every map this installation can use."""
    found: list[tuple[str, str, str]] = [
        (slug, mapping.name, "built in") for slug, mapping in sorted(BUILTIN_MAPS.items())
    ]
    for slug in sorted(_saved_slugs(data_dir)):
        if slug in BUILTIN_MAPS:
            continue
        try:
            mapping = load_map(slug, data_dir=data_dir)
        except CutoverMapError as exc:
            found.append((slug, f"unreadable: {exc}", "saved"))
            continue
        found.append((slug, mapping.name, "saved"))
    return found


def draft_from_headers(
    sheets: Mapping[str, Sequence[object]],
    *,
    slug: str,
    name: str = "",
    sheet_names: Mapping[str, str] | None = None,
    base: CutoverMap | None = None,
) -> tuple[CutoverMap, dict[str, list[str]]]:
    """A starting map read off a workbook's own headers.

    Returns the map and, per sheet, the headers that matched nothing. The second
    half is the honest part: a header nobody mapped is a column whose meaning is
    unknown, and the operator is the only one who can say what it holds. Guessing
    would be how a price column silently becomes a quantity.
    """
    template = base or LEGACY_V1
    built: dict[str, SheetMap] = {}
    unmatched: dict[str, list[str]] = {}
    for canonical, header in sheets.items():
        template_sheet = template.sheet(canonical)
        present = {
            _norm_header(cell): str(cell).strip() for cell in header if str(cell or "").strip()
        }
        columns: dict[str, tuple[str, ...]] = {}
        used: set[str] = set()
        for column, aliases in template_sheet.columns.items():
            matched = [alias for alias in aliases if _norm_header(alias) in present]
            if matched:
                columns[column] = tuple(matched)
                used.update(_norm_header(alias) for alias in matched)
        leftovers = [original for norm, original in present.items() if norm not in used]
        if leftovers:
            unmatched[canonical] = leftovers
        names: tuple[str, ...] = template_sheet.names
        if sheet_names and sheet_names.get(canonical):
            names = (sheet_names[canonical],) + tuple(
                item for item in names if item != sheet_names[canonical]
            )
        built[canonical] = SheetMap(
            names=names,
            columns=columns or template_sheet.columns,
            required=tuple(item for item in template_sheet.required if item in columns)
            or template_sheet.required,
        )
    mapping = CutoverMap(
        slug=slug,
        name=name or slug,
        sheets=built,
        date_formats=template.date_formats,
        notes="Drafted from a workbook's headers; columns that matched nothing are listed"
        " in the draft's 'unmapped' report and need a person to name them.",
    )
    return mapping, unmatched


def draft_from_workbook(
    path: str | Path, *, slug: str, name: str = "", base: CutoverMap | None = None
) -> tuple[CutoverMap, dict[str, list[str]]]:
    """Read the first row of every known sheet and draft a map from it.

    The file is opened read-only: drafting a map must not be able to change the
    pharmacy's export.
    """
    from openpyxl import load_workbook

    workbook = load_workbook(str(path), read_only=True, data_only=True)
    try:
        template = base or LEGACY_V1
        by_norm = {_norm_header(item): item for item in workbook.sheetnames}
        headers: dict[str, Sequence[object]] = {}
        sheet_names: dict[str, str] = {}
        for canonical in KNOWN_COLUMNS:
            template_sheet = template.sheet(canonical)
            actual = next(
                (
                    by_norm.get(_norm_header(item))
                    for item in template_sheet.names
                    if by_norm.get(_norm_header(item))
                ),
                None,
            )
            if actual is None:
                continue
            first = next(workbook[actual].iter_rows(max_row=1, values_only=True), ())
            headers[canonical] = list(first or ())
            sheet_names[canonical] = actual

        # THE ITEMS SHEET OF A SYSTEM NOBODY HAS SEEN IS NOT CALLED WHAT WE CALL IT.
        # When no sheet carries a name the template knows, the items sheet is the one
        # whose header matches the most item columns, and the draft names that sheet.
        # Falling back to "the first sheet" would draft a map for whatever the
        # workbook happens to open on.
        if SHEET_ITEMS not in sheet_names and workbook.sheetnames:
            aliases = template.sheet(SHEET_ITEMS).columns
            best: tuple[int, str, Sequence[object]] | None = None
            for candidate in workbook.sheetnames:
                first = next(workbook[candidate].iter_rows(max_row=1, values_only=True), ())
                header = list(first or ())
                present = {_norm_header(cell) for cell in header if str(cell or "").strip()}
                score = sum(
                    1
                    for names in aliases.values()
                    if any(_norm_header(alias) in present for alias in names)
                )
                if best is None or score > best[0]:
                    best = (score, candidate, header)
            if best is not None:
                headers[SHEET_ITEMS] = best[2]
                sheet_names[SHEET_ITEMS] = best[1]
    finally:
        workbook.close()
    return draft_from_headers(headers, slug=slug, name=name, sheet_names=sheet_names, base=base)


__all__ = [
    "BUILTIN_MAPS",
    "CutoverMap",
    "CutoverMapError",
    "INFO_KEYS",
    "KNOWN_COLUMNS",
    "LEGACY_V1",
    "REQUIRED_COLUMNS",
    "SHEET_CUSTOMERS",
    "SHEET_INFO",
    "SHEET_INVOICES",
    "SHEET_ITEMS",
    "SHEET_SUPPLIERS",
    "SheetMap",
    "available_maps",
    "draft_from_headers",
    "drafts_dir",
    "draft_from_workbook",
    "load_map",
    "map_from_dict",
    "maps_dir",
    "save_map",
]
