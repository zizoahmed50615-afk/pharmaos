"""Backup subsystem: encrypted at rest, keys bundle included, restore drill
into a scratch DB succeeds, unconfigured cloud is a clean no-op."""

import json
import os
from collections.abc import Iterator
from pathlib import Path

import asyncpg
import pytest

from pharmaos_api.services import backup_service
from tests.drill_db_support import drill_database
from tests.rbac_seed_support import seeded_permission_codes


@pytest.fixture
def drill_db_url() -> Iterator[str]:
    """A disposable database for the restore drill, named for this run.

    A fixed name plus a DROP made it a shared resource: a killed run leaves a
    backend connected, the next DROP waits on it, and the suite wedges before a
    test line prints. The name is this run's, the teardown drops it, and a blocked
    statement fails in two seconds instead of hanging (tests/drill_db_support.py).
    """
    with drill_database("pharmaos_drill") as url:
        yield url


async def test_backup_roundtrip_and_restore_drill(
    tmp_path: Path, seeded_user: dict, drill_db_url: str
) -> None:
    backup_file = backup_service.create_backup(tmp_path)
    assert backup_file.suffix == backup_service.BACKUP_SUFFIX.lstrip(".") or str(
        backup_file
    ).endswith(backup_service.BACKUP_SUFFIX)

    raw = backup_file.read_bytes()
    # Encrypted at rest: no pg_dump magic ("PGDMP") and no obvious plaintext.
    assert b"PGDMP" not in raw
    assert seeded_user["username"].encode() not in raw
    assert b"jwt_private_key_pem" not in raw

    members = backup_service.decrypt_backup(backup_file)
    # recovery_v1: the key bundle is enveloped, not plaintext. This assertion used
    # to name keys.json; the shape changed on purpose and the test says which
    # shape it now expects rather than accepting either.
    assert {"db.dump", backup_service.KEYS_ENVELOPE_FILENAME, "meta.json"} <= set(members)
    assert backup_service.LEGACY_KEYS_FILENAME not in members
    assert b"jwt_private_key_pem" not in members[backup_service.KEYS_ENVELOPE_FILENAME]
    meta = json.loads(members["meta.json"])
    assert meta["keys_envelope"] == backup_service.KEYS_ENVELOPE_VERSION
    archive_id = meta["archive_id"]
    assert (
        archive_id
        and backup_service.keys_envelope_archive_id(members[backup_service.KEYS_ENVELOPE_FILENAME])
        == archive_id
    )
    # The bundle still opens - with the recovery key, and only with it.
    bundle = backup_service.parse_keys_bundle(members, require_db_password=False)
    assert bundle["jwt_private_key_pem"]
    assert members["db.dump"].startswith(b"PGDMP")

    counts = backup_service.restore_drill(backup_file, drill_database_url=drill_db_url)
    assert counts["users"] >= 1  # the seeded user made it through the drill
    # Derived from the seed, never a literal: WAVE 2 keeps adding permissions
    # (this run added cashier.drawer_movement), and a stale literal here has
    # already broken this drill once.
    assert counts["permissions"] == len(seeded_permission_codes())

    # The drill is a recovery test, not only a decrypt test: every business
    # count used by the release runbook must match the source snapshot.
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    try:
        source = {
            "users": int(await conn.fetchval("SELECT COUNT(*) FROM users")),
            "medications": int(await conn.fetchval("SELECT COUNT(*) FROM medications")),
            "invoices": int(await conn.fetchval("SELECT COUNT(*) FROM invoices")),
            "audit_logs": int(await conn.fetchval("SELECT COUNT(*) FROM audit_logs")),
        }
    finally:
        await conn.close()
    assert {key: counts[key] for key in source} == source


def test_tampered_backup_rejected(tmp_path: Path) -> None:
    backup_file = backup_service.create_backup(tmp_path)
    blob = bytearray(backup_file.read_bytes())
    blob[-1] ^= 0x01
    backup_file.write_bytes(bytes(blob))
    with pytest.raises(Exception, match=".*"):
        backup_service.decrypt_backup(backup_file)


