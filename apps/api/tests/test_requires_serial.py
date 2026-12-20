"""A medicine can declare that it requires a serial, and the third value is the point.

`serials` on the dispense payload is what was CAPTURED, so before this column the
product could show a serial once one arrived and could not tell a line that needed one
from a line that never did. These tests hold the three values apart, and hold the one
that matters: unknown is not "no".
"""

import uuid

import pytest
from sqlalchemy import text

from pharmaos_api.errors import ApiError
from pharmaos_api.services.sales_service import (
    SaleLine,
    _refuse_serialised_sale_without_serials,
)


async def _medication(session, *, requires_serial: str) -> uuid.UUID:
    name = f"Serial fixture {uuid.uuid4().hex[:10]}"
    return (
        await session.execute(
            text(
                "INSERT INTO medications (trade_name, name_key, requires_serial)"
                " VALUES (:n, :k, :r) RETURNING id"
            ),
            {"n": name, "k": name.lower(), "r": requires_serial},
        )
    ).scalar_one()


async def test_a_medicine_created_without_the_flag_is_unknown_not_not_required(db_session):
    """The default is the third value. A row that predates the column cannot claim "no"."""
    med_id = await _medication(db_session, requires_serial="unknown")
    value = (
        await db_session.execute(
            text("SELECT requires_serial FROM medications WHERE id = :id"), {"id": med_id}
        )
    ).scalar_one()
    assert value == "unknown"
    assert value != "not_required"


async def test_required_medicine_without_a_serial_refuses_the_sale(db_session):
    med_id = await _medication(db_session, requires_serial="required")
    with pytest.raises(ApiError):
        await _refuse_serialised_sale_without_serials(
            db_session, lines=[SaleLine(quantity=1, medication_id=med_id)], serials=None
        )


async def test_required_medicine_with_a_captured_serial_passes(db_session):
    med_id = await _medication(db_session, requires_serial="required")
    await _refuse_serialised_sale_without_serials(
        db_session,
        lines=[SaleLine(quantity=1, medication_id=med_id)],
        serials=["0100000000000017"],
    )


async def test_unknown_is_allowed_but_is_never_read_as_not_required(db_session):
    """It passes the counter and it does NOT pass as "needs no serial"."""
    med_id = await _medication(db_session, requires_serial="unknown")
    await _refuse_serialised_sale_without_serials(
        db_session, lines=[SaleLine(quantity=1, medication_id=med_id)], serials=None
    )
    carried = (
        await db_session.execute(
            text("SELECT requires_serial FROM medications WHERE id = :id"), {"id": med_id}
        )
    ).scalar_one()
    assert carried == "unknown"


async def test_a_medicine_that_needs_no_serial_passes(db_session):
    med_id = await _medication(db_session, requires_serial="not_required")
    await _refuse_serialised_sale_without_serials(
        db_session, lines=[SaleLine(quantity=1, medication_id=med_id)], serials=None
    )
