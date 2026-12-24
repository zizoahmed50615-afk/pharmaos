"""The configured device timezone RESOLVES on a machine with no IANA database.

`timeutil.pharmacy_today()` falls back to the OS clock when `ZoneInfo(...)` raises, and
that fallback is right for a device whose clock is the pharmacy's local time. What must
never happen is the fallback running on a machine that HAS the database: the day, the
expiry sweep, the FEFO pick and the document-number prefix would then come from whatever
the host's clock says. `tzdata` is a runtime dependency for exactly this reason - Windows
ships no IANA database - and until now nothing proved the configured zone actually
resolved from it. Every existing test passes on Linux because Linux has the database,
which is why the fallback could have been firing on the device for weeks unnoticed.

The simulation: `zoneinfo.reset_tzpath` points the filesystem search at an EMPTY
directory, so the only remaining source is the `tzdata` package. That is the device's
situation, and it is asserted rather than assumed - the directory is listed and shown
empty, so a resolution cannot have come from the OS.
"""

import datetime as dt
import time
import zoneinfo

import pytest

from pharmaos_api import timeutil
from pharmaos_api.config import get_settings

# 2026-12-21 22:30 UTC is 00:30 on the 22nd in Cairo: the two clocks disagree about the
# day, which is the whole point. A fallback to the OS clock in UTC answers the 21st.
_MOMENT = dt.datetime(2026, 12, 21, 22, 30, tzinfo=dt.UTC)


@pytest.fixture
def no_system_tz_database(tmp_path, monkeypatch):
    empty = tmp_path / "no-system-tzdb"
    empty.mkdir()
    saved = zoneinfo.TZPATH
    zoneinfo.reset_tzpath(to=[str(empty)])
    try:
        import tzdata  # noqa: F401  the runtime dependency the frozen build carries
    except ModuleNotFoundError:
        pytest.fail(
            "tzdata is not installed: the runtime dependency declared for Windows is "
            "missing here, so no machine in this environment could resolve a zone"
        )
    # The control, stated: the filesystem source holds nothing, so anything that
    # resolves below resolved from the package.
    assert tuple(zoneinfo.TZPATH) == (str(empty),)
    assert list(empty.iterdir()) == [], "the simulated system database is not empty"
    yield empty
    zoneinfo.reset_tzpath(to=list(saved))


def test_the_configured_zone_resolves_with_no_system_database(no_system_tz_database) -> None:
    zone = zoneinfo.ZoneInfo(get_settings().device_timezone)
    assert zone.key == get_settings().device_timezone


def test_pharmacy_today_uses_the_configured_zone_and_does_not_fall_back(
    no_system_tz_database, monkeypatch
) -> None:
    fallbacks: list[tuple] = []
    monkeypatch.setattr(timeutil.logger, "warning", lambda *a, **k: fallbacks.append(a))

    day = timeutil.pharmacy_today(now=_MOMENT)

    assert day == dt.date(2026, 12, 22), "the configured zone decided the day, not the OS clock"
    assert fallbacks == [], "the OS-clock fallback ran although the configured zone is resolvable"


def test_the_same_question_answered_by_the_os_clock_would_be_a_different_day(
    no_system_tz_database, monkeypatch
) -> None:
    """What the test above would have seen if the fallback had run.

    A fallback resolves the instant in the host's zone. On this machine that is UTC, and
    the day it reports is the 21st, one day before the pharmacy's. Without this control
    the assertions above could not tell "the configured zone answered" from "a zone
    answered".
    """
    if not hasattr(time, "tzset"):
        pytest.skip(
            "time.tzset does not exist on this platform, so the host clock cannot be put "
            "in UTC and this control cannot show a different day"
        )
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()

    def _no_database(_key: str) -> zoneinfo.ZoneInfo:
        raise zoneinfo.ZoneInfoNotFoundError("no database")

    monkeypatch.setattr(timeutil, "ZoneInfo", _no_database)
    fallbacks: list[tuple] = []
    monkeypatch.setattr(timeutil.logger, "warning", lambda *a, **k: fallbacks.append(a))

    day = timeutil.pharmacy_today(now=_MOMENT)

    assert fallbacks != [], "the fallback must announce itself"
    assert day == dt.date(2026, 12, 21), (
        "the fallback answers with the host clock's day - here UTC, the day before the "
        "pharmacy's - which is what the tests above must not be seeing"
    )
