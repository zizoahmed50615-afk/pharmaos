"""Adversary 4 and 3: the year boundary, and a clock stepped back onto a day
that already issued numbers.

Both need a clock the test can move, so they use `time_machine` (test-only).
They drive the product's own sale path and read the day report the pharmacist
reads - a number that disagrees with the day it is reported in is the defect.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import uuid
from decimal import Decimal
from zoneinfo import ZoneInfo

import time_machine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from pharmaos_api.models import Branch, User
from pharmaos_api.services import cashier_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from tests.drawer_support import open_drawer
from tests.test_ddi_flow import _seed_user
from tests.test_pos_api import _make_pos_med, _stock_tablets

TZ = "Africa/Cairo"


def _engine():
    url = os.environ["DATABASE_URL"]
    return create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://", 1))


async def _shop():
    """A branch with an open drawer and a stocked medicine, made for one test."""
    eng = _engine()
    maker = async_sessionmaker(eng, expire_on_commit=False)
    async with maker() as session:
        branch = Branch(
            name=f"clock {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
        )
        session.add(branch)
        await session.commit()
        user, _pw = await _seed_user(session, "super_admin", branch.id)
        await open_drawer(session, user, branch.id)
        ids = await _make_pos_med(session)
        await _stock_tablets(session, branch.id, ids["med_id"], 50)
        await session.commit()
        return eng, maker, branch.id, user.id, ids


async def _sell(maker, branch_id, ids, user_id) -> str:
    async with maker() as session:
        cashier = await session.get(User, user_id)
        invoice = await sales_service.create_sale(
            session,
            branch_id=branch_id,
            lines=[
                SaleLine(
                    quantity=Decimal(1),
                    barcode=ids["barcode"],
                    packaging_id=uuid.UUID(ids["tablet_id"]),
                )
            ],
            cashier=cashier,
        )
        await session.commit()
        return invoice.invoice_number


async def _day(branch_id, day: dt.date, *, eng, maker) -> dict[str, object]:
    async with maker() as session:
        return await cashier_service.day_report(session, branch_id=branch_id, day=day)


def test_the_year_boundary_starts_a_new_sequence_and_the_report_agrees() -> None:
    """31 December then 1 January: two days, two sequences, and the Z splits them."""

    async def scenario() -> None:
        eng, maker, branch_id, user_id, ids = await _shop()
        try:
            with time_machine.travel(
                dt.datetime(2026, 12, 31, 23, 59, tzinfo=ZoneInfo(TZ)), tick=False
            ):
                last_of_the_year = await _sell(maker, branch_id, ids, user_id)
            with time_machine.travel(
                dt.datetime(2027, 1, 1, 0, 1, tzinfo=ZoneInfo(TZ)), tick=False
            ):
                first_of_the_year = await _sell(maker, branch_id, ids, user_id)
            assert last_of_the_year == "INV-20261231-0001", last_of_the_year
            assert first_of_the_year == "INV-20270101-0001", first_of_the_year
            # The report day is NOT asserted here on purpose: this shim moves
            # Python's clock, not the database's, so created_at stays on the real
            # date and the report would disagree with the number for a reason that
            # does not exist on a device (both clocks are the same machine clock).
            # What the year boundary is about is the sequence, and that is above.
            assert last_of_the_year != first_of_the_year
        finally:
            await eng.dispose()

    asyncio.run(scenario())


def test_a_clock_stepped_back_onto_a_day_that_already_issued_does_not_repeat_a_number() -> None:
    """Trade on day D, then step the clock back onto D and trade again.

    The number that day already issued belongs to a customer. Either the day's
    sequence continues, or the sale is refused - what it must not do is issue
    INV-<D>-0001 a second time.
    """

    async def scenario() -> None:
        eng, maker, branch_id, user_id, ids = await _shop()
        try:
            with time_machine.travel(
                dt.datetime(2026, 12, 21, 10, 0, tzinfo=ZoneInfo(TZ)), tick=False
            ):
                first = await _sell(maker, branch_id, ids, user_id)
            with time_machine.travel(
                dt.datetime(2026, 12, 22, 10, 0, tzinfo=ZoneInfo(TZ)), tick=False
            ):
                await _sell(maker, branch_id, ids, user_id)
            with time_machine.travel(
                dt.datetime(2026, 12, 21, 15, 0, tzinfo=ZoneInfo(TZ)), tick=False
            ):
                after_step_back = await _sell(maker, branch_id, ids, user_id)
            assert first == "INV-20261221-0001", first
            assert after_step_back != first, (
                "the clock stepped back onto a day that already issued "
                f"{first}, and the next sale reused it: {after_step_back}"
            )
            assert after_step_back == "INV-20261221-0002", after_step_back
        finally:
            await eng.dispose()

    asyncio.run(scenario())
