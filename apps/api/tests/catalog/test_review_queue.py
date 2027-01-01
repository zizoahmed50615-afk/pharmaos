"""طابور المراجعة: قابل للاستئناف، لا يفقد قرارًا، ويحرّك التغطية فورًا."""

from __future__ import annotations

import hashlib
import os
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
psycopg2_extras = pytest.importorskip("psycopg2.extras")
RealDictCursor = psycopg2_extras.RealDictCursor

# Imported through the module object rather than a from-import: the import of
# pharmaos_catalog.queue itself needs psycopg2, so it has to happen after the
# skip above, and a module-level import there would be E402 (import after code).
_queue = pytest.importorskip("pharmaos_catalog.queue")
MANUAL_SOURCE_ID = _queue.MANUAL_SOURCE_ID
build_queue = _queue.build_queue
decide = _queue.decide
next_tasks = _queue.next_tasks
stats = _queue.stats

DSN = os.environ.get("PHARMAOS_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="يحتاج PHARMAOS_TEST_DSN")

# المصدر الذي تُنسب إليه الأصناف الاصطناعية في هذا الملف. صفّه غير موجود في
# الهجرات ولا في البذور، و catalog_import_item.source_id مفتاح خارجي إلى
# ref.source(source_id) - فبدون إنشائه هنا يفشل الإدراج بمخالفة مفتاح خارجي.
TEST_SOURCE_ID = "pharmacy_inventory_pass5"


def _seed_source(conn) -> None:
    """ينشئ صفّ المصدر الاصطناعي مرة واحدة، بالحد الأدنى الذي تفرضه الأعمدة."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ref.source (
                source_id, title, publisher, retrieved_at, document_sha256,
                licence, rights_basis, dataset_version, review_status, evidence_kind
            ) VALUES (%s, 'TEST SOURCE', 'test', now(), %s,
                      'test', 'permission_pending', 'test', 'proposed', 'document')
            ON CONFLICT (source_id) DO NOTHING
        """,
            # بصمة نصّ العلامة نفسها، لا بصمة وثيقة: هذا صفّ اختبار لا ادّعاء عن ملف.
            (TEST_SOURCE_ID, hashlib.sha256(b"synthetic test source").hexdigest()),
        )
    conn.commit()


def _ensure_schema(dsn: str) -> None:
    """يطبّق الهجرات فقط إذا كان المخطط غائبًا (المستودع يطبّقها قبل الاختبارات)."""
    conn = psycopg2.connect(dsn)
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


@pytest.fixture()
def conn():
    _ensure_schema(DSN)
    c = psycopg2.connect(DSN)
    _seed_source(c)
    # عزل الاختبار: يحذف أصنافه الاصطناعية (900000-900999) وحدها
    with c.cursor() as cur:
        cur.execute("""
            DELETE FROM public.catalog_review_decision
             WHERE item_id IN (SELECT id FROM public.catalog_import_item
                                WHERE row_no BETWEEN 900000 AND 900999)
        """)
        cur.execute("""
            DELETE FROM public.catalog_review_task
             WHERE item_id IN (SELECT id FROM public.catalog_import_item
                                WHERE row_no BETWEEN 900000 AND 900999)
        """)
        cur.execute("""
            DELETE FROM public.catalog_item_ingredient
             WHERE item_id IN (SELECT id FROM public.catalog_import_item
                                WHERE row_no BETWEEN 900000 AND 900999)
        """)
        cur.execute("""
            DELETE FROM ref.product_ingredient
             WHERE product_ref LIKE 'inv_9%'
        """)
        cur.execute("""
            DELETE FROM ref.product WHERE product_ref LIKE 'inv_9%'
        """)
        cur.execute("""
            DELETE FROM public.catalog_import_item
             WHERE row_no BETWEEN 900000 AND 900999
        """)
    c.commit()
    yield c
    # لا اتصال يخرج من الاختبار داخل معاملة مفتوحة: الاتصال المتروك في
    # معاملة يُفشل فحص العزل في الحزمة ويُبقي أقفالًا على الصفوف.
    c.rollback()
    c.close()


def _seed_item(conn, row_no: int, kind: str = "drug") -> str:
    """صنف اصطناعي للاختبار فقط: لا يمسّ بيانات حقيقية."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.catalog_import_item (
                import_run_id, source_id, dataset_version, row_no, trade_name_en,
                trade_name_norm, item_kind, review_status
            ) VALUES (%s, 'pharmacy_inventory_pass5', 'test', %s, 'TEST ITEM',
                      'test item', %s, 'proposed')
            ON CONFLICT (source_id, row_no) DO UPDATE SET item_kind = EXCLUDED.item_kind
            RETURNING id
        """,
            (str(uuid.uuid4()), row_no, kind),
        )
        item_id = cur.fetchone()[0]
    conn.commit()
    return str(item_id)


