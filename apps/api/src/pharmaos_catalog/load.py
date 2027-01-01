"""الكتابة في قاعدة البيانات: ref.* للمرجعي، public.* لكتالوج الصيدلية.

كل صف مرجعي يحمل الأعمدة الأربعة (source_id, dataset_version, review_status,
attestation_id) كما يفرضها التصميم §5.4. وكل صف من كتالوج الصيدلية يحمل
مصدره وإصداره وحالته.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import psycopg2.extensions
from psycopg2.extras import execute_values

from .match import Decision, decide, ingredient_id, split_scientific_names
from .normalize import canonical_form, canonical_strength, normalize_latin, parse_strengths
from .parse_inventory import InventoryItem
from .parse_otc import ParseReport

# ---------------------------------------------------------------------------
# المادة الفعالة من عمود «Active» في قائمة EDA
# ---------------------------------------------------------------------------

_ACTIVE_SPLIT = re.compile(r"\s*(?:/|\+|&)\s*")
_LEADING_NAME = re.compile(r"^(?P<name>[^\d]+?)\s*(?:\d|$)")


_LEADING_STRENGTH_RE = re.compile(r"^\d+(?:[.,]\d+)?\s*(?:mg|mcg|gm|g|ml)\b", re.IGNORECASE)


def _is_plausible_ingredient_name(name: str) -> bool:
    """يرفض المقطع الذي ليس اسم مادة: جملة وصفية، أو تركيز في أوله، أو طول مفرط."""
    if len(name) < 3 or len(name) > 60:
        return False
    if name.lower().startswith("equivalent"):
        return False
    if "contains:" in name.lower():
        return False
    return not _LEADING_STRENGTH_RE.match(name)


def ingredient_names_from_active(text: str) -> list[str]:
    """«Aluminum Hydroxide 460 mg eq... /Magnesium Hydroxide 400 mg» ← مادتان.

    الاسم هو ما قبل أول رقم. الأقواس التفسيرية تُحذف. لا تخمين: مقطع بلا اسم
    واضح يُهمَل ويُحصى.
    """
    if not text:
        return []
    cleaned = re.sub(r"\([^)]*\)", " ", text)
    out: list[str] = []
    for chunk in _ACTIVE_SPLIT.split(cleaned):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = _LEADING_NAME.match(chunk)
        name = (m.group("name") if m else chunk).strip(" .,-")
        name = re.sub(r"\s+", " ", name)
        if not _is_plausible_ingredient_name(name):
            continue
        out.append(name)
    seen: set[str] = set()
    unique: list[str] = []
    for name in out:
        key = normalize_latin(name)
        if key not in seen:
            seen.add(key)
            unique.append(name)
    return unique


@dataclass
class Coverage:
    total_rows: int
    drug_rows: int
    drug_rows_with_ingredient: int
    cosmetic_rows: int
    non_product_rows: int
    unknown_non_drug_rows: int
    rows_with_own_scientific_name: int
    rows_with_name_strength_form_no_reference: int
    distinct_ingredients: int
    matched_by_official_source: int
    matched_by_own_scientific_name: int
    rejected_name_only: int
    conflicts: int
    unmatched: int

    @property
    def coverage_of_all_rows(self) -> float:
        return (
            round(100 * self.drug_rows_with_ingredient / self.total_rows, 2)
            if self.total_rows
            else 0.0
        )

    @property
    def coverage_of_drug_rows(self) -> float:
        return (
            round(100 * self.drug_rows_with_ingredient / self.drug_rows, 2)
            if self.drug_rows
            else 0.0
        )


def ensure_source(conn: psycopg2.extensions.connection, source: dict[str, Any]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ref.source (
                source_id, title, publisher, document_id, source_url, published_at,
                retrieved_at, document_sha256, licence, licence_url, licence_checked_at,
                rights_basis, notes_ar, dataset_version, review_status,
                row_count, parser_version, evidence_kind
            ) VALUES (
                %(source_id)s, %(title)s, %(publisher)s, %(document_id)s, %(source_url)s,
                %(published_at)s, %(retrieved_at)s, %(document_sha256)s, %(licence)s,
                %(licence_url)s, %(licence_checked_at)s, %(rights_basis)s, %(notes_ar)s,
                %(dataset_version)s, %(review_status)s, %(row_count)s, %(parser_version)s,
                %(evidence_kind)s
            )
            ON CONFLICT (source_id) DO UPDATE SET
                row_count = EXCLUDED.row_count,
                parser_version = EXCLUDED.parser_version,
                document_sha256 = EXCLUDED.document_sha256,
                retrieved_at = EXCLUDED.retrieved_at,
                notes_ar = EXCLUDED.notes_ar,
                evidence_kind = EXCLUDED.evidence_kind
            """,
            {"evidence_kind": "document", **source},
        )
    conn.commit()