def test_cloud_upload_noop_when_unconfigured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.delenv("BACKUP_CLOUD_BUCKET", raising=False)
    backup_file = backup_service.create_backup(tmp_path)
    assert backup_service.upload_to_cloud(backup_file) is False


async def test_backup_checksum_sidecar_written_and_verifies(tmp_path: Path) -> None:
    import hashlib

    backup_file = backup_service.create_backup(tmp_path)
    sidecar = backup_file.with_name(backup_file.name + backup_service.CHECKSUM_SUFFIX)
    assert sidecar.is_file()
    expected = hashlib.sha256(backup_file.read_bytes()).hexdigest()
    assert sidecar.read_text(encoding="ascii").startswith(expected)
    assert backup_service.verify_checksum(backup_file) is True
    # corruption flips the verdict
    corrupted = bytearray(backup_file.read_bytes())
    corrupted[-1] ^= 0x01
    backup_file.write_bytes(bytes(corrupted))
    assert backup_service.verify_checksum(backup_file) is False


def _sealed_archive(tmp_path: Path) -> Path:
    """A real archive with a real sidecar, written without touching a cluster."""
    path = tmp_path / f"pharmaos_corruption{backup_service.BACKUP_SUFFIX}"
    path.write_bytes(backup_service._seal_archive({"meta.json": b"{}", "db.dump": b"dump"}))
    backup_service.write_checksum(path)
    return path


def test_a_damaged_archive_is_named_as_corruption_not_a_wrong_key(tmp_path: Path) -> None:
    """The same bytes the health panel calls backup_corrupt must not read as a key problem.

    A bit flip and a wrong key both end in AES-GCM's InvalidTag, so the restore used to tell an
    operator to import another device's key for a file that was simply damaged. The sidecar needs
    no key and answers that question first.
    """
    path = _sealed_archive(tmp_path)
    damaged = bytearray(path.read_bytes())
    damaged[-1] ^= 0x01
    path.write_bytes(bytes(damaged))

    with pytest.raises(backup_service.BackupCorruptError) as raised:
        backup_service.decrypt_backup(path)
    message = str(raised.value)
    assert "damaged" in message
    assert "not a wrong key" in message
    assert not isinstance(raised.value, backup_service.BackupKeyMismatchError)


def test_a_truncated_archive_is_named_as_truncation(tmp_path: Path) -> None:
    """Too few bytes to hold a nonce and a tag is not a key problem either, sidecar or not."""
    path = tmp_path / f"pharmaos_truncated{backup_service.BACKUP_SUFFIX}"
    path.write_bytes(b"PK\x03\x04 short")

    with pytest.raises(backup_service.BackupCorruptError) as raised:
        backup_service.decrypt_backup(path)
    assert "truncated" in str(raised.value)


def test_an_intact_archive_with_a_wrong_key_still_names_the_key(tmp_path: Path) -> None:
    """The other direction: the new check must not swallow the key mismatch it exists beside."""
    from pharmaos_api.security import keystore

    path = _sealed_archive(tmp_path)
    keystore.delete_secret(keystore.BACKUP_KEY_NAME)
    keystore.ensure_backup_key()

    with pytest.raises(backup_service.BackupKeyMismatchError) as raised:
        backup_service.decrypt_backup(path)
    assert "does not match this backup" in str(raised.value)


def test_retention_keeps_newest_and_removes_sidecars(tmp_path: Path) -> None:
    names = [f"pharmaos_2026010{i}T000000Z{backup_service.BACKUP_SUFFIX}" for i in range(1, 6)]
    for i, name in enumerate(names):
        path = tmp_path / name
        path.write_bytes(b"x" * (10 + i))
        path.with_name(path.name + backup_service.CHECKSUM_SUFFIX).write_text(
            "deadbeef\n", encoding="utf-8"
        )
        os.utime(path, (1_700_000_000 + i * 3600, 1_700_000_000 + i * 3600))

    deleted = backup_service.prune_old_backups(tmp_path, keep=2)

    remaining = sorted(p.name for p in tmp_path.glob(f"*{backup_service.BACKUP_SUFFIX}"))
    assert remaining == names[-2:]
    assert [p.name for p in deleted] == names[:3]
    # sidecars of the pruned copies are gone too; kept ones remain
    assert not (tmp_path / (names[0] + backup_service.CHECKSUM_SUFFIX)).exists()
    assert not (tmp_path / (names[2] + backup_service.CHECKSUM_SUFFIX)).exists()
    assert (tmp_path / (names[3] + backup_service.CHECKSUM_SUFFIX)).is_file()