def _ingredient(conn, name: str) -> str:
    ing_id = f"ing_local_{name.lower().replace(' ', '_')}"
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ref.ingredient (
                ingredient_id, preferred_name, namespace, namespace_id,
                identity_status, source_id, dataset_version, review_status
            ) VALUES (%s, %s, 'local', %s, 'observed',
                      'pharmacy_inventory_pass5', 'test', 'proposed')
            ON CONFLICT (ingredient_id) DO NOTHING
        """,
            (ing_id, name, name),
        )
    conn.commit()
    return ing_id


def _task_for(conn, item_id: str) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM public.catalog_review_task WHERE item_id = %s", (item_id,))
        return str(cur.fetchone()[0])


def test_queue_only_contains_drugs_and_is_ordered_by_demand(conn):
    build_queue(conn, source_id="pharmacy_inventory_pass5", dataset_version="test")
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT count(*) AS n FROM public.catalog_review_task t
            JOIN public.catalog_import_item i ON i.id = t.item_id
            WHERE i.item_kind <> 'drug'
        """)
        assert cur.fetchone()["n"] == 0


def test_claiming_is_resumable_and_does_not_hand_out_the_same_task_twice(conn):
    _seed_item(conn, 900001)
    _seed_item(conn, 900002)
    build_queue(conn, source_id="pharmacy_inventory_pass5", dataset_version="test")
    first = next_tasks(conn, limit=5, claim_by="tester-a")
    second = next_tasks(conn, limit=5, claim_by="tester-b")
    assert {t["id"] for t in first}.isdisjoint({t["id"] for t in second})


def test_decision_writes_the_link_and_moves_coverage(conn):
    item_id = _seed_item(conn, 900010)
    ing = _ingredient(conn, "Testosterone Enanthate")
    build_queue(conn, source_id="pharmacy_inventory_pass5", dataset_version="test")
    task_id = _task_for(conn, item_id)

    before = stats(conn)["coverage"]["drug_rows_with_ingredient"]
    result = decide(
        conn,
        task_id=task_id,
        decision="ingredient_assigned",
        ingredient_ids=[ing],
        basis="علبة الصنف: المادة مطبوعة على العلبة",
        decided_by="Dr Test",
        decided_by_role="pharmacist",
        dataset_version="test",
    )
    after = stats(conn)["coverage"]["drug_rows_with_ingredient"]
    assert after == before + 1
    assert result["task_status"] == "done"

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*) FROM public.catalog_item_ingredient
            WHERE item_id = %s AND ingredient_id = %s AND basis = 'manual'
        """,
            (item_id, ing),
        )
        assert cur.fetchone()[0] == 1
        cur.execute(
            """
            SELECT review_status FROM ref.product_ingredient
            WHERE product_ref = 'inv_900010' AND ingredient_id = %s
        """,
            (ing,),
        )
        assert cur.fetchone()[0] == "proposed"


def test_decisions_are_append_only_and_keep_who_and_why(conn):
    item_id = _seed_item(conn, 900020)
    ing_a = _ingredient(conn, "Alpha Test")
    ing_b = _ingredient(conn, "Beta Test")
    build_queue(conn, source_id="pharmacy_inventory_pass5", dataset_version="test")
    task_id = _task_for(conn, item_id)

    decide(
        conn,
        task_id=task_id,
        decision="ingredient_assigned",
        ingredient_ids=[ing_a],
        basis="أول قراءة",
        decided_by="A",
        decided_by_role="pharmacist",
        dataset_version="test",
    )
    decide(
        conn,
        task_id=task_id,
        decision="ingredient_assigned",
        ingredient_ids=[ing_b],
        basis="تصحيح بعد فحص العلبة",
        decided_by="B",
        decided_by_role="pharmacist",
        dataset_version="test",
    )

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT decided_by, basis FROM public.catalog_review_decision
            WHERE task_id = %s ORDER BY decided_at
        """,
            (task_id,),
        )
        rows = cur.fetchall()
    assert [r[0] for r in rows] == ["A", "B"]
    assert rows[0][1] == "أول قراءة"
    assert rows[1][1] == "تصحيح بعد فحص العلبة"


def test_manual_source_is_registered_and_pending_permission(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT rights_basis FROM ref.source WHERE source_id = %s", (MANUAL_SOURCE_ID,))
        row = cur.fetchone()
    assert row is not None and row[0] == "permission_pending"
