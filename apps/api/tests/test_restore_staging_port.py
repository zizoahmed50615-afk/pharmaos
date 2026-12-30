"""The restore's staging port: chosen by the OS, retried, and refused in a sentence.

`_restore_to_cluster_locked` never depends on a fixed staging port. It asks the OS for a free
loopback port, re-checks it, and retries `_STAGING_PORT_ATTEMPTS` times before refusing with
"no free loopback port for the staging cluster". Both the retry loop and that refusal carried
`# pragma: no cover - bind race` until 30 December 2026: the code existed, and no test had ever
made either happen. A path that can fail, whose failure sentence nobody has seen produced, is the
kind of thing this repository has spent a day learning to distrust.

These tests make the race happen on purpose by patching the two functions that observe it, so the
retry count and the refusal text are proved rather than hoped for. They stop at the first step that
needs a database: the port is chosen before anything is decrypted or staged.
"""

from pathlib import Path

import pytest

from pharmaos_api.services import backup_service
from pharmaos_api.services.backup_service import BackupError


class _StopAfterPortError(Exception):
    """Raised by the patched decrypt to prove the port block was passed."""


def _stop_at_decrypt(_backup_file: object) -> None:
    raise _StopAfterPortError()


@pytest.fixture()
def _quiet_preflight(monkeypatch: pytest.MonkeyPatch) -> None:
    """Everything before the port choice, made inert.

    The three helpers here inspect the target directory and repair an interrupted swap; neither is
    what these tests are about, and both would need a real cluster.
    """
    monkeypatch.setattr(backup_service, "_refuse_foreign_pgdata_target", lambda _dir: None)
    monkeypatch.setattr(backup_service, "recover_interrupted_swap", lambda _dir: None)
    monkeypatch.setattr(backup_service, "_sweep_stale_staging", lambda _dir: None)


def _restore(pgdata: Path) -> None:
    # The private entry point, called directly: the public wrapper only takes the maintenance lock,
    # and a lock is not what these two assertions are about.
    backup_service._restore_to_cluster_locked(
        Path("unused.pharmaos-backup"),
        pgdata_dir=pgdata,
    )


def test_no_free_port_refuses_with_its_own_sentence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _quiet_preflight: None,
) -> None:
    """Every port is taken: the restore stops before touching anything, and says why."""
    monkeypatch.setattr(backup_service, "_free_staging_port", lambda: 55433)
    monkeypatch.setattr(backup_service, "_port_is_free", lambda _port: False)

    with pytest.raises(BackupError) as caught:
        _restore(tmp_path)

    assert str(caught.value) == "no free loopback port for the staging cluster"


def test_it_retries_and_takes_the_third_free_port(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _quiet_preflight: None,
) -> None:
    """Two collisions, then a free port: the retry loop is what saves the restore."""
    offered = iter([55433, 55434, 55435])
    asked: list[int] = []

    def _free_port() -> int:
        port = next(offered)
        asked.append(port)
        return port

    # The first port the OS offers is already taken, the second too, the third is free.
    taken = {55433, 55434}
    monkeypatch.setattr(backup_service, "_free_staging_port", _free_port)
    monkeypatch.setattr(backup_service, "_port_is_free", lambda port: port not in taken)
    # Stop at the first step that would need a database, and prove the port block was passed.
    monkeypatch.setattr(backup_service, "decrypt_backup", _stop_at_decrypt)

    with pytest.raises(_StopAfterPortError):
        _restore(tmp_path)

    # One initial choice plus two retries: three offers, and the loop stopped at the free one.
    assert asked == [55433, 55434, 55435]
