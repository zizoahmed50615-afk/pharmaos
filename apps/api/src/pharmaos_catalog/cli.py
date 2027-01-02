"""أوامر التشغيل: migrate ثم ingest.

python -m pharmaos_catalog.cli migrate --dsn ...
python -m pharmaos_catalog.cli ingest  --otc-pdf X --inventory Y --dsn ... --out DIR
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg2
import psycopg2.extensions

from pharmaos_api.cli_output import say

from . import PARSER_VERSION
from .alarm import check_row_count
from .export import export_dataset
from .load import (
    Coverage,
    apply_ladder,
    coverage,
    ensure_dataset,
    ensure_source,
    load_inventory,
    load_otc,
)
from .parse_inventory import read_workbook
from .parse_otc import parse_pdf
from .queue import (
    build_queue,
    confirm_by_name,
    confirm_candidates,
    decide,
    decide_group,
    next_groups,
    next_tasks,
    set_priorities,
    stats,
)
from .sources import EDA_EDDB_MANUAL, EDA_OTC, PHARMACY_INVENTORY, with_file_facts

# مسار الهجرات: في المستودع supabase/migrations من جذر المستودع، ويمكن تجاوزه
# بمتغير بيئة للاختبار المحلي أو لتشغيل من حزمة مثبَّتة.
MIGRATIONS = Path(
    os.environ.get(
        "PHARMAOS_MIGRATIONS_DIR",
        Path(__file__).resolve().parents[4] / "supabase" / "migrations",
    )
)


def cmd_migrate(args: argparse.Namespace) -> int:
    """يطبّق الهجرات مرة واحدة لكل ملف، ويسجّل ما طُبِّق.

    الجدول `public.schema_migrations` هو سجل التطبيق: إعادة التشغيل لا تعيد
    إنشاء ما أُنشئ، ولا تُسكت خطأً حقيقيًا في هجرة جديدة.
    """
    conn = psycopg2.connect(args.dsn)
    conn.autocommit = True
    applied: list[str] = []
    skipped: list[str] = []
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS public.schema_migrations (
                filename   TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        cur.execute("SELECT filename FROM public.schema_migrations")
        done = {r[0] for r in cur.fetchall()}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name.endswith("_down.sql"):
                continue
            if path.name in done:
                skipped.append(path.name)
                continue
            cur.execute(path.read_text(encoding="utf-8"))
            cur.execute(
                "INSERT INTO public.schema_migrations (filename) VALUES (%s)",
                (path.name,),
            )
            applied.append(path.name)
    say(json.dumps({"applied": applied, "skipped": skipped}, ensure_ascii=False))
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    now = datetime.now(UTC).isoformat()
    version = args.dataset_version
    conn = psycopg2.connect(args.dsn)

    # 1) الوثيقة الرسمية: تحليل مع إنذار شكل
    report = parse_pdf(args.otc_pdf)
    otc_source = with_file_facts(EDA_OTC, args.otc_pdf, now)
    otc_source["dataset_version"] = version

    # 2) ملف الصيدلية
    items, inv_stats = read_workbook(args.inventory)
    inv_source = with_file_facts(PHARMACY_INVENTORY, args.inventory, now)
    inv_source["dataset_version"] = version

    # 3) إنذار عدد الصفوف لكل مصدر قبل أي كتابة
    checks = {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT row_count FROM ref.source WHERE source_id = %s", (otc_source["source_id"],)
        )
        row = cur.fetchone()
        checks["otc"] = check_row_count(row[0] if row else None, report.row_count)
        cur.execute(
            "SELECT row_count FROM ref.source WHERE source_id = %s", (inv_source["source_id"],)
        )
        row = cur.fetchone()
        checks["inventory"] = check_row_count(row[0] if row else None, inv_stats["raw_rows"])

    held = [name for name, chk in checks.items() if chk.held]
    if held:
        for source in (otc_source, inv_source):
            source["row_count"] = None
        with conn.cursor() as cur:
            for name, chk in checks.items():
                source_id = otc_source["source_id"] if name == "otc" else inv_source["source_id"]
                cur.execute(
                    """
                    INSERT INTO ref.ingest_run (
                        source_id, dataset_id, dataset_version, parser_name,
                        parser_version, document_sha256, status, rows_parsed,
                        prev_row_count, delta_ratio, hold_reason_ar, finished_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, 'held', %s, %s, %s, %s, NOW())
                """,
                    (
                        source_id,
                        args.dataset_id,
                        version,
                        name,
                        PARSER_VERSION,
                        (
                            otc_source["document_sha256"]
                            if name == "otc"
                            else inv_source["document_sha256"]
                        ),
                        chk.current,
                        chk.previous,
                        chk.delta_ratio,
                        chk.reason_ar,
                    ),
                )
        conn.commit()
        say(
            json.dumps(
                {
                    "status": "held",
                    "reason": {name: chk.reason_ar for name, chk in checks.items() if chk.held},
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    # 4) السجل والإصدار
    otc_source["row_count"] = report.row_count
    inv_source["row_count"] = inv_stats["raw_rows"]
    ensure_source(conn, otc_source)
    ensure_source(conn, inv_source)
    ensure_dataset(conn, args.dataset_id, version, [otc_source, inv_source])

    # 5) التحميل والمطابقة
    otc_loaded = load_otc(conn, report, source_id=otc_source["source_id"], dataset_version=version)
    import uuid

    import_run_id = str(uuid.uuid4())
    rows = load_inventory(
        conn,
        items,
        source_id=inv_source["source_id"],
        dataset_version=version,
        import_run_id=import_run_id,
    )
    ladder = apply_ladder(
        conn, rows, otc_loaded["index"], source_id=inv_source["source_id"], dataset_version=version
    )
    cov = coverage(conn)

    # الطابور جزء من الإدخال: التغطية والطابور دائمًا متزامنان
    # لا بصمة صفرية ولا وقت تنزيل مصطنع: هذا مصدر قرار بشري لا وثيقة، وصفّه يحمل
    # evidence_kind = human_verification. القيمة "0"*64 كانت تُكتب في جدول الأنساب
    # لتُرضي قيدًا، والقيد الآن يرفضها.
    manual = {
        **EDA_EDDB_MANUAL,
        "document_sha256": None,
        "retrieved_at": None,
        "licence_checked_at": None,
        "review_status": "proposed",
        "row_count": None,
        "dataset_version": version,
    }
    ensure_source(conn, manual)
    build_queue(conn, source_id=inv_source["source_id"], dataset_version=version)
    set_priorities(
        conn, {item.row_no: item.demand_signal for item in items}, source_id=inv_source["source_id"]
    )

    # 6) سجلات التشغيل
    with conn.cursor() as cur:
        for source, chk, parsed, accepted in (
            (otc_source, checks["otc"], report.row_count, otc_loaded["products"]),
            (inv_source, checks["inventory"], inv_stats["raw_rows"], len(items)),
        ):
            cur.execute(
                """
                INSERT INTO ref.ingest_run (
                    source_id, dataset_id, dataset_version, parser_name,
                    parser_version, document_sha256, status, rows_parsed,
                    rows_accepted, prev_row_count, delta_ratio, finished_at
                ) VALUES (%s, %s, %s, %s, %s, %s, 'succeeded', %s, %s, %s, %s, NOW())
            """,
                (
                    source["source_id"],
                    args.dataset_id,
                    version,
                    "otc" if source is otc_source else "inventory",
                    source["parser_version"],
                    source["document_sha256"],
                    parsed,
                    accepted,
                    chk.previous,
                    chk.delta_ratio,
                ),
            )
    conn.commit()

    # 7) التصدير
    manifest = _export(conn, args.out, args.dataset_id, version, otc_source, inv_source, cov)

    summary = {
        "status": "succeeded",
        "dataset_version": version,
        "otc": {
            "rows_parsed": report.row_count,
            "products": otc_loaded["products"],
            "ingredients": otc_loaded["ingredients"],
            "product_ingredient_links": otc_loaded["links"],
            "rows_without_active": otc_loaded["skipped_no_active"],
            "pages": report.pages,
        },
        "inventory": inv_stats,
        "ladder": ladder,
        "coverage": {
            "total_rows": cov.total_rows,
            "drug_rows": cov.drug_rows,
            "drug_rows_with_ingredient": cov.drug_rows_with_ingredient,
            "coverage_of_all_rows_pct": cov.coverage_of_all_rows,
            "coverage_of_drug_rows_pct": cov.coverage_of_drug_rows,
            "cosmetic_rows": cov.cosmetic_rows,
            "non_product_rows": cov.non_product_rows,
            "unknown_non_drug_rows": cov.unknown_non_drug_rows,
            "distinct_ingredients": cov.distinct_ingredients,
            "rows_with_own_scientific_name": cov.rows_with_own_scientific_name,
            "rows_with_name_strength_form_no_reference": (
                cov.rows_with_name_strength_form_no_reference
            ),
            "matched_by_official_source": cov.matched_by_official_source,
            "matched_by_own_scientific_name": cov.matched_by_own_scientific_name,
            "rejected_name_only": cov.rejected_name_only,
            "conflicts": cov.conflicts,
            "unmatched": cov.unmatched,
        },
        "export": manifest["counts"],
        "row_count_checks": {
            k: {"previous": v.previous, "current": v.current, "delta": v.delta_ratio}
            for k, v in checks.items()
        },
    }
    say(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _export(
    conn: psycopg2.extensions.connection,
    out_dir: str,
    dataset_id: str,
    version: str,
    otc_source: dict[str, Any],
    inv_source: dict[str, Any],
    cov: Coverage,
) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT product_ref, trade_name_ar, trade_name_en, gtin,
                   eda_registration_no, dosage_form, strength_text,
                   pack_description, manufacturer, source_id, dataset_version,
                   review_status, identity_method
            FROM ref.product ORDER BY product_ref
        """)
        cols = [c[0] for c in cur.description or ()]
        products = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]

        cur.execute("""
            SELECT ingredient_id, preferred_name, name_ar, namespace, namespace_id,
                   identity_status, source_id, dataset_version, review_status
            FROM ref.ingredient ORDER BY ingredient_id
        """)
        cols = [c[0] for c in cur.description or ()]
        ingredients = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]

        cur.execute("""
            SELECT product_ref, ingredient_id, strength_value, strength_unit,
                   basis, source_id, dataset_version, review_status
            FROM ref.product_ingredient ORDER BY product_ref, ingredient_id
        """)
        cols = [c[0] for c in cur.description or ()]
        links = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]

    def _src(s: dict[str, Any]) -> dict[str, Any]:
        return {
            k: (str(v) if k in ("retrieved_at", "licence_checked_at") else v) for k, v in s.items()
        }

    return export_dataset(
        out_dir,
        dataset_id=dataset_id,
        version=version,
        products=products,
        ingredients=ingredients,
        links=links,
        sources=[_src(otc_source), _src(inv_source)],
        extra_files={
            "coverage.json": json.dumps(
                {
                    "total_rows": cov.total_rows,
                    "drug_rows": cov.drug_rows,
                    "drug_rows_with_ingredient": cov.drug_rows_with_ingredient,
                    "coverage_of_all_rows_pct": cov.coverage_of_all_rows,
                    "coverage_of_drug_rows_pct": cov.coverage_of_drug_rows,
                    "cosmetic_rows": cov.cosmetic_rows,
                    "non_product_rows": cov.non_product_rows,
                    "unknown_non_drug_rows": cov.unknown_non_drug_rows,
                    "distinct_ingredients": cov.distinct_ingredients,
                },
                ensure_ascii=False,
                indent=2,
            ),
        },
    )


