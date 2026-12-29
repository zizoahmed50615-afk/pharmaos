"""تطبيع الحقول: الاسم، التركيز، الشكل، العبوة.

القواعد من خطة المصادر المجانية §3.2، ومبدأ التصميم: النص الأصلي يبقى للعرض،
والقيمة المطبَّعة تُستخدم للمطابقة فقط.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# الاسم العربي
# ---------------------------------------------------------------------------

_TASHKEEL = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
_TATWEEL = "\u0640"
_PUNCT = re.compile(r"[^\w\s\u0600-\u06ff]+", re.UNICODE)


# : THE SQL FUNCTION IS THE DEFINITION, AND THIS IS ITS MIRROR
# (20260711000300_catalog_schema.sql:26-34).
#:
# : It was a SECOND SET OF RULES: it folded ؤ to و and ئ to ي, lowercased, stripped punctuation and
# NFKC'd, while
#: the SQL function does none of those - its whole body is "strip tashkeel, strip tatweel, translate
# : 'أإآٱىة' to 'اااايه'". So the Python copy and the database's copy disagreed on waw/yeh hamza, on
# digits, on
# : case and on punctuation, and the only test of this one asserted the two rules both copies share
# - a green
# : test measuring a mirror while the product's function behaved differently. Measured 2026-12-26 on
# a3441b67.
#:
# : This function now reproduces the SQL exactly, character for character, and its test asserts the
# boundaries : that used to differ rather than only the ones that agreed. It has no caller on any
# key path: the catalogue's : keys and indexes are the SQL function's, and the search fold is
# arabic_search_fold(). It exists for a Python : caller that must reproduce the key the database
# stores, and it is only worth having while it is identical.
_TASHKEEL_SQL = re.compile("[\u064b-\u0652\u0670]")
_TATWEEL_SQL = "\u0640"
_TRANSLATE_SQL = str.maketrans(
    {
        "\u0623": "\u0627",  # أ
        "\u0625": "\u0627",  # إ
        "\u0622": "\u0627",  # آ
        "\u0671": "\u0627",  # ٱ
        "\u0649": "\u064a",  # ى
        "\u0629": "\u0647",  # ة
    }
)


def normalize_arabic(text: str) -> str:
    """The SQL function normalize_arabic(), reproduced exactly.

    ت strip tashkeel (U+064B-U+0652 and U+0670), strip tatweel, then map أ إ آ ٱ -> ا and ى -> ي and
    ة -> ه.
    Nothing else: no case folding, no punctuation, no NFKC, and NOT waw/yeh hamza - the SQL does not
    fold them,
    which is why a catalogue search typed without the hamza used to miss. The search fold that does
    fold them is
    arabic_search_fold().
    """
    if not text:
        return ""
    s = _TASHKEEL_SQL.sub("", text)
    s = s.replace(_TATWEEL_SQL, "")
    return s.translate(_TRANSLATE_SQL)


def normalize_latin(text: str) -> str:
    """تطبيع الاسم اللاتيني: توحيد المسافات والشرطات وحالة الأحرف."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2019", "'")
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


# ---------------------------------------------------------------------------
# التركيز
# ---------------------------------------------------------------------------

_UNIT_FACTOR_TO_MG = {
    "mg": (1.0, "mg"),
    "mcg": (0.001, "mg"),
    "ug": (0.001, "mg"),
    "µg": (0.001, "mg"),
    "gm": (1000.0, "mg"),
    "g": (1000.0, "mg"),
    "ml": (1.0, "ml"),
    "iu": (1.0, "iu"),
    "%": (1.0, "%"),
    "mg/ml": (1.0, "mg/ml"),
}

_STRENGTH_RE = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>mg/ml|mg|mcg|µg|ug|gm|g|ml|iu|%)",
    re.IGNORECASE,
)

_STRENGTH_IN_TRADE_NAME = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>mg|mcg|gm|g|ml|iu)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Strength:
    value: float  # بعد التحويل للوحدة الأساسية
    unit: str  # 'mg' | 'ml' | 'iu' | '%'
    raw_value: float  # كما كُتب
    raw_unit: str  # كما كُتب
    raw: str  # المقطع الأصلي

    @property
    def canonical(self) -> str:
        v = self.value
        text = f"{v:g}"
        return f"{text}{self.unit}"


def parse_strengths(text: str) -> list[Strength]:
    """يستخرج كل مقادير التركيز من نص حر، مرتّبة كما وردت.

    «460 mg / 400 mg / 4.3 ml» تعطي ثلاثة مقادير، لا واحدًا. الخطة §3.2 تمنع
    دمج التركيب في حقل واحد.
    """
    if not text:
        return []
    out: list[Strength] = []
    for m in _STRENGTH_RE.finditer(text):
        raw_value = float(m.group("value").replace(",", "."))
        raw_unit = m.group("unit").lower()
        factor, unit = _UNIT_FACTOR_TO_MG[raw_unit]
        out.append(
            Strength(
                value=round(raw_value * factor, 6),
                unit=unit,
                raw_value=raw_value,
                raw_unit=raw_unit,
                raw=m.group(0).strip(),
            )
        )
    return out


