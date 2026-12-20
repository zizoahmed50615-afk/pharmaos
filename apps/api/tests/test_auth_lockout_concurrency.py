"""The account lockout must hold when the guesses arrive together.

CLAUDE.md: MAX_LOGIN_ATTEMPTS = 5, then the account is locked for 15 minutes.
The counter used to be read-modify-write on the ORM object, so N concurrent
wrong passwords each read the same value and wrote the same value + 1: the
account never reached the threshold and the lockout never fired. An attacker
who can send requests in parallel (any machine on the pharmacy LAN) could
therefore keep guessing for as long as they liked at the transport limit.

These tests drive the real endpoint through the ASGI app, so they measure the
control, not the helper.
"""

import asyncio
import uuid

from sqlalchemy import select, text

from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password

PW = "T3st@user!"

# THE BURST IS BOUNDED BY THE POOL, NOT BY THE ATTACK - and that is a finding of its own.
# Twenty at once is what the lane measured on its fork, and on this tree it cannot run: a failed
# login needs TWO connections (the request's, then the audit's independent transaction), the engine
# pool is 15 (db.get_engine: pool_size=5, max_overflow=10), so twenty simultaneous refusals pin all
# fifteen and every request times out after 30s with QueuePool - measured here on 8847d1b7 before
# any change: "15 connection(s) checked out after this test". That is a login-route availability
# defect (eight parallel wrong passwords stall the till) and it is NOT the defect this file is
# about. Six is above MAX_LOGIN_ATTEMPTS (5), so a lost update still cannot reach the threshold and
# the test still fails on the counter; and six is under the pool ceiling, so what it measures is the
# counter rather than the connection pool.
BURST = 6


async def _user(db_session, role_code: str = "super_admin") -> str:  # type: ignore[no-untyped-def]
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"lock_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name="x",
            password_hash=hash_password(PW),
            role_id=role.id,
        )
    )
    await db_session.commit()
    return username


async def _state(db_session, username: str) -> tuple[int, object]:  # type: ignore[no-untyped-def]
    row = (
        await db_session.execute(
            text(
                "SELECT failed_login_attempts, locked_until FROM users WHERE username = :u"
            ).bindparams(u=username)
        )
    ).one()
    return row[0], row[1]


async def _bad(client, username: str):  # type: ignore[no-untyped-def]
    return await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "definitely-wrong"}
    )


async def test_sequential_failures_lock_the_account(client, db_session) -> None:
    """Control: the lockout works when the guesses arrive one at a time."""
    username = await _user(db_session)
    codes = [(await _bad(client, username)).status_code for _ in range(5)]
    assert codes[:4] == [401, 401, 401, 401], codes
    assert codes[4] == 423, codes
    attempts, locked_until = await _state(db_session, username)
    assert locked_until is not None
    # A locked account refuses the CORRECT password too.
    ok = await client.post("/api/v1/auth/login", json={"username": username, "password": PW})
    assert ok.status_code == 423, ok.text


async def test_concurrent_failures_lock_the_account(client, db_session) -> None:
    """A burst of wrong passwords must leave the account locked, not half-counted."""
    username = await _user(db_session)
    results = await asyncio.gather(*[_bad(client, username) for _ in range(BURST)])
    codes = [r.status_code for r in results]
    attempts, locked_until = await _state(db_session, username)
    assert locked_until is not None, (
        f"{BURST} concurrent wrong passwords left the account unlocked "
        f"(attempts={attempts}, codes={sorted(set(codes))})"
    )
    assert all(c in (401, 423) for c in codes), codes


async def test_concurrent_failures_do_not_let_the_password_in(client, db_session) -> None:
    """After a parallel burst the real password must still be refused while locked."""
    username = await _user(db_session)
    await asyncio.gather(*[_bad(client, username) for _ in range(BURST)])
    ok = await client.post("/api/v1/auth/login", json={"username": username, "password": PW})
    assert ok.status_code == 423, (
        f"the account accepted its real password after {BURST} concurrent wrong ones "
        f"({ok.status_code}) - the lockout was defeated"
    )
