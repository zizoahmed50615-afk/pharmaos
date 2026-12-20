"""محلّل «قائمة الأدوية غير الوصفية» الصادرة عن هيئة الدواء المصرية.

المصدر جدول من ستة أعمدة يتكرر رأسُه على كل صفحة:

    Trade Name | Active | Dosage form | Strength | Approved Indication | Approved Package

قرارات التحليل، ولماذا:

* **الأعمدة تُحدَّد بإحداثيات x، لا بترتيب الخلايا.** استخراج pdfplumber التلقائي
  ينتج 6 أو 8 أو 10 أو 14 عمودًا على صفحات مختلفة لنفس الجدول، فربط الخلية
  بترتيبها يعطي بيانات في الأعمدة الخطأ بصمت. الحدود أدناه مقيسة من رأس الجدول،
  وأي انزياح عنها أكثر من `X_TOLERANCE` يُوقف التحليل.
* **الصفوف تُبنى من نطاقات الاسم التجاري.** كل خلية اسم تجاري تفتح نطاقًا رأسيًا
  يمتد إلى بداية الخلية التالية، وكل خلية أخرى تُنسب إلى النطاق الذي تتقاطع معه
  أكثر. هذا يحل مشكلة الخلية الواحدة التي تمتد على عدة أسطر بجانب خلية قصيرة.
* **النص العربي لا يُستخرج آليًا.** استخراج العربي من هذا الملف يخرج بترتيب
  معكوس (visual order) ومشوّش، وخطة المصادر §4.2 تمنع الاعتماد على نص عربي
  مستخرج. الحقول العربية هنا تُترك للنص الأصلي كما هو، ولا تُستخدم في المطابقة.
* **أي تغيّر في الشكل يرفع `SourceFormatChangedError`**، لا صفوفًا ناقصة بصمت.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TypedDict

import pdfplumber
from pdfplumber.table import Table

PARSER_NAME = "eda_otc_list"
PARSER_VERSION = "otc-1.0.0"

COLUMNS: tuple[str, ...] = (
    "trade_name",
    "active",
    "dosage_form",
    "strength",
    "indication",
    "package",
)

# حدود الأعمدة (x0 بالبنط) كما تُقرأ من رأس الجدول في هذا الإصدار من الملف.
HEADER_X0: tuple[float, ...] = (72.3, 167.5, 288.1, 358.7, 416.8, 583.0)
X_TOLERANCE = 4.0

# أقل عرض لجدول يُعتبر جدول محتوى. الكتل الأضيق نص رأسي أو تذييل.
MIN_TABLE_WIDTH = 300.0

_HEADER_LABELS = {
    "trade name": "trade_name",
    "active": "active",
    "dosage form": "dosage_form",
    "strength": "strength",
    "approved indication": "indication",
    "approved package": "package",
}

_FOOTER_RE = re.compile(
    r"(non-?prescription\s+medication\s+list|edrex\s*:|version\s*/\s*year|" r"^\s*\d+\s*$)",
    re.IGNORECASE,
)


class SourceFormatChangedError(RuntimeError):
    """شكل المصدر تغيّر بما يكفي لإبطال التحليل. يُوقف البناء، لا يُسكت."""


class _Band(TypedDict):
    """A row band on one page: where it starts, where it ends, and its row."""

    top: float
    bottom: float
    row: RawRow


@dataclass
class RawRow:
    """صف خام كما ورد من الوثيقة، بلا أي تفسير."""

    page: int
    row_no: int
    cells: dict[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return " | ".join(self.cells.get(c, "") for c in COLUMNS)

    @property
    def row_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass
class ParseReport:
    pages: int
    rows: list[RawRow]
    header_pages: list[int]
    orphan_cells: int
    dropped_footer_cells: int

    @property
    def row_count(self) -> int:
        return len(self.rows)


def _column_for(x0: float) -> int:
    """رقم العمود من إحداثي البداية، بالنطاق لا بأقرب حد.

    الخلايا المقسومة داخل العمود نفسه (مثل 422.2 داخل عمود الاستخدام الذي
    يبدأ عند 416.8) تنتمي لعمودها، لا لحدّ أقرب. لذلك نأخذ أكبر حدّ يسبق
    الإحداثي، بسماحية بكسل واحد لتقريب الفاصلة العشرية.
    """
    if x0 < HEADER_X0[0] - 1.0:
        raise SourceFormatChangedError(
            f"خلية عند x={x0:.1f} يسار أول عمود ({HEADER_X0[0]}). الشكل تغيّر."
        )
    col = 0
    for i, boundary in enumerate(HEADER_X0):
        if x0 >= boundary - 1.0:
            col = i
    return col


def _header_matches(tables: Iterable[Table]) -> bool:
    for tbl in tables:
        for row in tbl.rows:
            labels = set()
            for cell in row.cells:
                if not cell:
                    continue
                labels.add(cell)
            # لا نص هنا؛ الفحص الحقيقي في parse_page عبر extract
    return False


def parse_pdf(path: str) -> ParseReport:
    rows: list[RawRow] = []
    header_pages: list[int] = []
    orphan_cells = 0
    dropped_footer = 0
    current: RawRow | None = None
    row_no = 0

    with pdfplumber.open(path) as pdf:
        total_pages = len(pdf.pages)
        for page_index, page in enumerate(pdf.pages, start=1):
            tables = [t for t in page.find_tables() if (t.bbox[2] - t.bbox[0]) >= MIN_TABLE_WIDTH]
            if not tables:
                raise SourceFormatChangedError(f"صفحة {page_index}: لا جدول محتوى. الشكل تغيّر.")

            cells: list[tuple[int, float, float, float, str]] = []
            page_has_header = False

            for tbl in tables:
                matrix = tbl.extract()
                for r_index, row in enumerate(tbl.rows):
                    if r_index >= len(matrix):
                        break
                    for c_index, bbox in enumerate(row.cells):
                        if not bbox:
                            continue
                        text = (matrix[r_index][c_index] or "").strip()
                        if not text:
                            continue
                        text = re.sub(r"\s+", " ", text)
                        label = text.lower().strip(" :")
                        if label in _HEADER_LABELS:
                            page_has_header = True
                            expected = _HEADER_LABELS[label]
                            expected_x = HEADER_X0[COLUMNS.index(expected)]
                            if abs(bbox[0] - expected_x) > 1.5:
                                raise SourceFormatChangedError(
                                    f"صفحة {page_index}: رأس العمود «{text}» عند "
                                    f"x={bbox[0]:.1f} بدل {expected_x}. الشكل تغيّر."
                                )
                            continue
                        if _FOOTER_RE.search(text):
                            dropped_footer += 1
                            continue
                        cells.append((_column_for(bbox[0]), bbox[0], bbox[1], bbox[3], text))

            if page_has_header:
                header_pages.append(page_index)
            elif page_index == 1:
                raise SourceFormatChangedError("الصفحة الأولى بلا رأس جدول معروف. الشكل تغيّر.")

            if not cells:
                raise SourceFormatChangedError(
                    f"صفحة {page_index}: جدول بلا خلايا نصية. الشكل تغيّر."
                )

            trade_cells = sorted((c for c in cells if c[0] == 0), key=lambda c: c[2])
            if not trade_cells:
                # صفحة استمرار: كل خلاياها تُلحق بآخر صف
                if current is None:
                    raise SourceFormatChangedError(
                        f"صفحة {page_index}: لا اسم تجاري ولا صف سابق يُلحق به."
                    )
                for col, _x0, _top, _bottom, text in cells:
                    key = COLUMNS[col]
                    current.cells[key] = (current.cells.get(key, "") + " " + text).strip()
                continue

            # نطاقات الصفوف على هذه الصفحة
            bands: list[_Band] = []
            for i, (_col, _x0, top, _bottom, text) in enumerate(trade_cells):
                nxt = trade_cells[i + 1][2] if i + 1 < len(trade_cells) else float("inf")
                row_no += 1
                band: _Band = {
                    "top": top,
                    "bottom": nxt,
                    "row": RawRow(page=page_index, row_no=row_no, cells={}),
                }
                band["row"].cells["trade_name"] = text
                bands.append(band)
                rows.append(band["row"])

            # الخلايا التي تعلو أول اسم تجاري في صفحة غير أولى = ذيل صف سابق
            first_top = trade_cells[0][2]
            for col, _x0, top, _bottom, text in cells:
                if top < first_top - 1:
                    if current is not None:
                        key = COLUMNS[col]
                        current.cells[key] = (current.cells.get(key, "") + " " + text).strip()
                    else:
                        orphan_cells += 1

            # باقي الخلايا تُنسب إلى النطاق الأكثر تقاطعًا
            for col, _x0, top, bottom, text in cells:
                if top < first_top - 1:
                    continue
                best_band: _Band | None = None
                best_overlap = 0.0
                for band in bands:
                    overlap = min(bottom, band["bottom"]) - max(top, band["top"])
                    if overlap > best_overlap:
                        best_overlap, best_band = overlap, band
                if best_band is None:
                    orphan_cells += 1
                    continue
                key = COLUMNS[col]
                if key == "trade_name":
                    continue
                existing = best_band["row"].cells.get(key, "")
                best_band["row"].cells[key] = (existing + " " + text).strip() if existing else text

            current = rows[-1]

    if not rows:
        raise SourceFormatChangedError("لم يُقرأ أي صف من الوثيقة.")
    # رأس الجدول يُطبع مرة واحدة أعلى الوثيقة، والصفحات التالية استمرار له.
    if 1 not in header_pages:
        raise SourceFormatChangedError(
            f"رأس الجدول غير موجود في الصفحة الأولى (ظهر في: {header_pages}). الشكل تغيّر."
        )

    for parsed_row in rows:
        for column in COLUMNS:
            parsed_row.cells.setdefault(column, "")

    return ParseReport(
        pages=total_pages,
        rows=rows,
        header_pages=header_pages,
        orphan_cells=orphan_cells,
        dropped_footer_cells=dropped_footer,
    )
