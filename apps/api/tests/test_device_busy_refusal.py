"""A saturated pool answers 503 + Retry-After, not a 30-second hang and a 500.

The pool is 15 connections (5 + 10 overflow) and a request holds one for its whole
life, so a burst larger than that cannot all be served. What the 16th request gets
is the question: before this it waited out the pool timeout and came back as a
500 E-SYS-001, which tells the client its request was broken when the truth is
"the device is busy, try again in a moment".

The refusal is distinguishable on purpose: its own code (E-SYS-003, not E-SYS-001
for a dead database and not an E-LIC licence code) plus Retry-After, so a client
can branch and wait instead of showing a generic failure.
"""

import httpx
import pytest

from pharmaos_api.db import _get_request_session_factory, get_engine


async def test_a_saturated_pool_answers_503_with_retry_after(client, db_session) -> None:
    # Hold every connection the pool has (5 + 10 overflow).
    held = []
    factory = _get_request_session_factory()
    try:
        for _ in range(15):
            session = factory()
            await session.execute(__import__("sqlalchemy").text("SELECT 1"))
            held.append(session)
        assert get_engine().pool.checkedout() == 15, (
            f"the harness did not saturate the pool: {get_engine().pool.checkedout()} checked out"
        )
        # A route that actually queries: /auth/me refuses the missing token before it
        # touches the database, so it can never be the one that finds the pool empty.
        resp = await client.post(
            "/api/v1/auth/login", json={"username": "nobody", "password": "x"}
        )
    finally:
        for session in held:
            await session.close()

    assert (
        resp.status_code == 503
    ), f"a saturated pool answered {resp.status_code} instead of 503: {resp.text[:160]}"
    body = resp.json()["error"]
    assert body["code"] == "E-SYS-003", f"the refusal is not distinguishable: {body['code']}"
    assert (
        resp.headers.get("retry-after") == "2"
    ), f"no Retry-After on a busy-device refusal: {dict(resp.headers)}"
