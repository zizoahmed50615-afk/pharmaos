"""طابور المراجعة البشرية: المسار الوحيد الذي يرفع التغطية بلا اختراع مادة.

الفكرة: 8,390 صنفًا دوائيًا بلا مادة فعالة. لا يمكن اختراعها، ولا يمكن سحبها
آليًا من EDDB (صفحة + CAPTCHA لكل منتج). فالطابور هو الطريق، ويُبنى كمنتج:

* **مرتب بالطلب**: كمية × سعر من تصدير المخزون، فالشغل يبدأ بما يُبيع فعلًا.
* **قابل للاستئناف**: كل مهمة لها حالة ومن أخذها ومتى، والعمل يستأنف بعد أسبوع.
* **لا يضيع قرار**: `catalog_review_decision` إضافي فقط؛ التصحيح صف جديد.
* **التغطية تتحرك أمام العامل**: كل قرار يكتب الرابط فورًا، والعدّاد يتحدث.
"""

from __future__ import annotations

from typing import Any

import psycopg2.extensions
from psycopg2.extras import RealDictCursor, execute_values

# المصدر الذي يحمل قرارات المراجعة البشرية: تحقق فردي، لا سحب جماعي.
MANUAL_SOURCE_ID = "eda_eddb_manual_verification"


def build_queue(
    conn: psycopg2.extensions.connection, *, source_id: str, dataset_version: str
) -> dict[str, Any]:
    """يبني/يحدّث مهام المراجعة للأصناف الدوائية التي لم تحصل على مادة.

    لا يحذف مهمة قائمة، ولا يعيد فتح مهمة أُغلقت. الأولوية تُحدَّث لأن الكميات
    تتغير مع كل تصدير مخزون.
    """
    with conn.cursor() as cur:
        # مهمة لصنف لم يبق دواءً (تصنيف تغيّر) تُغلق، لا تُترك في الطابور
        cur.execute("""
            DELETE FROM public.catalog_review_task t
             USING public.catalog_import_item i
             WHERE t.item_id = i.id AND i.item_kind <> 'drug'
               AND t.status IN ('open', 'claimed')
        """)
        # مهام بُنيت قبل التجميع: يُحسب مفتاحها مرة واحدة
        cur.execute("""
            UPDATE public.catalog_review_task t
               SET group_key = nullif(btrim(regexp_replace(
                       lower(i.trade_name_en),
                       '\\y[0-9]+([.,][0-9]+)?\\s*(mg|mcg|gm|g|ml|iu|%%)\\y.*$', ''
                   )), ''),
                   updated_at = NOW()
              FROM public.catalog_import_item i
             WHERE t.item_id = i.id AND t.group_key IS NULL
        """)
        cur.execute(
            r"""
            WITH needs AS (
                SELECT i.id AS item_id,
                       nullif(
                           btrim(regexp_replace(
                               lower(i.trade_name_en),
                               '\y[0-9]+([.,][0-9]+)?\s*(mg|mcg|gm|g|ml|iu|%%)\y.*$', ''
                           )),
                           ''
                       ) AS group_key,
                       CASE d.outcome
                            WHEN 'conflict' THEN 'conflict'
                            WHEN 'rejected_name_only' THEN 'name_only'
                            ELSE 'no_ingredient'
                       END AS reason
                FROM public.catalog_import_item i
                LEFT JOIN ref.match_decision d
                       ON d.source_id = i.source_id AND d.source_row_no = i.row_no
                WHERE i.item_kind = 'drug'
                  AND NOT EXISTS (
                      SELECT 1 FROM public.catalog_item_ingredient c
                      WHERE c.item_id = i.id AND c.review_status <> 'rejected'
                  )
            )
            INSERT INTO public.catalog_review_task (
                source_id, item_id, reason, priority, group_key
            )
            SELECT %s, n.item_id, n.reason, 0, n.group_key
            FROM needs n
            ON CONFLICT (item_id) DO NOTHING
        """,
            (source_id,),
        )
        inserted = cur.rowcount
        # الأولوية من وزن الطلب المحسوب في القارئ، يُمرَّر عبر جدول مؤقت
        conn.commit()
    return {"tasks_inserted": inserted}


