"""اختبار العيّنة الثابتة (fixture): المحلّل يفشل بصوت عالٍ لو تغيّر شكل المصدر.

العيّنة هي أول صفحتين من الملف الرسمي كما نُزِّل، والمتوقع مأخوذ من قراءة
بصرية للصفحة نفسها ثم تثبيته. أي تغيّر في الشكل يغيّر هذه الصفوف، فيسقط
الاختبار بدل أن يمرّ الكتالوج ناقصًا بصمت.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pharmaos_catalog.parse_otc import COLUMNS, SourceFormatChangedError, parse_pdf

_HERE = Path(__file__).resolve().parent
FIXTURES = _HERE / "fixtures" if (_HERE / "fixtures").is_dir() else _HERE.parent / "fixtures"


def test_fixture_rows_are_exactly_as_recorded():
    expected = json.loads(
        (FIXTURES / "otc_list_pages_1_2.expected.json").read_text(encoding="utf-8")
    )
    report = parse_pdf(str(FIXTURES / "otc_list_pages_1_2.pdf"))

    assert report.row_count == len(expected) == 5
    for got, want in zip(report.rows, expected, strict=True):
        assert got.row_no == want["row_no"]
        assert got.page == want["page"]
        for column in COLUMNS:
            assert (
                got.cells[column] == want["cells"][column]
            ), f"الصف {got.row_no} العمود {column}: الشكل تغيّر"
        assert got.row_hash == want["hash"]


def test_known_first_row_values():
    """قيم مقروءة بصريًا من صفحة المصدر نفسها."""
    report = parse_pdf(str(FIXTURES / "otc_list_pages_1_2.pdf"))
    first = report.rows[0].cells
    assert first["trade_name"] == "Rani-F"
    assert first["active"] == "Famotidine"
    assert first["strength"] == "0.02 gm"
    assert first["dosage_form"] == "Effervescen t granules"


def test_page_without_header_raises_loudly():
    """صفحة استمرار بلا رأس جدول: التحليل يرفض، لا يُخمّن."""
    with pytest.raises(SourceFormatChangedError):
        parse_pdf(str(FIXTURES / "otc_list_pages_3_4.pdf"))


def test_row_hash_is_stable_across_runs():
    a = parse_pdf(str(FIXTURES / "otc_list_pages_1_2.pdf"))
    b = parse_pdf(str(FIXTURES / "otc_list_pages_1_2.pdf"))
    assert [r.row_hash for r in a.rows] == [r.row_hash for r in b.rows]