def strength_from_trade_name(trade_name: str) -> list[Strength]:
    """التركيز المطبوع داخل الاسم التجاري («Nerhafluks 20 mg»).

    يُستخدم فقط عندما يكون عمود التركيز فاضيًا، ويُعلَّم الصف بأن التركيز
    مستخرج من الاسم لا من العمود المخصص.
    """
    if not trade_name:
        return []
    return parse_strengths(_STRENGTH_IN_TRADE_NAME.sub(lambda m: m.group(0), trade_name))


def canonical_strength(strengths: list[Strength]) -> str:
    """مفتاح مطابقة واحد: المقادير مرتبة كما وردت، بلا مسافات."""
    if not strengths:
        return ""
    return "+".join(s.canonical for s in strengths)


# ---------------------------------------------------------------------------
# الشكل الدوائي
# ---------------------------------------------------------------------------

# الترتيب مهم: أول نمط يطابق هو الذي يحكم. الأشكال المتأخرة هي الأعم.
_FORM_RULES: tuple[tuple[str, str], ...] = (
    (r"oro[\s-]*dispersible\s+film", "orodispersible_film"),
    (r"film[\s-]*coated\s+tablet", "film_coated_tablet"),
    (r"enteric[\s-]*coated\s+tablet", "enteric_coated_tablet"),
    (r"gastro[\s-]*resistant\s+tablet", "gastro_resistant_tablet"),
    (r"delayed[\s-]*release\s+tablet", "delayed_release_tablet"),
    (r"prolonged[\s-]*release\s+tablet", "prolonged_release_tablet"),
    (r"sustained[\s-]*release\s+tablet", "prolonged_release_tablet"),
    (r"effervescent\s+tablet", "effervescent_tablet"),
    (r"chewable\s+tablet", "chewable_tablet"),
    (r"sublingual\s+tablet", "sublingual_tablet"),
    (r"tablet", "tablet"),
    (r"hard\s+gelatin\s+capsule", "hard_capsule"),
    (r"soft\s+gelatin\s+capsule", "soft_capsule"),
    (r"capsule", "capsule"),
    (r"delayed[\s-]*release\s+granule", "delayed_release_granules"),
    (r"effervescent\s+granule", "effervescent_granules"),
    (r"granule", "granules"),
    (r"oral\s+suspension", "oral_suspension"),
    (r"suspension", "suspension"),
    (r"oral\s+solution", "oral_solution"),
    (r"solution", "solution"),
    (r"syrup", "syrup"),
    (r"drop", "drops"),
    (r"sachet", "sachet"),
    (r"cream", "cream"),
    (r"ointment", "ointment"),
    (r"gel", "gel"),
    (r"suppositor", "suppository"),
    (r"spray", "spray"),
    (r"inhaler|inhalation", "inhaler"),
    (r"pessar", "pessary"),
)

_FORM_COMPILED = tuple((re.compile(p, re.IGNORECASE), name) for p, name in _FORM_RULES)


def canonical_form(text: str) -> str:
    """شكل دوائي قانوني واحد، أو 'other' إن لم يُعرف.

    الشكل جزء من هوية المنتج (§3.2: XR/SR/MR أشكال منفصلة، لا نفس المنتج).
    """
    if not text:
        return "other"
    flat = re.sub(r"[\s\u00a0]+", " ", text).strip()
    for pattern, name in _FORM_COMPILED:
        if pattern.search(flat):
            return name
    return "other"


# ---------------------------------------------------------------------------
# العبوة
# ---------------------------------------------------------------------------

_PACK_MULTI = re.compile(
    r"(?P<outer>\d+)\s*\(?[^0-9]{0,30}?\)?\s*(?:strips?|blisters?|sachets?|bottles?)"
    r"[^0-9]{0,40}?(?:each|of)\s*(?P<inner>\d+)",
    re.IGNORECASE,
)
_PACK_SIMPLE = re.compile(r"(?P<outer>\d+)\s*(?:strips?|blisters?|sachets?)", re.IGNORECASE)


@dataclass(frozen=True)
class Pack:
    units_total: int | None
    raw: str


def parse_pack(text: str) -> Pack:
    """«Carton box containing 2 (Al / Al) strips, each of 7 tablets» ← 14 وحدة."""
    if not text:
        return Pack(None, "")
    m = _PACK_MULTI.search(text)
    if m:
        total = int(m.group("outer")) * int(m.group("inner"))
        return Pack(total, text)
    m = _PACK_SIMPLE.search(text)
    if m:
        return Pack(int(m.group("outer")), text)
    return Pack(None, text)
