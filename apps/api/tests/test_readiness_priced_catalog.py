"""2.9: a shelf of zero-priced items rings up at zero.

`catalog` asks whether the pharmacy has items and `stock` asks whether any of them is on a shelf.
Neither asked whether the level the till would add to a line carries a price above zero - and an
imported catalogue routinely arrives without the pharmacy's own retail prices, because a supplier
file carries packs and names, not what this pharmacy charges. The panel would call that install
ready while every sale at its counter took the stock and the margin and looked normal on every
report.

RED BEFORE GREEN: on the tree before this change there is no `priced_catalog` check and no
`inventory_service.pricing_summary`, so these tests fail with AttributeError.

The database is shared, so every count is asserted as a DELTA against a reading taken first.
"""

import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Medication, MedicationPackaging
from pharmaos_api.services import first_run_readiness, inventory_service


def _check(report: dict, key: str) -> dict:
    return next(c for c in report["checks"] if c["key"] == key)


async def _make_level(db_session: AsyncSession, price: str) -> tuple[uuid.UUID, uuid.UUID]:
    """One sellable level on an active medicine - the shape an import leaves behind."""
    med = Medication(trade_name=f"P {uuid.uuid4().hex[:6]}", trade_name_ar="صنف بلا سعر")
    db_session.add(med)
    await db_session.flush()
    pack = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=(
            await db_session.execute(
                text(
                    "INSERT INTO units (name_ar) VALUES ('علبة') "
                    "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                )
            )
        ).scalar_one(),
        name_ar="علبة",
        selling_price=Decimal(price),
        is_default_sale=True,
    )
    db_session.add(pack)
    await db_session.commit()
    return med.id, pack.id


async def _drop(db_session: AsyncSession, med_id: uuid.UUID, pack_id: uuid.UUID) -> None:
    await db_session.execute(
        text("DELETE FROM medication_packaging WHERE id = :id"), {"id": pack_id}
    )
    await db_session.execute(text("DELETE FROM medications WHERE id = :id"), {"id": med_id})
    await db_session.commit()


async def test_a_level_priced_at_zero_is_counted_as_unpriced(db_session: AsyncSession) -> None:
    before = await inventory_service.pricing_summary(db_session)
    med_id, pack_id = await _make_level(db_session, "0.00")
    try:
        after = await inventory_service.pricing_summary(db_session)
        assert after["unpriced_packaging"] == before["unpriced_packaging"] + 1
        assert after["sellable_packaging"] == before["sellable_packaging"] + 1
        assert after["priced_packaging"] == before["priced_packaging"]
    finally:
        await _drop(db_session, med_id, pack_id)


async def test_setting_the_price_moves_the_item_out_of_the_unpriced_count(
    db_session: AsyncSession,
) -> None:
    before = await inventory_service.pricing_summary(db_session)
    med_id, pack_id = await _make_level(db_session, "0.00")
    try:
        with_zero = await inventory_service.pricing_summary(db_session)
        await db_session.execute(
            text("UPDATE medication_packaging SET selling_price = 12.50 WHERE id = :id"),
            {"id": pack_id},
        )
        await db_session.commit()
        with_price = await inventory_service.pricing_summary(db_session)

        assert with_zero["unpriced_packaging"] == before["unpriced_packaging"] + 1
        assert with_price["unpriced_packaging"] == before["unpriced_packaging"]
        assert with_price["priced_packaging"] == before["priced_packaging"] + 1
        # Nothing else moved: the same levels are on the shelf, one of them now has a price.
        assert with_price["sellable_packaging"] == with_zero["sellable_packaging"]
    finally:
        await _drop(db_session, med_id, pack_id)


async def test_the_panel_blocks_on_an_unpriced_level(db_session: AsyncSession) -> None:
    med_id, pack_id = await _make_level(db_session, "0.00")
    try:
        check = await first_run_readiness._price_check(db_session)
        assert check["key"] == "priced_catalog"
        assert check["blocking"] is True
        assert check["status"] == first_run_readiness.PENDING
        assert check["action"] == "set_prices"
        assert check["facts"]["unpriced_packaging"] >= 1
    finally:
        await _drop(db_session, med_id, pack_id)


async def test_the_check_is_in_the_walk(db_session: AsyncSession) -> None:
    report = await first_run_readiness.build(db_session)
    check = _check(report, "priced_catalog")
    assert check["blocking"] is True
    assert check["status"] in (first_run_readiness.VERIFIED, first_run_readiness.PENDING)
