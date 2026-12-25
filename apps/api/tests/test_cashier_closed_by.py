"""A CLOSED DRAWER SAYS WHO CLOSED IT, ON EVERY READ THAT SAYS WHEN.

`closed_by` has been on the row since the first cash_sessions migration, the ORM carries it, and the close path
writes it - but every read payload is built by hand and each one carried `closed_at` with no name beside it. So
the row knew who closed the till and the product could not say, and the two-till conflict state could not exist.

Four reads carry `closed_at`, so four are asserted here: the session list (one joined query for the whole page),
the till's own Z report (one lookup for its sessions), the post-close block, and the router's session payload
(which needs no query at all, because the actor on a close IS the closer).

The last test needs no database: `_session_json` is a pure function over a session row, and it is the one that
every session payload goes through.
"""

import datetime as dt
import types
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, User
from pharmaos_api.routers.cashier import _session_json
from pharmaos_api.services import cashier_service
from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


async def _closed(db_session: AsyncSession, actor: User, branch: Branch):
    row = await open_drawer(db_session, actor, branch.id, Decimal("100.00"))
    closed = await cashier_service.close_session(
        db_session, actor=actor, cash_session=row, counted_cash=Decimal("100.00")
    )
    await db_session.commit()
    return closed


def test_the_session_payload_carries_the_closer_and_the_name_needs_no_query() -> None:
    """The router's payload is pure: the actor on a close is the closer, so no lookup is needed."""
    closer = uuid.uuid4()
    row = types.SimpleNamespace(
        id=uuid.uuid4(),
        branch_id=uuid.uuid4(),
        cashier_id=uuid.uuid4(),
        status="closed",
        opening_float=Decimal("100.00"),
        opened_at=dt.datetime.now(dt.UTC),
        closed_at=dt.datetime.now(dt.UTC),
        expected_cash=Decimal("100.00"),
        counted_cash=Decimal("100.00"),
        discrepancy=Decimal("0.00"),
        closing_notes=None,
        till_id=None,
        closed_by=closer,
    )
    payload = _session_json(row, "سارة")
    assert payload["closed_by"] == str(closer)
    assert payload["closed_by_name"] == "سارة"
    # And an open drawer says null rather than inventing a name.
    open_payload = _session_json(
        types.SimpleNamespace(**{**row.__dict__, "closed_at": None, "closed_by": None})
    )
    assert open_payload["closed_by"] is None and open_payload["closed_by_name"] is None


async def test_the_session_list_names_who_closed_it(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    await _closed(db_session, actor, branch)
    rows = await cashier_service.list_sessions(db_session, branch_id=branch.id)
    closed = [r for r in rows if r["status"] == "closed"]
    assert closed, "the fixture closed a drawer, so the list has one"
    assert closed[0]["closed_by"] is not None
    assert closed[0]["closed_by_name"] in {actor.full_name, actor.username}


async def test_the_till_z_report_names_who_closed_it(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    await _closed(db_session, actor, branch)
    report = await cashier_service.till_day_report(
        db_session, branch_id=branch.id, day=pharmacy_today(), till_id=None
    )
    rows = report["sessions"] if isinstance(report, dict) else report
    closed = [r for r in rows if r["status"] == "closed"]
    assert closed, "the till report has the session this test closed"
    assert closed[0]["closed_by"] is not None
    assert closed[0]["closed_by_name"] in {actor.full_name, actor.username}


async def test_the_post_close_block_names_who_closed_it(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    closed = await _closed(db_session, actor, branch)
    block = await cashier_service.post_close_refunds(
        db_session, closed, actor.full_name or actor.username
    )
    assert block["closed_at"] is not None
    assert block["closed_by"] == str(closed.closed_by)
    assert block["closed_by_name"] in {actor.full_name, actor.username}