def test_retention_refuses_to_keep_zero(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        backup_service.prune_old_backups(tmp_path, keep=0)


def test_new_cluster_pins_durability_contract(tmp_path: Path) -> None:
    (tmp_path / "postgresql.conf").write_text("fsync = off\n", encoding="utf-8")

    backup_service._pin_cluster_config(tmp_path, port=55433)

    config = (tmp_path / "postgresql.conf").read_text(encoding="utf-8")
    assert "wal_level = 'replica'" in config
    assert "synchronous_commit = 'on'" in config
    assert "fsync = 'on'" in config
    assert "full_page_writes = 'on'" in config
    assert "port = 55433" in config


def test_secondary_copy_is_atomic_and_checksum_verified(tmp_path: Path) -> None:
    source = tmp_path / "primary" / f"one{backup_service.BACKUP_SUFFIX}"
    secondary = tmp_path / "secondary"
    source.parent.mkdir()
    source.write_bytes(b"fictional backup bytes")

    copied = backup_service.copy_to_secondary(source, secondary)

    assert copied.read_bytes() == source.read_bytes()
    assert backup_service.verify_checksum(copied) is True
    assert not list(secondary.glob("*.tmp"))


def test_resolve_restore_log_dir_prefers_writable_logs_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_root = tmp_path / "ProgramData"
    pgdata = data_root / "pgdata"
    logs_dir = data_root / "logs"
    pgdata.mkdir(parents=True)
    logs_dir.mkdir(parents=True)

    # Simulate read-only data_root while logs_dir remains writable.
    original_writable = backup_service._is_dir_writable
    monkeypatch.setattr(
        backup_service,
        "_is_dir_writable",
        lambda path: False if path == data_root else original_writable(path),
    )

    assert backup_service._resolve_restore_log_dir(pgdata) == logs_dir


def test_recover_interrupted_swap_states(tmp_path: Path) -> None:
    # 1. Legacy sibling pgdata.previous -> pgdata
    legacy_pgdata = tmp_path / "legacy_pgdata"
    legacy_prev = tmp_path / "pgdata.previous"
    legacy_prev.mkdir()
    (legacy_prev / "PG_VERSION").write_text("17\n", encoding="utf-8")
    assert backup_service.recover_interrupted_swap(legacy_pgdata) is True
    assert (legacy_pgdata / "PG_VERSION").is_file()
    assert not legacy_prev.exists()

    # 2. In-place preparing crash (partial move to .pgdata.previous)
    pgdata = tmp_path / "pgdata"
    pgdata.mkdir()
    (pgdata / "postgresql.conf").write_text("port = 5433\n", encoding="utf-8")
    inplace_prev = pgdata / backup_service._INPLACE_PREVIOUS_NAME
    inplace_prev.mkdir()
    (inplace_prev / "PG_VERSION").write_text("17\n", encoding="utf-8")
    (pgdata / backup_service._PREPARING_MARKER_NAME).write_text("1", encoding="utf-8")
    (pgdata / f"{backup_service._STAGING_PREFIX}1234abcd").mkdir()

    assert backup_service.recover_interrupted_swap(pgdata) is True
    assert (pgdata / "PG_VERSION").is_file()
    assert (pgdata / "postgresql.conf").is_file()
    assert not inplace_prev.exists()
    assert not (pgdata / backup_service._PREPARING_MARKER_NAME).exists()
    assert not list(pgdata.glob(f"{backup_service._STAGING_PREFIX}*"))

    # 3. In-place promoting crash (partial new files + full old cluster)
    (pgdata / "PG_VERSION").unlink()
    (pgdata / "postgresql.conf").unlink()
    (pgdata / "partial_new.txt").write_text("partial", encoding="utf-8")
    inplace_prev.mkdir()
    (inplace_prev / "PG_VERSION").write_text("17\n", encoding="utf-8")
    (inplace_prev / "old.txt").write_text("old", encoding="utf-8")
    (pgdata / backup_service._PROMOTING_MARKER_NAME).write_text("1", encoding="utf-8")

    assert backup_service.recover_interrupted_swap(pgdata) is True
    assert not (pgdata / "partial_new.txt").exists()
    assert (pgdata / "old.txt").read_text(encoding="utf-8") == "old"
    assert not inplace_prev.exists()
    assert not (pgdata / backup_service._PROMOTING_MARKER_NAME).exists()

    # 4. Obsolete dir cleanup only (no recovery needed)
    obsolete = pgdata / f"{backup_service._OBSOLETE_PREFIX}deadbeef"
    obsolete.mkdir()
    (obsolete / "junk").write_text("x", encoding="utf-8")
    assert backup_service.recover_interrupted_swap(pgdata) is False
    assert not obsolete.exists()
    assert (pgdata / "old.txt").is_file()


async def test_a_backup_without_its_recovery_key_fails_closed_naming_the_archive(
    tmp_path: Path, seeded_user: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The property the whole split exists for, on a real archive.

    A device that holds the backup key but not the recovery key must refuse and
    say which archive it cannot open - not restore a database whose encrypted
    columns could never be read.
    """
    backup_file = backup_service.create_backup(tmp_path)
    members = backup_service.decrypt_backup(backup_file)
    archive_id = json.loads(members["meta.json"])["archive_id"]

    monkeypatch.setattr(backup_service.keystore, "get_recovery_key", lambda: None)
    with pytest.raises(backup_service.BackupError) as excinfo:
        backup_service.parse_keys_bundle(members)

    assert archive_id in str(excinfo.value)
    assert "recovery key" in str(excinfo.value)


async def test_a_legacy_archive_rewraps_and_then_restores(
    tmp_path: Path, seeded_user: dict, drill_db_url: str
) -> None:
    """The hole survives in the archives a pharmacy already has.

    A legacy archive is readable with the backup key alone; rewrapping writes a
    NEW file whose key bundle is wrapped under the recovery key, leaves the
    original untouched, and that new file still restores.
    """
    fresh = backup_service.create_backup(tmp_path)
    # Rebuild it in the legacy shape: plaintext keys.json, no envelope, no meta marker.
    members = backup_service.decrypt_backup(fresh)
    keys_json = backup_service.keys_from_archive_members(members)[0]
    legacy_members = {
        name: data
        for name, data in members.items()
        if name != backup_service.KEYS_ENVELOPE_FILENAME
    }
    legacy_members[backup_service.LEGACY_KEYS_FILENAME] = json.dumps(keys_json).encode("utf-8")
    meta = json.loads(legacy_members["meta.json"])
    meta.pop("keys_envelope", None)
    meta.pop("archive_id", None)
    legacy_members["meta.json"] = json.dumps(meta).encode("utf-8")
    legacy_file = tmp_path / "legacy.pharmaos-backup"
    legacy_file.write_bytes(backup_service._seal_archive(legacy_members))

    _, was_legacy = backup_service.keys_from_archive_members(
        backup_service.decrypt_backup(legacy_file)
    )
    assert was_legacy is True
    # A legacy archive still restores - that is what keeps old restore points usable.
    legacy_counts = backup_service.restore_drill(legacy_file, drill_database_url=drill_db_url)
    assert legacy_counts["users"] >= 1
    assert legacy_counts["keys_envelope"] == "legacy"

    rewrapped = backup_service.rewrap_archive(legacy_file)

    assert rewrapped != legacy_file and rewrapped.exists()
    assert legacy_file.exists(), "the original restore point is left in place"
    new_members = backup_service.decrypt_backup(rewrapped)
    assert backup_service.LEGACY_KEYS_FILENAME not in new_members
    keys, legacy_after = backup_service.keys_from_archive_members(new_members)
    assert legacy_after is False
    assert keys["jwt_private_key_pem"] == keys_json["jwt_private_key_pem"]
    new_meta = json.loads(new_members["meta.json"])
    assert new_meta["rewrapped_from_legacy"] is True
    assert new_meta["archive_id"]

    counts = backup_service.restore_drill(rewrapped, drill_database_url=drill_db_url)
    assert counts["users"] >= 1
