"""إنذار عدد الصفوف: نفس قاعدة الخطة §4.3.4.

لو عدد صفوف مصدر تغيّر أكثر من 10% في دفعة، الدفعة تتحجر لحد مراجعة بشرية،
والنسخة النشطة تبقى كما هي. الإنذار يحمي من أسوأ حالة: مصدر «نجح» ورجع نصف
صفوفه، فيصير الكتالوج ناقصًا بلا أن يلاحظ أحد.
"""

from __future__ import annotations

from dataclasses import dataclass

HOLD_THRESHOLD = 0.10


@dataclass(frozen=True)
class CountCheck:
    previous: int | None
    current: int
    delta_ratio: float | None
    held: bool
    reason_ar: str


def check_row_count(
    previous: int | None, current: int, threshold: float = HOLD_THRESHOLD
) -> CountCheck:
    """يقارن عدد الصفوف الجديد بالسابق. أول تشغيل لا يُحجر."""
    if previous is None:
        return CountCheck(previous, current, None, False, "أول تشغيل: لا عدد سابق للمقارنة")
    if previous == 0:
        return CountCheck(
            previous,
            current,
            None,
            current == 0,
            "العدد السابق صفر: لا نسبة تُحسب" if current else "المصدر رجع صفر صفوف",
        )
    delta = (current - previous) / previous
    if abs(delta) > threshold:
        return CountCheck(
            previous,
            current,
            round(delta, 4),
            True,
            f"عدد الصفوف تغيّر {delta:+.1%} (من {previous} إلى {current})، "
            f"والحد المسموح {threshold:.0%}. الدفعة محتجزة لمراجعة بشرية.",
        )
    return CountCheck(previous, current, round(delta, 4), False, "")
