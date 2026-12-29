"""عيّنة ثابتة لملف الصيدلية: أي تغيّر في الشكل أو الأعداد يُسقط الاختبار."""

from __future__ import annotations

import collections
import json
import os
from pathlib import Path

import pytest

from pharmaos_catalog.parse_inventory import SourceFormatChangedError, read_workbook

_HERE = Path(__file__).resolve().parent
FIXTURES = _HERE / "fixtures" if (_HERE / "fixtures").is_dir() else _HERE.parent / "fixtures"
WORKBOOK = os.environ.get("PHARMAOS_TEST_INVENTORY")

pytestmark = pytest.mark.skipif(
    not (WORKBOOK and Path(WORKBOOK).exists()),
    reason="يحتاج PHARMAOS_TEST_INVENTORY إلى ملف الصيدلية",
)


def test_workbook_counts_match_the_fixture():
    expected = json.loads(
        (FIXTURES / "pharmacy_inventory.expected.json").read_text(encoding="utf-8")
    )
    items, stats = read_workbook(WORKBOOK)
    assert stats["raw_rows"] == expected["raw_rows"]
    assert stats["with_scientific_name"] == expected["with_scientific_name"]
    assert stats["real_gtin"] == expected["real_gtin"]
    assert stats["placeholder_gtin"] == expected["placeholder_gtin"]
    kinds = collections.Counter(i.item_kind for i in items)
    assert dict(kinds) == expected["item_kind"]


def test_placeholder_gtin_is_never_stored_as_a_barcode():
    items, _ = read_workbook(WORKBOOK)
    assert not [i for i in items if i.gtin == "12345678"]
    assert all(i.gtin == "" or i.gtin.isdigit() for i in items)


def test_missing_required_column_raises(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inventory_Import"
    ws.append(["internal_code", "trade_name_en"])
    ws.append(["1", "X"])
    path = tmp_path / "broken.xlsx"
    wb.save(path)
    with pytest.raises(SourceFormatChangedError):
        read_workbook(str(path))
