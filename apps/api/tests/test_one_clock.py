"""One clock: a document's day is recorded at issue, and nothing recomputes it.

Adversary 3 reproduced the defect with a real device timezone change under an open
shift: the invoice was numbered INV-20261220-0001 while its created_at said
2026-12-21, and the Z for the 20th reported nothing. This test is the proof that the
fix holds, and it deliberately does NOT use a clock shim: a shim moves Python's clock
and not the database's, so it could pass for the wrong reason. Here both clocks are
real, the device timezone setting is what moves, and the connection's TimeZone is
then pushed somewhere else entirely to prove it cannot move the answer.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from pharmaos_api.config import get_settings
from pharmaos_api.models import Branch, User
from pharmaos_api.services import cashier_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from tests.drawer_support import open_drawer
from tests.test_ddi_flow import _seed_user
from tests.test_pos_api import _make_pos_med, _stock_tablets


def _engine():
    url = os.environ["DATABASE_URL"]
    return create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://", 1))


def _a_zone_on_another_day(reference: str, candidates: list[str]) -> str:
    """A zone whose local date differs from `reference`'s right now.

    The test needs the setting change to move the day. Naming a fixed second zone made
    that depend on the hour the suite ran: Africa/Cairo and Pacific/Midway are 13 hours
    apart, so from 13:00 to 23:59 Cairo they are on the same date and this test failed on
    the clock instead of on the product (chunk 18, 2026-12-21 22:40). Midway is 13 hours
    behind Cairo and Kiritimati 12 ahead, so between them one is always on another date.
    """
    now = dt.datetime.now(dt.UTC)
    today = now.astimezone(ZoneInfo(reference)).date()
    for name in candidates:
        if now.astimezone(ZoneInfo(name)).date() != today:
            return name
    raise AssertionError(f"none of {candidates} is on another date than {reference}")


async def test_a_timezone_change_under_an_open_shift_cannot_split_the_day(
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    eng = _engine()
    maker = async_sessionmaker(eng, expire_on_commit=False)
    try:
        async with maker() as session:
            branch = Branch(
                name=f"one clock {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
            )
            session.add(branch)
            await session.commit()
            user, _pw = await _seed_user(session, "super_admin", branch.id)
            await open_drawer(session, user, branch.id)
            ids = await _make_pos_med(session)
            await _stock_tablets(session, branch.id, ids["med_id"], 20)
            await session.commit()
            branch_id, user_id = branch.id, user.id

        async def sell() -> tuple[str, dt.date]:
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
                return invoice.invoice_number, invoice.business_day

        # The device's timezone as it ships, then a change that lands the device a day
        # behind - the same shape as a machine whose clock steps back.
        monkeypatch.setattr(get_settings(), "device_timezone", "Africa/Cairo")
        first_number, first_day = await sell()
        # A change that lands the device on another day, whichever side of midnight the
        # suite happens to run - the same shape as a machine whose clock steps.
        monkeypatch.setattr(
            get_settings(),
            "device_timezone",
            _a_zone_on_another_day("Africa/Cairo", ["Pacific/Midway", "Pacific/Kiritimati"]),
        )
        second_number, second_day = await sell()

        # The day follows the device timezone in force at issue - that is the design,
        # and it is why the recorded value matters. What must never differ is the
        # number's day and the recorded day: the defect was INV-20261220-0001 on an
        # invoice whose report day was the 21st.
        assert first_number.split("-")[1] == first_day.strftime("%Y%m%d"), first_number
        assert second_number.split("-")[1] == second_day.strftime("%Y%m%d"), second_number
        assert (
            second_day != first_day
        ), "this test is only meaningful if the setting change moved the day"

        # The Z counts them on the recorded day - and the connection's TimeZone is
        # pushed to a third zone to prove it is not an input to that answer.
        async with maker() as session:
            await session.execute(text("SET TIME ZONE 'Pacific/Kiritimati'"))
            first_report = await cashier_service.day_report(
                session, branch_id=branch_id, day=first_day
            )
            second_report = await cashier_service.day_report(
                session, branch_id=branch_id, day=second_day
            )
        assert first_report["invoice_count"] == 1, first_report
        assert second_report["invoice_count"] == 1, second_report
    finally:
        await eng.dispose()
