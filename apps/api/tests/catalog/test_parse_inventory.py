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

# لماذا التخطّي على الاختبار نفسه لا على الملف كله: الاختبار الثالث يبني ملفه
# بنفسه، وكان يُتخطّى معه بلا سبب - وتخطٍّ في الإجماليات لا يفرّق بينه وبين
# نجاح. والسبب يسمّي الملف والأرقام المثبَّتة، حتى يقرأ القارئ قرارًا لا فراغًا.
REAL_WORKBOOK_SKIP = pytest.mark.skipif(
    not (WORKBOOK and Path(WORKBOOK).exists()),
    reason=(
        "يثبّت أرقام تصدير الصيدلية الحقيقي من PHARMAOS_TEST_INVENTORY "
        "(raw_rows 33374، with_scientific_name 9961، real_gtin 2653، "
        "placeholder_gtin 30721)، وملف اصطناعي لا يقيسها؛ "
        "الملف الحقيقي لا يدخل المستودع"
    ),
)
SYNTHETIC = FIXTURES / "pharmacy_inventory.synthetic.xlsx"
SYNTHETIC_EXPECTED = FIXTURES / "pharmacy_inventory.synthetic.expected.json"


@REAL_WORKBOOK_SKIP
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


@REAL_WORKBOOK_SKIP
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


def test_synthetic_workbook_matches_its_own_golden():
    """عيّنة اصطناعية في المستودع: تعمل في CI بلا ملف الصيدلية ولا DSN."""
    expected = json.loads(SYNTHETIC_EXPECTED.read_text(encoding="utf-8"))
    items, stats = read_workbook(str(SYNTHETIC))
    assert stats["raw_rows"] == expected["raw_rows"]
    assert stats["with_scientific_name"] == expected["with_scientific_name"]
    assert stats["real_gtin"] == expected["real_gtin"]
    assert stats["placeholder_gtin"] == expected["placeholder_gtin"]
    kinds = collections.Counter(i.item_kind for i in items)
    assert dict(kinds) == expected["item_kind"]


def test_synthetic_workbook_exercises_every_classification_and_the_placeholder():
    """العيّنة تغطّي التصنيفات الأربعة، والباركود البديل لا يُخزَّن باركودًا."""
    items, _ = read_workbook(str(SYNTHETIC))
    assert {i.item_kind for i in items} == {
        "drug",
        "cosmetic",
        "non_product",
        "unknown_non_drug",
    }
    assert not [i for i in items if i.gtin == "12345678"]
    assert all(i.gtin == "" or i.gtin.isdigit() for i in items)


def test_a_workbook_without_the_quantity_column_is_a_format_error_not_a_key_error(tmp_path):
    """العمود يقرأه القارئ في كل صفّ، فهو عمود مطلوب وإن لم يكن في القائمة.

    غيابه كان يرفع KeyError من داخل الحلقة: خطأ برمجي، لا رسالة «الشكل تغيّر»
    التي تحمل اسم العمود. والاختبار يقيس الرسالة نفسها لا نوع الاستثناء فقط.
    """
    import openpyxl

    columns = [
        "internal_code",
        "trade_name_en",
        "trade_name_ar",
        "scientific_name",
        "manufacturer",
        "drug_class",
        "route",
        "gtin",
        "price_egp",
    ]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inventory_Import"
    ws.append(columns)
    ws.append(
        ["S1", "TEST DRUG 5 MG", "صنف", "TESTINE", "M", "CLASS", "ORAL", "6221048100123", 10.0]
    )
    path = tmp_path / "no_quantity.xlsx"
    wb.save(path)
    with pytest.raises(SourceFormatChangedError) as raised:
        read_workbook(str(path))
    assert "quantity" in str(raised.value)