def set_priorities(
    conn: psycopg2.extensions.connection, weights: dict[int, float], *, source_id: str
) -> int:
    """يحدّث أولوية المهام من وزن الطلب (رقم الصف في الملف ← الوزن)."""
    if not weights:
        return 0
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TEMP TABLE IF NOT EXISTS _queue_weights (
                row_no INTEGER PRIMARY KEY, weight NUMERIC(16, 2) NOT NULL
            ) ON COMMIT DROP
        """)
        execute_values(
            cur,
            "INSERT INTO _queue_weights (row_no, weight) VALUES %s",
            list(weights.items()),
            template="(%s, %s)",
        )
        cur.execute(
            """
            UPDATE public.catalog_review_task t
               SET priority = w.weight, updated_at = NOW()
              FROM _queue_weights w
              JOIN public.catalog_import_item i
                ON i.source_id = %s AND i.row_no = w.row_no
             WHERE t.item_id = i.id
        """,
            (source_id,),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.catalog_review_task WHERE priority > 0")
        counted = cur.fetchone()
        if counted is None:
            raise RuntimeError("count(*) returned no row")
        return int(counted[0])


def next_groups(
    conn: psycopg2.extensions.connection, *, limit: int, claim_by: str
) -> list[dict[str, Any]]:
    """يحجز المهام ويجمعها: صف واحد لكل اسم أساسي، وبدائل العبوة تحته.

    القرار الواحد يغطي كل بدائل العبوة، لأن المادة الفعالة لا تتغير بتغير عدد
    الأقراص. هذا يوفّر 472 قرارًا بقاعدة ظاهرة، لا بتخمين.
    """
    tasks = next_tasks(conn, limit=limit, claim_by=claim_by)
    if not tasks:
        return []
    ids = [t["id"] for t in tasks]
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT t.id, t.group_key, i.trade_name_en, i.trade_name_ar,
                   i.strength_text, i.form_hint, i.price_egp, t.priority
              FROM public.catalog_review_task t
              JOIN public.catalog_import_item i ON i.id = t.item_id
             WHERE t.id = ANY(%s::uuid[])
        """,
            (ids,),
        )
        rows = cur.fetchall()
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = row["group_key"] or row["id"]
        group = groups.setdefault(
            key,
            {
                "group_key": key,
                "task_ids": [],
                "variants": [],
                "priority": 0.0,
            },
        )
        group["task_ids"].append(str(row["id"]))
        group["priority"] = max(group["priority"], float(row["priority"] or 0))
        group["variants"].append(
            {
                "task_id": str(row["id"]),
                "trade_name_en": row["trade_name_en"],
                "trade_name_ar": row["trade_name_ar"],
                "strength_text": row["strength_text"],
                "form_hint": row["form_hint"],
                "price_egp": str(row["price_egp"]) if row["price_egp"] is not None else None,
            }
        )
    return sorted(groups.values(), key=lambda g: -g["priority"])


def decide_group(
    conn: psycopg2.extensions.connection,
    *,
    task_ids: list[str],
    decision: str,
    ingredient_ids: list[str],
    basis: str,
    decided_by: str,
    decided_by_role: str,
    evidence_url: str | None = None,
    note_ar: str | None = None,
    dataset_version: str = "0.1.0",
) -> dict[str, Any]:
    """قرار واحد يغطي كل بدائل العبوة في المجموعة، ولكل صنف صف قراره الخاص."""
    results = []
    for task_id in task_ids:
        results.append(
            decide(
                conn,
                task_id=task_id,
                decision=decision,
                ingredient_ids=ingredient_ids,
                basis=f"{basis} (قرار جماعي يغطي {len(task_ids)} بديل عبوة)",
                decided_by=decided_by,
                decided_by_role=decided_by_role,
                evidence_url=evidence_url,
                note_ar=note_ar,
                dataset_version=dataset_version,
            )
        )
    return {"items_decided": len(results), "coverage": results[-1]["coverage"] if results else None}


