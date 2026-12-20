"""The drawer a test's sale belongs to.

Since 17 Dec a sale is refused without an open cash session (E-CSH-005), so a
test that rings a sale has to open the drawer first — exactly like the cashier
standing at the till does. This module is that one step, so the change lives in
one place instead of a copy of `open_session(...)` in every sale test.

`test_cashier_m10.py` deliberately does NOT use it: that file owns the gate and
has to be able to sell with no drawer to prove the refusal.
"""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import User
from pharmaos_api.services import cashier_service


async def open_drawer(
    db_session: AsyncSession,
    actor: User,
    branch_id: uuid.UUID,
    opening_float: Decimal = Decimal("0.00"),
) -> object:
    session = await cashier_service.open_session(
        db_session, actor=actor, branch_id=branch_id, opening_float=opening_float
    )
    # A test helper IS a boundary: the request under test runs in its own
    # transaction (db.get_session), so seeding that is only flushed would be
    # invisible to it. Services no longer commit; the caller does, here.
    await db_session.commit()
    return session


async def open_drawer_for_username(
    db_session: AsyncSession,
    username: str,
    branch_id: uuid.UUID,
    opening_float: Decimal = Decimal("0.00"),
) -> None:
    """The same one step, for tests that hold a USERNAME rather than a User.

    The HTTP-level tests log in as a user they seed by role and only keep the
    username (`_seed_role_user` returns a string), so the drawer has to be opened
    for the row that username names - the seller's own drawer, which is what the
    gate's second rule uses when the client cannot be placed on a till.
    """
    from pharmaos_api.models import User

    user = (await db_session.execute(select(User).where(User.username == username))).scalar_one()
    await open_drawer(db_session, user, branch_id, opening_float)
