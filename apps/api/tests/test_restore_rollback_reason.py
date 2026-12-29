"""A restore that is rolled back must not be reported as an invalid backup.

The swap has already happened when the post-restore migration runs, so a
deadline there is undone by restore_to_cluster's own handler. What the operator
then sees decides whether they retry or panic: "the backup is invalid" is wrong
and would send them looking for another file, while "the restore was rolled back,
the device is on its previous database, retrying is safe" is the truth.
"""

from __future__ import annotations

from pharmaos_api.migrations_runner import MigrationError, MigrationTimeoutError
from pharmaos_api.services import backup_service


def _timeout(kind: str = "statement") -> MigrationTimeoutError:
    return MigrationTimeoutError(
        f"migration 20260101000100_slow ran longer than the deadline ({kind}_timeout)",
        version="20260101000100_slow",
        kind=kind,
        deadline_seconds=300,
        statement_head="SELECT pg_sleep(600);",
    )


def test_a_deadline_produces_an_operator_sentence() -> None:
    reason = backup_service._restore_rollback_reason(_timeout())

    assert reason is not None
    assert "rolled back" in reason
    assert "previous database" in reason
    assert "retrying the restore is safe" in reason
    assert "20260101000100_slow" in reason


def test_any_other_failure_keeps_its_own_error() -> None:
    assert backup_service._restore_rollback_reason(MigrationError("bad sql")) is None
    assert backup_service._restore_rollback_reason(RuntimeError("disk gone")) is None


def test_rolled_back_is_a_backup_error_but_not_an_invalid_backup() -> None:
    """It must stay catchable as BackupError, and be distinguishable from it."""

    exc = backup_service.RestoreRolledBackError("rolled back")

    assert isinstance(exc, backup_service.BackupError)
    assert not isinstance(exc, backup_service.BackupIncompatibleError)
