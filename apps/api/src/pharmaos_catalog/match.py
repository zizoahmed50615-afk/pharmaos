"""سلّم المطابقة: كيف يُربط صنف الصيدلية بمادة فعالة، وكيف يُرفض الربط.

السلّم من خطة المصادر المجانية §3.3، بترتيب صارم:

1. **رقم التسجيل** — المفتاح الأقوى، مطابقة حرفية ← مؤكدة.
2. **اسم تجاري + تركيز + شكل** — مطابقة قوية؛ الاسم وحده لا يكفي.
3. **اسم تجاري وحده** — **مرفوض**، ويُسجَّل رفضًا مرئيًا لا صمتًا.
4. **اسم علمي مكتوب في الملف** — حقيقة من الطرف الأول، تُقسم إلى مواد.

قاعدة لا تُخترق: لا تُخترع مادة فعالة لرفع التغطية. صف بلا دليل يبقى بلا مادة،
ويُعدّ في خانة «غير مطابق» بسببه.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .normalize import canonical_form, canonical_strength, normalize_latin

_SPLIT_RE = re.compile(r"\s*(?:/|\+|&|,|\band\b|\bwith\b)\s*", re.IGNORECASE)
_PAREN_RE = re.compile(r"\([^)]*\)")

_SALT_TOKENS = {
    "hydrochloride",
    "hcl",
    "sodium",
    "potassium",
    "calcium",
    "magnesium",
    "dihydrochloride",
    "sulfate",
    "sulphate",
    "phosphate",
    "nitrate",
    "maleate",
    "tartrate",
    "citrate",
    "succinate",
    "fumarate",
    "mesylate",
    "besylate",
    "acetate",
    "propionate",
    "valerate",
    "dipropionate",
    "hydrate",
    "sesquihydrate",
    "trihydrate",
    "monohydrate",
    "anhydrous",
    "micronized",
}


def split_scientific_names(raw: str) -> list[str]:
    """يقسم الاسم العلمي إلى مواد، ويحذف الأقواس التفسيرية."""
    if not raw:
        return []
    text = _PAREN_RE.sub(" ", raw)
    text = re.sub(r"\s+", " ", text)
    parts = [p.strip(" .;:*") for p in _SPLIT_RE.split(text)]
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if len(part) < 3:
            continue
        key = normalize_latin(part)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(part)
    return out


def salt_free(name: str) -> str:
    """الاسم بلا أملاح ولا هيدرات: للتجميع فقط، لا للعرض ولا للربط."""
    tokens = [t for t in normalize_latin(name).split() if t not in _SALT_TOKENS]
    return " ".join(tokens)


def ingredient_id(namespace: str, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", normalize_latin(name)).strip("_")
    return f"ing_{namespace}_{slug}"[:80]


@dataclass(frozen=True)
class Decision:
    method: str
    outcome: str
    reason_ar: str
    product_ref: str | None = None
    ingredient_names: tuple[str, ...] = ()


def decide(
    *,
    trade_name: str,
    strengths: list[Any],
    form: str,
    registration_no: str | None,
    gtin: str | None,
    scientific_name_raw: str,
    product_index: dict[str, Any],
) -> Decision:
    """يطبّق السلّم على صنف واحد مقابل فهرس المنتجات المرجعية."""
    registration_no = (registration_no or "").strip()
    if registration_no and registration_no in product_index.get("reg", {}):
        return Decision(
            method="registration",
            outcome="matched",
            reason_ar="رقم تسجيل مطابق حرفيًا",
            product_ref=product_index["reg"][registration_no],
        )

    gtin = (gtin or "").strip()
    if gtin and gtin in product_index.get("gtin", {}):
        return Decision(
            method="registration",
            outcome="matched",
            reason_ar="باركود (GTIN) مطابق حرفيًا",
            product_ref=product_index["gtin"][gtin],
        )

    name_key = normalize_latin(trade_name)
    strength_key = canonical_strength(strengths)
    form_key = canonical_form(form) if form else ""
    if name_key and strength_key and form_key:
        ref = product_index.get("name", {}).get((name_key, strength_key, form_key))
        if ref:
            return Decision(
                method="name_strength_form",
                outcome="matched",
                reason_ar="اسم تجاري + تركيز + شكل مطابقة كاملة",
                product_ref=ref,
            )
        for (n, s, f), other_ref in product_index.get("name", {}).items():
            if n == name_key and f == form_key and s != strength_key:
                return Decision(
                    method="name_strength_form",
                    outcome="conflict",
                    reason_ar=f"الاسم والشكل متطابقان والتركيز مختلف ({s} مقابل {strength_key})",
                    product_ref=other_ref,
                )

    if scientific_name_raw:
        names = split_scientific_names(scientific_name_raw)
        if names:
            return Decision(
                method="scientific_name",
                outcome="proposed",
                reason_ar="الاسم العلمي مكتوب في ملف الصيدلية نفسه",
                ingredient_names=tuple(names),
            )

    if name_key:
        return Decision(
            method="name_strength_form",
            outcome="rejected_name_only",
            reason_ar="اسم تجاري بلا تركيز وشكل مطابقين، والاسم وحده لا يربط مادة فعالة",
        )

    return Decision(
        method="none",
        outcome="unmatched",
        reason_ar="لا اسم علمي ولا مطابقة مرجعية",
    )