_REASON_AR = {
    "name_only": "الاسم التجاري موجود، ومفيش تركيز وشكل يطابقان مرجعًا رسميًا",
    "no_ingredient": "مفيش اسم علمي في الملف ولا مطابقة رسمية",
    "conflict": "الاسم والشكل متطابقان مع مرجع، والتركيز مختلف",
}


def _reason_key(task: dict[str, Any]) -> str:
    """The queue reason as a string; a missing one prints empty, not None."""
    reason = task.get("reason")
    return reason if isinstance(reason, str) else ""


def _worklist(tasks: list[dict[str, Any]], by: str) -> str:
    """ورقة عمل تُطبع أو تُحفظ: صف واحد لكل صنف، والمطلوب من الصيدلي مكتوب تحته."""
    lines = [
        "ورقة مراجعة الكتالوج — PharmaOS",
        f"المسؤول: {by}    عدد الأصناف: {len(tasks)}",
        "",
        "لكل صنف: اكتب المادة الفعالة كما هي على العلبة أو في صفحة EDDB،",
        "وحدد الأساس (علبة / EDDB / فاتورة)، ثم سجّل بالأمر الموضح في آخر الورقة.",
        "",
    ]
    for n, task in enumerate(tasks, start=1):
        lines += [
            f"{n}) {task.get('trade_name_ar') or task.get('trade_name_en')}",
            f"    الاسم الإنجليزي: {task.get('trade_name_en')}",
            f"    الشركة: {task.get('manufacturer') or '—'}"
            f"   |   السعر: {task.get('price_egp') or '—'}"
            f"   |   التصنيف: {task.get('drug_class') or '—'}",
            f"    ليه في الطابور: {_REASON_AR.get(_reason_key(task), _reason_key(task))}",
            "    المادة الفعالة: ______________________________",
            "    الأساس: [ ] علبة  [ ] صفحة EDDB  [ ] فاتورة   |  رقم التسجيل إن وُجد: __________",
            "    ملاحظة: ______________________________",
            f"    task_id: {task.get('id')}",
            "",
        ]
    lines += [
        "التسجيل:",
        '  python -m pharmaos_catalog.cli queue decide --dsn "$DSN" \\',
        "    --task-id <task_id> --decision ingredient_assigned \\",
        '    --ingredient ing_local_<اسم المادة> --basis "علبة الصنف، تاريخ اليوم" \\',
        '    --by "<اسمك>" --role pharmacist',
        "",
        'لو الصنف مش دواء: --decision not_a_drug --basis "مستلزم تجميلي/جهاز"',
        'لو مش لاقي المادة: --decision deferred --basis "محتاج فحص تاني"',
    ]
    return "\n".join(lines)


