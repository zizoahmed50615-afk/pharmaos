"""A restore holds the device maintenance lock itself, not only when the CLI runs it.

The lock used to live in `cli.main`, which wrapped every maintenance command -
including `backup restore`. So a restore started by the CLI was serialised and a
restore started any other way (a second process, a scheduled job, a future route)
was not: two restores ran at once, raced for the same staging port, and the loser
died with `pg_ctl start failed (rc=1) - see /tmp/pharmaos-pg-staging.log`. That is
a broken installation to the person reading it, not "another restore is running".

These tests pin the lock to the operation: while the device lock is held, a
restore refuses with the sentence a pharmacist can act on, and the CLI does not
try to take the lock twice for the same restore.
"""

from __future__ import annotations

import pathlib
import threading

import pytest

from pharmaos_api.maintenance import MaintenanceBusyError, maintenance_lock
from pharmaos_api.services import backup_service


def _bogus_backup(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "not-really.pharmaos-backup"
    path.write_bytes(b"this is not a backup")
    return path


def test_a_restore_refuses_while_another_maintenance_operation_holds_the_device(
    tmp_path: pathlib.Path,
) -> None:
    """The refusal must be the lock's, not the backup parser's.

    Red before the fix: the call walked straight past the lock and failed on the
    archive instead, which is why two restores could run at once.
    """
    # A worker thread, not this thread: the lock's own re-entrancy guard is
    # thread-local, so a thread that opens the lock file itself is the shape a
    # second process has - which is the caller this test is about.
    seen: list[BaseException] = []

    def attempt() -> None:
        try:
            backup_service.restore_to_cluster(
                _bogus_backup(tmp_path), pgdata_dir=tmp_path / "pgdata"
            )
        except BaseException as exc:  # noqa: BLE001 - the point is what the caller sees
            seen.append(exc)

    with maintenance_lock():
        thread = threading.Thread(target=attempt)
        thread.start()
        thread.join(timeout=30)
    assert len(seen) == 1, seen
    assert isinstance(seen[0], MaintenanceBusyError), seen[0]
    assert "another maintenance operation" in str(seen[0])


def test_the_cli_restore_does_not_take_the_lock_twice(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`backup restore` must reach the operation, not die on its own lock.

    The command used to be wrapped by the CLI's lock; the operation now owns it,
    so the CLI must not hold it for this one subcommand. A recursive acquisition
    raises MaintenanceBusyError("recursive ..."), which would make every CLI
    restore fail on a device where nothing else is running.
    """
    from pharmaos_api import cli

    monkeypatch.setattr(cli, "default_data_dir", lambda: tmp_path, raising=False)
    code = cli.main(
        [
            "backup",
            "restore",
            "--file",
            str(_bogus_backup(tmp_path)),
            "--pgdata",
            str(tmp_path / "pgdata"),
        ]
    )
    assert code == 1, "a bad archive is a failed restore (1), not a lock refusal (75)"