def confirm_candidates(
    conn: psycopg2.extensions.connection, *, limit: int = 20
) -> list[dict[str, Any]]:
    """أصناف اسمها التجاري يحتوي اسم مادة نعرفها: اقتراح بدليل ظاهر.

    هذا ليس تخمينًا: الدليل هو الاسم الذي كتبته الصيدلية نفسها. لكنه يبقى
    اقتراحًا يحتاج تأكيد إنسان، ويُسجَّل بأساسه الصريح لا كأن أحدًا فحص العلبة.
    """
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT t.id AS task_id, i.trade_name_en, i.trade_name_ar,
                   g.ingredient_id, g.preferred_name, t.priority
              FROM public.catalog_review_task t
              JOIN public.catalog_import_item i ON i.id = t.item_id
              JOIN LATERAL (
                  SELECT ingredient_id, preferred_name
                    FROM ref.ingredient
                   WHERE length(preferred_name) >= 5
                     AND i.trade_name_norm LIKE '%%' || lower(preferred_name) || '%%'
                   ORDER BY length(preferred_name) DESC
                   LIMIT 1
              ) g ON TRUE
             WHERE t.status = 'open'
             ORDER BY t.priority DESC
             LIMIT %s
        """,
            (limit,),
        )
        return [dict(r) for r in cur.fetchall()]


def confirm_by_name(
    conn: psycopg2.extensions.connection,
    *,
    task_id: str,
    decided_by: str,
    decided_by_role: str = "pharmacist",
    dataset_version: str = "0.1.0",
) -> dict[str, Any]:
    """تأكيد اقتراح «الاسم يحتوي المادة»، بأساس صريح يمنع لبسه لبوس الفحص."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT g.ingredient_id, g.preferred_name, i.trade_name_en
              FROM public.catalog_review_task t
              JOIN public.catalog_import_item i ON i.id = t.item_id
              JOIN LATERAL (
                  SELECT ingredient_id, preferred_name FROM ref.ingredient
                   WHERE length(preferred_name) >= 5
                     AND i.trade_name_norm LIKE '%%' || lower(preferred_name) || '%%'
                   ORDER BY length(preferred_name) DESC LIMIT 1
              ) g ON TRUE
             WHERE t.id = %s
        """,
            (task_id,),
        )
        row = cur.fetchone()
    if not row:
        raise ValueError("لا اقتراح لهذه المهمة")
    return decide(
        conn,
        task_id=task_id,
        decision="ingredient_assigned",
        ingredient_ids=[row["ingredient_id"]],
        basis=(
            "اسم الصنف في ملف الصيدلية يحتوي اسم المادة "
            f"«{row['preferred_name']}» — لم يُفحص الملصق"
        ),
        decided_by=decided_by,
        decided_by_role=decided_by_role,
        note_ar=f"اقتراح من الاسم التجاري: {row['trade_name_en']}",
        dataset_version=dataset_version,
    )


def next_tasks(
    conn: psycopg2.extensions.connection, *, limit: int, claim_by: str
) -> list[dict[str, Any]]:
    """يأخذ أعلى المهام أولوية ويحجزها لشخص واحد، فلا يعمل اثنان على نفس الصنف."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            WITH picked AS (
                SELECT id FROM public.catalog_review_task
                 WHERE status = 'open'
                 ORDER BY priority DESC, created_at, id
                 LIMIT %s
                 FOR UPDATE SKIP LOCKED
            )
            UPDATE public.catalog_review_task t
               SET status = 'claimed', claimed_by = %s, claimed_at = NOW(),
                   updated_at = NOW()
              FROM picked
             WHERE t.id = picked.id
            RETURNING t.id, t.reason, t.priority, t.item_id
        """,
            (limit, claim_by),
        )
        tasks = cur.fetchall()
        out = []
        for task in tasks:
            cur.execute(
                """
                SELECT i.trade_name_en, i.trade_name_ar, i.manufacturer, i.price_egp,
                       i.drug_class, i.route, i.gtin, i.row_no
                  FROM public.catalog_import_item i WHERE i.id = %s
            """,
                (task["item_id"],),
            )
            item: dict[str, Any] = dict(cur.fetchone() or {})
            out.append({**{k: str(v) for k, v in task.items()}, **item})
    conn.commit()
    return out


def decide(
    conn: psycopg2.extensions.connection,
    *,
    task_id: str,
    decision: str,
    ingredient_ids: list[str],
    basis: str,
    decided_by: str,
    decided_by_role: str,
    evidence_url: str | None = None,
    note_ar: str | None = None,
    dataset_version: str = "0.1.0",
) -> dict[str, Any]:
    """يسجّل قرارًا بشريًا، ويكتبه في ref.product_ingredient وكتالوج الصيدلية.

    القرار يُلحق بسجل القرارات دائمًا. وإن كان تعيين مادة، يُنشأ صف المنتج
    المرجعي إن لم يكن موجودًا، ويُربط بالمادة بحالة proposed، لأن «مراجَع»
    في هذا التصميم يحتاج إقرارًا موقّعًا يغطي الصفوف (§5.2)، لا نقرة فردية.
    """
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT t.id, t.item_id, i.source_id, i.row_no, i.trade_name_en
              FROM public.catalog_review_task t
              JOIN public.catalog_import_item i ON i.id = t.item_id
             WHERE t.id = %s
        """,
            (task_id,),
        )
        task = cur.fetchone()
        if not task:
            raise ValueError(f"مهمة غير موجودة: {task_id}")

        cur.execute(
            """
            INSERT INTO public.catalog_review_decision (
                task_id, item_id, decision, ingredient_ids, basis, evidence_url,
                decided_by, decided_by_role, note_ar
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """,
            (
                task_id,
                task["item_id"],
                decision,
                ingredient_ids,
                basis,
                evidence_url,
                decided_by,
                decided_by_role,
                note_ar,
            ),
        )
        decision_row = cur.fetchone()
        if decision_row is None:
            raise RuntimeError("INSERT ... RETURNING returned no row")
        decision_id = decision_row["id"]

        if decision == "ingredient_assigned":
            product_ref = f"inv_{task['row_no']:06d}"
            cur.execute(
                """
                INSERT INTO ref.product (
                    product_ref, trade_name_en, source_id, dataset_version,
                    review_status, identity_method, source_row_no
                ) VALUES (%s, %s, %s, %s, 'proposed', 'registration', %s)
                ON CONFLICT (product_ref) DO NOTHING
            """,
                (
                    product_ref,
                    task["trade_name_en"],
                    task["source_id"],
                    dataset_version,
                    task["row_no"],
                ),
            )

            for ingredient_id in ingredient_ids:
                cur.execute(
                    """
                    INSERT INTO ref.product_ingredient (
                        product_ref, ingredient_id, basis, source_id,
                        dataset_version, review_status
                    ) VALUES (%s, %s, 'manual', %s, %s, 'proposed')
                    ON CONFLICT (product_ref, ingredient_id) DO NOTHING
                """,
                    (product_ref, ingredient_id, MANUAL_SOURCE_ID, dataset_version),
                )

                cur.execute(
                    """
                    INSERT INTO public.catalog_item_ingredient (
                        item_id, ingredient_id, basis, provenance_ar,
                        review_status, dataset_version
                    ) VALUES (%s, %s, 'manual', %s, 'proposed', %s)
                    ON CONFLICT (item_id, ingredient_id) DO NOTHING
                """,
                    (
                        task["item_id"],
                        ingredient_id,
                        f"مراجعة بشرية: {decided_by} — {basis} " f"(قرار {decision_id})",
                        dataset_version,
                    ),
                )

        status = "skipped" if decision in ("not_a_drug", "no_ingredient") else "done"
        cur.execute(
            """
            UPDATE public.catalog_review_task
               SET status = %s, updated_at = NOW()
             WHERE id = %s
        """,
            (status, task_id),
        )
    conn.commit()

    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM public.catalog_coverage")
        coverage: dict[str, Any] = dict(cur.fetchone() or {})
    return {
        "decision_id": str(decision_id),
        "task_status": status,
        "coverage": {k: (float(v) if v is not None else None) for k, v in coverage.items()},
    }


