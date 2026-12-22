"""The product's calendar day is the pharmacy's, not the host's.

WHY THIS FILE EXISTS. Five production call sites computed "today" from the host clock:
privacy_service's retention cutoffs and `as_of`, inventory_service's expired-batch check,
staff_service's default window, catalog_price_service's effective date and catalog_pipeline's
default. On a server whose zone differs from the pharmacy's - the CI runner is UTC, the pharmacy is
Africa/Cairo - each of them is a day out between 22:00 and 24:00 UTC, which is 00:00-02:00 in Cairo.
The consequence is not cosmetic: a retention cutoff a day early deletes records the pharmacy must
keep, an expiry check a day out sells or pulls the wrong stock, and a price effective date a day out
charges a customer a price nobody set.

The proofs are of two shapes and each says which it is:
  * BEHAVIOURAL - the value the function returns is compared with pharmacy_today(). These fail under
    TZ=UTC on a host a day behind the pharmacy, and pass once the function reads the product's day.
  * SOURCE - the module does not compute a date from the host at all. That is the only cheap proof
    for the three sites whose behaviour needs a batch, a price write and an HTTP body respectively,
    and it is the same claim the guard in test_no_naive_today.py makes, narrowed to these files.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.config import get_settings
from pharmaos_api.services import privacy_service, staff_service
from pharmaos_api.timeutil import pharmacy_today

_SRC = Path(__file__).resolve().parents[1] / "src" / "pharmaos_api"
_NAIVE = re.compile(r"\bdate\.today\(\)")


@pytest.mark.asyncio
async def test_privacy_retention_status_reports_the_pharmacy_day(db_session: AsyncSession) -> None:
    """`as_of` is what the retention screen says it is looking at."""
    status = await privacy_service.retention_status(db_session)
    assert status["as_of"] == pharmacy_today().isoformat()


def test_the_staff_window_ends_on_the_pharmacy_day() -> None:
    """A manager asking for "today" means the pharmacy's today, and the default window says so."""
    _, end = staff_service._window(None, None)
    assert end == pharmacy_today()


@pytest.mark.parametrize(
    "module",
    [
        "services/inventory_service.py",
        "services/catalog_price_service.py",
        "routers/catalog_pipeline.py",
    ],
)
def test_the_module_never_reads_the_host_clock(module: str) -> None:
    """SOURCE proof for the three whose behaviour needs a batch, a price write or an HTTP body."""
    offenders = [
        f"{module}:{number}"
        for number, line in enumerate((_SRC / module).read_text(encoding="utf-8").splitlines(), 1)
        if _NAIVE.search(line)
    ]
    assert not offenders, (
        "this module computes a calendar date from the host clock; use pharmacy_today(): "
        + ", ".join(offenders)
    )


# ---------------------------------------------------------------------------------------------
# THE DATABASE'S OWN IDEA OF TODAY. The Python side is one population; SQL is a second and
# independent one. A query that filters on CURRENT_DATE, or casts a timestamp to a date, resolves
# the day from the session's TimeZone - which the application pins to the pharmacy's zone on both of
# its engines (db.py, server_settings) and which a bare `asyncpg.connect` does not pin at all. These
# assertions say that the session the tests use resolves the pharmacy's day, and that an instant on
# either side of pharmacy midnight lands on the same day in SQL and in the service.
async def test_the_session_resolves_the_pharmacy_day(db_session: AsyncSession) -> None:
    zone = await db_session.scalar(text("SHOW TimeZone"))
    assert zone == get_settings().device_timezone, (
        f"the session runs in {zone!r}, not the pharmacy's "
        f"{get_settings().device_timezone!r}: every CURRENT_DATE in this session is a different "
        "day from the one the product means"
    )
    assert await db_session.scalar(text("SELECT CURRENT_DATE")) == pharmacy_today()


async def test_an_instant_either_side_of_midnight_is_one_day_in_sql_and_in_the_service(
    db_session: AsyncSession,
) -> None:
    """The boundary itself: 23:30 and 00:30 pharmacy time are two days, in both places."""
    zone = ZoneInfo(get_settings().device_timezone)
    cases = (
        (dt.datetime(2026, 12, 22, 23, 30, tzinfo=zone), dt.date(2026, 12, 22)),
        (dt.datetime(2026, 12, 23, 0, 30, tzinfo=zone), dt.date(2026, 12, 23)),
    )
    for moment, expected in cases:
        in_sql = await db_session.scalar(
            text("SELECT CAST(:m AS timestamptz)::date"), {"m": moment}
        )
        assert in_sql == expected, (
            f"{moment.isoformat()} is {in_sql} in SQL, expected {expected}"
        )
        assert pharmacy_today(moment) == expected, (
            f"{moment.isoformat()} is {pharmacy_today(moment)} in the service, expected {expected}"
        )


async def test_the_sql_day_follows_the_session_zone_not_a_hard_coded_one(
    db_session: AsyncSession,
) -> None:
    """A session in another zone must move the day with it, or "Cairo" is hard-coded somewhere."""
    try:
        await db_session.execute(text("SET LOCAL TIME ZONE 'Pacific/Auckland'"))
        # 22:00 UTC on 22 Dec is 11:00 on 23 Dec in Auckland (UTC+13 in December).
        in_sql = await db_session.scalar(
            text("SELECT CAST('2026-12-22T22:00:00Z' AS timestamptz)::date")
        )
        assert in_sql == dt.date(2026, 12, 23), (
            f"a session in Pacific/Auckland read 22:00Z as {in_sql}: the SQL day is not following "
            "the session zone"
        )
    finally:
        await db_session.rollback()


def test_every_asyncpg_connection_carries_the_session_zone() -> None:
    """POPULATION proof, by syntax tree rather than by grep.

    The two engines in db.py pass the pharmacy's zone, but thirteen other places open a
    connection of their own, and a raw ``asyncpg.connect`` inherits the server's zone. None of them
    computes a day today - which is exactly why one of them will in six months, in a file that has
    never had a reason to know the rule. So the rule is checked over the whole tree and the list is
    not allowed to grow: every ``asyncpg.connect(...)`` in src/ must pass ``server_settings``.

    A grep would pass on a call that mentions the word in a comment, and fail on one that builds its
    kwargs elsewhere, so this reads the AST and asks the call itself.
    """
    import ast

    offenders: list[str] = []
    for path in sorted(_SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (
                isinstance(func, ast.Attribute)
                and func.attr == "connect"
                and isinstance(func.value, ast.Name)
                and func.value.id == "asyncpg"
            ):
                continue
            if not any(kw.arg == "server_settings" for kw in node.keywords):
                offenders.append(f"{path.relative_to(_SRC)}:{node.lineno}")
    assert not offenders, (
        "these connections let the SERVER decide what day it is; pass "
        "server_settings=session_server_settings(): " + ", ".join(offenders)
    )
