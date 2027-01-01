"""قارئ تصدير مخزون الصيدلية، وتصنيف صفوفه قبل أي مطابقة.

الملف: PharmaOS_Inventory_Import_pass5.xlsx — 33,374 صفًا، 18 عمودًا.

ثلاث قواعد تحكم هذا الملف:

1. **ليس مخزونًا هنا.** أعمدة batch/expiry/quantity تُقرأ ولا تُخزَّن. المخزون
   شأن تشغيلي منفصل، والتصميم §5.3 يحفظ المرجع في `ref` والمحلي في `public`.
2. **التصنيف قبل المطابقة.** صفوف الدفع والأنظمة ومستحضرات التجميل لا تدخل
   المطابقة السريرية، لأن أسوأ نتيجة ممكنة هي ربط «BUBBLES SPONGE» بمادة فعالة.
3. **لا اختراع.** الاسم العلمي يُؤخذ من الملف كما هو. ما لا يوجد في الملف يبقى
   غير موجود، ويُعلَن عدده بدلًا من تخمينه.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import openpyxl

SHEET = "Inventory_Import"

# رموز أنظمة ودفع تظهر في تصدير المخزون وليست أصنافًا
_SYSTEM_TOKENS = {
    "ss",
    "instapay",
    "insta pay",
    "visa",
    "master",
    "mastercard",
    "cash",
    "fawry",
    "meeza",
    "valU".lower(),
    "opening",
    "balance",
    "discount",
    "خصم",
    "رصيد",
    "افتتاحي",
    "كاش",
    "فيزا",
}

_COSMETIC_MARKERS = ("تجميل", "cosmetic", "makeup", "skin care", "skincare")

# تصنيفات موجودة في الملف لكنها ليست أدوية: أجهزة ومستلزمات وعناية شخصية.
# وجود drug_class لا يجعل الصف دواءً؛ «PERSONAL CARE.ACCESSORIES» أجهزة نزع شعر.
_NON_DRUG_CLASS_MARKERS = (
    "personal care",
    "medical devices",
    "accessories",
    "baby care",
    "cosmetics",
    "surgical",
    "dressings",
    "orthopedic",
)

# كلمات تدل على منتج غير دوائي شائع في رفوف الصيدلية المصرية
_NON_DRUG_NAME_HINTS = (
    "sponge",
    "comb",
    "brush",
    "diffuser",
    "air path",
    "bottle",
    "nipple",
    "pacifier",
    "diaper",
    "wipes",
    "mask",
    "shampoo",
    "soap",
    "cream base",
    "cotton",
    "syringe needle",
    "gloves",
    "thermometer",
)

# لاحقات الشكل والتركيز داخل الاسم التجاري: «ADWIFLAM 75 MG 6 AMP»
_TRADE_SUFFIX_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:mg|mcg|gm|g|ml|iu|%)\b.*$", re.IGNORECASE)
_STRENGTH_RE = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>mg|mcg|gm|g|ml|iu|%)", re.IGNORECASE
)
_FORM_HINTS = (
    (r"\bamp(?:oule)?s?\b", "ampoule"),
    (r"\btabs?\b|\btablets?\b", "tablet"),
    (r"\bcaps?\b|\bcapsules?\b", "capsule"),
    (r"\bsyr\b|\bsyrup\b", "syrup"),
    (r"\bsusp\b|\bsuspension\b", "suspension"),
    (r"\bdrops?\b", "drops"),
    (r"\bcream\b", "cream"),
    (r"\bgel\b", "gel"),
    (r"\bsachets?\b", "sachet"),
    (r"\bsupp\b|\bsuppositor", "suppository"),
    (r"\bsup\b|\bspray\b", "spray"),
    (r"\bsol\b|\bsolution\b", "solution"),
    (r"\bemulgel\b", "emulgel"),
    (r"\blotion\b", "lotion"),
    (r"\bshampoo\b", "shampoo"),
    (r"\binj\b|\binjection\b", "injection"),
)
_FORM_COMPILED = tuple((re.compile(p, re.IGNORECASE), n) for p, n in _FORM_HINTS)


@dataclass
class InventoryItem:
    row_no: int
    internal_code: str
    trade_name_en: str
    trade_name_ar: str
    scientific_name_raw: str
    manufacturer: str
    drug_class: str
    route: str
    gtin: str
    price_egp: float | None
    item_kind: str
    exclusion_reason_ar: str = ""
    # وزن الطلب للترتيب فقط: كمية × سعر. لا يُخزَّن في كتالوج الأصناف.
    demand_signal: float = 0.0
    strength_values: list[tuple[float, str]] = field(default_factory=list)
    form_hint: str = ""

    @property
    def trade_name_base(self) -> str:
        """الاسم بلا تركيز ولا شكل ولا عدد عبوات: «ADWIFLAM 75 MG 6 AMP» ← «ADWIFLAM»."""
        name = self.trade_name_en or ""
        name = _TRADE_SUFFIX_RE.sub("", name)
        name = re.sub(r"\s+", " ", name).strip(" -/,")
        return name


def _s(value: object) -> str:
    return "" if value is None else str(value).strip()


def classify(
    trade_en: str, trade_ar: str, sci: str, drug_class: str, route: str, manufacturer: str
) -> tuple[str, str]:
    """يصنّف الصف: دواء، تجميل، ليس منتجًا، أو غير معروف غير دوائي.

    الدواء وحده يدخل المطابقة السريرية. التصنيف يعتمد على إشارات موجودة في
    الملف نفسه، ولا يستنتج شيئًا من اسم يشبه دواءً.
    """
    blob = " ".join((trade_en, trade_ar, drug_class, manufacturer)).lower()

    token = re.sub(r"[^a-z\u0600-\u06ff ]", "", trade_en.strip().lower()).strip()
    if token in _SYSTEM_TOKENS:
        return "non_product", "سطر نظام أو دفع، ليس صنفًا"

    if any(marker in blob for marker in _COSMETIC_MARKERS):
        return "cosmetic", "مستحضر تجميلي، خارج المطابقة السريرية"

    if drug_class and any(m in drug_class.lower() for m in _NON_DRUG_CLASS_MARKERS):
        return "unknown_non_drug", f"تصنيف غير دوائي في الملف: {drug_class}"

    if sci or drug_class or route:
        return "drug", ""

    lowered = trade_en.lower()
    if any(hint in lowered for hint in _NON_DRUG_NAME_HINTS):
        return "unknown_non_drug", "اسم يشير إلى منتج غير دوائي، بلا اسم علمي"

    return "unknown_non_drug", "بلا اسم علمي وبلا تصنيف أو طريق: لا يُطابق سريريًا"


_TOPICAL_FORM_RE = re.compile(
    r"\b(gel|cream|ointment|lotion|emulgel|shampoo|solution)\b", re.IGNORECASE
)


def extract_strength_and_form(trade_en: str) -> tuple[list[tuple[float, str]], str]:
    """التركيز والشكل من الاسم التجاري.

    قاعدة مهمة: في أشكال الموضعيات، «30 GM» بعد كلمة gel/cream هو حجم الأنبوبة
    لا تركيز. قراءته تركيزًا تنتج تعارضًا وهميًا مع المرجع. لذلك يُستبعد مقدار
    بالجرام/المللي إذا جاء بعد شكل موضعي، ويبقى مقدار النسبة المئوية إن وُجد.
    """
    text = trade_en or ""
    topical = bool(_TOPICAL_FORM_RE.search(text))
    strengths: list[tuple[float, str]] = []
    for m in _STRENGTH_RE.finditer(text):
        unit = m.group("unit").lower()
        if topical and unit in ("gm", "g", "ml"):
            continue
        strengths.append((float(m.group("value").replace(",", ".")), unit))
    if topical and not strengths:
        # لا نُفرغ الحقل تمامًا: المقدار الأول يبقى كما هو مع تنبيه المراجعة
        strengths = [
            (float(m.group("value").replace(",", ".")), m.group("unit").lower())
            for m in _STRENGTH_RE.finditer(text)
        ]
    form = ""
    for pattern, name in _FORM_COMPILED:
        if pattern.search(trade_en or ""):
            form = name
            break
    return strengths, form


def read_workbook(path: str) -> tuple[list[InventoryItem], dict[str, int]]:
    """يقرأ الورقة الأولى، ويعيد الأصناف وإحصاءات الملف الخام.

    أعمدة المخزون (batch_number, expiry_date, quantity, reorder_point,
    min_stock_level, max_stock_level, shelf_location) تُتجاهل بقرار.
    """
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if SHEET not in wb.sheetnames:
        raise SourceFormatChangedError(f"ورقة {SHEET} غير موجودة. الشكل تغيّر.")
    ws = wb[SHEET]
    rows = ws.iter_rows(values_only=True)
    header = [_s(h) for h in next(rows)]

    required = {
        "internal_code",
        "trade_name_en",
        "trade_name_ar",
        "scientific_name",
        "manufacturer",
        "drug_class",
        "route",
        "gtin",
        "price_egp",
        # يُقرأ في كل صفّ لوزن الطلب (كمية × سعر)، فغيابه KeyError من داخل الحلقة
        # لا SourceFormatChangedError. عمود يقرأه القارئ هو عمود مطلوب.
        "quantity",
    }
    missing = required - set(header)
    if missing:
        raise SourceFormatChangedError(f"أعمدة مفقودة: {sorted(missing)}")

    idx = {name: header.index(name) for name in header}
    items: list[InventoryItem] = []
    stats = {
        "raw_rows": 0,
        "with_scientific_name": 0,
        "real_gtin": 0,
        "placeholder_gtin": 0,
        "cosmetic_manufacturer": 0,
    }

    for row_no, raw in enumerate(rows, start=1):
        if raw is None or all(c is None or _s(c) == "" for c in raw):
            continue
        stats["raw_rows"] += 1
        trade_en = _s(raw[idx["trade_name_en"]])
        trade_ar = _s(raw[idx["trade_name_ar"]])
        sci = _s(raw[idx["scientific_name"]])
        manufacturer = _s(raw[idx["manufacturer"]])
        drug_class = _s(raw[idx["drug_class"]])
        route = _s(raw[idx["route"]])
        gtin_raw = _s(raw[idx["gtin"]])
        price_raw = raw[idx["price_egp"]]

        if sci:
            stats["with_scientific_name"] += 1
        if gtin_raw == "12345678":
            stats["placeholder_gtin"] += 1
            gtin = ""
        else:
            gtin = re.sub(r"\D", "", gtin_raw)
            if gtin:
                stats["real_gtin"] += 1
        if "تجميل" in manufacturer:
            stats["cosmetic_manufacturer"] += 1

        try:
            price = float(price_raw) if price_raw not in (None, "") else None
        except (TypeError, ValueError):
            price = None

        kind, reason = classify(trade_en, trade_ar, sci, drug_class, route, manufacturer)
        strengths, form = extract_strength_and_form(trade_en)
        try:
            qty = float(raw[idx["quantity"]] or 0)
        except (TypeError, ValueError):
            qty = 0.0
        demand_signal = (price or 0.0) * qty
        items.append(
            InventoryItem(
                row_no=row_no,
                internal_code=_s(raw[idx["internal_code"]]),
                trade_name_en=trade_en,
                trade_name_ar=trade_ar,
                scientific_name_raw=sci,
                manufacturer=manufacturer,
                drug_class=drug_class,
                route=route,
                gtin=gtin,
                price_egp=price,
                item_kind=kind,
                exclusion_reason_ar=reason,
                demand_signal=demand_signal,
                strength_values=strengths,
                form_hint=form,
            )
        )
    return items, stats


class SourceFormatChangedError(RuntimeError):
    """شكل الملف تغيّر بما يبطل القراءة."""
