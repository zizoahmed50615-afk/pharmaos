"""A price set below the recorded cost is refused, shown, and recorded — at the price end.

The below-cost rule already existed at the till: a cashier accepting a sale under cost is
refused or recorded in `below_cost_acknowledgements`. Nothing existed at the other end, so the
manager who sets the price that makes every sale of a pack a loss met no rule at all.

Two records, deliberately, because they are two different acts. `below_cost_ledger` is the one
reader across both: a report or screen about losses must not see half the story.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import Medication, MedicationPackaging, User
from pharmaos_api.services import catalog_price_service
from pharmaos_api.services.catalog_price_service import COST_ABOVE, COST_BELOW, COST_UNKNOWN
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    from sqlalchemy import select

    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def _pack(db_session: AsyncSession) -> uuid.UUID:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"T {uuid.uuid4().hex[:6]}", trade_name_ar="صنف")
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("0.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.commit()
    return box.id


async def _set_cost(db_session: AsyncSession, actor: User, pack: uuid.UUID) -> None:
    await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=pack,
        selling_price=Decimal("15.00"),
        purchase_price=Decimal("12.00"),
        price_source="manual",
    )


async def test_price_below_recorded_cost_is_refused_with_both_figures(
    db_session: AsyncSession, actor: User
) -> None:
    pack = await _pack(db_session)
    await _set_cost(db_session, actor, pack)

    with pytest.raises(ApiError) as raised:
        await catalog_price_service.record_price(
            db_session,
            actor=actor,
            packaging_id=pack,
            selling_price=Decimal("10.00"),
            price_source="manual",
        )
    assert raised.value.code == "E-CAT-019"
    assert "12.00" in raised.value.message and "10.00" in raised.value.message

    # Refused means nothing recorded: one version, and no loss row.
    versions = (
        await db_session.execute(
            text("SELECT count(*) FROM catalog_price_versions WHERE packaging_id = :p"),
            {"p": str(pack)},
        )
    ).scalar_one()
    assert versions == 1
    rows = (
        await db_session.execute(
            text("SELECT count(*) FROM price_below_cost_acknowledgements WHERE packaging_id = :p"),
            {"p": str(pack)},
        )
    ).scalar_one()
    assert rows == 0


async def test_acknowledged_below_cost_is_recorded_with_the_figures(
    db_session: AsyncSession, actor: User
) -> None:
    pack = await _pack(db_session)
    await _set_cost(db_session, actor, pack)

    version = await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=pack,
        selling_price=Decimal("10.00"),
        price_source="manual",
        acknowledge_below_cost=True,
    )
    assert version.cost_state == COST_BELOW

    row = (
        await db_session.execute(
            text(
                "SELECT selling_price, cost, difference, acknowledged_by "
                "FROM price_below_cost_acknowledgements WHERE packaging_id = :p"
            ),
            {"p": str(pack)},
        )
    ).one()
    assert row[0] == Decimal("10.00")
    assert row[1] == Decimal("12.00")
    assert row[2] == Decimal("-2.00")
    assert row[3] == actor.id


async def test_price_above_cost_is_silent(db_session: AsyncSession, actor: User) -> None:
    pack = await _pack(db_session)
    version = await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=pack,
        selling_price=Decimal("20.00"),
        purchase_price=Decimal("12.00"),
        price_source="manual",
    )
    assert version.cost_state == COST_ABOVE
    rows = (
        await db_session.execute(
            text("SELECT count(*) FROM price_below_cost_acknowledgements WHERE packaging_id = :p"),
            {"p": str(pack)},
        )
    ).scalar_one()
    assert rows == 0


async def test_unknown_cost_is_its_own_state(db_session: AsyncSession, actor: User) -> None:
    pack = await _pack(db_session)
    version = await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=pack,
        selling_price=Decimal("10.00"),
        price_source="manual",
    )
    assert version.cost_state == COST_UNKNOWN
    meta = (
        await db_session.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE action = 'catalog.price_recorded' "
                "AND entity_id = :p ORDER BY created_at DESC LIMIT 1"
            ),
            {"p": str(pack)},
        )
    ).scalar_one()
    assert meta["cost_state"] == COST_UNKNOWN


async def test_the_ledger_reads_both_ends_in_one_shape(
    db_session: AsyncSession, actor: User
) -> None:
    """The single reader: a price set at a loss and a sale accepted at a loss, one query.

    A report that read only one table would answer half the question, which is the failure
    the two-records decision exists to prevent.
    """
    pack = await _pack(db_session)
    await _set_cost(db_session, actor, pack)
    await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=pack,
        selling_price=Decimal("10.00"),
        price_source="manual",
        acknowledge_below_cost=True,
    )

    result = await db_session.execute(
        text("SELECT kind, selling_price, cost, loss_amount FROM below_cost_ledger")
    )
    kinds = [r[0] for r in result.all()]
    assert "price_set" in kinds
    # The view must also be able to answer the sale-side rows; the shape is what matters here.
    shape = await db_session.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'below_cost_ledger' ORDER BY ordinal_position"
        )
    )
    columns = shape.scalars().all()
    assert columns == [
        "kind",
        "branch_id",
        "medication_id",
        "packaging_id",
        "invoice_id",
        "invoice_item_id",
        "selling_price",
        "cost",
        "loss_amount",
        "source",
        "approved_kind",
        "actor_id",
        "occurred_at",
    ]


# --------------------------------------------------------------------------
# the listing: a number a person reads, with the rows behind it
# --------------------------------------------------------------------------


async def test_the_import_listing_counts_exactly_the_rows_it_returns(
    db_session: AsyncSession, actor: User
) -> None:
    pack = await _pack(db_session)
    await _set_cost(db_session, actor, pack)

    # Two rows a catalogue path accepted, one a person decided.
    for price in ("10.00", "11.00"):
        await catalog_price_service.record_price(
            db_session,
            actor=actor,
            packaging_id=pack,
            selling_price=Decimal(price),
            price_source="pipeline",
            approved_kind="pipeline",
            acknowledge_below_cost=True,
        )
    await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=pack,
        selling_price=Decimal("9.00"),
        price_source="manual",
        acknowledge_below_cost=True,
    )

    imported = await catalog_price_service.list_price_below_cost(db_session, approved_kind="import")
    assert imported["total"] == 2
    assert len(imported["rows"]) == 2, "the count and the page must not disagree"
    assert {r["approved_kind"] for r in imported["rows"]} == {"import"}

    decided = await catalog_price_service.list_price_below_cost(db_session, approved_kind="user")
    assert decided["total"] == 1
    assert len(decided["rows"]) == 1


async def test_an_import_that_accepted_no_losses_reads_zero_not_an_error(
    db_session: AsyncSession, actor: User
) -> None:
    await _pack(db_session)
    empty = await catalog_price_service.list_price_below_cost(db_session, approved_kind="import")
    assert empty["total"] == 0
    assert empty["rows"] == []


async def test_a_price_dated_in_the_future_is_refused_rather_than_applied_now(
    db_session: AsyncSession, actor: User
) -> None:
    """A FUTURE DATE SILENTLY CHANGED THE PRICE TODAY.

    current_price reads the row whose superseded_at is NULL and never looks at effective_date, and
    record_price supersedes today's open row on every write - so a price dated next month became the
    price the counter charged now. Measured 28 Dec 2026: record_price accepted it and the open
    version carried the future date. Refused now, with the two facts the operator needs: it was
    recorded as of today, and scheduling is not supported.
    """
    packaging_id = await _pack(db_session)
    with pytest.raises(ApiError) as exc:
        await catalog_price_service.record_price(
            db_session,
            actor=actor,
            packaging_id=packaging_id,
            selling_price=Decimal("9.00"),
            effective_date=pharmacy_today() + timedelta(days=1),
        )
    assert exc.value.code == "E-PRC-002"
    assert exc.value.http_status == 422

    # THE POSITIVE CONTROL IN THE SAME TEST: today's date still records, so the guard refuses a
    # schedule and not the endpoint.
    version = await catalog_price_service.record_price(
        db_session,
        actor=actor,
        packaging_id=packaging_id,
        selling_price=Decimal("9.00"),
        effective_date=pharmacy_today(),
    )
    assert version.effective_date == pharmacy_today()
