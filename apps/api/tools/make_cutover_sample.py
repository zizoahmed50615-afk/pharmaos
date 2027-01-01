#!/usr/bin/env python
"""Build the synthetic pharmacy export the cutover path is proved against.

This writes the file described by docs/cutover-export-format.md - a workbook a
Windows-era pharmacy system would print - and it deliberately contains the rows a
real export contains and a demo file does not:

  1. an item with no barcode at all (a repackaged bottle, a fridge item);
  2. an item whose pack size disagrees with the catalogue's for the same barcode,
     which is either a different pack of the same medicine or a different
     medicine, and either way changes what three boxes means;
  3. a negative stock line, because an old system's book goes negative whenever
     it sold something it never received;
  4. a customer carrying a balance the pharmacy will still be collecting;
  5. suppliers with outstanding invoices - one of them declaring a balance that
     disagrees with its own invoices, which is the case a lump-sum opening
     balance would have hidden;
  6. a malformed row: a quantity cell reading "12 pcs", which is what a person
     typing into Excel produces and what a formatted export writes;
  7. an item with nothing on the shelf (no lot, no expiry, no cost);
  8. a lot that expired before the switch, because the shelf really does hold it;
  9. a pack size of zero, which refuses the row as pack_size_invalid;
 10. a quantity with no batch number, which refuses the row as batch_missing.

Usage:
    python tools/make_cutover_sample.py --out /tmp/pharmacy-export.xlsx

``run`` exists for the test suite: barcodes are unique across the whole catalogue
and item names are unique per name key, so a test that runs twice against the same
database needs identifiers of its own. With no run token the file uses the
realistic barcodes a pharmacy would actually print.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
from pathlib import Path

from openpyxl import Workbook

#: The day the pharmacy switches. Balances are dated to it and the expiry cases
#: are chosen relative to it.
SWITCH_DATE = dt.date(2026, 12, 16)

#: The item the pack-mismatch case hangs on. The pharmacy's export says its box
#: holds 24; the catalogue says 20. The test seeds the catalogue with this row's
#: own barcode so the two can disagree.
PACK_MISMATCH_NAME = "Panadol Extra 24 tab"

ITEMS_HEADER = [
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
]

CUSTOMERS_HEADER = ["Name", "Phone", "Balance", "Notes"]

SUPPLIERS_HEADER = ["Name", "Phone", "Balance", "Notes"]

INVOICES_HEADER = ["Supplier", "InvoiceNo", "InvoiceDate", "DueDate", "Amount"]


def _barcode(index: int, run: str) -> str:
    """A 13-digit barcode: realistic, and unique per run when the suite gives one.

    622 is the Egyptian GS1 prefix. The length matters as much as the value: a
    barcode that is not 8, 12, 13 or 14 digits cannot identify anything, so the
    importer would store it as absent and the item would not link - which is the
    right behaviour for a real placeholder and the wrong test fixture for a
    real barcode. The run token is padded rather than truncated for that reason.
    """
    if run:
        # Six digits out of the run token: enough that two runs of the suite cannot
        # collide on a barcode, which would make the second run LINK to the first
        # run's item and quietly test nothing.
        token = f"{int(hashlib.sha256(run.encode()).hexdigest()[:8], 16) % 10**6:06d}"
    else:
        token = "700000"  # noqa: S105 - a barcode prefix, not a secret
    return "622" + token + f"{index:04d}"


def _items(run: str) -> list[list[object]]:
    suffix = f" {run}" if run else ""
    return [
        # an ordinary box, created by the import
        [
            "A-1001",
            "Augmentin 1g 14 tab" + suffix,
            "أوجمنتين ١ جم",
            _barcode(1, run),
            14,
            "tablet",
            3,
            84.00,
            96.00,
            "AU-2401",
            dt.date(2027, 8, 31),
            "A1",
            "Ibn Sina Pharma",
        ],
        # the pack level that disagrees with the catalogue (24 here, 20 there)
        [
            "A-1002",
            PACK_MISMATCH_NAME + suffix,
            "بنادول إكسترا",
            _barcode(2, run),
            24,
            "tablet",
            3,
            96.00,
            120.00,
            "PN-7712",
            dt.date(2027, 11, 30),
            "A2",
            "Ibn Sina Pharma",
        ],
        # a product with no barcode at all
        [
            "A-1003",
            "Normal Saline 0.9% 500ml" + suffix,
            "محلول ملح ٥٠٠ مل",
            "",
            1,
            "bottle",
            12,
            18.50,
            25.00,
            "NS-11",
            dt.date(2028, 3, 31),
            "B4",
            "Multipharma",
        ],
        # a negative stock line: the old system sold more than it ever received
        [
            "A-1004",
            "Zincovit 30 tab" + suffix,
            "زنكوفيت",
            _barcode(4, run),
            30,
            "tablet",
            -2,
            45.00,
            60.00,
            "ZC-9",
            dt.date(2027, 1, 31),
            "C1",
            "Multipharma",
        ],
        # malformed: the quantity cell holds a number and a unit glued together
        [
            "A-1005",
            "Brufen 600 30 tab" + suffix,
            "بروفين ٦٠٠",
            _barcode(5, run),
            30,
            "tablet",
            "12 pcs",
            66.00,
            84.00,
            "BR-451",
            dt.date(2027, 6, 30),
            "C2",
            "Multipharma",
        ],
        # an item with nothing on the shelf and no price in the file: it belongs
        # in the catalogue, not the shelf, and there is nothing to sell it for yet
        [
            "A-1006",
            "Ventolin Inhaler 100mcg" + suffix,
            "فنتولين بخاخ",
            _barcode(6, run),
            1,
            "unit",
            0,
            None,
            None,
            "",
            None,
            "",
            "",
        ],
        # a lot that expired before the switch day: still on the shelf
        [
            "A-1007",
            "Amoxil 500 16 cap" + suffix,
            "أموكسيل ٥٠٠",
            _barcode(7, run),
            16,
            "capsule",
            2,
            40.00,
            52.00,
            "AX-118",
            dt.date(2025, 12, 31),
            "D3",
            "Pharma Overseas",
        ],
        # one more ordinary row AFTER the two bad ones, so the file proves that a
        # rejected line does not stop the lines below it
        [
            "A-1008",
            "Concor 5mg 30 tab" + suffix,
            "كونكور ٥",
            _barcode(8, run),
            30,
            "tablet",
            5,
            52.50,
            72.00,
            "CO-77",
            dt.date(2027, 5, 31),
            "E1",
            "Pharma Overseas",
        ],
        # 9. a pack size of zero, which is what a spreadsheet writes when somebody clears the cell
        #    and leaves the format behind: the file cannot say how many units a pack holds, so the
        #    row is refused as pack_size_invalid rather than imported at a guessed size.
        [
            "A-1009",
            "Zithromax 250 6 tab" + suffix,
            "زيثروماكس",
            _barcode(9, run),
            0,
            "tablet",
            1,
            60.00,
            78.00,
            "ZI-31",
            dt.date(2027, 3, 31),
            "F1",
            "Multipharma",
        ],
        # 10. a quantity with no batch number: a row that lands stock has to name the lot it lands,
        #     so this one is refused as batch_missing instead of inventing a lot for it.
        [
            "A-1010",
            "Flagyl 500 20 tab" + suffix,
            "فلاجيل",
            _barcode(10, run),
            1,
            "box",
            3,
            45.00,
            58.00,
            None,
            dt.date(2027, 1, 31),
            "G1",
            "Ibn Sina Pharma",
        ],
    ]


def _customers() -> list[list[object]]:
    return [
        ["Ahmed Mahmoud", "01001234567", 1250.00, "old account, pays monthly"],
        ["Sayed Ali", "01109876543", 340.50, ""],
        ["Hoda Fathy", "01223334444", 0.00, "settled on the switch day"],
    ]


def _suppliers() -> list[list[object]]:
    return [
        # declared 4500 = the two invoices below: nothing to argue about
        ["Ibn Sina Pharma", "0223456789", 4500.00, "main distributor"],
        # no invoices listed: one opening balance is all the file knows
        ["Multipharma", "0223987654", 1800.00, ""],
        # declared 900 but the invoices add to 850: the difference is reported
        ["Pharma Overseas", "0225551234", 900.00, "disputed delivery in November"],
    ]


def _invoices() -> list[list[object]]:
    return [
        ["Ibn Sina Pharma", "INV-88213", dt.date(2026, 11, 20), dt.date(2026, 12, 20), 2500.00],
        ["Ibn Sina Pharma", "INV-88390", dt.date(2026, 12, 2), dt.date(2027, 1, 1), 2000.00],
        ["Pharma Overseas", "PO-5521", dt.date(2026, 11, 10), dt.date(2026, 12, 10), 750.00],
        ["Pharma Overseas", "PO-5590", dt.date(2026, 12, 5), dt.date(2027, 1, 5), 100.00],
        # this distributor has no row on the suppliers sheet: it is created from
        # the invoice, because a pharmacy that owes money has that distributor
        ["Al Dawaa Medical", "INV-771", dt.date(2026, 11, 30), dt.date(2026, 12, 30), 620.00],
    ]


def _info(row_count: int) -> list[list[object]]:
    return [
        ["System", "PharmaSoft 6.2"],
        ["SystemVersion", "6.2.114"],
        ["ExportedAt", "2026-12-15 21:40"],
        ["Branch", "صيدلية النور - المهندسين"],
        ["Currency", "EGP"],
        ["RowCount", str(row_count)],
    ]


def _sheet(workbook: Workbook, title: str, header: list[str], rows: list[list[object]]) -> None:
    sheet = workbook.create_sheet(title)
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    for index, name in enumerate(header, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=index).column_letter].width = max(
            12, len(name) + 4
        )


def build(path: str | Path, *, run: str = "") -> Path:
    """Write the sample export and return its path."""
    items = _items(run)
    workbook = Workbook()
    workbook.remove(workbook.active)
    _sheet(workbook, "Items", ITEMS_HEADER, items)
    _sheet(workbook, "Customers", CUSTOMERS_HEADER, _customers())
    _sheet(workbook, "Suppliers", SUPPLIERS_HEADER, _suppliers())
    _sheet(workbook, "SupplierInvoices", INVOICES_HEADER, _invoices())
    _sheet(workbook, "ExportInfo", ["Key", "Value"], _info(len(items)))
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(str(target))
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="pharmacy-export.xlsx", help="Where to write it.")
    args = parser.parse_args()
    written = build(args.out)
    print(written)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
