"""The workbook a pharmacy's export looks like, for tests that need one.

SAMPLE data written here, not the pharmacy's file: three rows, one of which has no nameable licence
holder. It lives beside the tests rather than inside one because two importers now read it - the
staged pipeline (`catalog_workbook_import`, reachable from the CLI) and the pharmacy's path
(`POST /catalog/import`) - and the two disagree about some rows on purpose:

  * the `branch` column: the pipeline ignored it, catalog_io rejects a row that names another
    branch (`branch_mismatch`);
  * a shared barcode: the pipeline de-duplicated it, catalog_io rejects both rows
    (`duplicate_barcode_in_file`);
  * the shelf: the pipeline stored anything, catalog_io applies `normalize_shelf_location`.

Each is a keyword here so a caller says which behaviour it is exercising.
"""

from __future__ import annotations

import datetime as dt
import io
import uuid

from openpyxl import Workbook

IMPORT_COLUMNS = (
    "internal_code",
    "trade_name_en",
    "trade_name_ar",
    "scientific_name",
    "manufacturer",
    "drug_class",
    "route",
    "gtin",
    "price_egp",
    "branch",
    "batch_number",
    "expiry_date",
    "quantity",
    "purchase_price",
    "reorder_point",
    "min_stock_level",
    "max_stock_level",
    "shelf_location",
)


def workbook_bytes(
    *,
    manufacturer: str = "Sample Manufacturing Co",
    branch_name: str = "SAMPLE BRANCH",
    shelf: str = "A1",
    unique_barcodes: bool = False,
) -> bytes:
    """A three-row workbook: two importable rows, one with no licence holder.

    ``branch_name`` is the workbook's own `branch` column. THE TWO IMPORTERS READ IT DIFFERENTLY,
    and that difference is real rather than a test artefact: the staged pipeline ignores the column
    and imports into the device's branch, while ``POST /catalog/import`` refuses a row that names a
    different branch (`branch_mismatch`) - stock in the wrong branch is worse than a failed import.
    A caller that imports through the pharmacy's path has to name the branch it is importing into.

    ``shelf`` is A1 rather than SAMPLE-A1 because the product's shelf rule is one or two letters
    and a number (`normalize_shelf_location`): the staged pipeline stored SAMPLE-A1 without
    complaint, and ``POST /catalog/import`` refuses it as `invalid_shelf`. A fixture that only the
    retired importer accepts is a fixture that hides the difference.
    """
    nonce = uuid.uuid4().hex[:6].upper()
    rows = [
        {
            "internal_code": f"SAMPLE-{nonce}-1",
            "trade_name_en": f"SAMPLEPARA{nonce} 500 MG 20 TAB",
            "trade_name_ar": f"سامبل بارا {nonce}",
            "scientific_name": "Sampleparacetamol",
            "manufacturer": manufacturer,
            "drug_class": "Analgesic (sample)",
            "route": "oral",
            "gtin": "",
            "price_egp": 12.5,
            "branch": branch_name,
            "batch_number": "SAMPLE-B1",
            "expiry_date": dt.datetime(2030, 1, 1),
            "quantity": 150,
            "purchase_price": 9,
            "reorder_point": 5,
            "min_stock_level": 5,
            "max_stock_level": 50,
            "shelf_location": shelf,
        },
        {
            "internal_code": f"SAMPLE-{nonce}-2",
            "trade_name_en": f"SAMPLEB{nonce} 10 TAB",
            "trade_name_ar": f"سامبل ب {nonce}",
            "scientific_name": None,
            # A placeholder manufacturer means nobody can be named as the
            # licence holder — the row must be quarantined, not accepted.
            "manufacturer": "غير معرفة",
            "drug_class": None,
            "route": None,
            "gtin": "12345678",
            "price_egp": 1,
            "branch": branch_name,
            "batch_number": "SAMPLE-B2",
            "expiry_date": dt.datetime(2030, 1, 1),
            "quantity": 10,
            "purchase_price": 1,
            "reorder_point": 1,
            "min_stock_level": 1,
            "max_stock_level": 10,
            "shelf_location": shelf,
        },
        {
            "internal_code": f"SAMPLE-{nonce}-3",
            "trade_name_en": f"SAMPLEC{nonce} 30 CAP",
            "trade_name_ar": f"سامبل ج {nonce}",
            "scientific_name": "Samplecillin",
            "manufacturer": manufacturer,
            "drug_class": "Antibiotic (sample)",
            "route": "oral",
            # TWO ROWS SHARING A BARCODE IS THE PIPELINE'S DUPLICATE CASE AND catalog_io's FATAL
            # ONE: `POST /catalog/import` rejects both rows (`duplicate_barcode_in_file`) rather
            # than choosing which product owns the barcode. A caller that needs a clean import
            # says so.
            "gtin": "22345678" if unique_barcodes else "12345678",
            "price_egp": 30,
            "branch": branch_name,
            "batch_number": "SAMPLE-B3",
            "expiry_date": dt.datetime(2030, 1, 1),
            "quantity": 40,
            "purchase_price": 22,
            "reorder_point": 5,
            "min_stock_level": 5,
            "max_stock_level": 40,
            "shelf_location": shelf,
        },
    ]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Inventory_Import"
    sheet.append(list(IMPORT_COLUMNS))
    for row in rows:
        sheet.append([row[column] for column in IMPORT_COLUMNS])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