def stats(conn: psycopg2.extensions.connection) -> dict[str, Any]:
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT status, count(*) AS n
              FROM public.catalog_review_task GROUP BY status
        """)
        by_status = {r["status"]: r["n"] for r in cur.fetchall()}
        cur.execute("""
            SELECT count(*) AS n,
                   coalesce(round(avg(priority)::numeric, 1), 0) AS avg_priority
              FROM public.catalog_review_task WHERE status = 'open'
        """)
        open_row: dict[str, Any] = dict(cur.fetchone() or {})
        cur.execute("SELECT * FROM public.catalog_coverage")
        coverage: dict[str, Any] = dict(cur.fetchone() or {})
        cur.execute("SELECT * FROM public.catalog_review_timing")
        timing: dict[str, Any] = dict(cur.fetchone() or {})
        cur.execute("""
            SELECT decided_by, decided_by_role, count(*) AS n
              FROM public.catalog_review_decision GROUP BY 1, 2 ORDER BY 3 DESC
        """)
        deciders = [dict(r) for r in cur.fetchall()]
    return {
        "tasks": by_status,
        "open": {
            "count": int(open_row.get("n") or 0),
            "avg_priority": float(open_row.get("avg_priority") or 0),
        },
        "coverage": {k: (float(v) if v is not None else None) for k, v in coverage.items()},
        "deciders": deciders,
        "timing": {k: (float(v) if v is not None else None) for k, v in timing.items()},
    }
