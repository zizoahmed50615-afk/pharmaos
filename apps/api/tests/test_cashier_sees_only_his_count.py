"""5.15/5.16: a cashier sees his own count, and nothing else.

THE DECISION (plan 5.15, 2026-12-30): the count belongs to the person who counted it. A cashier
sees their own drawer's Z and not a colleague's, and not the pharmacy's total.

THE STATE THIS WAS WRITTEN FROM. `GET /cashier/sessions/{id}/report` asked only for
`cashier.view_cash`, and the cashier role does not hold it
(packages/db/seeds/rbac_seed.sql:162-174), so the one person the drawer belongs to could not read
their own count, while every holder of the wider permission could read every drawer in the branch.
Neither half of the decision was true.

What is asserted here:
  1. a cashier reads their OWN session's report;
  2. a cashier is refused a colleague's report (403), which is the decision, not an accident;
  3. a manager holding `cashier.view_cash` reads either drawer - the decision narrows the cashier,
     it does not blind the manager;
  4. the branch-wide Z stays manager-only, so "sees only his own count" cannot be reached around
     through the total.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Role, User, UserBranch
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import cashier_service

REPORT = "/api/v1/cashier/sessions/{}/report"


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """The real branch rule, as in tests/test_cashier_m10.py: each user states its branches."""


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    row = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(row)
    await db_session.commit()
    return row


async def _user(db_session: AsyncSession, branch: Branch, role_code: str) -> User:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        username=f"{role_code}_{uuid.uuid4().hex[:8]}",
        full_name=f"م {role_code}",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(UserBranch(user_id=user.id, branch_id=branch.id))
    await db_session.commit()
    return user


async def _login(client: httpx.AsyncClient, user: User) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"username": user.username, "password": "T3st@user!"}
    )
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["csrf_token"])


async def _session(db_session: AsyncSession, branch: Branch, user: User) -> uuid.UUID:
    row = await cashier_service.open_session(
        db_session, actor=user, branch_id=branch.id, opening_float=Decimal("100.00")
    )
    await db_session.commit()
    return row.id


async def test_a_cashier_reads_his_own_count_and_not_a_colleagues(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """The decision in one test: own drawer yes, colleague's drawer no."""
    mine = await _user(db_session, branch, "cashier")
    theirs = await _user(db_session, branch, "cashier")
    my_session = await _session(db_session, branch, mine)
    their_session = await _session(db_session, branch, theirs)

    await _login(client, mine)

    own = await client.get(REPORT.format(my_session))
    assert own.status_code == 200, own.text
    assert own.json()["data"]["session"]["id"] == str(my_session)

    other = await client.get(REPORT.format(their_session))
    assert other.status_code == 403, (
        "a cashier read a colleague's drawer: the count belongs to the person who counted it "
        f"({other.status_code}) {other.text[:200]}"
    )


async def test_a_manager_reads_any_drawer_and_the_branch_total(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """The manager keeps the wider view; narrowing the cashier did not blind the counter."""
    cashier = await _user(db_session, branch, "cashier")
    manager = await _user(db_session, branch, "branch_manager")
    their_session = await _session(db_session, branch, cashier)

    await _login(client, manager)
    seen = await client.get(REPORT.format(their_session))
    assert seen.status_code == 200, seen.text

    total = await client.get("/api/v1/cashier/z-report", params={"branch_id": str(branch.id)})
    assert total.status_code == 200, total.text


async def test_the_branch_total_stays_out_of_the_cashiers_reach(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch
) -> None:
    """ "Only his own count" cannot be reached around by asking for the whole branch's."""
    cashier = await _user(db_session, branch, "cashier")
    await _session(db_session, branch, cashier)

    await _login(client, cashier)
    total = await client.get("/api/v1/cashier/z-report", params={"branch_id": str(branch.id)})
    assert (
        total.status_code == 403
    ), f"a cashier read the branch's drawer total: {total.status_code} {total.text[:200]}"
