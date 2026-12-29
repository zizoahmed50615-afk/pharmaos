"""The audit window is the PHARMACY's day, not the database session's day.

The defect this file was written against, measured on 25 Dec 2026: `audit_query_service._filters`
bound the window as `a.created_at >= :f AND a.created_at < :t_excl` with bare `datetime.date`
values. `audit_logs.created_at` is `timestamptz`, so Postgres cast each date to midnight IN THE
SESSION'S ZONE. On a server whose session zone is UTC the trail searched a UTC day, and between
22:00 and 24:00 UTC the pharmacy (Africa/Cairo) is already in tomorrow - so a row written at 22:30
UTC, which is 00:30 of the pharmacy's next day, fell outside a window that named that very day. The
API gate went from green to red with ten date-window failures the moment it ran in those two hours,
on the same commit that had been green earlier.

Why this test pins the session zone rather than the host's: the bug is a disagreement between two
zones, and the only way to prove the fix does not merely depend on which one the server happens to
run is to put the session in the zone that disagrees and require the pharmacy day anyway. A test
that let the session be whatever the machine's zone is would pass for the wrong reason on a Cairo
server. It fails before the fix with the session in UTC, which is the proof this file exists for.

Pinning the session zone is not the fix and is not offered as one: the product computes the
boundary from the pharmacy's own zone, and this file only makes sure it does.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.services import audit_query_service
from pharmaos_api.timeutil import pharmacy_day_start, pharmacy_zone


async def _insert_row(session: AsyncSession, *, created_at: dt.datetime, action: str) -> uuid.UUID:
    row_id = uuid.uuid4()
    await session.execute(
        text(
            "insert into audit_logs "
            "(id, action, actor_username, entity_type, metadata, created_at) "
            "values (:i, :a, 'mostafa', 'audit_log', '{}'::jsonb, :c)"
        ),
        {"i": row_id, "a": action, "c": created_at},
    )
    await session.flush()
    return row_id


async def test_a_row_written_in_the_pharmacys_first_hour_is_in_that_days_window(
    db_session: AsyncSession,
) -> None:
    """22:30 UTC is 00:30 tomorrow in Cairo, and the trail must file it under tomorrow.

    The session is put in UTC first, because that is the session zone in which the two days
    disagree; if the fix only worked when the session matched the pharmacy, this would fail.
    """
    await db_session.execute(text("set local timezone = 'UTC'"))
    day = dt.date(2026, 3, 1)
    first_hour = pharmacy_day_start(day) + dt.timedelta(minutes=30)
    begins_previous_utc_day = first_hour.astimezone(dt.UTC).date() == dt.date(2026, 2, 28)
    assert begins_previous_utc_day, (
        "this test is only meaningful if the pharmacy day begins on the previous UTC date; "
        f"the boundary it measured is {first_hour.isoformat()}"
    )
    wanted = await _insert_row(db_session, created_at=first_hour, action="audit.exported")
    outside = await _insert_row(
        db_session,
        created_at=pharmacy_day_start(day) - dt.timedelta(minutes=30),
        action="audit.exported",
    )

    page = await audit_query_service.list_entries(
        db_session, date_from=day, date_to=day, sort="seq"
    )
    ids = [str(row["id"]) for row in page["rows"]]

    assert str(wanted) in ids, (
        "the trail dropped a row written 30 minutes into the pharmacy day because the session "
        f"zone is UTC; it returned {len(ids)} row(s) for {day.isoformat()}"
    )
    assert str(outside) not in ids, "the window reached back before the pharmacy day began"


async def test_the_boundary_is_the_pharmacys_midnight_in_every_session_zone(
    db_session: AsyncSession,
) -> None:
    """The same day asked for from two session zones must be the same window."""
    day = dt.date(2026, 7, 15)
    at_midnight = pharmacy_day_start(day)
    # ONE row, written once, then the same day asked for from three session zones: a row added
    # inside the loop would make the counts differ for a reason that has nothing to do with zones.
    wanted = await _insert_row(db_session, created_at=at_midnight, action="audit.viewed")
    counts: list[int] = []
    for zone in ("UTC", "Africa/Cairo", "Pacific/Auckland"):
        await db_session.execute(
            text(f"set local timezone = '{zone}'")
        )  # noqa: S608 - fixed literals
        page = await audit_query_service.list_entries(
            db_session, date_from=day, date_to=day, sort="seq"
        )
        found = {str(row["id"]) for row in page["rows"]}
        assert str(wanted) in found, (
            f"the pharmacy day's first instant was outside the window with the session in {zone}: "
            f"{at_midnight.isoformat()}"
        )
        counts.append(len(found))
    assert counts[0] == counts[1] == counts[2], (
        "the same pharmacy day returned a different number of rows depending on the session's "
        f"zone: {counts}"
    )


def test_the_pharmacy_day_start_is_the_pharmacys_midnight() -> None:
    """A cheap guard on the helper itself, so a wrong boundary fails here first."""
    start = pharmacy_day_start(dt.date(2026, 12, 26))
    assert (
        start.tzinfo is not None
    ), "a bare date is what caused the defect; the bound must be aware"
    assert start.utcoffset() == dt.datetime(2026, 12, 26, tzinfo=pharmacy_zone()).utcoffset()
    assert start.astimezone(dt.UTC).hour == 22, (
        "Cairo is UTC+2 in December, so its midnight is 22:00 UTC; the boundary read "
        f"{start.astimezone(dt.UTC).isoformat()}"
    )


@pytest.mark.parametrize("day", [dt.date(2026, 1, 1), dt.date(2026, 7, 1)])
def test_the_boundary_follows_the_pharmacys_daylight_saving(day: dt.date) -> None:
    """Cairo keeps daylight saving, so the boundary is not a constant offset."""
    start = pharmacy_day_start(day).astimezone(dt.UTC)
    assert start.date() == day - dt.timedelta(days=1)
    assert start.hour in (21, 22), (
        f"the pharmacy day beginning {day.isoformat()} starts at {start.isoformat()} UTC, which is "
        "neither the summer nor the winter offset"
    )
