"""تشغيل كامل على قاعدة حقيقية: هجرة + إدخال + مطابقة + تصدير، مرتين.

يُشغَّل فقط عند وجود PHARMAOS_TEST_DSN، لأن الهجرات تحتاج PostgreSQL.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

psycopg2 = pytest.importorskip("psycopg2")

DSN = os.environ.get("PHARMAOS_TEST_DSN")
# الملفان موجودان في المستودع: قائمة OTC المنزَّلة، وملف مخزون اصطناعي لا صفّ
# فيه من تصدير الصيدلية. المتغيّران يتجاوزانهما عند الحاجة، وغيابهما لم يكن سببًا
# للتخطّي - كان يترك اختبارًا كاملًا لا يعمل في أي مكان.
_FIXTURES = Path(__file__).resolve().parent / "fixtures"
OTC_PDF = os.environ.get("PHARMAOS_TEST_OTC_PDF") or str(_FIXTURES / "otc_list_pages_1_2.pdf")
INVENTORY = os.environ.get("PHARMAOS_TEST_INVENTORY") or str(
    _FIXTURES / "pharmacy_inventory.synthetic.xlsx"
)

pytestmark = pytest.mark.skipif(
    not DSN,
    reason=(
        "يحتاج PHARMAOS_TEST_DSN: يهاجر قاعدة حقيقية ويشغّل خط الأنابيب مرتين. "
        "الملفان من fixtures/ داخل المستودع، فلا يحتاج مسارًا خارجيًا"
    ),
)


def _ensure_schema(dsn: str) -> None:
    """يطبّق الهجرات فقط إذا كان المخطط غائبًا.

    في المستودع الهجرات تُطبَّق بـ apply-migrations.sh قبل الاختبارات، فإعادة
    تطبيقها هنا تفشل بـ DuplicateTable. الاختبار يتحقق أولًا، ويُطبّق فقط على
    قاعدة فارغة (تشغيل محلي).
    """
    import psycopg2 as _pg

    conn = _pg.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT count(*) FROM information_schema.tables
                 WHERE table_schema = 'ref' AND table_name = 'attestation'
            """)
            present = cur.fetchone()[0]
    finally:
        conn.close()
    if not present:
        from pharmaos_catalog.cli import main

        main(["migrate", "--dsn", dsn])


def _run(args):
    from pharmaos_catalog.cli import main

    return main(args)


def test_end_to_end_twice_is_idempotent(tmp_path):
    _ensure_schema(DSN)
    out1 = tmp_path / "run1"
    assert (
        _run(
            [
                "ingest",
                "--otc-pdf",
                OTC_PDF,
                "--inventory",
                INVENTORY,
                "--dsn",
                DSN,
                "--out",
                str(out1),
            ]
        )
        == 0
    )

    conn = psycopg2.connect(DSN)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM ref.product")
        products_first = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM public.catalog_import_item")
        items_first = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM ref.match_decision")
        decisions_first = cur.fetchone()[0]
    conn.close()

    out2 = tmp_path / "run2"
    assert (
        _run(
            [
                "ingest",
                "--otc-pdf",
                OTC_PDF,
                "--inventory",
                INVENTORY,
                "--dsn",
                DSN,
                "--out",
                str(out2),
            ]
        )
        == 0
    )

    conn = psycopg2.connect(DSN)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM ref.product")
        assert cur.fetchone()[0] == products_first
        cur.execute("SELECT count(*) FROM public.catalog_import_item")
        assert cur.fetchone()[0] == items_first
        cur.execute("SELECT count(*) FROM ref.match_decision")
        assert cur.fetchone()[0] == decisions_first
        cur.execute("""
            SELECT count(*) FROM ref.product
            WHERE source_id IS NULL OR dataset_version IS NULL OR review_status IS NULL
        """)
        assert cur.fetchone()[0] == 0
        cur.execute("""
            SELECT count(*) FROM ref.product_ingredient
            WHERE source_id IS NULL OR dataset_version IS NULL OR review_status IS NULL
        """)
        assert cur.fetchone()[0] == 0
    conn.close()

    manifest = json.loads((out2 / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["counts"]["products"] == products_first
    assert (out2 / "SHA256SUMS").exists()
    assert (out2 / "products.jsonl").exists()


def test_publish_gate_blocks_pending_permission():
    _ensure_schema(DSN)
    conn = psycopg2.connect(DSN)
    conn.autocommit = True
    with conn.cursor() as cur, pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute("SELECT ref.assert_publishable('pharmaos-catalog', '0.1.0')")
    conn.close()


def test_stock_columns_never_reach_the_catalogue():
    """قرار المستخدم: التصدير كتالوج لا مخزون."""
    conn = psycopg2.connect(DSN)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'catalog_import_item'
        """)
        columns = {r[0] for r in cur.fetchall()}
    conn.close()
    assert not columns & {
        "batch_number",
        "expiry_date",
        "quantity",
        "reorder_point",
        "min_stock_level",
        "max_stock_level",
        "shelf_location",
    }
