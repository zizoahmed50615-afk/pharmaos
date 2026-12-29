"""The pharmacy day is right at the hour that separates it from the host's day.

WHY THIS FILE EXISTS. On 25 Dec 2026 the API gate ran from 22:14 to 22:40 UTC and
came back with ten date-window failures that had nothing to do with the tree:
Cairo is UTC+2, so between 22:00 and 24:00 UTC the host's date is yesterday's
pharmacy day. The same commit's gate had gone green earlier that evening because
it ran before 22:00. A verdict that depends on the hour it ran is not a verdict.

So this test pins the two instants that separate the days - 22:30 UTC and 23:59
UTC on one calendar date - and asserts the pharmacy day in both, with the host
zone forced to UTC so the answer cannot come from the machine. It also asserts
the audit window's bounds resolve to the pharmacy's midnight, because a window
that resolves in the host's zone is the same defect one layer down: it would show
a pharmacist a day of activity that is not the day they asked for.

The host zone is set with TZ and tzset rather than by patching the product,
because the point is that the product must be right whatever the host thinks the
date is.
"""

import datetime as dt
import os
import time

import pytest
from sqlalchemy import text

from pharmaos_api.services import audit_query_service
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture()
def host_in_utc():
    """Run the body with the host zone set to UTC, and put it back afterwards."""
    before = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()


@pytest.mark.parametrize(
    ("utc_instant", "expected"),
    [
        # 21:59 UTC is 23:59 in Cairo: still the same calendar day there.
        (dt.datetime(2026, 12, 25, 21, 59, tzinfo=dt.UTC), dt.date(2026, 12, 25)),
        # 22:00 UTC is midnight in Cairo: the pharmacy has turned the page, the host has not.
        (dt.datetime(2026, 12, 25, 22, 0, tzinfo=dt.UTC), dt.date(2026, 12, 26)),
        (dt.datetime(2026, 12, 25, 22, 30, tzinfo=dt.UTC), dt.date(2026, 12, 26)),
        (dt.datetime(2026, 12, 25, 23, 59, tzinfo=dt.UTC), dt.date(2026, 12, 26)),
    ],
)
def test_the_pharmacy_day_turns_over_at_cairo_midnight_not_the_hosts(
    host_in_utc, utc_instant: dt.datetime, expected: dt.date
) -> None:
    assert pharmacy_today(utc_instant) == expected


async def test_the_audit_window_resolves_to_cairo_midnight_under_a_utc_host(
    db_session, host_in_utc
) -> None:
    """The window's lower bound is Cairo midnight, whatever zone the host is in."""
    day = dt.date(2026, 12, 26)
    where, params = audit_query_service._filters(
        date_from=day,
        date_to=day,
        branch_id=None,
        actor=None,
        family=None,
        search=None,
    )
    assert "a.created_at >= :f" in where
    bounds = (
        await db_session.execute(
            text(
                "SELECT CAST(:f AS date)::timestamptz, CAST(:t_excl AS date)::timestamptz, "
                "current_setting('TimeZone')"
            ),
            params,
        )
    ).first()
    assert bounds[0] == dt.datetime(2026, 12, 25, 22, 0, tzinfo=dt.UTC), (
        f"the window opens at {bounds[0]}, not Cairo midnight (2026-12-25 22:00Z): a "
        "window resolved in the host's zone would report the wrong day to a pharmacist"
    )
    assert bounds[1] == dt.datetime(2026, 12, 26, 22, 0, tzinfo=dt.UTC)
    assert bounds[2] == "Africa/Cairo", (
        f"the session's zone is {bounds[2]}: the window's cast would resolve there, "
        "not in the pharmacy's"
    )
