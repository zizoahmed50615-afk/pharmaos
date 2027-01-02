"""The backup's client tools must match the server, and a mismatch must say so.

A pg_dump older than the server refuses it with rc=1 and a one-line stderr. That reached a
pharmacy as a nightly backup that failed every night, and the failure looked exactly like a
backup that ran: nothing to read, nothing to act on, until the night someone needed a restore.
The gate found it, because the gate runs a PostgreSQL 17 cluster on a machine whose PATH carries
a 14 client.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharmaos_api import pg_bin
from pharmaos_api.services import backup_service


def test_a_client_older_than_the_server_is_refused_before_anything_runs(monkeypatch) -> None:
    monkeypatch.setattr(pg_bin, "resolve", lambda tool: Path("/usr/bin") / tool)
    monkeypatch.setattr(pg_bin, "version_major", lambda path: 14)
    with pytest.raises(backup_service.BackupError) as excinfo:
        backup_service._client_tool("pg_dump", server_major=17)
    message = str(excinfo.value)
    # Both versions named, and what to do about it: an operator can act on this line.
    assert "pg_dump 14" in message
    assert "PostgreSQL 17" in message
    assert "PG_BIN_DIR" in message
    assert "Nothing was run" in message


def test_a_matching_client_is_used(monkeypatch) -> None:
    monkeypatch.setattr(pg_bin, "resolve", lambda tool: Path("/opt/pg17/bin") / tool)
    monkeypatch.setattr(pg_bin, "version_major", lambda path: 17)
    assert backup_service._client_tool("pg_dump", server_major=17) == Path("/opt/pg17/bin/pg_dump")


def test_an_unreadable_client_version_does_not_block_a_backup(monkeypatch) -> None:
    """A --version that does not parse is not evidence of a mismatch; the dump decides."""
    monkeypatch.setattr(pg_bin, "resolve", lambda tool: Path("/usr/bin") / tool)
    monkeypatch.setattr(pg_bin, "version_major", lambda path: None)
    assert backup_service._client_tool("pg_dump", server_major=17) == Path("/usr/bin/pg_dump")


def test_create_backup_refuses_on_mismatch_and_never_calls_pg_dump(monkeypatch, tmp_path) -> None:
    """The check is in create_backup's path, not only in the helper: nothing is dumped."""
    monkeypatch.setattr(backup_service, "_server_facts", lambda url: {"postgres_major": 17})
    monkeypatch.setattr(pg_bin, "resolve", lambda tool: Path("/usr/bin") / tool)
    monkeypatch.setattr(pg_bin, "version_major", lambda path: 14)
    calls: list[list[str]] = []
    monkeypatch.setattr(backup_service, "_run", lambda cmd, **kw: calls.append(cmd))

    with pytest.raises(backup_service.BackupError) as excinfo:
        backup_service.create_backup(tmp_path, database_url="postgresql://x/y")

    assert "pg_dump 14" in str(excinfo.value)
    assert calls == [], "pg_dump was invoked despite a version mismatch"


def test_the_job_records_a_failure_where_the_alert_reads_it(monkeypatch, tmp_path) -> None:
    """Who finds out: the `backup_failed` alert, because the job writes the failure record.

    The nightly task used to call create_backup directly, which raises and records nothing - so a
    device whose pg_dump was too old failed every night and the alert never fired, because the
    record it reads was never written. The task now goes through the job, and this is the job's
    half of that: the failure is recorded, then re-raised so the caller still sees it.
    """
    monkeypatch.setattr(
        backup_service,
        "create_backup",
        lambda *a, **k: (_ for _ in ()).throw(
            backup_service.BackupError("pg_dump 14 vs server 17")
        ),
    )

    with pytest.raises(backup_service.BackupError):
        backup_service.create_backup_job(tmp_path, cloud=False)

    recorded = "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.json"))
    assert (
        "pg_dump 14" in recorded
    ), "the failure was not recorded where the backup_failed alert reads"


def test_the_nightly_task_goes_through_the_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The nightly task RUNS and calls the job, not create_backup.

    This used to read the source and say so, because celery was not installed. Reading
    the source cannot tell whether the task is registered, whether its body executes, or
    whether the job it calls is the one that records a failure - and the record is what
    the backup_failed alert reads. With the `cloud` extra installed (see
    tests/test_gate_environment.py, which fails without it) the task is executed here.
    """
    # A box without celery cannot execute the task, and that is a missing capability rather than a
    # wrong wiring - so it skips with the reason and points at the test whose JOB is to be red on
    # such a box. A silent skip would be as bad as the source-reading version this replaced.
    pytest.importorskip(
        "celery",
        reason=(
            "celery is not installed in this environment, so the nightly task cannot be executed; "
            "test_gate_environment.py::test_celery_is_installed_and_the_nightly_task_is_wired names "  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
            "the fix (the `cloud` extra)"
        ),
    )
    from pharmaos_api import celery_app as worker

    calls: dict[str, object] = {}

    def fake_job(destination: object, *, cloud: bool = False) -> dict[str, object]:
        calls["destination"] = destination
        calls["cloud"] = cloud
        return {"file_name": "pharmaos-2026-12-16.dump", "cloud_uploaded": False}

    monkeypatch.setattr(backup_service, "create_backup_job", fake_job)
    monkeypatch.setenv("BACKUP_PATH", str(tmp_path))

    returned = worker.daily_backup_task()

    assert calls == {"destination": tmp_path, "cloud": True}, (
        "the nightly task did not go through create_backup_job with the cloud copy on: " f"{calls}"
    )
    assert returned == str(tmp_path / "pharmaos-2026-12-16.dump")
