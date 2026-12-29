"""The initdb password file, and what happens when the child cannot read it.

A Windows device failed device-init with "could not open file ... for reading:
Permission denied" on the transient --pwfile under %TEMP%. The code sets no ACL,
so the cause has to come from the environment; these tests pin the behaviour
that turns the next occurrence into a diagnosis instead of a guess:

- the file is read back from this process before the child is spawned, so
  "never readable" and "became unreadable" are distinguishable;
- if the %TEMP% attempt fails, the same secret is written into the product's own
  tree and initdb is retried once, which both diagnoses %TEMP% and fixes it;
- when both attempts fail the raised error carries the identity/ACL report.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pytest

from pharmaos_api.services import backup_service


class _PgBin:
    def resolve(self, name: str) -> Path:
        return Path("/nonexistent/pg") / name


@pytest.fixture()
def staging(tmp_path: Path) -> Path:
    data_root = tmp_path / "PharmaOS"
    (data_root / "logs").mkdir(parents=True)
    staging_dir = data_root / "pgdata-staging"
    staging_dir.mkdir()
    (staging_dir / "leftover").write_text("x", encoding="utf-8")
    return staging_dir


def test_the_secret_is_read_back_before_the_child_runs(monkeypatch, staging, caplog):
    calls: list[list[str]] = []
    monkeypatch.setattr(backup_service, "pg_bin", _PgBin())
    monkeypatch.setattr(backup_service, "_pin_cluster_config", lambda *a, **k: None)

    def fake_run(cmd: list[str], **_kwargs: Any):
        calls.append(cmd)
        return backup_service.subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(backup_service, "_run", fake_run)
    with caplog.at_level("INFO"):
        backup_service._init_staging(staging, db_user="pharmaos", db_password="s3cret")

    assert len(calls) == 1, "a healthy first attempt must not be retried"
    assert "read-back ok" in caplog.text, "the file must be read back before the spawn"


def test_a_temp_failure_is_retried_from_the_product_tree(monkeypatch, staging, caplog):
    calls: list[list[str]] = []
    monkeypatch.setattr(backup_service, "pg_bin", _PgBin())
    monkeypatch.setattr(backup_service, "_pin_cluster_config", lambda *a, **k: None)

    def fake_run(cmd: list[str], **_kwargs: Any):
        calls.append(cmd)
        if len(calls) == 1:
            raise backup_service.BackupError("initdb failed (rc=1): Permission denied")
        return backup_service.subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(backup_service, "_run", fake_run)
    with caplog.at_level("WARNING"):
        backup_service._init_staging(staging, db_user="pharmaos", db_password="s3cret")

    assert len(calls) == 2, "the second attempt is what proves %TEMP% was the problem"
    first_pwfile = Path(calls[0][calls[0].index("--pwfile") + 1])
    second_pwfile = Path(calls[1][calls[1].index("--pwfile") + 1])
    assert ".pg-secret-" in str(first_pwfile), "the secret lives in a directory beside the cluster"
    assert (
        first_pwfile.parent.parent == staging.parent
    ), "the secret directory must sit under the product's data root, not in %TEMP%"
    assert (
        Path(tempfile.gettempdir()) != first_pwfile.parent.parent
    ), "the secret directory must be the product's data root, never the process temp directory"
    assert second_pwfile.parent == staging.parent / "logs", "the retry uses the product's own tree"
    assert (
        not staging.exists() or not (staging / "leftover").exists()
    ), "the failed attempt's staging directory must be cleared before the retry"
    assert "succeeded from" in caplog.text
    assert not second_pwfile.exists(), "the retry secret must be removed afterwards"


def test_both_attempts_failing_carries_the_acl_report(monkeypatch, staging):
    monkeypatch.setattr(backup_service, "pg_bin", _PgBin())
    monkeypatch.setattr(backup_service, "_pin_cluster_config", lambda *a, **k: None)

    def always_fail(cmd: list[str], **_kwargs: Any):
        raise backup_service.BackupError("initdb failed (rc=1): Permission denied")

    monkeypatch.setattr(backup_service, "_run", always_fail)
    with pytest.raises(backup_service.BackupError) as excinfo:
        backup_service._init_staging(staging, db_user="pharmaos", db_password="s3cret")

    message = str(excinfo.value)
    assert "also failed" in message
    assert "mode=" in message or "icacls" in message, "the error must carry the permissions report"


class _FakeSubprocess:
    """Records the whoami/icacls calls the grant makes, and answers them."""

    def __init__(self, icacls_rc: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.icacls_rc = icacls_rc

    def __call__(self, cmd: list[str], **_kwargs: Any):
        self.calls.append(cmd)
        if cmd and cmd[0] == "whoami":
            return backup_service.subprocess.CompletedProcess(
                cmd, 0, b'"desktop-8laol7m\\mosta","S-1-5-21-111-222-333-1001"\r\n', b""
            )
        return backup_service.subprocess.CompletedProcess(cmd, self.icacls_rc, b"", b"")


def test_the_secret_is_granted_to_the_running_account_explicitly(monkeypatch, staging, caplog):
    """A file that is only readable by inheritance is the bug, not the fallback.

    The device that failed showed the secret with SYSTEM and Administrators full
    and the running account only inherited - and the child was denied anyway. The
    fix is an explicit ACE for the account that created it, addressed by SID so no
    account name has to resolve.
    """
    calls: list[list[str]] = []
    monkeypatch.setattr(backup_service, "pg_bin", _PgBin())
    monkeypatch.setattr(backup_service, "_pin_cluster_config", lambda *a, **k: None)
    monkeypatch.setattr(backup_service, "_WINDOWS", True)

    def fake_run(cmd: list[str], **_kwargs: Any):
        calls.append(cmd)
        return backup_service.subprocess.CompletedProcess(cmd, 0, b"", b"")

    fake = _FakeSubprocess()
    monkeypatch.setattr(backup_service, "_run", fake_run)
    monkeypatch.setattr(backup_service.subprocess, "run", fake)

    with caplog.at_level("INFO"):
        backup_service._init_staging(staging, db_user="pharmaos", db_password="s3cret")

    grants = [c for c in fake.calls if c and c[0] == "icacls"]
    assert grants, "the secret must be granted explicitly, not left to inheritance"
    pwfile = calls[0][calls[0].index("--pwfile") + 1]
    assert any(
        g[1] == pwfile and g[3].endswith(":(F)") for g in grants
    ), "the pwfile itself must carry an explicit ACE for the running account"
    assert any(
        "(OI)(CI)F" in g[3] for g in grants
    ), "the directory the secret lives in must carry it too, so the file inherits it"
    assert all("*S-1-5-21-" in g[3] for g in grants), "the SID needs no name resolution"
    assert "granted" in caplog.text


def test_a_failed_grant_does_not_stop_provisioning(monkeypatch, staging, caplog):
    calls: list[list[str]] = []
    monkeypatch.setattr(backup_service, "pg_bin", _PgBin())
    monkeypatch.setattr(backup_service, "_pin_cluster_config", lambda *a, **k: None)
    monkeypatch.setattr(backup_service, "_WINDOWS", True)

    def fake_run(cmd: list[str], **_kwargs: Any):
        calls.append(cmd)
        return backup_service.subprocess.CompletedProcess(cmd, 0, b"", b"")

    fake = _FakeSubprocess(icacls_rc=5)
    monkeypatch.setattr(backup_service, "_run", fake_run)
    monkeypatch.setattr(backup_service.subprocess, "run", fake)

    with caplog.at_level("INFO"):
        backup_service._init_staging(staging, db_user="pharmaos", db_password="s3cret")

    assert len(calls) == 1, "a failed grant must not stop initdb from being attempted"
    assert (
        "grant to" in caplog.text and "rc=5" in caplog.text
    ), "the failure has to be in the log, not silent"