def ensure_dataset(
    conn: psycopg2.extensions.connection,
    dataset_id: str,
    version: str,
    sources: list[dict[str, Any]],
) -> None:
    snapshot = [
        {
            "source_id": s["source_id"],
            "document_sha256": s["document_sha256"],
            "retrieved_at": s["retrieved_at"],
        }
        for s in sources
    ]
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ref.dataset (
                dataset_id, version, release_status, built_at, source_snapshot,
                content_hash, review_basis
            ) VALUES (%s, %s, 'DRAFT', NOW(), %s, %s, 'machine_extracted')
            ON CONFLICT (dataset_id, version) DO UPDATE SET
                source_snapshot = EXCLUDED.source_snapshot,
                content_hash = EXCLUDED.content_hash
            """,
            (
                dataset_id,
                version,
                json.dumps(snapshot, ensure_ascii=False),
                _snapshot_hash(snapshot),
            ),
        )
    conn.commit()


def _snapshot_hash(snapshot: list[dict[str, Any]]) -> str:
    import hashlib

    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_otc(
    conn: psycopg2.extensions.connection,
    report: ParseReport,
    *,
    source_id: str,
    dataset_version: str,
) -> dict[str, Any]:
    """يحمّل صفوف قائمة EDA كمنتجات ومواد مرجعية، ويعيد فهرس المطابقة."""
    products: list[tuple[Any, ...]] = []
    ingredients: dict[str, tuple[Any, ...]] = {}
    links: list[tuple[Any, ...]] = []
    index: dict[str, dict[Any, Any]] = {"reg": {}, "gtin": {}, "name": {}}
    skipped_active = 0

    for row in report.rows:
        cells = row.cells
        product_ref = f"otc_{row.row_no:04d}"
        trade = cells["trade_name"].strip()
        strengths = parse_strengths(cells["strength"])
        form = canonical_form(cells["dosage_form"])
        names = ingredient_names_from_active(cells["active"])
        if not names:
            skipped_active += 1

        products.append(
            (
                product_ref,
                None,  # trade_name_ar: القائمة لا تحمله
                trade or None,
                None,  # gtin: المصدر لا يحمله
                None,  # eda_registration_no: المصدر لا يحمله
                (cells["dosage_form"] or None) and cells["dosage_form"][:60],
                (cells["strength"] or None) and cells["strength"][:80],
                (cells["package"] or None) and cells["package"][:120],
                None,  # manufacturer: القائمة لا تحمله
                source_id,
                dataset_version,
                "proposed",
                "name_strength_form" if strengths and form else "none",
                row.row_no,
                row.row_hash,
            )
        )

        for name in names:
            ing_id = ingredient_id("eda", name)
            ingredients.setdefault(
                ing_id,
                (
                    ing_id,
                    name[:255],
                    None,
                    "eda",
                    name[:80],
                    "observed",
                    source_id,
                    dataset_version,
                    "proposed",
                ),
            )
            value = strengths[0].value if strengths else None
            unit = strengths[0].unit if strengths else None
            links.append(
                (
                    product_ref,
                    ing_id,
                    value,
                    unit,
                    "eda_list",
                    None,
                    source_id,
                    dataset_version,
                    "proposed",
                )
            )

        name_key = (
            normalize_latin(
                re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:mg|mcg|gm|g|ml|iu|%)\b.*$", "", trade, flags=re.I)
            ),
            canonical_strength(strengths),
            form,
        )
        if all(name_key):
            index["name"][name_key] = product_ref

    with conn.cursor() as cur:
        execute_values(
            cur,
            """
            INSERT INTO ref.product (
                product_ref, trade_name_ar, trade_name_en, gtin, eda_registration_no,
                dosage_form, strength_text, pack_description, manufacturer,
                source_id, dataset_version, review_status, identity_method,
                source_row_no, source_row_hash
            ) VALUES %s
            ON CONFLICT (product_ref) DO NOTHING
        """,
            products,
        )
        execute_values(
            cur,
            """
            INSERT INTO ref.ingredient (
                ingredient_id, preferred_name, name_ar, namespace, namespace_id,
                identity_status, source_id, dataset_version, review_status
            ) VALUES %s
            ON CONFLICT (ingredient_id) DO NOTHING
        """,
            list(ingredients.values()),
        )
        execute_values(
            cur,
            """
            INSERT INTO ref.product_ingredient (
                product_ref, ingredient_id, strength_value, strength_unit, basis,
                confidence, source_id, dataset_version, review_status
            ) VALUES %s
            ON CONFLICT (product_ref, ingredient_id) DO NOTHING
        """,
            links,
        )
    conn.commit()
    return {
        "index": index,
        "products": len(products),
        "ingredients": len(ingredients),
        "links": len(links),
        "skipped_no_active": skipped_active,
    }


def load_inventory(
    conn: psycopg2.extensions.connection,
    items: list[InventoryItem],
    *,
    source_id: str,
    dataset_version: str,
    import_run_id: str,
) -> list[tuple[str, InventoryItem]]:
    """يحمّل كتالوج الصيدلية في public.catalog_import_item. بلا أي عمود مخزون."""
    payload = []
    for item in items:
        payload.append(
            (
                import_run_id,
                source_id,
                dataset_version,
                item.row_no,
                item.internal_code or None,
                item.trade_name_en or None,
                item.trade_name_ar or None,
                normalize_latin(item.trade_name_en),
                item.scientific_name_raw or None,
                item.manufacturer or None,
                item.drug_class or None,
                item.route or None,
                item.gtin or None,
                item.price_egp,
                item.item_kind,
                item.exclusion_reason_ar or None,
                "proposed",
                ", ".join(f"{v:g}{u}" for v, u in item.strength_values)[:80] or None,
                item.form_hint or None,
            )
        )
    with conn.cursor() as cur:
        execute_values(
            cur,
            """
            INSERT INTO public.catalog_import_item (
                import_run_id, source_id, dataset_version, row_no, internal_code, trade_name_en,
                trade_name_ar, trade_name_norm, scientific_name_raw, manufacturer,
                drug_class, route, gtin, price_egp, item_kind, exclusion_reason_ar,
                review_status, strength_text, form_hint
            ) VALUES %s
            ON CONFLICT (source_id, row_no) DO UPDATE SET
                trade_name_en = EXCLUDED.trade_name_en,
                scientific_name_raw = EXCLUDED.scientific_name_raw,
                item_kind = EXCLUDED.item_kind,
                strength_text = EXCLUDED.strength_text,
                form_hint = EXCLUDED.form_hint
        """,
            payload,
        )
        cur.execute(
            "SELECT id, row_no FROM public.catalog_import_item WHERE source_id = %s",
            (source_id,),
        )
        ids = {row_no: str(uid) for uid, row_no in cur.fetchall()}
    conn.commit()
    return [(ids[item.row_no], item) for item in items]


def apply_ladder(
    conn: psycopg2.extensions.connection,
    rows: list[tuple[str, InventoryItem]],
    index: dict[str, dict[Any, Any]],
    *,
    source_id: str,
    dataset_version: str,
) -> dict[str, Any]:
    """يشغّل سلّم المطابقة على أصناف الدواء فقط، ويكتب القرار ونتيجته."""
    decisions: list[tuple[Any, ...]] = []
    item_links: list[tuple[Any, ...]] = []
    new_ingredients: dict[str, tuple[Any, ...]] = {}
    counters = {
        "matched_official": 0,
        "proposed_own": 0,
        "rejected_name_only": 0,
        "conflict": 0,
        "unmatched": 0,
    }

    for item_id, item in rows:
        if item.item_kind != "drug":
            continue
        decision: Decision = decide(
            trade_name=item.trade_name_base,
            strengths=item.strength_values
            and [
                type("S", (), {"value": v, "unit": u, "canonical": f"{v:g}{u}"})()
                for v, u in item.strength_values
            ]
            or [],
            form=item.form_hint,
            registration_no=None,
            gtin=item.gtin or None,
            scientific_name_raw=item.scientific_name_raw,
            product_index=index,
        )

        identity_key = (
            f"{normalize_latin(item.trade_name_base)}|{item.strength_values}|{item.form_hint}"
        )
        decisions.append(
            (
                source_id,
                item.row_no,
                dataset_version,
                decision.method,
                decision.outcome,
                decision.product_ref,
                identity_key[:400],
                decision.reason_ar,
            )
        )

        if decision.outcome == "matched":
            counters["matched_official"] += 1
            # المادة الفعالة تأتي من المنتج المرجعي المطابق
            item_links.append((item_id, decision.product_ref, "eda_list"))
        elif decision.outcome == "proposed":
            counters["proposed_own"] += 1
            for name in decision.ingredient_names:
                ing_id = ingredient_id("local", name)
                new_ingredients.setdefault(
                    ing_id,
                    (
                        ing_id,
                        name[:255],
                        None,
                        "local",
                        name[:80],
                        "observed",
                        source_id,
                        dataset_version,
                        "proposed",
                    ),
                )
                item_links.append((item_id, ing_id, "scientific_name_exact"))
        elif decision.outcome == "rejected_name_only":
            counters["rejected_name_only"] += 1
        elif decision.outcome == "conflict":
            # تعارض مع المرجع لا يمحو حقيقة الصيدلية عن نفسها: الاسم العلمي
            # المكتوب في ملفها يبقى مصدرًا لمادتها، والتعارض يُسجَّل للمراجعة.
            counters["conflict"] += 1
            for name in split_scientific_names(item.scientific_name_raw):
                ing_id = ingredient_id("local", name)
                new_ingredients.setdefault(
                    ing_id,
                    (
                        ing_id,
                        name[:255],
                        None,
                        "local",
                        name[:80],
                        "observed",
                        source_id,
                        dataset_version,
                        "proposed",
                    ),
                )
                item_links.append((item_id, ing_id, "scientific_name_exact"))
        else:
            counters["unmatched"] += 1

    with conn.cursor() as cur:
        # إعادة التشغيل لا تكرّر القرارات: التشغيل الجديد يحل محل قرارات المصدر
        cur.execute("DELETE FROM ref.match_decision WHERE source_id = %s", (source_id,))
        execute_values(
            cur,
            """
            INSERT INTO ref.ingredient (
                ingredient_id, preferred_name, name_ar, namespace, namespace_id,
                identity_status, source_id, dataset_version, review_status
            ) VALUES %s
            ON CONFLICT (ingredient_id) DO NOTHING
        """,
            list(new_ingredients.values()),
        )

        execute_values(
            cur,
            """
            INSERT INTO ref.match_decision (
                source_id, source_row_no, dataset_version, method, outcome,
                matched_product_ref, identity_key, reason_ar
            ) VALUES %s
        """,
            decisions,
        )

        # الروابط: المطابقة الرسمية تأخذ مواد المنتج المرجعي، والمقترحة تأخذ
        # المواد المستخرجة من الاسم العلمي للصيدلية نفسه.
        resolved: dict[tuple[str, str], str] = {}
        for item_id, target, basis in item_links:
            if basis == "eda_list":
                cur.execute(
                    "SELECT ingredient_id FROM ref.product_ingredient WHERE product_ref = %s",
                    (target,),
                )
                for (ing_id,) in cur.fetchall():
                    resolved[(item_id, ing_id)] = basis
            else:
                resolved[(item_id, target)] = basis

        execute_values(
            cur,
            """
            INSERT INTO public.catalog_item_ingredient (
                item_id, ingredient_id, basis, confidence, provenance_ar,
                review_status, dataset_version
            ) VALUES %s
            ON CONFLICT (item_id, ingredient_id) DO NOTHING
        """,
            [
                (
                    item_id,
                    ing_id,
                    basis,
                    None,
                    (
                        "من الاسم العلمي المكتوب في ملف الصيدلية"
                        if basis.startswith("scientific")
                        else "من قائمة EDA الرسمية عبر مطابقة اسم + تركيز + شكل"
                    ),
                    "proposed",
                    dataset_version,
                )
                for (item_id, ing_id), basis in resolved.items()
            ],
        )
    conn.commit()
    return counters


def coverage(conn: psycopg2.extensions.connection) -> Coverage:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                count(*) AS total_rows,
                count(*) FILTER (WHERE item_kind = 'drug') AS drug_rows,
                count(*) FILTER (
                    WHERE item_kind = 'drug' AND EXISTS (
                        SELECT 1 FROM public.catalog_item_ingredient c
                        WHERE c.item_id = i.id AND c.review_status <> 'rejected'
                    )
                ) AS drug_rows_with_ingredient,
                count(*) FILTER (WHERE item_kind = 'cosmetic') AS cosmetic_rows,
                count(*) FILTER (WHERE item_kind = 'non_product') AS non_product_rows,
                count(*) FILTER (WHERE item_kind = 'unknown_non_drug') AS unknown_non_drug_rows
            FROM public.catalog_import_item i
        """)
        coverage_row = cur.fetchone()
        if coverage_row is None:
            raise RuntimeError("the coverage aggregate returned no row")
        total, drug, covered, cosmetic, non_product, unknown = coverage_row

        cur.execute("""
            SELECT
                count(*) FILTER (WHERE scientific_name_raw IS NOT NULL),
                count(*) FILTER (
                    WHERE item_kind = 'drug' AND scientific_name_raw IS NULL
                      AND strength_text IS NOT NULL AND form_hint IS NOT NULL
                )
            FROM public.catalog_import_item
        """)
        own_sci_row = cur.fetchone()
        if own_sci_row is None:
            raise RuntimeError("the coverage aggregate returned no row")
        own_sci, name_strength_form = own_sci_row

        cur.execute("SELECT count(*) FROM ref.ingredient")
        ingredient_row = cur.fetchone()
        if ingredient_row is None:
            raise RuntimeError("count(*) returned no row")
        (distinct_ingredients,) = ingredient_row

        cur.execute("""
            SELECT outcome, count(*) FROM ref.match_decision GROUP BY outcome
        """)
        outcomes = dict(cur.fetchall())

    return Coverage(
        total_rows=total,
        drug_rows=drug,
        drug_rows_with_ingredient=covered,
        cosmetic_rows=cosmetic,
        non_product_rows=non_product,
        unknown_non_drug_rows=unknown,
        rows_with_own_scientific_name=own_sci,
        rows_with_name_strength_form_no_reference=name_strength_form,
        distinct_ingredients=distinct_ingredients,
        matched_by_official_source=outcomes.get("matched", 0),
        matched_by_own_scientific_name=outcomes.get("proposed", 0),
        rejected_name_only=outcomes.get("rejected_name_only", 0),
        conflicts=outcomes.get("conflict", 0),
        unmatched=outcomes.get("unmatched", 0),
    )
