"""One pharmacy, one clock: the till, the day report and the phone must agree.

A Windows device does not ship the IANA timezone database, and the API does not
depend on `tzdata`, so `ZoneInfo("Africa/Cairo")` raises there. The two fallbacks
in the tree then disagree: `timeutil` falls back to the OS clock (which on a device
is the pharmacy's local time), while `mobile_read._tz` falls back to UTC. The till
and the phone then answer "which day is this sale on?" differently.

The case that makes it a money problem rather than a timezone curiosity is a sale
just after local midnight: 00:30 in Cairo is 22:30 UTC on the previous day. The
till's report files it under the new day; the mobile view's "today" window is built
from UTC, so the sale is not in it at all and the pharmacist's phone shows a day
that is missing a sale.

This test puts the device in exactly that state - no IANA database, clock on Cairo -
and asks all three surfaces the same question.
"""

import datetime as dt
import time
from zoneinfo import ZoneInfoNotFoundError

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import timeutil
from pharmaos_api.services import mobile_read

# 2026-12-22 00:30 in Cairo (UTC+2), which is still the 21st in UTC.
_SALE_AT = dt.datetime(2026, 12, 21, 22, 30, tzinfo=dt.UTC)


def _no_iana_database(*_args: object, **_kwargs: object) -> None:
    raise ZoneInfoNotFoundError("no IANA database on this Windows device")


@pytest.fixture
def windows_device_without_tzdata(monkeypatch: pytest.MonkeyPatch) -> None:
    """A frozen Windows build: no IANA database, and the clock set to Cairo."""
    if not hasattr(time, "tzset"):
        # NAMED, NOT GUARDED INTO A PASS. This device cannot be simulated here: TZ is applied to
        # the process clock by time.tzset(), which Windows does not have - measured on the runner
        # 24 Dec 2026 as "AttributeError: module 'time' has no attribute 'tzset'" in both tests.
        # Without it the environment variable changes nothing, so the test would run against the
        # host's zone and its assertion would be about a device nobody configured.
        pytest.skip(
            "time.tzset does not exist on this platform, so TZ cannot be applied to the process "
            "clock and the frozen-Windows device without an IANA database cannot be simulated"
        )
    monkeypatch.setenv("TZ", "Africa/Cairo")
    time.tzset()
    monkeypatch.setattr(timeutil, "ZoneInfo", _no_iana_database)
    monkeypatch.setattr(mobile_read, "ZoneInfo", _no_iana_database)
    yield
    monkeypatch.delenv("TZ", raising=False)
    time.tzset()


def test_the_till_and_the_phone_agree_on_a_sale_just_after_midnight(
    windows_device_without_tzdata: None,
) -> None:
    till_day = timeutil.pharmacy_today(_SALE_AT)
    assert till_day == dt.date(2026, 12, 22), "the till's day is the pharmacy's local day"

    start, end = mobile_read.day_bounds(till_day)
    assert start <= _SALE_AT < end, (
        f"the phone's window for {till_day} is {start}..{end} and does not contain "
        f"the sale at {_SALE_AT} - the till counts a sale the phone cannot see"
    )


async def test_the_day_report_puts_the_sale_on_the_same_day(
    windows_device_without_tzdata: None, db_session: AsyncSession
) -> None:
    """The database session carries the pharmacy zone; the report must agree with it."""
    day = (
        await db_session.execute(
            text("SELECT date_trunc('day', CAST(:t AS timestamptz))::date"), {"t": _SALE_AT}
        )
    ).scalar_one()
    assert day == dt.date(2026, 12, 22)
    assert day == timeutil.pharmacy_today(_SALE_AT)
