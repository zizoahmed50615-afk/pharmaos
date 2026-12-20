"""One definition of a searchable medication, shared by the tests that need one.

The POS search answers one row per catalogue match and overlays the branch's stock, so a
test that counts what the route costs has to know exactly what is in the catalogue. Two
tests seeding their own medication would be two definitions of "searchable": the next
person to change the matching rules would fix the one they were looking at and leave the
other green, which is the shape the product code spent a night removing.

Lifted from tests/test_pos_api.py on 17 December 2026, where it was `_make_pos_med`, when
tests/test_route_query_budget.py needed the same row to measure against.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Medication, MedicationBarcode, MedicationPackaging


async def make_pos_med(
    db_session: AsyncSession,
    *,
    gtin: str | None = None,
    box_sellable: bool = True,
) -> dict[str, str]:
    """Med with box(90)/strip(30, default, barcode)/tablet(3.50) levels.
    Conversion: 1 box = 3 strips = 30 tablets; 1 strip = 10 tablets."""
    unit_ids: dict[str, uuid.UUID] = {}
    for name_ar in ("علبة", "شريط", "قرص"):
        unit_ids[name_ar] = (
            await db_session.execute(
                text(
                    "INSERT INTO units (name_ar) VALUES (:n) "
                    "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                ).bindparams(n=name_ar)
            )
        ).scalar_one()
    await db_session.commit()  # release upsert lock (cross-session FK checks)

    med = Medication(
        trade_name=f"PosMed {uuid.uuid4().hex[:6]}", trade_name_ar="دواء نقطة البيع", gtin=gtin
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_ids["علبة"],
        name_ar="علبة",
        qty_in_parent=None,
        selling_price=Decimal("90.00"),
        is_sellable=box_sellable,
    )
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_ids["شريط"],
        name_ar="شريط",
        qty_in_parent=Decimal(3),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    tablet = MedicationPackaging(
        medication_id=med.id,
        level=3,
        unit_id=unit_ids["قرص"],
        name_ar="قرص",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("3.50"),
    )
    db_session.add_all([box, strip, tablet])
    await db_session.flush()
    barcode = f"622{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    await db_session.commit()
    return {
        "med_id": str(med.id),
        "box_id": str(box.id),
        "strip_id": str(strip.id),
        "tablet_id": str(tablet.id),
        "barcode": barcode,
    }
