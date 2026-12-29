"""The lock-isolation harness, proved on itself, then used on the C5 race.

The first test proves the harness on a query with no product code in it. The second uses it
on the pay-out path: the request must be observed waiting on the drawer row, blocked by the
connection that holds it. The third is the negative control over the real path.
"""

import asyncio
import uuid
from decimal import Decimal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.lock_probe import assert_blocked, assert_not_blocked, hold_row
from tests.scenario_support import new_branch
from tests.test_drawer_movements_w2 import _env, _move, _post, _sale


async def _locking_read(session: AsyncSession, row_id: uuid.UUID, *, relation: str) -> object:
    assert relation.isidentifier()
    return (
        await session.execute(
            # The noqa sits on the line ruff flags, which is the one carrying the f-string: black
            # split this call, and a suppression that ends up on the closing paren suppresses
            # nothing - it reads as one and the finding returns.
            text(
                f"SELECT id FROM {relation} WHERE id = :i FOR UPDATE"  # noqa: S608 - test-built probe SQL over fixed table names
            ).bindparams(i=row_id)
        )
    ).scalar_one()


async def test_the_harness_names_the_pid_a_locking_read_is_blocked_by(
    db_session: AsyncSession,
) -> None:
    """No product code: the semantics the harness depends on, pinned.

    A locking read of a held row must be reported as blocked BY THE HOLDER'S PID. A plain
    SELECT is not blocked by a row lock at all, which is why the harness only proves
    something when the path's own read takes a lock."""
    branch_id = (await db_session.execute(text("SELECT id FROM branches LIMIT 1"))).scalar_one()

    from tests.lock_probe import waiter_session

    async with waiter_session() as (waiter, _pid), hold_row("branches", branch_id) as held:
        task = asyncio.create_task(_locking_read(waiter, branch_id, relation="branches"))
        waiting = await assert_blocked(held, task, what="a locking read of the held row")
        assert waiting
        await held.release()
        assert await asyncio.wait_for(task, timeout=10) == branch_id

    # Negative control on the harness itself: nothing held, the same locking read finishes.
    async with waiter_session() as (waiter, _pid):
        assert (
            await assert_not_blocked(
                lambda: _locking_read(waiter, branch_id, relation="branches"),
                what="a locking read with nothing held",
            )
            == branch_id
        )


async def test_a_pay_out_is_observed_waiting_on_the_drawer_row(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """C5 with the harness: the pay-out must be seen blocked by the drawer row's holder."""
    branch = await new_branch(db_session)
    env = await _env(client, db_session, branch)
    sale = await _post(client, env, _sale(branch, env, [{"method": "cash"}]))
    assert sale.status_code == 200, sale.text

    async with hold_row("cash_sessions", env.drawer.id) as held:
        payout = asyncio.create_task(_move(client, env, "out", "10.00", "safe_drop"))
        await assert_blocked(held, payout, what="the pay-out")
        await held.release()
        response = await asyncio.wait_for(payout, timeout=20)

    assert response.status_code == 200, response.text
    after = Decimal(
        (
            await client.get(
                "/api/v1/cashier/sessions/current", params={"branch_id": str(branch.id)}
            )
        ).json()["data"]["summary"]["expected_cash"]
    )
    assert after == Decimal("150.00"), after


async def test_the_same_pay_out_does_not_wait_with_nothing_held(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The negative control over the real path: same request, nothing held."""
    branch = await new_branch(db_session)
    env = await _env(client, db_session, branch)
    sale = await _post(client, env, _sale(branch, env, [{"method": "cash"}]))
    assert sale.status_code == 200, sale.text

    response = await assert_not_blocked(
        lambda: _move(client, env, "out", "10.00", "safe_drop"), what="the pay-out"
    )
    assert response.status_code == 200, response.text
