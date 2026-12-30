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


# --------------------------------------------------------------------------------------------------
# THE PATH THE SCREEN ACTUALLY DRIVES. Everything above measures the staged pipeline's reader
# (`catalog_workbook_import.read_workbook`), which is reachable only from the CLI. The pharmacist's
# setup wizard uploads through `POST /catalog/import`, and that route had its own reader which took
# `wb.worksheets[0]` - so the sentence on the screen ("the sheet must be named Items or
# Inventory_Import") described a rule the product did not enforce on the only path a pharmacist
# uses, and a workbook whose first sheet was a price list was read as items with no complaint. These
# tests bind the route's reader to the same list, so the screen, the template, the export and both
# readers answer "which sheet?" the same way.
# --------------------------------------------------------------------------------------------------


def _items_payload(sheet_names: list[str], *, name: str = "Paracetamol 500mg") -> bytes:
    """A workbook with one sheet per name; the LAST one carries the real items header.

    Every sheet before the last carries a header that is not the import format, so a reader that
    falls back to the first worksheet fails loudly instead of passing by luck.
    """
    import io

    from pharmaos_api.services.catalog_io_service import IMPORT_COLUMNS

    workbook = Workbook()
    default = workbook.active
    workbook.remove(default)
    for index, sheet_name in enumerate(sheet_names):
        sheet = workbook.create_sheet(sheet_name)
        if index == len(sheet_names) - 1:
            sheet.append(list(IMPORT_COLUMNS))
            sheet.append([name] + [""] * (len(IMPORT_COLUMNS) - 1))
        else:
            sheet.append(["Name", "Balance"])
            sheet.append(["صيدلية النور", "1500"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize("sheet_name", ACCEPTED_ITEM_SHEETS)
def test_the_pharmacys_route_reads_each_accepted_sheet_name(sheet_name: str) -> None:
    """A file named the way the screen says is read - on the route the screen drives."""
    from pharmaos_api.routers.catalog import _rows_from_xlsx_bytes

    rows = _rows_from_xlsx_bytes(_items_payload([sheet_name]))

    assert [row["trade_name_en"] for row in rows] == ["Paracetamol 500mg"], rows


def test_the_pharmacys_route_refuses_a_workbook_with_neither_name() -> None:
    """Neither accepted name is a refusal that names both, not a guess at the first sheet."""
    from pharmaos_api.routers.catalog import _rows_from_xlsx_bytes

    with pytest.raises(ValueError) as raised:
        _rows_from_xlsx_bytes(_items_payload(["Suppliers"], name="x"))

    message = str(raised.value)
    for sheet in ACCEPTED_ITEM_SHEETS:
        assert sheet in message, f"the refusal does not name {sheet!r} as accepted: {message!r}"
    assert (
        "Suppliers" in message
    ), f"the refusal does not say which sheets the file actually has: {message!r}"


def test_the_pharmacys_route_does_not_read_the_first_sheet_by_position() -> None:
    """An instructions sheet in front of the items sheet is skipped, not imported as items."""
    from pharmaos_api.routers.catalog import _rows_from_xlsx_bytes

    rows = _rows_from_xlsx_bytes(_items_payload(["تعليمات", CUTOVER_ITEM_SHEET]))

    assert [row["trade_name_en"] for row in rows] == ["Paracetamol 500mg"], rows


def test_the_preference_order_is_the_one_module_and_it_wins_a_collision() -> None:
    """A workbook carrying both names is read from `Inventory_Import`, on both readers."""
    from pharmaos_api.routers.catalog import _rows_from_xlsx_bytes

    rows = _rows_from_xlsx_bytes(
        _items_payload([CUTOVER_ITEM_SHEET, PIPELINE_ITEM_SHEET], name="From The Pipeline Name")
    )

    assert [row["trade_name_en"] for row in rows] == ["From The Pipeline Name"], rows


def test_the_template_the_screen_offers_carries_an_accepted_name() -> None:
    """The file the product hands the pharmacist satisfies the rule the screen states.

    The template's items sheet used to be called "القالب": the screen said one name and the
    template carried another, and only the route's first-sheet fallback made the two meet.
    """
    import io

    from openpyxl import load_workbook

    from pharmaos_api.services.catalog_io_service import IMPORT_COLUMNS, build_import_template_xlsx

    workbook = load_workbook(io.BytesIO(build_import_template_xlsx()), read_only=True)
    chosen = next((n for n in ACCEPTED_ITEM_SHEETS if n in workbook.sheetnames), None)
    assert chosen is not None, (
        "the import template's sheets are "
        f"{workbook.sheetnames}, none of which the importer accepts "
        f"({', '.join(ACCEPTED_ITEM_SHEETS)}): a pharmacist who downloads the template and "
        "uploads it back would be refused by the rule the screen states"
    )
    header = next(workbook[chosen].iter_rows(values_only=True))
    assert [str(c).strip().lower() for c in header] == list(IMPORT_COLUMNS), header
