"""سجل المصادر: نوع الدليل، ومصدر التحقق البشري الموجود في القاعدة.

الهجرات وحدها، بلا بذور: هذه هي الحالة التي يفشل فيها أول قرار تحقق بشري.
"""

from __future__ import annotations

import os

import pytest

psycopg2 = pytest.importorskip("psycopg2")

DSN = os.environ.get("PHARMAOS_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="يحتاج PHARMAOS_TEST_DSN")

MANUAL = "eda_eddb_manual_verification"


@pytest.fixture()
def conn():
    c = psycopg2.connect(DSN)
    yield c
    c.rollback()
    c.close()


def test_the_manual_verification_source_exists_after_the_migrations(conn):
    """قاعدة مهاجَرة بالكامل وبلا بذور تحمل صفّ المصدر البشري، فلا يفشل أول قرار."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT evidence_kind, retrieved_at, document_sha256, rights_basis
              FROM ref.source WHERE source_id = %s
            """,
            (MANUAL,),
        )
        row = cur.fetchone()
    assert row is not None, "صفّ eda_eddb_manual_verification غائب عن قاعدة مهاجَرة"
    kind, retrieved_at, sha, rights = row
    assert kind == "human_verification"
    assert retrieved_at is None and sha is None
    assert rights == "permission_pending"


def test_a_document_source_without_a_sha256_is_refused(conn):
    """القيد الذي يمنع الرجوع إلى قيمة مصطنعة: مصدر وثيقة بلا بصمة يُرفض."""
    with conn.cursor() as cur, pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(
            """
                INSERT INTO ref.source (
                    source_id, title, publisher, retrieved_at, document_sha256,
                    licence, rights_basis, dataset_version, evidence_kind
                ) VALUES ('test_doc_no_sha', 'x', 'x', now(), NULL,
                          'unknown', 'permission_pending', 'test', 'document')
                """
        )
    conn.rollback()


def test_a_human_verification_source_cannot_carry_a_document_hash(conn):
    """والاتجاه الآخر: تحقق بشري ببصمة ملف يعني أن الصفّ يكذب عن نوع دليله."""
    with conn.cursor() as cur, pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(
            """
                INSERT INTO ref.source (
                    source_id, title, publisher, retrieved_at, document_sha256,
                    licence, rights_basis, dataset_version, evidence_kind
                ) VALUES ('test_human_with_sha', 'x', 'x', NULL, %s,
                          'unknown', 'permission_pending', 'test', 'human_verification')
                """,
            ("0" * 64,),
        )
    conn.rollback()