def _grouped_worklist(groups: list[dict[str, Any]], by: str) -> str:
    """ورقة عمل مجمّعة: اسم أساسي واحد، وبدائل العبوة تحته، وقرار واحد للجميع."""
    total = sum(len(g["task_ids"]) for g in groups)
    lines = [
        "ورقة مراجعة الكتالوج — PharmaOS (مجمّعة)",
        f"المسؤول: {by}    مجموعات: {len(groups)}    أصناف: {total}",
        "",
        "قرار واحد يغطي كل بدائل العبوة، لأن المادة الفعالة لا تتغير بعدد الأقراص.",
        "",
    ]
    for n, group in enumerate(groups, start=1):
        first = group["variants"][0]
        lines.append(f"{n}) {first['trade_name_ar'] or first['trade_name_en']}")
        for variant in group["variants"]:
            lines.append(
                f"     - {variant['trade_name_en']}  |  {variant['strength_text'] or '—'}"
                f"  |  {variant['form_hint'] or '—'}  |  {variant['price_egp'] or '—'} ج.م"
            )
        lines += [
            "    المادة الفعالة: ______________________________",
            "    الأساس: [ ] علبة  [ ] صفحة EDDB  [ ] فاتورة",
            "    task_ids: " + " ".join(group["task_ids"]),
            "",
        ]
    lines += [
        "التسجيل لقرار واحد يغطي المجموعة:",
        '  python -m pharmaos_catalog.cli queue decide --dsn "$DSN" \\',
        "    --task-ids <id1> <id2> ... --decision ingredient_assigned \\",
        '    --ingredient ing_local_<المادة> --basis "علبة الصنف، تاريخ اليوم" \\',
        '    --by "<اسمك>" --role pharmacist',
    ]
    return "\n".join(lines)


