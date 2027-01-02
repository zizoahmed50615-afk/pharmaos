"""A counter named in a branch that does not exist is refused, with a reason.

WHAT WAS WRONG. POST /api/v1/tills with a branch_id that was never persisted answered
nothing at all: the foreign key refused the row, the failure happened at commit - which ran
after the route had returned - and the client saw a dropped connection with an empty body.
With the boundary commit fixed the same request answers, but answers E-SYS-001 "Unexpected
error" with an incident id, which tells the person installing a device that something
inexplicable happened when in fact they named a branch that is not there.

The branch is the caller's own input, so the answer is about the input: a 404 that names it.
"""

import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_config import _login, _seed_user, branch  # noqa: F401


@pytest.fixture
async def admin(  # noqa: F811 - the fixture shadows the import of the same name, by design
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_config); the import is how pytest gets it, the name here is how the test asks for it
):  # type: ignore[no-untyped-def]
    username = await _seed_user(db_session, "super_admin", branch.id)
    csrf = await _login(client, username)
    return client, csrf


async def _till_count(session: AsyncSession) -> int:
    return int((await session.execute(text("SELECT count(*) FROM tills"))).scalar_one())


async def test_a_counter_in_a_branch_that_does_not_exist_is_refused(
    admin, db_session: AsyncSession  # type: ignore[no-untyped-def]
) -> None:
    client, csrf = admin
    before = await _till_count(db_session)
    r = await client.post(
        "/api/v1/tills",
        headers={"X-CSRF-Token": csrf},
        json={"branch_id": str(uuid.uuid4()), "label": "counter"},
    )
    assert (
        r.status_code == 404
    ), f"a branch that does not exist answered {r.status_code}: {r.text[:200]}"
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "E-VAL-001", body
    assert "branch" in body["error"]["message"].lower(), body
    assert await _till_count(db_session) == before, "a counter was created anyway"
