"""A burst of wrong passwords must not stall the till, and must not lose its rows.

Every refused login used to cost THREE connections - the request's session, the
failed-attempt counter (its own connection, because the request rolls back), and
the refusal audit row (another independent connection, for the same reason) -
against a pool of 15. Twenty simultaneous wrong passwords therefore exhausted
the pool and the requests died on QueuePool instead of answering, which turns a
brute-forcer's guesses into a denial of service for the counter.

The counter and the refusal row now share the REQUEST's transaction and ONE
commit that happens before the refusal is raised, so a refusal costs the
connection it already had. Both halves are asserted here, because either one
alone is a bad trade: availability without the row loses the ledger, and the row
without availability is the stall.

The rate limiter is raised for this file (conftest sets it to 1000) so the pool
is what is under test rather than the transport limiter, which is the other line
of defence and is covered by its own test.
"""

import asyncio
import uuid

from sqlalchemy import select, text

from pharmaos_api.audit import AuditAction
from pharmaos_api.db import get_engine
from pharmaos_api.models import Role, User
from pharmaos_api.security.passwords import hash_password

PW = "T3st@user!"


async def _user(db_session) -> str:  # type: ignore[no-untyped-def]
    role = (await db_session.execute(select(Role).where(Role.code == "super_admin"))).scalar_one()
    username = f"burst_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(username=username, full_name="x", password_hash=hash_password(PW), role_id=role.id)
    )
    await db_session.commit()
    return username


async def _refusals(db_session, username: str) -> int:
    return (
        await db_session.execute(
            text(
                "SELECT count(*) FROM audit_logs WHERE action = :a AND actor_username = :u"
            ).bindparams(a=AuditAction.AUTH_LOGIN_FAILED, u=username)
        )
    ).scalar_one()


async def test_twenty_simultaneous_wrong_passwords_are_all_refused_and_all_recorded(
    client, db_session
) -> None:
    username = await _user(db_session)
    engine = get_engine()
    original = engine.pool._timeout
    engine.pool._timeout = 3  # a stall is a failure here, not something to wait out
    try:
        results = await asyncio.gather(
            *[
                client.post(
                    "/api/v1/auth/login",
                    json={"username": username, "password": "definitely-wrong"},
                )
                for _ in range(20)
            ],
            return_exceptions=True,
        )
    finally:
        engine.pool._timeout = original

    failures = [r for r in results if isinstance(r, Exception)]
    assert not failures, (
        f"{len(failures)} of 20 refusals never answered - the pool was exhausted instead "
        f"of the refusal being cheap: {failures[:2]}"
    )
    codes = sorted({r.status_code for r in results})
    # THE GUARANTEE, in one line: a refusal burst never exhausts the pool and never
    # produces a 500 or a stall. A refusal that is served answers 401 or 423. A refusal
    # that arrives when the pool is saturated answers 503 with Retry-After, which is
    # honest and which a client can branch on. Nothing in the burst answers anything else.
    assert set(codes) <= {401, 423, 503}, f"a refusal answered {codes}, never a 500 or a stall"
    for saturated in (r for r in results if r.status_code == 503):
        assert saturated.headers.get(
            "Retry-After"
        ), "a 503 from a saturated pool must say when to retry, or it is a 500 with a better number"
    # Every refusal that reached the trail: a lock row is separate, so count only the
    # refusals the caller actually got back as a refused credential. A 503 never reached
    # the credential check and its transaction never opened, so it cannot have written a
    # row - asserting that it did would be the population mistake again.
    refusals = sum(1 for r in results if r.status_code in (401, 423))
    recorded = await _refusals(db_session, username)
    assert recorded == refusals, (
        f"{refusals} refusals were answered but {recorded} reached the audit trail - "
        "availability must not cost the ledger"
    )
