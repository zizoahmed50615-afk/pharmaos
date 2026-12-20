"""An import that says it is running when nothing is running.

Two ways a row stays "running" with nothing behind it: the process died, or the
task died inside a live process. The boot path clears the first; the second is
only visible by asking whether the row has moved. Either way the screen must be
able to say "interrupted, here is the action" rather than showing a spinner for
ever and refusing every later import because a dead row holds the only slot.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import text

from pharmaos_api.errors import ApiError
from pharmaos_api.services import catalog_import_jobs as jobs

pytestmark = pytest.mark.anyio


async def _job(db_session, *, status: str, started_minutes_ago: int) -> uuid.UUID:
    started = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=started_minutes_ago)
    # One active import at a time is a product rule (a unique index), so a row
    # left active by another test has to be closed before this one exists.
    await db_session.execute(
        text(
            "UPDATE catalog_import_jobs SET status = 'failed'"
            " WHERE status IN ('queued', 'running')"
        )
    )
    row = (
        await db_session.execute(
            text(
                "INSERT INTO catalog_import_jobs"
                " (file_name, stored_path, file_sha256, status, counts, started_at)"
                " VALUES ('open.xlsx', '/tmp/open.xlsx', :sha, :st, '{}'::jsonb, :sa)"
                " RETURNING id"
            ).bindparams(sha=uuid.uuid4().hex * 2, st=status, sa=started)
        )
    ).scalar_one()
    await db_session.commit()
    return row


async def test_a_running_job_that_has_not_moved_is_interrupted(db_session) -> None:
    job_id = await _job(db_session, status="running", started_minutes_ago=30)
    job = await jobs.get(db_session, job_id)
    assert job is not None
    assert jobs.is_interrupted(job) is True
    payload = jobs.view(job)
    assert payload["interrupted"] is True
    assert payload["recoverable"] is True


async def test_a_running_job_that_is_moving_is_not(db_session) -> None:
    job_id = await _job(db_session, status="running", started_minutes_ago=1)
    job = await jobs.get(db_session, job_id)
    assert job is not None
    assert jobs.is_interrupted(job) is False
    assert jobs.view(job)["interrupted"] is False


async def test_a_finished_job_is_never_interrupted(db_session) -> None:
    job_id = await _job(db_session, status="succeeded", started_minutes_ago=600)
    job = await jobs.get(db_session, job_id)
    assert job is not None
    assert jobs.is_interrupted(job) is False


async def test_recover_refuses_a_job_that_is_still_moving(db_session, seeded_user) -> None:
    from pharmaos_api.models import User

    job_id = await _job(db_session, status="running", started_minutes_ago=1)
    actor = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    with pytest.raises(ApiError) as refused:
        await jobs.recover(db_session, job_id=job_id, actor=actor)
    assert refused.value.http_status == 409
