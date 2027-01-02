"""A commit that fails is a FAILED response, not a 200 with nothing stored.

WHY THIS FILE EXISTS. `db.get_session` says, in its own docstring, "the commit happens
before the response leaves the process, so a request can never answer 200 for work that was
not made durable". It did not. A dependency with a `yield` has scope "request" by default,
and a request-scoped exit code runs AFTER the response has been sent: the commit ran in the
teardown, its exception became an ASGI log line, and the client had already been told 200.

That is why the audit-chain defect of 17 Dec was silent rather than loud. On the documented
runtime role every audited write failed at COMMIT with "permission denied for table
audit_logs"; a 500 would have been noticed the day it landed. Instead the screen said the
branch was saved and the register was empty.

The fix is `Depends(get_session, scope="function")` at every call site: the exit code then
runs after the route returns and BEFORE the response is sent, so a failing commit is a
failing response. This test makes a commit fail on purpose, through the real HTTP stack, and
asserts the client is told.

The failure is planted where it really happens: a DEFERRABLE INITIALLY DEFERRED constraint
trigger on `branches` that raises at COMMIT. No route can see it, which is the point - the
same shape as the chain append.
"""

import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.test_config import _login, _seed_user, branch  # noqa: F401

# One statement per entry: asyncpg refuses several commands in one prepared statement.
_PLANT = (
    """
CREATE OR REPLACE FUNCTION qa_refuse_at_commit() RETURNS trigger AS $f$
BEGIN
    RAISE EXCEPTION 'qa: this row refuses to commit';
END $f$ LANGUAGE plpgsql
""",
    "DROP TRIGGER IF EXISTS trg_qa_refuse_at_commit ON branches",
    """
CREATE CONSTRAINT TRIGGER trg_qa_refuse_at_commit
    AFTER INSERT ON branches
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION qa_refuse_at_commit()
""",
)

_UNPLANT = (
    "DROP TRIGGER IF EXISTS trg_qa_refuse_at_commit ON branches",
    "DROP FUNCTION IF EXISTS qa_refuse_at_commit()",
)


@pytest.fixture
async def admin(  # noqa: F811 - the fixture shadows the import of the same name, by design
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_config); the import is how pytest gets it, the name here is how the test asks for it
):  # type: ignore[no-untyped-def]
    username = await _seed_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    return client, csrf


async def _run_as_owner(statements: tuple[str, ...]) -> None:
    """Run DDL and trigger installation as the database OWNER (2026-12-21).

    The name was already the intent: installing qa_refuse_at_commit() is DDL, and
    app_user holds no CREATE on the schema, so on the serving role this fixture
    failed before any product path was reached. PHARMAOS_QA_OWNER_URL is the
    owner's connection; when it is unset the suite is running as the owner anyway
    and DATABASE_URL is the same thing.
    """

    engine = create_async_engine(_qa_url())
    try:
        async with engine.begin() as conn:
            for statement in statements:
                await conn.execute(text(statement))
    finally:
        await engine.dispose()


def _qa_url() -> str:
    """The database under test - never settings.

    THIS FILE REACHED THE PRODUCTION DEFAULT AND NOTHING SAID SO. Both engines below were
    built from get_settings().async_database_url, which is the production URL unless
    DATABASE_URL says otherwise, so on a machine where something listens on 5433 these
    tests measured another database and passed. The guard that named it is
    tests/test_no_test_talks_to_another_database.py.
    """
    import os

    url = os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip()
    if not url:
        url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "REFUSING: neither PHARMAOS_QA_OWNER_URL nor TEST_DATABASE_URL is set, so this "
            "test has no database under test. It will not fall back to settings - that is "
            "the production default."
        )
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


async def _branch_count(name: str) -> int:
    engine = create_async_engine(_qa_url())
    try:
        async with engine.connect() as conn:
            return int(
                (
                    await conn.execute(
                        text("SELECT count(*) FROM branches WHERE name = :n").bindparams(n=name)
                    )
                ).scalar_one()
            )
    finally:
        await engine.dispose()


async def test_a_commit_that_fails_answers_with_an_error(admin) -> None:  # type: ignore[no-untyped-def]
    """The client must not be told 200 for a transaction that never committed."""
    client, csrf = admin
    name = f"فرع لا يُحفظ {uuid.uuid4().hex[:6]}"
    await _run_as_owner(_PLANT)
    try:
        # raise_app_exceptions=False: the point is what the CLIENT sees, so an exception
        # that escapes the app must become a response instead of being re-raised here.
        transport = httpx.ASGITransport(
            app=client._transport.app,  # type: ignore[attr-defined]
            raise_app_exceptions=False,
        )
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", cookies=client.cookies
        ) as raw:
            r = await raw.post(
                "/api/v1/branches",
                headers={"X-CSRF-Token": csrf},
                json={"name": name, "country_code": "EG", "currency_code": "EGP"},
            )
    finally:
        await _run_as_owner(_UNPLANT)

    assert r.status_code >= 500, (
        f"a commit that raised answered {r.status_code}: the client was told the branch was "
        f"saved and nothing was stored. body={r.text[:200]}"
    )
    assert await _branch_count(name) == 0, "the row exists although the commit raised"


async def test_the_same_request_succeeds_when_the_commit_can(admin) -> None:  # type: ignore[no-untyped-def]
    """The control: with nothing planted the same call answers 200 and the row is there.

    Without this, the test above would pass on an API that refuses everything.
    """
    client, csrf = admin
    name = f"فرع يُحفظ {uuid.uuid4().hex[:6]}"
    r = await client.post(
        "/api/v1/branches",
        headers={"X-CSRF-Token": csrf},
        json={"name": name, "country_code": "EG", "currency_code": "EGP"},
    )
    assert r.status_code == 200, r.text
    assert await _branch_count(name) == 1, "the route answered 200 and the row is not stored"
