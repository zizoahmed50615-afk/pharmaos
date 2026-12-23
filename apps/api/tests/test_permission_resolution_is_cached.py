"""One request resolves a user's permission codes once, and never borrows another user's.

Why this file exists: every guarded route used to resolve the effective permission set itself, and
one resolution is three statements (the catalog, the role's codes, the live grants). A traced
request to a route that checks one permission ran the bundle twice, and every guarded route in the
product paid it - four extra statements on a counters route whose own body is one query.

The cache lives on the request, and its key is written out in `deps._permission_cache_key` as the
inputs the resolution actually reads. These two tests are the pair that makes the key checkable: the
second call must not cost anything, and a different user in the same request must not get the first
user's answer.
"""

import uuid

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from pharmaos_api.db import get_engine
from pharmaos_api.deps import request_permission_codes
from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password


def _request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "headers": []})


async def _user_with_role(db_session: AsyncSession, role_code: str) -> User:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        username=f"{role_code}_{uuid.uuid4().hex[:8]}",
        full_name=f"م {role_code}",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.commit()
    return user


async def test_one_request_resolves_the_codes_once(db_session: AsyncSession) -> None:
    """The second call costs nothing: that is the whole point of the cache."""
    user = await _user_with_role(db_session, "cashier")
    request = _request()
    engine = get_engine().sync_engine
    counted = {"n": 0}

    def _count(*_args: object, **_kwargs: object) -> None:
        counted["n"] += 1

    event.listen(engine, "before_cursor_execute", _count)
    try:
        first = await request_permission_codes(request, db_session, user)
        after_first = counted["n"]
        second = await request_permission_codes(request, db_session, user)
        after_second = counted["n"]
    finally:
        event.remove(engine, "before_cursor_execute", _count)

    assert first == second
    assert after_first == 3, f"one resolution is three statements, this one took {after_first}"
    assert after_second == after_first, (
        f"the second resolution ran {after_second - after_first} more statement(s): the cache is "
        "not being read"
    )


async def test_two_users_in_one_request_get_their_own_answers(db_session: AsyncSession) -> None:
    """A cache keyed on the request alone would hand the second user the first user's codes."""
    cashier = await _user_with_role(db_session, "cashier")
    admin = await _user_with_role(db_session, "super_admin")
    request = _request()

    cashier_codes = await request_permission_codes(request, db_session, cashier)
    admin_codes = await request_permission_codes(request, db_session, admin)

    assert cashier_codes and admin_codes
    assert admin_codes != cashier_codes, (
        "two users in one request got the same permission set, so the cache key does not name the "
        "user it resolved for"
    )
    # Not a guess about which codes each role holds: the admin's set is strictly larger, which is
    # what a second answer for a second user has to look like.
    assert admin_codes > cashier_codes, (
        f"the admin holds {len(admin_codes)} codes and the cashier {len(cashier_codes)}; the admin "
        "set is not a superset, so this pair does not tell the two users apart"
    )
