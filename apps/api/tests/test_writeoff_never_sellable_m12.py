"""A written-off (damaged) unit never becomes sellable again.

The one path a held unit has back to the shelf is inventory_service.release_hold,
and it floors the releasable pool at held - damaged. This probe tries to walk a
damaged unit back out through that path, and through a status change, and asserts
that the sellable figure never grows.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Branch, Medication, User
from pharmaos_api.services import inventory_service
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def test_a_damaged_unit_cannot_be_released_back_to_the_shelf(
    db_session: AsyncSession, seeded_user: dict, branch: Branch
) -> None:
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    med = Medication(trade_name=f"دوا {uuid.uuid4().hex[:6]}", trade_name_ar=None)
    db_session.add(med)
    await db_session.flush()
    batch = await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=med.id,
        batch_number=f"DM-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("10"),
        purchase_price=Decimal("5.0000"),
    )

    # Three units came back from a customer and two of them are damaged: they are
    # held, and the damaged two are recorded as such.
    batch.held_quantity = Decimal("3")
    batch.damaged_quantity = Decimal("2")
    await db_session.commit()
    sellable_before = batch.quantity - batch.held_quantity

    with pytest.raises(ApiError) as refused:
        await inventory_service.release_hold(
            db_session,
            actor=actor,
            batch=batch,
            quantity=Decimal("3"),
            reason="العلبة سليمة",
        )
    assert "never become sellable" in str(refused.value), refused.value

    # One of the damaged units is thrown away; the sellable figure must not move.
    after_writeoff = await inventory_service.write_off_damaged(
        db_session,
        actor=actor,
        batch_id=batch.id,
        quantity=Decimal("1"),
        reason="العلبة اتفتحت",
    )
    assert Decimal(str(after_writeoff["sellable"])) == sellable_before, after_writeoff
    assert Decimal(str(after_writeoff["damaged_quantity"])) == Decimal("1.000")

    # And the floor moved with it: only one unit can be released now.
    with pytest.raises(ApiError) as second:
        await inventory_service.release_hold(
            db_session,
            actor=actor,
            batch=batch,
            quantity=Decimal("2"),
            reason="العلبة سليمة",
        )
    assert "1 unit(s)" in str(second.value) or "Only 1" in str(second.value), second.value