def cmd_queue(args: argparse.Namespace) -> int:
    conn = psycopg2.connect(args.dsn)
    if args.action == "stats":
        say(json.dumps(stats(conn), ensure_ascii=False, indent=2))
        return 0
    if args.action == "next" and args.grouped:
        groups = next_groups(conn, limit=args.limit, claim_by=args.by)
        if args.format == "worklist":
            say(_grouped_worklist(groups, args.by))
        else:
            say(
                json.dumps(
                    {
                        "groups": len(groups),
                        "by": args.by,
                        "claimed_items": sum(len(g["task_ids"]) for g in groups),
                        "items": groups,
                    },
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )
            )
        return 0
    if args.action == "confirm":
        candidates = confirm_candidates(conn, limit=args.limit)
        if not args.apply:
            say(
                json.dumps(
                    {"proposed": len(candidates), "items": candidates},
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )
            )
            return 0
        done = []
        for cand in candidates:
            done.append(
                confirm_by_name(
                    conn,
                    task_id=cand["task_id"],
                    decided_by=args.by,
                    decided_by_role=args.role,
                    dataset_version=args.dataset_version,
                )
            )
        say(
            json.dumps(
                {"confirmed": len(done), "coverage": done[-1]["coverage"] if done else None},
                ensure_ascii=False,
                indent=2,
                default=str,
            )
        )
        return 0
    if args.action == "next":
        tasks = next_tasks(conn, limit=args.limit, claim_by=args.by)
        if args.format == "worklist":
            say(_worklist(tasks, args.by))
        else:
            say(
                json.dumps(
                    {"claimed": len(tasks), "by": args.by, "tasks": tasks},
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )
            )
        return 0
    if args.action == "decide" and args.task_ids:
        result = decide_group(
            conn,
            task_ids=args.task_ids,
            decision=args.decision,
            ingredient_ids=args.ingredient or [],
            basis=args.basis,
            decided_by=args.by,
            decided_by_role=args.role,
            evidence_url=args.evidence_url,
            note_ar=args.note,
            dataset_version=args.dataset_version,
        )
        say(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    if args.action == "decide":
        result = decide(
            conn,
            task_id=args.task_id,
            decision=args.decision,
            ingredient_ids=args.ingredient or [],
            basis=args.basis,
            decided_by=args.by,
            decided_by_role=args.role,
            evidence_url=args.evidence_url,
            note_ar=args.note,
            dataset_version=args.dataset_version,
        )
        say(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.action == "build":
        result = build_queue(conn, source_id=args.source_id, dataset_version=args.dataset_version)
        say(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    raise SystemExit(f"إجراء غير معروف: {args.action}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pharmaos_catalog")
    sub = parser.add_subparsers(dest="command", required=True)

    p_mig = sub.add_parser("migrate")
    p_mig.add_argument("--dsn", required=True)
    p_mig.set_defaults(func=cmd_migrate)

    p_ing = sub.add_parser("ingest")
    p_ing.add_argument("--otc-pdf", required=True)
    p_ing.add_argument("--inventory", required=True)
    p_ing.add_argument("--dsn", required=True)
    p_ing.add_argument("--out", required=True)
    p_ing.add_argument("--dataset-id", default="pharmaos-catalog")
    p_ing.add_argument("--dataset-version", default="0.1.0")
    p_ing.set_defaults(func=cmd_ingest)

    p_q = sub.add_parser("queue")
    p_q.add_argument("action", choices=["build", "next", "decide", "stats", "confirm"])
    p_q.add_argument("--dsn", required=True)
    p_q.add_argument("--limit", type=int, default=10)
    p_q.add_argument("--by", default="")
    p_q.add_argument("--role", default="pharmacist")
    p_q.add_argument("--task-id", default="")
    p_q.add_argument("--task-ids", nargs="*", default=None)
    p_q.add_argument("--grouped", action="store_true")
    p_q.add_argument("--apply", action="store_true")
    p_q.add_argument("--decision", default="ingredient_assigned")
    p_q.add_argument("--ingredient", action="append")
    p_q.add_argument("--basis", default="")
    p_q.add_argument("--evidence-url", default=None)
    p_q.add_argument("--note", default=None)
    p_q.add_argument("--source-id", default="pharmacy_inventory_pass5")
    p_q.add_argument("--dataset-version", default="0.1.0")
    p_q.add_argument("--format", choices=["json", "worklist"], default="json")
    p_q.set_defaults(func=cmd_queue)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
