"""A restore refuses to run under a running API, and says what it found.

The restore replaces the database under whatever is connected to it. The route disposes its own
pool before the swap, but nothing stopped a second process - the desktop app, a till, the scheduled
task - from writing into a cluster that was being moved away, and the result is a mixed state
nobody can reason about afterwards. Disposing a pool is not a lock.

So the CLI's restore asks first: is the API answering on this device's port? If it is, the restore
refuses, names the port and the API, and says what to do. These tests hold the three facts that make
that real:

  * with the API answering, the restore refuses before it touches anything - the cluster is never
    stopped, nothing is staged, nothing is decrypted;
  * with nothing answering, it proceeds past the guard;
  * the route, which IS the API, is not blocked by its own guard.
"""

from pathlib import Path

import pytest

from pharmaos_api.services import backup_service
from pharmaos_api.services.backup_service import BackupError


class _ReachedDecryptError(Exception):
    """Raised by the patched decrypt to prove the guard let the restore through."""


def _stop_at_decrypt(_backup_file: object) -> None:
    raise _ReachedDecryptError()


@pytest.fixture()
def _quiet_preflight(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backup_service, "_refuse_foreign_pgdata_target", lambda _dir: None)
    monkeypatch.setattr(backup_service, "recover_interrupted_swap", lambda _dir: None)
    monkeypatch.setattr(backup_service, "_sweep_stale_staging", lambda _dir: None)


def _restore(pgdata: Path, **kwargs: object) -> None:
    backup_service._restore_to_cluster_locked(
        Path("unused.pharmaos-backup"),
        pgdata_dir=pgdata,
        **kwargs,
    )


def test_a_running_api_refuses_the_restore_and_names_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _quiet_preflight: None,
) -> None:
    monkeypatch.setattr(backup_service, "_api_is_serving", lambda _port: True)
    # If the guard fails to fire, this makes the failure say so rather than stopping a cluster.
    monkeypatch.setattr(
        backup_service,
        "_stop_cluster",
        lambda *_a, **_k: pytest.fail("the restore stopped the cluster despite a running API"),
    )

    with pytest.raises(BackupError) as caught:
        _restore(tmp_path)

    message = str(caught.value)
    assert "the PharmaOS API is running" in message
    assert "127.0.0.1:" in message
    assert "/api/v1/health" in message
    assert "close PharmaOS" in message
    assert "Nothing has been changed" in message


def test_a_stopped_api_lets_the_restore_through(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _quiet_preflight: None,
) -> None:
    monkeypatch.setattr(backup_service, "_api_is_serving", lambda _port: False)
    monkeypatch.setattr(backup_service, "decrypt_backup", _stop_at_decrypt)

    with pytest.raises(_ReachedDecryptError):
        _restore(tmp_path)


def test_the_route_is_not_blocked_by_its_own_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _quiet_preflight: None,
) -> None:
    """The API is serving by definition when the route runs; it must still be able to restore."""
    monkeypatch.setattr(backup_service, "_api_is_serving", lambda _port: True)
    monkeypatch.setattr(backup_service, "decrypt_backup", _stop_at_decrypt)

    with pytest.raises(_ReachedDecryptError):
        _restore(tmp_path, api_is_caller=True)
