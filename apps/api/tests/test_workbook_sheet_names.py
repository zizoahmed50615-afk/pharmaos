"""One list of sheet names, and the screen that tells a pharmacist which name to use.

THE DEFECT THIS EXISTS FOR: the setup screen said the sheet must be called `Items`, the importer
refused that name and wanted `Inventory_Import`, two constants carried the same fact in two
modules, and the router fell back to the first sheet in the file when neither was present - so any
workbook at all was read as items without a complaint. A pharmacy that uploaded a price list got a
catalogue built out of it.

Three things are asserted here, and each one is a way the drift can come back:
  1. the screen text names every sheet the importer accepts, in both languages;
  2. the importer and the cutover format take their names from the one module, not their own
     literals;
  3. a workbook whose sheets are neither accepted name is REFUSED, with the accepted names in the
     reason, instead of being read from whatever sheet came first.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from openpyxl import Workbook

from pharmaos_api.catalog_workbook_import import read_workbook
from pharmaos_api.services import cutover_format
from pharmaos_api.services.workbook_sheets import (
    ACCEPTED_ITEM_SHEETS,
    CUTOVER_ITEM_SHEET,
    PIPELINE_ITEM_SHEET,
)

REPO = Path(__file__).resolve().parents[3]
I18N = REPO / "apps" / "web" / "src" / "lib" / "i18n.ts"
KEY = "setup.catalog.columns"


def _screen_values() -> list[str]:
    """Every value written for the key, one per language arm of the dictionary."""
    text = I18N.read_text(encoding="utf-8")
    values: list[str] = []
    for match in re.finditer(rf"'{re.escape(KEY)}':\s*\n?\s*'((?:[^'\\]|\\.)*)'", text):
        values.append(match.group(1))
    return values


def test_the_screen_names_every_accepted_sheet_in_every_language() -> None:
    values = _screen_values()
    assert len(values) >= 2, (
        f"{KEY} should have an Arabic and an English arm; found {len(values)}. A key the setup "
        "screen reads in one language only is a screen that lies in the other."
    )
    for value in values:
        for sheet in ACCEPTED_ITEM_SHEETS:
            assert sheet in value, (
                f"the setup screen text does not name {sheet!r}, which the importer accepts. A "
                "pharmacist following the screen literally would name a sheet the importer "
                f"refuses - which is the defect this test exists for. Screen text: {value!r}"
            )


def test_the_names_come_from_one_module() -> None:
    from pharmaos_api import catalog_workbook_import

    assert catalog_workbook_import.IMPORT_SHEET == PIPELINE_ITEM_SHEET
    assert cutover_format.SHEET_ITEMS == CUTOVER_ITEM_SHEET
    assert cutover_format.SHEET_ITEMS in ACCEPTED_ITEM_SHEETS, (
        "the cutover export writes a sheet name the importer does not accept: an exported file "
        "would not re-import"
    )
    for module in (catalog_workbook_import.__file__, cutover_format.__file__):
        source = Path(module).read_text(encoding="utf-8")
        assert 'SHEET_ITEMS = "Items"' not in source, f"{module} still carries its own literal"
        assert (
            'IMPORT_SHEET = "Inventory_Import"' not in source
        ), f"{module} still carries its own literal"


def test_the_router_does_not_fall_back_to_the_first_sheet() -> None:
    source = (
        REPO / "apps" / "api" / "src" / "pharmaos_api" / "routers" / "catalog_pipeline.py"
    ).read_text(encoding="utf-8")
    assert "sheetnames[0]" not in source, (
        "the router falls back to the first sheet again. A workbook whose first sheet is a price "
        "list or a suppliers sheet would be read as items with no complaint - a silent wrong "
        "import."
    )
    assert "ACCEPTED_ITEM_SHEETS" in source


@pytest.mark.parametrize("sheet_name", ACCEPTED_ITEM_SHEETS)
def test_each_accepted_name_is_read(tmp_path: Path, sheet_name: str) -> None:
    path = tmp_path / "items.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    sheet.append(["TradeName", "Qty"])
    sheet.append(["Paracetamol 500mg", 3])
    workbook.save(path)

    rows = read_workbook(path)

    assert (
        rows and rows[0]["TradeName"] == "Paracetamol 500mg"
    ), f"a workbook whose items sheet is named {sheet_name!r} was not read"


def test_a_workbook_with_neither_name_is_refused_by_name(tmp_path: Path) -> None:
    path = tmp_path / "prices.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Suppliers"
    sheet.append(["Name", "Balance"])
    workbook.save(path)

    with pytest.raises(ValueError) as raised:
        read_workbook(path)

    message = str(raised.value)
    for sheet in ACCEPTED_ITEM_SHEETS:
        assert sheet in message, f"the refusal does not name {sheet!r} as accepted: {message!r}"
    assert "Suppliers" in message, "the refusal does not say which sheets the file actually has"


def test_the_screen_names_the_columns_the_importer_reads() -> None:
    """The screen's column list is bound to the importer's own list, not to a copy in this test.

    If this test carried the column names, the next person could change the importer and the test
    would still pass; reading IMPORT_COLUMNS and OPTIONAL_COLUMNS from the module means it fails the
    moment the screen and the importer disagree - which is the only useful form of this guard.
    """
    from pharmaos_api.services.catalog_io_service import IMPORT_COLUMNS, OPTIONAL_COLUMNS

    required = [c for c in IMPORT_COLUMNS if c not in OPTIONAL_COLUMNS]
    values = _screen_values()
    assert len(values) >= 2, f"{KEY} should have an Arabic and an English arm"
    for value in values:
        for column in required:
            assert column in value, (
                f"the setup screen does not name the required column {column!r}, which the "
                f"importer reads. Screen text: {value!r}"
            )
