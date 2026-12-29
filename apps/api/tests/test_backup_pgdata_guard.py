"""The restore refuses a target that is not a cluster, before it moves anything.

restore_to_cluster moves every entry of the target aside and deletes the rollback
point after a successful promotion. Pointed at a directory that is not a
PostgreSQL cluster, that is data destruction: the plausible operator error is
`--pgdata <data dir>` instead of `<data dir>/pgdata`, which would take logs/ and
backups/ with it. A cluster always has PG_VERSION; a missing or empty directory
stays allowed for a disaster restore.
"""

from pathlib import Path

import pytest

from pharmaos_api.services import backup_service


def _call(pgdata: Path, backup: Path | None = None) -> dict[str, object]:
    # A path that does not exist: the restore must fail on the backup, not on the target.
    missing_backup = pgdata.parent / "definitely-not-a-backup.pharmaos-backup"
    return backup_service.restore_to_cluster(
        backup or missing_backup,
        pgdata_dir=pgdata,
        live_port=55990,
        staging_port=55991,
    )


def _target_refusal(pgdata: Path) -> str:
    """What the TARGET guard said about this directory ("" = it accepted it).

    The call always fails, because the backup path does not exist. What these tests
    care about is WHY it failed, and that depended on the session keystore: the
    keystore fixture is deliberately shared for the whole session, so once any other
    backup test has generated a key, decrypt_backup gets past the key check and dies
    reading the missing file (FileNotFoundError). Without a key it raises
    BackupKeyMissingError first. Reading the keystore state instead of assuming it is
    what makes these tests independent of file order.
    """
    try:
        _call(pgdata)
    except backup_service.BackupError as exc:
        return str(exc)
    except FileNotFoundError:
        return ""
    raise AssertionError("the restore returned instead of failing on the missing backup")


def test_a_directory_holding_files_is_refused_and_its_files_survive(tmp_path: Path) -> None:
    victim = tmp_path / "not-a-cluster"
    (victim / "subdir").mkdir(parents=True)
    (victim / "important.txt").write_text("owner data", encoding="utf-8")
    (victim / "subdir" / "notes.txt").write_text("more", encoding="utf-8")

    with pytest.raises(backup_service.BackupError) as exc:
        _call(victim)

    message = str(exc.value)
    assert "PG_VERSION" in message
    assert "not a PostgreSQL data directory" in message
    # Nothing moved, nothing deleted, nothing created.
    assert (victim / "important.txt").read_text(encoding="utf-8") == "owner data"
    assert (victim / "subdir" / "notes.txt").is_file()
    assert sorted(p.name for p in victim.iterdir()) == ["important.txt", "subdir"]


def test_a_directory_of_backups_is_refused(tmp_path: Path) -> None:
    """The case that would hurt most: pointing at the data dir, not its pgdata."""
    data_dir = tmp_path / "PharmaOS"
    (data_dir / "backups").mkdir(parents=True)
    (data_dir / "logs").mkdir()
    (data_dir / "backups" / "pharmaos_20261211T000000Z.pharmaos-backup").write_bytes(b"x")

    with pytest.raises(backup_service.BackupError):
        _call(data_dir)

    assert (data_dir / "backups" / "pharmaos_20261211T000000Z.pharmaos-backup").is_file()
    assert (data_dir / "logs").is_dir()


def test_a_file_target_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "a-file"
    target.write_text("not a directory", encoding="utf-8")
    with pytest.raises(backup_service.BackupError) as exc:
        _call(target)
    assert "not a directory" in str(exc.value)
    assert target.read_text(encoding="utf-8") == "not a directory"


def test_a_real_cluster_target_gets_past_the_guard(tmp_path: Path) -> None:
    """With PG_VERSION present the guard allows it and the failure is about the backup."""
    cluster = tmp_path / "pgdata"
    cluster.mkdir()
    (cluster / "PG_VERSION").write_text("17\n", encoding="utf-8")

    assert "PG_VERSION" not in _target_refusal(cluster)  # refused for the backup, not the target


def test_a_missing_directory_is_allowed(tmp_path: Path) -> None:
    """Disaster restore: the cluster is gone, so there is no PG_VERSION to find."""
    assert "not a PostgreSQL data directory" not in _target_refusal(tmp_path / "gone")


def test_an_empty_directory_is_allowed(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    assert "not a PostgreSQL data directory" not in _target_refusal(empty)


def test_a_directory_of_restore_markers_is_allowed(tmp_path: Path) -> None:
    """A crash mid-restore leaves only this module's own markers; recovery owns it."""
    crashed = tmp_path / "pgdata"
    crashed.mkdir()
    (crashed / ".restore-preparing").write_text("1", encoding="utf-8")
    assert "not a PostgreSQL data directory" not in _target_refusal(crashed)
