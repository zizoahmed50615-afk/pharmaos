"""Encrypted database backup, safe cluster-level restore, one-way cloud copy.

Design (CLAUDE.md + installer decisions 9/10/11):
- pg_dump (custom format) + an EMERGENCY COPY of the keystore keys (JWT pair,
  field-encryption key, and the DB password) are bundled into a tar archive,
  encrypted as ONE AES-256-GCM blob with the INDEPENDENT backup key. Without
  the key copy a lost device would make restore impossible; with the DB
  password included, cross-device recovery is self-contained (DPAPI keys are
  not portable — the backup envelope is the transport).
- One-way cloud copy: upload-only to a Supabase Storage bucket
  (BACKUP_CLOUD_BUCKET) using SUPABASE_URL + SUPABASE_ANON_KEY with an
  insert-only storage policy. The device never holds the service-role key and
  never gains read/delete on the bucket — device theft cannot reach history.
- Restore drill: decrypt -> pg_restore into a scratch database -> sanity
  checks. "A backup that was never restored is not a backup."
- Device restore is CLUSTER-LEVEL and fail-safe (restore_to_cluster): a
  staging cluster is built and verified FIRST — the live cluster is only
  swapped in after verification passes, with pgdata.previous as the rollback
  point. A failure at any step leaves the running device untouched.

The backup key itself must be exported ONCE by the owner (CLI: backup
export-key) and kept offline — it is the recovery root. Restoring on a fresh
device requires `backup import-key` FIRST (never as a command-line argument);
restore never silently generates a key (decision 10).
"""

import asyncio
import ctypes
import datetime as dt
import hashlib
import io
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import quote, urlparse

import asyncpg
import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from pharmaos_api import __version__, pg_bin
from pharmaos_api.config import session_server_settings
from pharmaos_api.maintenance import maintenance_lock
from pharmaos_api.security import keystore
from pharmaos_api.services import db_roles
from pharmaos_api.utils_async import run_coro_sync

logger = logging.getLogger(__name__)

_NONCE_SIZE = 12
_BACKUP_CONTEXT = b"pharmaos.backup.v1"

# ── the keys envelope (recovery_v1) ────────────────────────────────────────────
#
# Today the archive carries keys.json - JWT pair, field-encryption key, database
# password, clock HMAC key - sealed under the same backup key as db.dump. Whoever
# takes the file therefore holds the key to every encrypted column inside it, so a
# stolen backup and a stolen database are the same theft.
#
# From recovery_v1 the key bundle is wrapped under a key DERIVED from a separate
# recovery key that is never in the archive, and that key lives on paper in the
# pharmacy's safe. The archive id is in the header in the clear because a restore
# has to name the archive it belongs to before it can ask for the right key.
#
# Layout:  MAGIC | id_len(1) | archive_id | nonce(12) | AESGCM(key, keys_json)
# AAD is the whole header, so an edited archive id fails closed rather than
# deriving a wrong key and reporting a corrupt archive.
KEYS_ENVELOPE_VERSION = "recovery_v1"
KEYS_ENVELOPE_MAGIC = b"PHARMAOSKEYS\x01"
KEYS_ENVELOPE_FILENAME = "keys.json.enc"
LEGACY_KEYS_FILENAME = "keys.json"
_KEYS_ENVELOPE_INFO = b"pharmaos.backup.keys.v1"


def new_archive_id() -> str:
    """A fresh archive identifier; it is public and travels in the header."""

    return uuid.uuid4().hex


def _recovery_wrap_key(recovery_key: bytes, archive_id: str) -> bytes:
    """HKDF(recovery_key) bound to this archive, so one leak is one archive."""

    if not recovery_key:
        raise BackupError("no recovery key — the archive's keys cannot be unwrapped")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=archive_id.encode("utf-8"),
        info=_KEYS_ENVELOPE_INFO,
    ).derive(recovery_key)


def wrap_keys_for_archive(keys_json: bytes, recovery_key: bytes, archive_id: str) -> bytes:
    """Seal the key bundle under the recovery key for one archive."""

    header = KEYS_ENVELOPE_MAGIC + bytes([len(archive_id)]) + archive_id.encode("utf-8")
    nonce = os.urandom(_NONCE_SIZE)
    ciphertext = AESGCM(_recovery_wrap_key(recovery_key, archive_id)).encrypt(
        nonce, keys_json, header
    )
    return header + nonce + ciphertext


def keys_envelope_archive_id(blob: bytes) -> str:
    """The archive id from an envelope header, without needing the key.

    This is what lets a restore say "this archive is <id>, and I am missing the
    recovery key for it" instead of "corrupt file".
    """

    if not blob.startswith(KEYS_ENVELOPE_MAGIC):
        raise BackupError("keys envelope has no recognisable header — not a recovery_v1 archive")
    start = len(KEYS_ENVELOPE_MAGIC)
    if len(blob) < start + 1:
        raise BackupError("keys envelope header is truncated")
    id_len = blob[start]
    id_start = start + 1
    id_end = id_start + id_len
    if len(blob) < id_end + _NONCE_SIZE:
        raise BackupError("keys envelope header is truncated")
    try:
        return blob[id_start:id_end].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BackupError("keys envelope header is not valid UTF-8") from exc


def unwrap_keys_from_archive(blob: bytes, recovery_key: bytes) -> bytes:
    """Open a keys envelope, failing closed and naming what is missing."""

    archive_id = keys_envelope_archive_id(blob)
    header_len = len(KEYS_ENVELOPE_MAGIC) + 1 + len(archive_id)
    header = blob[:header_len]
    nonce = blob[header_len : header_len + _NONCE_SIZE]
    ciphertext = blob[header_len + _NONCE_SIZE :]
    if not recovery_key:
        raise BackupError(
            f"archive {archive_id} needs its recovery key to restore — "
            "no recovery key was supplied and none is on this device"
        )
    try:
        return AESGCM(_recovery_wrap_key(recovery_key, archive_id)).decrypt(
            nonce, ciphertext, header
        )
    except InvalidTag as exc:
        raise BackupError(
            f"archive {archive_id}: the recovery key does not open this archive's keys "
            "— wrong recovery key, or the header was altered"
        ) from exc


BACKUP_SUFFIX = ".pharmaos-backup"
CHECKSUM_SUFFIX = ".sha256"
STATUS_FILENAME = "backup_status.json"
BACKUP_FORMAT = "pharmaos.backup.v1"


# Newest schema this runtime understands: a backup from a NEWER device must be
# rejected, not half-restored.
#
# This is READ from the migrations the runtime ships rather than kept beside them
# as a copy. It used to be a hand-written constant, and it drifted: a migration
# landed without it, and the product then refused its own backup on the newest
# build - "backup schema ... is NEWER than this runtime supports - upgrade
# PharmaOS first" - while the guard that would have caught it sat in a file no
# run included. A value that is a read of the tree cannot disagree with the tree.
def _shipped_schema_version() -> str:
    from pharmaos_api.migrations_runner import default_migrations_dir

    names = [path.stem.split("_")[0] for path in default_migrations_dir().glob("*.sql")]
    newest = max(names) if names else ""
    if not newest:
        # Not a silent zero: a runtime with no migrations cannot say what it
        # supports, and an empty version would compare as older than everything.
        raise RuntimeError(
            "no migrations found next to this runtime; cannot determine the "
            f"schema it supports (looked in {default_migrations_dir()})"
        )
    return newest


SUPPORTED_SCHEMA_VERSION = _shipped_schema_version()
# PG 17 per docs/versions.md — pg_restore/dump are major-locked.
EXPECTED_PG_MAJOR = 17
LIVE_PORT = 5433
STAGING_PORT = 55433
_READY_TIMEOUT_SECONDS = 30


def _as_major(value: object) -> int | None:
    """The server major from _server_facts, which stores it as an int or not at all."""
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class BackupError(RuntimeError):
    """Backup/restore failed (decryption, members, verification)."""


class BackupKeyMissingError(BackupError):
    """No backup key in the keystore — `backup import-key` has not run."""


class BackupKeyMismatchError(BackupError):
    """The stored backup key does not decrypt this backup."""


class RestoreRolledBackError(BackupError):
    """The swap happened, a post-promotion step failed, and the device was put back.

    Separate from BackupError on purpose: the backup itself was valid, so a
    caller must not report it as an invalid backup (422). The message says what
    failed and that the device is on its previous database, because that is the
    one thing the operator needs to know before retrying.
    """


class BackupIncompatibleError(BackupError):
    """The backup is not compatible with this runtime (format/PG major/schema)."""


def _database_url() -> str:
    from pharmaos_api.config import get_settings

    return get_settings().resolved_database_url


def default_backup_dir() -> Path:
    """Device: <data dir>/backups. Dev/CI: BACKUP_PATH or ./backups."""
    from pharmaos_api.config import default_data_dir, is_production_process

    if is_production_process():
        return default_data_dir() / "backups"
    env = os.environ.get("BACKUP_PATH")
    return Path(env) if env else Path("./backups")


def _run(
    cmd: list[str], *, input: bytes | None = None, timeout: int = 600
) -> subprocess.CompletedProcess[bytes]:
    """Run a postgres client tool; raise with its stderr - and its stdout - on failure.

    Both streams, because they answer different halves of one question. initdb writes
    ``creating directory <target> ...`` to STDOUT before it tries, and its complaint to
    STDERR; the failure carried only stderr, so the target it was actually working on was
    the one fact the message did not contain. On 24 Dec 2026 that gap cost a suite cycle:
    initdb was handed ``<test>/source`` and named ``<test>`` in its message, and nobody
    could say whether the argument or initdb's reporting was the odd one.
    """
    # THE ARGV IS LOGGED too, but the log is not the instrument: pytest captures at
    # WARNING, so the INFO lines written for this failure printed nothing in the run that
    # had them. Everything the failure needs travels in the exception text.
    logger.info("exec argv: %r", cmd)
    result = subprocess.run(  # noqa: S603
        cmd, capture_output=True, check=False, input=input, timeout=timeout
    )
    if result.returncode != 0:
        stderr_head = result.stderr.decode(errors="replace")[:500]
        stdout_tail = result.stdout.decode(errors="replace")[-400:].strip()
        detail = f"{stderr_head} | stdout: {stdout_tail}" if stdout_tail else stderr_head
        raise BackupError(f"{cmd[0]} failed (rc={result.returncode}): {detail}")
    return result


def _keys_bundle() -> bytes:
    """Emergency key copy: JWT pair + field key + DB password + clock key.

    The clock HMAC key joins the envelope (P4 §M2) so a cross-device restore
    heals instead of ending in key_lost. Absent only on devices that never
    activated/rotated one yet (null tolerated on read for old backups).
    """
    private_pem, public_pem = keystore.ensure_jwt_keypair()
    field_key = keystore.ensure_encryption_key()
    clock_key = keystore.get_clock_hmac_key()
    return json.dumps(
        {
            "jwt_private_key_pem": private_pem,
            "jwt_public_key_pem": public_pem,
            "encryption_key_hex": field_key.hex(),
            "db_password": keystore.get_db_password(),
            "clock_hmac_key_hex": clock_key.hex() if clock_key is not None else None,
        }
    ).encode("utf-8")


#: THE TABLES A RESTORE ACCOUNTS FOR. A schema gate says the tables exist; a count says the
#: rows arrived. Every one of these exists in 1.0, and a table missing on either side is reported
#: rather than counted as zero, because "the table is gone" and "the table is empty" need
#: different actions.
RESTORE_TOTAL_TABLES = (
    "users",
    "permissions",
    "installation_state",
    "medications",
    "batches",
    "stock_movements",
    "sales",
    "suppliers",
    "customers",
)


def totals_mismatch(recorded: object, staged: object) -> dict[str, tuple[object, object]] | None:
    """Which tables disagree, `{}` when every one agrees, None when nothing was recorded.

    None is NOT a pass: an archive taken before 2 Jan 2027 carries no totals, so the restore can
    report the counts were not measured and must not imply they matched. A table the archive counted
    and the restored cluster does not have is a mismatch, not a zero.
    """
    if not isinstance(recorded, dict) or not recorded or not isinstance(staged, dict):
        return None
    return {
        table: (count, staged.get(table))
        for table, count in recorded.items()
        if staged.get(table) != count
    }


async def _table_counts(conn: object, tables: tuple[str, ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in tables:
        present = await conn.fetchval(  # type: ignore[attr-defined]
            "SELECT to_regclass($1) IS NOT NULL", f"public.{table}"
        )
        if present:
            # noqa: S608 - the table name comes from RESTORE_TOTAL_TABLES, a module constant,
            # never from input; an identifier cannot be a query parameter.
            counts[table] = int(
                await conn.fetchval(  # type: ignore[attr-defined]
                    f"SELECT COUNT(*) FROM public.{table}"  # noqa: S608
                )
                or 0
            )
    return counts


def _source_totals(url: str) -> dict[str, int]:
    """What the source database held when the archive was taken.

    Read at creation and stored in meta.json, because the archive is the only thing a
    replacement device has: after the swap the source is gone, and a restore that cannot say
    "these are the same rows" can only say "this looks plausible". Best effort - a source that
    cannot be read produces no totals, and the restore reports them NOT MEASURED rather than
    inventing a match.
    """

    async def _q() -> dict[str, int]:
        try:
            conn = await asyncpg.connect(url, timeout=10, server_settings=session_server_settings())
        except Exception:
            logger.warning("could not read source totals; the archive carries none", exc_info=True)
            return {}
        try:
            return await _table_counts(conn, RESTORE_TOTAL_TABLES)
        except Exception:
            logger.warning("could not count the source tables", exc_info=True)
            return {}
        finally:
            await conn.close()

    return run_coro_sync(_q())


def _server_facts(url: str) -> dict[str, object]:
    """{postgres_major, schema_version} of the server behind `url` (best
    effort — None when unreachable/pre-migration; the compatibility gate
    treats unknown as unverifiable)."""

    async def _q() -> dict[str, object]:
        facts: dict[str, object] = {"postgres_major": None, "schema_version": None}
        try:
            conn = await asyncpg.connect(url, timeout=10, server_settings=session_server_settings())
        except Exception:
            return facts
        try:
            num = await conn.fetchval("SELECT current_setting('server_version_num')::int")
            if num is not None:
                facts["postgres_major"] = int(num) // 10000
            try:
                version = await conn.fetchval("SELECT MAX(version) FROM _pharmaos_migrations")
                if version is not None:
                    # versions are stored as full file stems
                    # (YYYYMMDDHHMMSS_description) — compare on the numeric
                    # stamp prefix only.
                    facts["schema_version"] = str(version).split("_", 1)[0]
            except Exception:  # table missing on a pre-migration cluster
                logger.debug("no _pharmaos_migrations on the backed-up cluster")
        finally:
            await conn.close()
        return facts

    return run_coro_sync(_q())


def _erasure_facts(url: str) -> dict[str, object]:
    """How many erasures this database has performed, and when the last one ran.

    A BACKUP IS A SNAPSHOT OF FORGETTING TOO (plan 4.13, decided 30 Dec 2026). Restoring a copy
    taken before somebody was erased puts the person back: the name, the phone and the national id
    return to a database the pharmacy already told them were gone. Nothing can prevent that - an
    old file is an old file - so the product does the two things it can: every archive RECORDS the
    erasure state it was taken at, and a restore that would undo an erasure SAYS SO, with both
    dates, instead of reporting a clean success.

    Best effort, like `_server_facts`: an unreachable or pre-migration cluster answers unknown
    rather than failing a backup.
    """

    async def _q() -> dict[str, object]:
        facts: dict[str, object] = {"count": None, "last_at": None}
        try:
            conn = await asyncpg.connect(url, timeout=10, server_settings=session_server_settings())
        except Exception:
            return facts
        try:
            count = await conn.fetchval("SELECT COUNT(*) FROM subject_erasure_events")
            last = await conn.fetchval("SELECT MAX(performed_at) FROM subject_erasure_events")
            facts["count"] = int(count) if count is not None else 0
            facts["last_at"] = last.isoformat() if last is not None else None
        except Exception:  # table missing on a pre-migration cluster
            logger.debug("no subject_erasure_events on the backed-up cluster")
        finally:
            await conn.close()
        return facts

    return run_coro_sync(_q())


def erasure_restore_warning(meta: dict[str, object], *, live_url: str) -> dict[str, object] | None:
    """The erasure this restore would undo, or None when it undoes none.

    Read before the swap, reported after it. A warning that stops the restore would be wrong -
    the owner restoring a backup is usually recovering from a worse problem, and refusing leaves
    them with no data at all. What must not happen is a silent success.
    """
    backup_erasure = meta.get("erasures")
    if not isinstance(backup_erasure, dict):
        return {
            "known": False,
            "reason": "the archive does not record its erasure state (taken by an older build)",
        }
    live = _erasure_facts(live_url)
    backup_last = backup_erasure.get("last_at")
    live_last = live.get("last_at")
    if live_last is None:
        return None
    if backup_last is not None and str(backup_last) >= str(live_last):
        return None
    return {
        "known": True,
        "backup_last_erasure_at": backup_last,
        "device_last_erasure_at": live_last,
        "device_erasure_count": live.get("count"),
        "backup_erasure_count": backup_erasure.get("count"),
        "message": (
            "This archive was taken before an erasure performed on this device. Restoring it "
            "brings back the identity of a person whose erasure was recorded, and the audit trail "
            "of that erasure is in the archive only up to the date it was taken."
        ),
    }


def _client_tool(tool: str, *, server_major: int | None) -> Path:
    """Resolve a client binary and refuse it when its major version cannot talk to the server.

    pg_dump and pg_restore are major-locked: a 14 client refuses a 17 server with
    "server version: 17.11; pg_dump version: 14.25" and rc=1. That reached a pharmacy as a
    nightly backup that failed every night with a raw rc=1, which is indistinguishable from
    having no backup at all until the night someone needs a restore. So the check is made
    before the dump, and the message names both versions and what to do about them.

    Resolution still goes through pg_bin: PG_BIN_DIR (the bundled device binaries) wins over
    PATH, so a device uses the client it shipped rather than whatever the machine happens to carry.
    """
    path = pg_bin.resolve(tool)
    client_major = pg_bin.version_major(path)
    if server_major is not None and client_major is not None and client_major != server_major:
        raise BackupError(
            f"{tool} {client_major} cannot work against a PostgreSQL {server_major} server: the "
            f"client tools must match the server's major version ({path}). Install the "
            f"PostgreSQL {server_major} client tools, or point PG_BIN_DIR at the bundled "
            f"PostgreSQL {server_major} binaries. Nothing was run."
        )
    return path


def create_backup(backup_dir: Path, *, database_url: str | None = None) -> Path:
    """Produce an encrypted backup file and return its path."""
    url = database_url or _database_url()
    backup_dir.mkdir(parents=True, exist_ok=True)

    # The server is asked first so the client can be checked against it before anything runs.
    facts = _server_facts(url)
    dump_cmd = _client_tool("pg_dump", server_major=_as_major(facts.get("postgres_major")))
    dump = _run([str(dump_cmd), "--format=custom", "--dbname", url]).stdout

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w") as tar:

        def _add(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = int(dt.datetime.now(dt.UTC).timestamp())
            tar.addfile(info, io.BytesIO(data))

        # recovery_v1: the key bundle is wrapped under the RECOVERY key, which is
        # a second secret that never enters this file. The archive still opens
        # only with the backup key for db.dump, so a stolen archive plus the
        # device that made it is no longer enough to read an encrypted column.
        archive_id = new_archive_id()
        _add("db.dump", dump)
        _add(
            KEYS_ENVELOPE_FILENAME,
            wrap_keys_for_archive(_keys_bundle(), keystore.ensure_recovery_key(), archive_id),
        )
        _add(
            "meta.json",
            json.dumps(
                {
                    "created_at": dt.datetime.now(dt.UTC).isoformat(),
                    "format": BACKUP_FORMAT,
                    "app_version": __version__,
                    "schema_version": facts["schema_version"],
                    "postgres_major": facts["postgres_major"],
                    "keys_envelope": KEYS_ENVELOPE_VERSION,
                    "archive_id": archive_id,
                    # WHAT THE PHARMACY HAD FORGOTTEN WHEN THIS FILE WAS TAKEN (plan 4.13). Read
                    # here, at creation, because it cannot be read later: the archive is the only
                    # thing a new device has, and the number it carries is what tells a restore
                    # whether it is about to undo an erasure.
                    "erasures": _erasure_facts(url),
                    # THE ROWS THIS ARCHIVE HOLDS, so a restore can prove it moved them all rather
                    # than prove the tables exist. A count is the cheapest question with a
                    # yes-or-no answer, and it is the one «مطابقة المجاميع» asks for.
                    "totals": _source_totals(url),
                }
            ).encode("utf-8"),
        )

    nonce = os.urandom(_NONCE_SIZE)
    blob = nonce + AESGCM(keystore.ensure_backup_key()).encrypt(
        nonce, tar_buf.getvalue(), _BACKUP_CONTEXT
    )

    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    out_path = backup_dir / f"pharmaos_{stamp}{BACKUP_SUFFIX}"
    # Two backups inside the same second (a retry after a failed upload, a
    # manual backup right after the scheduled one) would otherwise share a name
    # and silently REPLACE the first file — losing a restore point while the job
    # still reports success. Suffix instead of overwrite.
    if out_path.exists():
        out_path = backup_dir / f"pharmaos_{stamp}-{uuid.uuid4().hex[:6]}{BACKUP_SUFFIX}"
    temporary = out_path.with_name(f".{out_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(blob)
        os.chmod(temporary, 0o600)
        os.replace(temporary, out_path)
        write_checksum(out_path)
    finally:
        temporary.unlink(missing_ok=True)
    logger.info("Backup created: %s (%d bytes)", out_path, len(blob))
    return out_path


def _write_backup_status(backup_dir: Path, payload: dict[str, object]) -> None:
    """Atomically record the latest backup job outcome without secrets."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / STATUS_FILENAME
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def record_backup_success(
    backup_dir: Path,
    backup_file: Path,
    *,
    secondary_file: Path | None = None,
    secondary_verified: bool | None = None,
) -> None:
    """Record a successful primary backup for operators and diagnostics.

    The second destination is part of the record (Wave 1 §2): a job whose
    USB/external-disk copy failed is not a success, and the health screen must
    be able to say which of the two destinations holds the newest file.
    """
    try:
        _write_backup_status(
            backup_dir,
            {
                "status": "success",
                "completed_at": dt.datetime.now(dt.UTC).isoformat(),
                "backup_file": backup_file.name,
                "secondary_file": secondary_file.name if secondary_file else None,
                "secondary_verified": secondary_verified,
                "error": None,
            },
        )
    except OSError:
        logger.exception("Could not write backup success status in %s", backup_dir)


def record_backup_failure(backup_dir: Path, error: BaseException) -> None:
    """Record a failed scheduled/manual backup without exposing secrets."""
    try:
        _write_backup_status(
            backup_dir,
            {
                "status": "failure",
                "completed_at": dt.datetime.now(dt.UTC).isoformat(),
                "backup_file": None,
                "error": str(error)[:500],
            },
        )
    except OSError:
        logger.exception("Could not write backup failure status in %s", backup_dir)


def create_backup_job(
    backup_dir: Path, *, cloud: bool, database_url: str | None = None
) -> dict[str, object]:
    """Run one complete manual/scheduled backup job.

    The caller owns the device-wide maintenance lock. Keeping the lock at the
    caller lets the CLI and HTTP route share exactly the same job without
    acquiring the non-recursive lock twice.

    ``database_url`` is the role the dump runs as. The upgrade gate passes the
    owner connection, because a dump has to read every schema and the serving role
    deliberately cannot: run 49334440546's pre-upgrade backup failed with
    "permission denied for schema ref" and blocked the very migration that grants
    that schema, so an existing device could never upgrade past it.
    """

    from pharmaos_api.config import get_settings

    try:
        backup_file = create_backup(backup_dir, database_url=database_url)
        if not verify_checksum(backup_file):
            raise BackupError("backup checksum verification failed")

        settings = get_settings()
        secondary_file: Path | None = None
        secondary_verified: bool | None = None
        if settings.backup_secondary_path:
            # A second destination only counts once its copy has been read
            # back and hashed: a USB stick that fills up mid-copy leaves a
            # plausible-looking file, and only the hash catches that.
            secondary_file = copy_to_secondary(backup_file, settings.backup_secondary_path)
            secondary_verified = verify_checksum(secondary_file)
            if not secondary_verified:
                raise BackupError(
                    f"secondary backup copy failed checksum verification ({secondary_file})"
                )
        uploaded = upload_to_cloud(backup_file) if cloud else False
        deleted = prune_old_backups(backup_dir, keep=settings.backup_keep_count)
        pruned_secondary: list[Path] = []
        if settings.backup_secondary_path:
            pruned_secondary = prune_old_backups(
                settings.backup_secondary_path.expanduser(), keep=settings.backup_keep_count
            )
        record_backup_success(
            backup_dir,
            backup_file,
            secondary_file=secondary_file,
            secondary_verified=secondary_verified,
        )
        return {
            "file_name": backup_file.name,
            "size_bytes": backup_file.stat().st_size,
            "sha256": hashlib.sha256(backup_file.read_bytes()).hexdigest(),
            "secondary_file_name": secondary_file.name if secondary_file else None,
            "secondary_verified": secondary_verified,
            "cloud_uploaded": uploaded,
            "pruned_count": len(deleted),
            "secondary_pruned_count": len(pruned_secondary),
        }
    except Exception as exc:
        record_backup_failure(backup_dir, exc)
        raise


def pre_migration_backup_hook(
    *, hold_maintenance_lock: bool
) -> Callable[[list[str]], Awaitable[None]]:
    """Build the ``before_pending`` hook for the migration runner (R-05).

    Takes a full encrypted, checksum-verified backup before an upgrade touches
    the schema. ``hold_maintenance_lock`` is True when the caller does NOT
    already own the device-wide lock (API boot); the CLI ``migrate`` command
    holds it itself, and the lock is not re-entrant.
    """

    def _job(pending: list[str]) -> None:
        from pharmaos_api.config import get_settings

        if not get_settings().pre_migration_backup:
            # NOT A SETTING A DEVICE MAY CARRY. "Every upgrade path takes a backup" is the
            # acceptance, and a configuration flag that turns it off is a hole in it: the only
            # thing between a failed migration and a pharmacy with no way back. Development keeps
            # the escape hatch, because a test suite that dumps a database per migration is a
            # suite nobody runs; production refuses to apply anything.
            from pharmaos_api.config import is_production_process

            if is_production_process():
                raise BackupError(
                    "the pre-upgrade backup is switched off on this device "
                    "(PRE_MIGRATION_BACKUP=false) and it is running in production. Every upgrade "
                    f"path must take a backup before it touches the schema: refusing to apply "
                    f"{len(pending)} migration(s). Remove the setting and run the upgrade again."
                )
            logger.warning(
                "pre-migration backup DISABLED by configuration; applying %d migration(s) "
                "without a safety backup",
                len(pending),
            )
            return
        logger.info("taking pre-migration backup before applying %d migration(s)", len(pending))
        backup_dir = default_backup_dir()
        from pharmaos_api.services import upgrade_gate

        try:
            if hold_maintenance_lock:
                from pharmaos_api.maintenance import maintenance_lock

                with maintenance_lock():
                    result = create_backup_job(backup_dir, cloud=False)
            else:
                result = create_backup_job(backup_dir, cloud=False)
        except Exception as exc:
            # Record it for readiness before the runner wraps it in MigrationError
            # and the boot path deliberately carries on with the old schema: this
            # is the only place the reason survives for the installer to read.
            upgrade_gate.record_backup_failure(str(exc))
            raise
        logger.info("pre-migration backup ready: %s", result["file_name"])

    async def _hook(pending: list[str]) -> None:
        # create_backup shells out to pg_dump and blocks: keep the loop free.
        await asyncio.to_thread(_job, pending)

    return _hook


def write_checksum(backup_file: Path) -> Path:
    """SHA-256 sidecar next to the backup: integrity can be checked WITHOUT
    the backup key (corruption vs tampering; tampering is caught by GCM at
    decrypt anyway, but a silent bit-rot shows up here immediately)."""
    digest = hashlib.sha256(backup_file.read_bytes()).hexdigest()
    sidecar = backup_file.with_name(backup_file.name + CHECKSUM_SUFFIX)
    sidecar.write_text(f"{digest}  {backup_file.name}\n", encoding="ascii")
    return sidecar


def verify_checksum(backup_file: Path) -> bool:
    """True when the sidecar exists and the file still hashes to it."""
    sidecar = backup_file.with_name(backup_file.name + CHECKSUM_SUFFIX)
    if not sidecar.is_file():
        return False
    expected = sidecar.read_text(encoding="ascii").split()[0].strip().lower()
    return hashlib.sha256(backup_file.read_bytes()).hexdigest() == expected


def prune_old_backups(backup_dir: Path, *, keep: int) -> list[Path]:
    """Retention (release-prep phase 2): keep the newest `keep` backups,
    delete older ones with their checksum sidecars. Returns what was deleted.
    Refuses to run with keep < 1 — a config mistake must not wipe history."""
    if keep < 1:
        raise ValueError("backup retention must keep at least one backup")
    backups = sorted(
        (p for p in backup_dir.glob(f"*{BACKUP_SUFFIX}") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
    )
    victims = backups[:-keep] if len(backups) > keep else []
    for victim in victims:
        victim.with_name(victim.name + CHECKSUM_SUFFIX).unlink(missing_ok=True)
        victim.unlink()
    return victims


def copy_to_secondary(backup_file: Path, secondary_dir: Path) -> Path:
    """Atomically copy a completed backup to a second local destination.

    The destination is copied only after encryption has completed. A temporary
    file plus ``os.replace`` prevents a scheduled job or a power loss from
    leaving a plausible-looking partial backup at the second destination.
    """
    source = backup_file.resolve()
    destination_dir = secondary_dir.expanduser().resolve()
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / source.name
    if destination == source:
        raise BackupError("secondary backup path must differ from the primary path")
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
        os.chmod(destination, 0o600)
        write_checksum(destination)
    finally:
        temporary.unlink(missing_ok=True)
    logger.info("Backup copied to secondary destination: %s", destination)
    return destination


def decrypt_backup(backup_file: Path) -> dict[str, bytes]:
    """Decrypt a backup file and return its members {name: bytes}.

    NEVER generates a key (decision 10): a missing key is a loud error, and a
    wrong key explains the import-key path instead of failing cryptically."""
    key = keystore.get_backup_key()
    if key is None:
        raise BackupKeyMissingError(
            "no backup key in the keystore — import the offline recovery key "
            "first: pharmaos-api backup import-key"
        )
    # A missing or unreadable backup is an operator error, not a crash: the CLI
    # must print the path it was given, not a traceback. It is also the check the
    # restore tests rely on to prove the target guard ran first and did not move
    # anything before the backup itself was opened.
    try:
        blob = backup_file.read_bytes()
    except FileNotFoundError as exc:
        raise BackupError(f"backup file not found: {backup_file}") from exc
    except OSError as exc:
        raise BackupError(f"the backup file {backup_file} cannot be read: {exc}") from exc
    nonce, ciphertext = blob[:_NONCE_SIZE], blob[_NONCE_SIZE:]
    try:
        tar_bytes = AESGCM(key).decrypt(nonce, ciphertext, _BACKUP_CONTEXT)
    except InvalidTag as exc:
        hint = (
            " The stored key was auto-generated on THIS device — if the backup "
            "came from another device, import ITS offline key first."
            if not keystore.backup_key_imported()
            else ""
        )
        raise BackupKeyMismatchError(
            "backup decryption failed — the stored backup key does not match this backup." + hint
        ) from exc
    members: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r") as tar:
        for member in tar.getmembers():
            extracted = tar.extractfile(member)
            if extracted is not None:
                members[member.name] = extracted.read()
    return members


def _seal_archive(members: dict[str, bytes]) -> bytes:
    """Encrypt a member set into an archive blob under the backup key."""

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = int(dt.datetime.now(dt.UTC).timestamp())
            tar.addfile(info, io.BytesIO(data))
    nonce = os.urandom(_NONCE_SIZE)
    return nonce + AESGCM(keystore.ensure_backup_key()).encrypt(
        nonce, tar_buf.getvalue(), _BACKUP_CONTEXT
    )


def rewrap_archive(backup_file: Path) -> Path:
    """Re-seal a legacy archive's key bundle under the recovery key.

    A pharmacy that already has backups has them in the legacy shape, so the
    hole this work closes survives in exactly the files most likely to exist when
    something goes wrong. Opening a legacy archive is not the same as securing
    it: this writes a NEW file next to the old one, leaves the original in place
    (deleting a restore point is not a thing to do on the operator's behalf), and
    says which is which.
    """

    members = decrypt_backup(backup_file)
    if KEYS_ENVELOPE_FILENAME in members:
        raise BackupError(
            f"{backup_file.name} already carries a recovery_v1 key envelope — nothing to rewrap"
        )
    if LEGACY_KEYS_FILENAME not in members:
        raise BackupError(f"{backup_file.name} carries no key bundle to rewrap")
    keys_json = members.pop(LEGACY_KEYS_FILENAME)
    archive_id = new_archive_id()
    members[KEYS_ENVELOPE_FILENAME] = wrap_keys_for_archive(
        keys_json, keystore.ensure_recovery_key(), archive_id
    )
    try:
        meta = json.loads(members.get("meta.json", b"{}"))
    except json.JSONDecodeError as exc:
        raise BackupError("meta.json is not valid JSON — backup is corrupt") from exc
    if not isinstance(meta, dict):
        raise BackupError("meta.json is not an object — backup is corrupt")
    meta["keys_envelope"] = KEYS_ENVELOPE_VERSION
    meta["archive_id"] = archive_id
    meta["rewrapped_from_legacy"] = True
    members["meta.json"] = json.dumps(meta).encode("utf-8")

    out_path = backup_file.with_name(backup_file.stem + "-rewrapped" + backup_file.suffix)
    temporary = out_path.with_name(f".{out_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(_seal_archive(members))
        os.chmod(temporary, 0o600)
        os.replace(temporary, out_path)
        write_checksum(out_path)
    finally:
        temporary.unlink(missing_ok=True)
    logger.info("Rewrapped legacy archive %s -> %s", backup_file.name, out_path.name)
    return out_path


def keys_from_archive_members(members: dict[str, bytes]) -> tuple[dict[str, object], bool]:
    """The archive's key bundle, and whether it came from a legacy plaintext one.

    recovery_v1 archives carry keys.json.enc, wrapped under the recovery key; a
    restore without that key fails here, naming the archive, rather than
    half-restoring a database whose encrypted columns can never be read. Legacy
    archives carry keys.json and still restore with the backup key alone - they
    are marked legacy so the drill can say so, and `backup rewrap` can re-seal
    them once the owner has a recovery kit.
    """

    if KEYS_ENVELOPE_FILENAME in members:
        envelope = members[KEYS_ENVELOPE_FILENAME]
        archive_id = keys_envelope_archive_id(envelope)
        recovery_key = keystore.get_recovery_key()
        if recovery_key is None:
            raise BackupError(
                f"archive {archive_id} needs its recovery key to restore — "
                "import the recovery kit on this device first (backup import-recovery-kit)"
            )
        plaintext = unwrap_keys_from_archive(envelope, recovery_key)
        try:
            keys = json.loads(plaintext)
        except json.JSONDecodeError as exc:
            raise BackupError(
                f"archive {archive_id}: the unwrapped key bundle is not valid JSON"
            ) from exc
        return keys, False
    if LEGACY_KEYS_FILENAME in members:
        try:
            keys = json.loads(members[LEGACY_KEYS_FILENAME])
        except json.JSONDecodeError as exc:
            raise BackupError("keys.json is not valid JSON — backup is corrupt") from exc
        return keys, True
    raise BackupError(
        "backup carries no key bundle (neither keys.json.enc nor keys.json) — "
        "restore would be impossible"
    )


def import_backup_key(key_hex: str) -> None:
    """Store the owner's offline recovery key (decision 10). The key is never
    accepted as a command-line argument — hidden prompt or stdin only."""
    cleaned = key_hex.strip().lower()
    if len(cleaned) != 64 or any(c not in "0123456789abcdef" for c in cleaned):
        raise ValueError("the backup key must be exactly 32 bytes (64 hex characters)")
    keystore.set_secret(keystore.BACKUP_KEY_NAME, cleaned)
    keystore.mark_backup_key_imported()
    logger.info("Offline backup key imported (marked as owner-provided).")


def _parse_meta(members: dict[str, bytes]) -> dict[str, object]:
    if "meta.json" not in members:
        raise BackupError("backup is missing meta.json")
    try:
        meta = json.loads(members["meta.json"])
    except json.JSONDecodeError as exc:
        raise BackupError("meta.json is not valid JSON — backup is corrupt") from exc
    if meta.get("format") != BACKUP_FORMAT:
        raise BackupIncompatibleError(
            f"unsupported backup format {meta.get('format')!r} — expected {BACKUP_FORMAT!r}"
        )
    return meta  # type: ignore[no-any-return]


def _check_compatibility(meta: dict[str, object], *, our_pg_major: int) -> None:
    """Reject, before touching the live cluster, anything this runtime cannot
    faithfully restore (decision 9): unknown PG major, or a schema NEWER than
    the one this runtime ships."""
    backup_major = meta.get("postgres_major")
    if backup_major is not None:
        try:
            major = int(str(backup_major).strip())
        except (TypeError, ValueError):
            # Unreadable is not "probably fine": the gate must refuse before the
            # cluster is touched, with its own error rather than a raw ValueError.
            raise BackupIncompatibleError(
                f"backup metadata carries an unreadable PostgreSQL major "
                f"({backup_major!r}) — refusing to restore"
            ) from None
        if major != our_pg_major:
            raise BackupIncompatibleError(
                f"backup was taken on PostgreSQL {backup_major}; this runtime ships "
                f"PostgreSQL {our_pg_major} — restore on matching binaries instead"
            )
    schema = str(meta.get("schema_version") or "").split("_", 1)[0]
    if not schema:
        # No version at all is not "probably fine": a backup of unknown vintage
        # must be refused before the cluster is touched, exactly like garbage.
        raise BackupIncompatibleError(
            "backup metadata carries no schema version — refusing to restore"
        )
    if not any(ch.isdigit() for ch in schema):
        # A version string with no digits parses as 0, which is never "newer" and
        # would let a backup of unknown vintage through. Refuse instead.
        raise BackupIncompatibleError(
            f"backup schema version {schema!r} is unreadable — refusing to restore"
        )
    # Compare as numbers, not strings: a string compare only holds while both
    # versions are the same width, so a 15-digit version would sort BELOW a
    # 14-digit one and a newer backup would slip past this gate.
    if schema and _schema_number(schema) > _schema_number(SUPPORTED_SCHEMA_VERSION):
        raise BackupIncompatibleError(
            f"backup schema {schema} is NEWER than this runtime supports "
            f"({SUPPORTED_SCHEMA_VERSION}) — upgrade PharmaOS first"
        )


def _schema_number(version: str) -> int:
    """The numeric value of a schema version, ignoring any suffix or punctuation."""
    digits = "".join(ch for ch in version if ch.isdigit())
    return int(digits) if digits else 0


def parse_keys_bundle(
    members: dict[str, bytes], *, require_db_password: bool = True
) -> dict[str, object]:
    """Public read of the bundled keys (restore + `backup import-keys`).

    Thin public alias over the internal parser — same fail-closed errors,
    no private-module reaching from the CLI layer.
    """
    return _parse_keys(members, require_db_password=require_db_password)


def _parse_keys(
    members: dict[str, bytes], *, require_db_password: bool = True
) -> dict[str, object]:
    # Both archive shapes land here: keys.json.enc unwrapped with the recovery
    # key, or a legacy keys.json read as-is. A missing recovery key fails here,
    # naming the archive, before the cluster is touched.
    keys, _legacy = keys_from_archive_members(members)
    if not keys.get("db_password"):
        if not require_db_password:
            return keys  # drill: creds come from its URL
        # Cross-device restore requires the bundled password; same-device may
        # still fall back to the live keystore (older backup, same DPAPI store).
        fallback = keystore.get_db_password()
        if not fallback:
            raise BackupIncompatibleError(
                "backup predates the DB-password bundle and this keystore has no "
                "DB_PASSWORD — re-take the backup on the source device first"
            )
        keys["db_password"] = fallback
    return keys


# --------------------------------------------------------------------------
# Cluster-level safe restore (decision 11)
# --------------------------------------------------------------------------

_STAGING_PREFIX = ".restore-staging-"
_STAGING_PORT_ATTEMPTS = 8


API_HEALTH_PATH = "/api/v1/health"


def _api_is_serving(port: int) -> bool:
    """Is the PharmaOS API answering on this device's API port right now?

    The restore replaces the database under whatever is connected to it. Disposing a pool is not a
    lock: a running API can open a new connection the moment the swap starts and write into a
    database that is being moved out from under it, which leaves a state nobody can reason about
    afterwards. So the question is asked before anything is decrypted, staged or stopped.

    A health probe rather than a process table: it is the same fact the operator sees, it needs no
    process introspection (Windows and POSIX list processes differently and neither is free), and a
    stale process that is not serving cannot be disturbed by a restore it is not using.
    """
    try:
        response = httpx.get(
            f"http://127.0.0.1:{port}{API_HEALTH_PATH}",
            timeout=httpx.Timeout(1.0),
            follow_redirects=False,
        )
    except Exception:  # noqa: BLE001 - nothing listening, or not our API: either way, not serving
        return False
    return response.status_code == 200


def _free_staging_port() -> int:
    """A port nothing is listening on right now, for this restore's staging cluster."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _sweep_stale_staging(pgdata_dir: Path) -> None:
    """Stop and remove staging clusters an interrupted restore left behind.

    A restore that is killed between starting its staging cluster and stopping it
    (service stop during an upgrade, a reboot, a cancelled job) leaves a postmaster
    running and its directory in place. On a device that later state is silent:
    the next restore just fails to bind its staging port. Run 49365051225 step 9
    was that device - "could not bind IPv4 address 127.0.0.1: Only one usage of
    each socket address ... is normally permitted". So sweep before staging.
    """
    for leftover in sorted(pgdata_dir.glob(f"{_STAGING_PREFIX}*")):
        if not leftover.is_dir():
            continue
        logger.warning(
            "staging cluster left behind by an interrupted restore: %s - stopping it",
            leftover,
        )
        try:
            _stop_cluster(leftover, tolerate_not_running=True)
        except BackupError as exc:
            # Do not delete a cluster we could not stop: the next attempt gets
            # another chance, and its files stay available for diagnosis.
            logger.warning("could not stop leftover staging cluster %s: %s", leftover, exc)
            continue
        shutil.rmtree(leftover, ignore_errors=True)
        logger.info("removed leftover staging cluster %s", leftover)


_INPLACE_PREVIOUS_NAME = ".pgdata.previous"
_PREPARING_MARKER_NAME = ".restore-preparing"
# The post-restore mobile review marker (plan §5.4). It lives in pgdata, is
# written before the swap and cleared by the API boot path once the review ran.
_RESTORE_REVIEW_MARKER_NAME = ".restore-review-pending"
_PROMOTING_MARKER_NAME = ".restore-promoting"
_OBSOLETE_PREFIX = ".restore-obsolete-"

_LIVE_SECRETS = (
    keystore.JWT_PRIVATE_KEY_NAME,
    keystore.JWT_PUBLIC_KEY_NAME,
    keystore.ENCRYPTION_KEY_NAME,
    keystore.DB_PASSWORD_NAME,
    keystore.CLOCK_HMAC_KEY_NAME,
)


def _dsn(user: str, password: str, port: int, db_name: str) -> str:
    return f"postgresql://{user}:{quote(password, safe='')}@127.0.0.1:{port}/{db_name}"


def _conf_file(cluster_dir: Path) -> Path:
    return cluster_dir / "postgresql.conf"


def _pin_cluster_config(cluster_dir: Path, *, port: int) -> None:
    """Pin the runtime contract on a freshly initdb'd cluster.

    These durability settings are intentionally explicit rather than relying on
    PostgreSQL defaults; the installer smoke gate asserts the same contract.
    """
    with _conf_file(cluster_dir).open("a", encoding="utf-8") as fh:
        fh.write(
            "\n"
            "listen_addresses = '127.0.0.1'\n"
            f"port = {port}\n"
            "wal_level = 'replica'\n"
            "synchronous_commit = 'on'\n"
            "fsync = 'on'\n"
            "full_page_writes = 'on'\n"
        )
        if os.name != "nt":
            fh.write("unix_socket_directories = '/tmp'\n")


def _set_conf_port(cluster_dir: Path, *, port: int) -> None:
    """Rewrite the pinned port (staging -> live promotion keeps the contract)."""
    conf = _conf_file(cluster_dir)
    lines = conf.read_text(encoding="utf-8").splitlines(keepends=True)
    conf.write_text(
        "".join(f"port = {port}\n" if line.startswith("port = ") else line for line in lines),
        encoding="utf-8",
    )


def _secure_delete(path: Path) -> None:
    """Best-effort overwrite+delete for transient secret files (NTFS journaling
    makes true secure deletion impossible; this raises the bar)."""
    try:
        size = path.stat().st_size
        with path.open("r+b") as fh:
            fh.write(os.urandom(size))
            fh.flush()
            os.fsync(fh.fileno())
        path.unlink()
    except OSError:
        path.unlink(missing_ok=True)


def _pg_ctl(pgdata: Path, *args: str) -> None:
    _run([str(pg_bin.resolve("pg_ctl")), "-D", str(pgdata), *args])


def _pg_ctl_start(pgdata: Path, logfile: Path) -> None:
    """pg_ctl start WITHOUT captured pipes.

    pg_ctl detaches postgres.exe; if we capture stdout/stderr, the detached
    server inherits those pipe handles and keeps them open forever —
    subprocess.communicate() then hangs even after pg_ctl exits (Windows
    handle inheritance). The -l logfile is the diagnostic channel instead."""
    result = subprocess.run(  # noqa: S603
        [
            str(pg_bin.resolve("pg_ctl")),
            "-D",
            str(pgdata),
            "start",
            "-l",
            str(logfile),
        ],
        check=False,
        timeout=120,
    )
    if result.returncode != 0:
        # PostgreSQL 17's Windows pg_ctl can fail to create its restricted
        # token in some packaged/user-session environments (Win32 error 87),
        # even though postgres.exe can start the already-initialized cluster.
        # Keep pg_ctl as the primary path, but provide a bounded fallback so
        # backup restore is usable on the actual Windows device. Shutdown is
        # still performed through pg_ctl, using the normal postmaster.pid.
        if os.name == "nt":
            postgres = pg_bin.resolve("postgres")
            creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
            with logfile.open("ab") as log_handle:
                process = subprocess.Popen(  # noqa: S603
                    [str(postgres), "-D", str(pgdata)],
                    stdin=subprocess.DEVNULL,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                    creationflags=creationflags,
                )
            time.sleep(0.25)
            if process.poll() is None:
                logger.warning(
                    "pg_ctl start failed (rc=%s); started postgres.exe directly for cluster %s",
                    result.returncode,
                    pgdata,
                )
                return
        details = ""
        if logfile.is_file():
            try:
                log_text = logfile.read_text(encoding="utf-8", errors="replace").strip()
                if log_text:
                    details = f":\n{log_text}"
            except Exception:  # noqa: BLE001
                logger.debug("could not read pg_ctl logfile %s", logfile, exc_info=True)
        raise BackupError(f"pg_ctl start failed (rc={result.returncode}) — see {logfile}{details}")


def _wait_ready(port: int, *, timeout: int = _READY_TIMEOUT_SECONDS) -> None:
    pg_isready = pg_bin.resolve("pg_isready")
    for _ in range(timeout * 2):
        result = subprocess.run(  # noqa: S603
            [str(pg_isready), "-h", "127.0.0.1", "-p", str(port)],
            capture_output=True,
            check=False,
            timeout=10,
        )
        if result.returncode == 0:
            return
        time.sleep(0.5)
    raise BackupError(f"PostgreSQL on port {port} did not become ready in {timeout}s")


def _stop_cluster(pgdata: Path, *, tolerate_not_running: bool) -> None:
    if tolerate_not_running and not (pgdata / "PG_VERSION").is_file():
        # Destroyed/empty dir (disaster restore) or never-provisioned path -
        # pg_ctl would only say "not a database cluster directory".
        logger.info("no cluster at %s - nothing to stop", pgdata)
        return
    try:
        _pg_ctl(pgdata, "stop", "-m", "fast")
    except BackupError as exc:
        msg = str(exc)
        stale = (
            "No such process" in msg  # force-killed server left a stale pidfile
            or "not running" in msg
            or "does not exist" in msg
        )
        if tolerate_not_running and stale:
            (pgdata / "postmaster.pid").unlink(missing_ok=True)
            logger.info("cluster at %s was not running (stale pidfile removed)", pgdata)
            return
        raise


async def provision_restore_roles(
    conn: asyncpg.Connection,
    dump_roles: set[str] | frozenset[str],
    *,
    app_role: str,
    app_password: str,
    chain_writer_role: str = "chain_writer",
) -> list[str]:
    """Create the roles a restored dump names, ready to log in.

    The chain-writer role gets its password here, from the device keystore (minted if the
    device has none, as `migrate` does). Without it the restored cluster holds a
    chain_writer that can log in but has no password, so activation on a restored device
    fails at the clock-chain append with an error that names nothing.
    """
    chain_writer_password = keystore.get_chain_writer_password() or ""
    if not chain_writer_password:
        import secrets

        chain_writer_password = secrets.token_urlsafe(32)
        keystore.set_chain_writer_password(chain_writer_password)
    return await db_roles.ensure_roles(
        conn,
        dump_roles,
        app_role=app_role,
        app_password=app_password,
        chain_writer_role=chain_writer_role,
        chain_writer_password=chain_writer_password,
    )


def _roles_in_dump(dump: bytes) -> set[str]:
    """The roles a dump's ACL statements name, read by asking pg_restore for SQL.

    The dump is binary; `pg_restore --file=-` renders it as plain SQL, which is
    the only form whose GRANT/REVOKE/OWNER TO clauses can be read reliably.
    """
    tmp = Path(tempfile.mkdtemp(prefix="pharmaos-dump-")) / "db.dump"
    try:
        tmp.write_bytes(dump)
        rendered = _run([str(pg_bin.resolve("pg_restore")), "--file=-", str(tmp)])
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)
    return db_roles.required_roles(rendered.stdout.decode("utf-8", errors="replace"))


def _read_back(path: Path) -> str:
    """Prove the file the child will be handed can be read at all, from here.

    Splits "never readable" from "became unreadable between write and spawn",
    which is the difference between an ACL problem and something scanning the file behind us.
    """
    try:
        data = path.read_bytes()
    except OSError as exc:
        return f"{path}: read-back FAILED ({exc})"
    return f"{path}: read-back ok ({len(data)} bytes)"


# The platform seam the grant is tested through: patching os.name would change
# what pathlib.Path returns for every caller in the process.
_WINDOWS = os.name == "nt"


def _grant_current_user(path: Path, *, inherit: bool = False) -> str:
    """Give the account running this process explicit access to a secret.

    The pwfile inherits pgdata's ACL. On the Windows device that failed, the
    running account reached it only by inheritance and the child was still denied
    ("could not open file ... for reading: Permission denied" for a file the same
    user had just written). An explicit ACE for the creating account removes the
    dependency on inheritance entirely; the file is deleted in the same call that
    created it, so nothing wider is granted than the secret itself.

    Best effort and Windows-only: POSIX modes already cover this, and a failure
    here must not stop provisioning - the fallback secret location still applies,
    and the ACL report attached to a real failure says whether the grant landed.
    """
    if not _WINDOWS:
        return f"{path}: explicit grant not needed on this platform"
    account = ""
    try:
        who_cmd = ["whoami", "/user", "/fo", "csv", "/nh"]
        who = subprocess.run(  # noqa: S603, S607
            who_cmd,
            capture_output=True,
            timeout=30,
            check=False,
        )
        # "domain\\user","S-1-5-21-..." - the SID needs no name resolution and
        # survives a localized account name, so it is preferred when present.
        parts = (who.stdout or b"").decode(errors="replace").strip().strip('"').split('","')
        if len(parts) == 2 and parts[1].startswith("S-1-"):
            account = f"*{parts[1]}"
    except OSError:  # pragma: no cover - whoami ships with Windows
        account = ""
    if not account:
        user = os.environ.get("USERNAME")
        domain = os.environ.get("USERDOMAIN")
        if user:
            account = f"{domain}\\{user}" if domain else user
    if not account:
        return f"{path}: no account to grant (USERNAME is unset)"
    rights = "(OI)(CI)F" if inherit else "(F)"
    try:
        grant_cmd = ["icacls", str(path), "/grant", f"{account}:{rights}"]
        grant = subprocess.run(  # noqa: S603, S607
            grant_cmd,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except OSError as exc:  # pragma: no cover - icacls ships with Windows
        return f"{path}: grant failed (icacls unavailable: {exc})"
    if grant.returncode != 0:
        detail = (grant.stderr or grant.stdout).decode(errors="replace").strip()
        return f"{path}: grant to {account} failed (rc={grant.returncode}: {detail})"
    return f"{path}: granted {account} {rights}"


def _secret_report(paths: list[Path]) -> str:
    """Identity, environment and ACLs, for the moment a permission failure happens.

    initdb reports only "Permission denied"; the ACL, the owner and who the
    process actually is are what turn that into a cause. On POSIX the same line
    reports the mode and owner instead, so CI gets the same diagnostic shape.
    """
    lines: list[str] = []
    if os.name == "nt":
        try:
            who = subprocess.run(  # noqa: S603
                ["whoami"],  # noqa: S607
                capture_output=True,
                timeout=30,
                check=False,
            )
            lines.append("whoami=" + who.stdout.decode(errors="replace").strip())
        except OSError as exc:  # pragma: no cover - only reachable without whoami.exe
            lines.append(f"whoami unavailable: {exc}")
        for label in ("TEMP", "TMP", "USERPROFILE", "USERNAME"):
            lines.append(f"{label}={os.environ.get(label)}")
        for path in paths:
            if not path.exists():
                lines.append(f"{path}: missing")
                continue
            try:
                icacls_cmd = ["icacls", str(path)]
                acl = subprocess.run(  # noqa: S603, S607
                    icacls_cmd, capture_output=True, timeout=30, check=False
                )
                rendered = (acl.stdout or acl.stderr).decode(errors="replace")
            except OSError as exc:  # pragma: no cover - icacls ships with Windows
                rendered = f"icacls unavailable: {exc}"
            lines.append(f"icacls {path}: " + " | ".join(rendered.split()))
    else:
        for path in paths:
            if not path.exists():
                lines.append(f"{path}: missing")
                continue
            st = path.stat()
            lines.append(f"{path}: mode={oct(st.st_mode)} uid={st.st_uid} gid={st.st_gid}")
    return "; ".join(lines)


def _fallback_secret_dir(staging_dir: Path) -> Path | None:
    """A writable directory inside the product's own tree, next to pgdata.

    The device data root is deliberately read-only for the daily user, but the
    runtime-owned subdirectories (pgdata, logs, backups) are granted to it by
    the installer, so one of those is the place to put a secret the child must
    read if %TEMP% turns out to be the problem.
    """
    for candidate in (staging_dir.parent / "logs", staging_dir.parent):
        try:
            if candidate.is_dir():
                probe = candidate / f".pharmaos-probe-{uuid.uuid4().hex[:8]}"
                probe.write_text("probe\n", encoding="utf-8")
                probe.unlink()
                return candidate
        except OSError:
            continue
    return None


def _describe_initdb_target(staging_dir: Path) -> str:
    """What initdb was told and what was on disk when it was told, as one line.

    This is the instrument for a message that did not add up: initdb reported
    ``could not create directory "<parent>": File exists`` for a target one level below
    the path in its own message. Two readings fit that - initdb reports an ancestor, or
    the parent itself refused - and reading either codebase cannot choose between them,
    so the failure prints the facts instead of an argument:

      given, resolved, exists, parent, whether the parent is a directory, the parent's
      listing (is our ``.pg-secret-*`` in it?), and, on Windows, GetFileAttributesW for
      both paths - the call pg_mkdir_p's own EEXIST tolerance depends on.

    It goes into the exception, not into a log line. The three logger.info lines written
    for this failure on 24 Dec 2026 printed nothing at all: pytest captures at WARNING,
    so the probe was in the run and invisible in the output.
    """
    parent = staging_dir.parent
    facts = [
        f"given={staging_dir}",
        f"resolved={staging_dir.resolve()}",
        f"exists={staging_dir.exists()}",
        f"parent={parent}",
        f"parent_is_dir={parent.is_dir()}",
        f"parent_writable={os.access(parent, os.W_OK)}",
    ]
    try:
        facts.append(f"parent_mode={oct(parent.stat().st_mode)}")
    except OSError as exc:
        facts.append(f"parent_stat_failed={exc!r}")
    try:
        facts.append(f"parent_listing={sorted(p.name for p in parent.iterdir())[:10]}")
    except OSError as exc:
        facts.append(f"parent_listing_failed={exc!r}")
    # CAN THIS FILESYSTEM MAKE THE DIRECTORY AT ALL? The last run answered everything else:
    # initdb printed "creating directory <child>", the parent was a readable directory, the
    # child did not exist - and initdb still failed, naming the parent. So either the mkdir
    # is refused (a fact about the volume, the ACL or the name) or initdb's own EEXIST
    # tolerance refused a directory that is plainly a directory. Two probes separate them,
    # and neither changes what the product does: mkdir on the parent is expected to fail with
    # EEXIST, and mkdir on the child is undone immediately if it works.
    # The parent is never removed, whatever the probe says: it exists, so mkdir must fail with
    # EEXIST, and a probe that could delete the directory it is measuring would be worse than
    # no probe at all.
    try:
        parent.mkdir()
    except OSError as exc:
        facts.append(f"parent_mkdir_probe=errno{exc.errno}({exc.strerror})")
    else:  # pragma: no cover - the parent exists, so this is unreachable in practice
        facts.append("parent_mkdir_probe=CREATED-a-directory-that-should-have-existed")
    if not staging_dir.exists():
        try:
            staging_dir.mkdir()
        except OSError as exc:
            facts.append(f"child_mkdir_probe=errno{exc.errno}({exc.strerror})")
        else:
            try:
                staging_dir.rmdir()
                facts.append("child_mkdir_probe=created-and-removed")
            except OSError as exc:  # pragma: no cover - the probe itself
                facts.append(f"child_mkdir_probe=created-but-not-removed({exc!r})")
    # sys.platform, not _WINDOWS, and the difference is the type checker: mypy narrows a literal
    # comparison against sys.platform and skips this block on the platform whose stubs have no
    # WinDLL, which is the only platform where these names are an error. _WINDOWS is the same test
    # at runtime (os.name == "nt"). Measured 24 Dec 2026: naming them behind _WINDOWS gave 3 errors
    # in this file on Linux against a budget of 1.
    if sys.platform == "win32":  # pragma: no cover - Windows-only diagnostic
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_attrs = kernel32.GetFileAttributesW
        get_attrs.restype = ctypes.c_uint32
        get_attrs.argtypes = [ctypes.c_wchar_p]
        for label, path in (("parent", parent), ("target", staging_dir)):
            attrs = get_attrs(str(path))
            error = ctypes.get_last_error() if attrs == 0xFFFFFFFF else 0
            facts.append(f"GetFileAttributesW({label})={attrs:#010x} err={error}")
    return " ".join(facts)


def _init_staging(
    staging_dir: Path, *, db_user: str, db_password: str, port: int = STAGING_PORT
) -> None:
    """initdb with the runtime contract (decision 12): SCRAM auth, ICU ar-EG
    (deterministic Arabic collation from the shipped ICU library, no OS locale
    dependency, and a ctype under which Arabic is word characters - see the flag
    comments), UTF-8, superuser = the app role with the RESTORED password."""
    initdb = pg_bin.resolve("initdb")

    def _cmd(pwfile_path: Path) -> list[str]:
        return [
            str(initdb),
            "-D",
            str(staging_dir),
            "-U",
            db_user,
            "-A",
            "scram-sha-256",
            "--pwfile",
            str(pwfile_path),
            "--encoding=UTF8",
            # ICU, not builtin C.UTF-8. A builtin C.UTF-8 database carries LC_CTYPE=C, and pg_trgm
            # takes its notion of a word character from there: show_trgm on an Arabic name returns
            # an empty set, so the trigram fallback cannot find a misspelled Arabic drug name on a
            # database the installer built. ICU ar-EG returns nine trigrams and 0.58 similarity for
            # the same pair, and it is deterministic for the same reason the builtin provider was
            # chosen - the behaviour comes from the ICU library we ship, not from the operating
            # system's locale, which on a Windows pharmacy machine may not even be installed.
            "--locale-provider=icu",
            "--icu-locale=ar-EG",
        ]

    # The secret lives beside the cluster it is for, never in %TEMP%. A Windows
    # device showed why: a file created under %TEMP% carried SYSTEM,
    # Administrators and OWNER RIGHTS and no entry for the account running the
    # process, so initdb - same user, inherited token - was denied. The directory
    # this creates sits under the same parent as the cluster, which the installer
    # grants to the daily user, so the file inherits a grant that includes them.
    pw_dir = staging_dir.parent / f".pg-secret-{uuid.uuid4().hex[:8]}"
    pw_dir.mkdir(mode=0o700)
    # Explicit access for the account running the install, inherited by the secret
    # written inside it: an inherited grant was not enough for the child that has
    # to read the file (see _grant_current_user).
    grants = [_grant_current_user(pw_dir, inherit=True)]
    pwfile = pw_dir / f".pg-pwfile-{uuid.uuid4().hex[:8]}"
    # A second copy in the product's own tree, written in the same run: if the
    # first attempt fails and this one succeeds, %TEMP% was the cause and the
    # retry is both the diagnosis and the fix.
    fallback_dir = _fallback_secret_dir(staging_dir)
    fallback = fallback_dir / pwfile.name if fallback_dir is not None else None
    try:
        pwfile.write_text(db_password + "\n", encoding="utf-8")
        grants.append(_grant_current_user(pwfile))
        prepared = [_read_back(pwfile)]
        if fallback is not None:
            fallback.write_text(db_password + "\n", encoding="utf-8")
            grants.append(_grant_current_user(fallback))
            prepared.append(_read_back(fallback))
        logger.info("initdb secret prepared: %s", "; ".join(prepared))
        logger.info("initdb secret access: %s", "; ".join(grants))
        data_root = staging_dir.parent
        logger.info(
            "initdb secret location: data_root=%s pw_dir=%s resolved=%s under_data_root=%s "
            "under_temp=%s short_name=%s",
            data_root,
            pw_dir,
            pw_dir.resolve(),
            str(pw_dir.resolve()).startswith(str(data_root.resolve())),
            str(pw_dir.resolve()).startswith(str(Path(tempfile.gettempdir()).resolve())),
            "~" in str(pw_dir),
        )
        # THE TARGET AND ITS NEIGHBOURS, AT THE MOMENT OF THE EXEC - and in the exception,
        # where a failing run can actually read them (see _describe_initdb_target).
        target_facts = _describe_initdb_target(staging_dir)
        logger.info("initdb target: %s", target_facts)
        try:
            _run(_cmd(pwfile))
        except BackupError as first:
            # Name the locale in the failure. initdb rejects an unknown ICU
            # locale with a message about the flag, and an installer that fell
            # back to a default collation instead would hand the pharmacy a
            # database whose Arabic search quietly returns nothing - a defect
            # nobody notices until a pharmacist cannot find a drug by name.
            if "icu" in str(first).lower() or "locale" in str(first).lower():
                raise BackupError(
                    "initdb refused the pinned locale provider/locale "
                    "(icu, ar-EG): the install stops here rather than provisioning "
                    f"a database with a different collation. initdb said: {first}"
                ) from first
            report = _secret_report([pw_dir, pwfile] + ([fallback] if fallback else []))
            logger.warning("initdb failed with the %%TEMP%% secret: %s; %s", first, report)
            if fallback is None:
                raise BackupError(
                    f"{first} | initdb target: {target_facts} | "
                    f"no fallback secret location: {report}"
                ) from first
            shutil.rmtree(staging_dir, ignore_errors=True)
            try:
                _run(_cmd(fallback))
            except BackupError as second:
                raise BackupError(
                    f"{first} | retry from {fallback_dir} also failed: {second} | "
                    f"initdb target: {target_facts} | {report}"
                ) from second
            logger.warning(
                "initdb succeeded from %s after failing from %%TEMP%% (%s); %s",
                fallback_dir,
                pwfile,
                report,
            )
    finally:
        _secure_delete(pwfile)
        if fallback is not None:
            _secure_delete(fallback)
        try:
            pw_dir.rmdir()
        except OSError:
            logger.warning("could not remove temporary initdb secret directory %s", pw_dir)
    _pin_cluster_config(staging_dir, port=port)


async def _verify_staging_async(
    *,
    port: int,
    db_user: str,
    db_password: str,
    db_name: str,
    encryption_key: bytes | None = None,
) -> dict[str, object]:
    dsn = _dsn(db_user, db_password, port, db_name)
    conn = await asyncpg.connect(dsn, server_settings=session_server_settings())
    try:
        missing = [
            table
            for table in ("users", "permissions", "installation_state")
            if await conn.fetchval("SELECT to_regclass($1) IS NULL", f"public.{table}")
        ]
        if missing:
            raise BackupError(f"restored schema is missing core tables: {', '.join(missing)}")
        users = int(await conn.fetchval("SELECT COUNT(*) FROM users") or 0)
        permissions = int(await conn.fetchval("SELECT COUNT(*) FROM permissions") or 0)
        # Encrypted-field spot check (decision 11): a real ciphertext must
        # decrypt with the RESTORED field key + the exact column context.
        encrypted_checked = False
        row = await conn.fetchrow(
            "SELECT national_id_encrypted FROM data_subjects "
            "WHERE national_id_encrypted IS NOT NULL LIMIT 1"
        )
        decrypted_sample: str | None = None
        if row is not None:
            from pharmaos_api.security.crypto import decrypt_field
            from pharmaos_api.services.customer_service import NATIONAL_ID_CONTEXT

            plaintext = decrypt_field(
                bytes(row["national_id_encrypted"]),
                context=NATIONAL_ID_CONTEXT,
                key=encryption_key,
            )
            decrypted_sample = plaintext[:3] + "…"  # never log full PII
            encrypted_checked = True
    finally:
        await conn.close()
    return {
        "users": users,
        "permissions": permissions,
        "counts": await _table_counts(conn, RESTORE_TOTAL_TABLES),
        "encrypted_field_verified": encrypted_checked,
        "encrypted_sample": decrypted_sample,
    }


def _verify_staging(
    *,
    port: int,
    db_user: str,
    db_password: str,
    db_name: str,
    encryption_key: bytes | None = None,
) -> dict[str, object]:
    return run_coro_sync(
        _verify_staging_async(
            port=port,
            db_user=db_user,
            db_password=db_password,
            db_name=db_name,
            encryption_key=encryption_key,
        )
    )


def _capture_live_secrets() -> dict[str, str | None]:
    return {name: keystore.get_secret(name) for name in _LIVE_SECRETS}


def _import_restored_secrets(keys: dict[str, object]) -> None:
    keystore.set_secret(keystore.JWT_PRIVATE_KEY_NAME, str(keys["jwt_private_key_pem"]))
    keystore.set_secret(keystore.JWT_PUBLIC_KEY_NAME, str(keys["jwt_public_key_pem"]))
    keystore.set_secret(keystore.ENCRYPTION_KEY_NAME, str(keys["encryption_key_hex"]).lower())
    keystore.set_db_password(str(keys["db_password"]))
    # P4 §M2: the clock key rides the same envelope — old backups predate it
    # (null/absent tolerated), newer ones restore it so the chain verifies.
    clock_hex = keys.get("clock_hmac_key_hex")
    if clock_hex:
        keystore.set_clock_hmac_key(bytes.fromhex(str(clock_hex).lower()))


def import_clock_key_only(keys: dict[str, object]) -> None:
    """`backup import-keys`: import ONLY the clock HMAC key from a backup.

    Refuses when a key already exists (never overwrite live state), touches
    no DB and no other secret — the documented cross-device heal path that
    complements (never replaces) a full `restore`.
    """
    if keystore.get_clock_hmac_key() is not None:
        raise BackupError(
            "a clock HMAC key already exists — refusing to overwrite "
            "(use a full restore or device-reset first)"
        )
    clock_hex = keys.get("clock_hmac_key_hex")
    if not clock_hex:
        raise BackupIncompatibleError(
            "backup predates the clock-key bundle (clock_hmac_key_hex missing) — "
            "re-take the backup on the source device first"
        )
    try:
        keystore.set_clock_hmac_key(bytes.fromhex(str(clock_hex).lower()))
    except ValueError as exc:
        raise BackupError("clock_hmac_key_hex is malformed — backup is corrupt") from exc


def _restore_live_secrets(saved: dict[str, str | None]) -> None:
    for name, value in saved.items():
        if value is None:
            keystore.delete_secret(name)
        else:
            keystore.set_secret(name, value)


def _is_dir_writable(path: Path) -> bool:
    if not path.is_dir():
        return False
    probe: Path | None = None
    try:
        fd, name = tempfile.mkstemp(prefix=".pharmaos-write-probe-", dir=path)
        os.close(fd)
        probe = Path(name)
        return True
    except OSError:
        return False
    finally:
        if probe is not None:
            probe.unlink(missing_ok=True)


def _resolve_restore_log_dir(pgdata_dir: Path) -> Path:
    """Choose a writable log directory without assuming pgdata's parent is writable.

    On Windows devices (installer decision 3), ProgramData\\PharmaOS is
    read-only (Users:RX) while logs/, backups/, and pgdata/ are writable.
    """
    from pharmaos_api.config import default_data_dir

    for candidate in (
        pgdata_dir.parent / "logs",
        pgdata_dir.parent,
        default_data_dir() / "logs",
    ):
        if _is_dir_writable(candidate):
            return candidate
    return Path(tempfile.gettempdir())


def _mark_restore_review_pending(pgdata_dir: Path) -> None:
    from pharmaos_api.services import restore_marker

    restore_marker.mark_pending(pgdata_dir)


def _clear_restore_review_marker(pgdata_dir: Path) -> None:
    from pharmaos_api.services import restore_marker

    restore_marker.clear(pgdata_dir)


def _durable_state_files(pgdata_dir: Path) -> dict[str, bytes]:
    """Files in pgdata that hold facts the database itself must not be able to
    roll back. The licence high-water mark is one: it exists precisely so an
    older backup cannot un-expire a licence, and it only works if a restore
    carries it across the swap. Read BEFORE the swap: the swap moves every
    non-internal entry into .pgdata.previous and deletes that rollback point
    once the promotion is confirmed."""
    from pharmaos_api.licensing import highwater
    from pharmaos_api.services import numbering

    saved: dict[str, bytes] = {}
    # The licence mark keeps a restore from un-expiring a licence; the numbering
    # mark keeps it from reissuing a number this device already printed. Both are
    # only useful if the swap carries them across.
    for name in (highwater.FILE_NAME, numbering.MARK_FILE_NAME):
        try:
            saved[name] = (pgdata_dir / name).read_bytes()
        except OSError:
            continue
    return saved


def _rewrite_durable_state_files(pgdata_dir: Path, saved: dict[str, bytes]) -> None:
    """Put the durable files back into the promoted cluster.

    A write failure must not fail the restore: the database is already the
    restored one, and rolling back would leave the pharmacy on the older data for
    a reason that only weakens a guard. What is lost is the licence rollback
    protection (the mark falls back to the restored database value), so it is
    logged for support instead."""
    for name, data in saved.items():
        try:
            (pgdata_dir / name).write_bytes(data)
        except OSError:
            logger.warning("could not rewrite durable state file %s after the restore", name)


def _is_internal_restore_entry(name: str) -> bool:
    return (
        name
        in {
            _INPLACE_PREVIOUS_NAME,
            _PREPARING_MARKER_NAME,
            _PROMOTING_MARKER_NAME,
            _RESTORE_REVIEW_MARKER_NAME,
        }
        or name.startswith(_STAGING_PREFIX)
        or name.startswith(_OBSOLETE_PREFIX)
    )


def _move_dir_contents(src: Path, dst: Path, *, skip_internal: bool = False) -> None:
    for entry in list(src.iterdir()):
        if skip_internal and _is_internal_restore_entry(entry.name):
            continue
        entry.rename(dst / entry.name)


def _clear_cluster_entries(pgdata_dir: Path) -> None:
    for entry in list(pgdata_dir.iterdir()):
        if _is_internal_restore_entry(entry.name):
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()


def _cleanup_restore_work_dirs(pgdata_dir: Path) -> None:
    for entry in list(pgdata_dir.iterdir()):
        if entry.name.startswith((_STAGING_PREFIX, _OBSOLETE_PREFIX)):
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)


def _rollback_inplace_swap(pgdata_dir: Path, previous_dir: Path) -> None:
    """Restore pre-swap cluster entries from .pgdata.previous inside pgdata."""
    preparing_marker = pgdata_dir / _PREPARING_MARKER_NAME
    promoting_marker = pgdata_dir / _PROMOTING_MARKER_NAME
    if not preparing_marker.exists():
        # Step 2 (promoting) or Phase 3/4 may have left partial/new cluster entries.
        _clear_cluster_entries(pgdata_dir)
        preparing_marker.write_text("1", encoding="utf-8")
        promoting_marker.unlink(missing_ok=True)
    _move_dir_contents(previous_dir, pgdata_dir)
    previous_dir.rmdir()
    preparing_marker.unlink(missing_ok=True)


def recover_interrupted_swap(pgdata_dir: Path) -> bool:
    """Recover an interrupted cluster-swap restore without needing parent write access.

    Handles both legacy sibling ``pgdata.previous`` swaps and in-place
    ``.pgdata.previous`` swaps inside ``pgdata_dir``. Returns True when a
    recovery happened (called at restore start; M4 also calls it at boot).
    """
    previous_sibling = pgdata_dir.parent / "pgdata.previous"
    if not pgdata_dir.exists() and previous_sibling.exists():
        os.rename(previous_sibling, pgdata_dir)
        logger.warning("recovered interrupted restore swap: pgdata.previous -> pgdata")
        return True
    if not pgdata_dir.is_dir():
        return False

    _cleanup_restore_work_dirs(pgdata_dir)
    inplace_previous = pgdata_dir / _INPLACE_PREVIOUS_NAME
    if inplace_previous.is_dir():
        _stop_cluster(pgdata_dir, tolerate_not_running=True)
        _rollback_inplace_swap(pgdata_dir, inplace_previous)
        logger.warning("recovered interrupted in-place restore swap: .pgdata.previous -> pgdata")
        return True

    (pgdata_dir / _PREPARING_MARKER_NAME).unlink(missing_ok=True)
    (pgdata_dir / _PROMOTING_MARKER_NAME).unlink(missing_ok=True)
    return False


def _refuse_foreign_pgdata_target(pgdata_dir: Path) -> None:
    r"""Refuse a target that is not a cluster and is not empty, before anything moves.

    A restore moves every entry of ``pgdata_dir`` aside and deletes the rollback
    point once the new cluster is promoted, so pointing it at the wrong directory
    destroys whatever was there: ``--pgdata C:\ProgramData\PharmaOS`` instead of
    ``...\\pgdata`` would take logs/ and backups/ with it, including the backups
    the operator was restoring from. A real cluster always has PG_VERSION. A
    missing or empty directory is a disaster restore and stays allowed, and so
    does a directory holding nothing but this module's own restore markers (a
    crash mid-restore, which recover_interrupted_swap then repairs).
    """
    if not pgdata_dir.exists():
        return
    if not pgdata_dir.is_dir():
        raise BackupError(
            f"the restore target {pgdata_dir} is not a directory; refusing to restore"
        )
    if (pgdata_dir / "PG_VERSION").is_file():
        return
    try:
        entries = list(pgdata_dir.iterdir())
    except OSError as exc:
        raise BackupError(f"the restore target {pgdata_dir} cannot be read: {exc}") from exc
    if all(_is_internal_restore_entry(entry.name) for entry in entries):
        return
    raise BackupError(
        f"the restore target {pgdata_dir} is not a PostgreSQL data directory: it has no "
        "PG_VERSION file, so a restore would replace the files it holds. Point --pgdata at "
        "the cluster's data directory (the folder that contains PG_VERSION), or at an empty "
        "or missing directory for a disaster restore."
    )


def _restore_rollback_reason(exc: BaseException) -> str | None:
    """A sentence for the operator when a post-promotion failure is a deadline.

    Returns None for anything else: those re-raise as they are, because a
    generic failure has no useful operator-facing story beyond its own text.
    """

    from pharmaos_api.migrations_runner import MigrationTimeoutError

    if not isinstance(exc, MigrationTimeoutError):
        return None
    return (
        "the restore was rolled back: a post-restore migration exceeded its "
        f"deadline ({exc}). The device is on its previous database, exactly as "
        "before the restore, and retrying the restore is safe."
    )


def restore_to_cluster(
    backup_file: Path,
    *,
    pgdata_dir: Path,
    live_port: int = LIVE_PORT,
    staging_port: int | None = None,
    stop_api: Callable[[], None] | None = None,
    start_api: Callable[[], None] | None = None,
    api_is_caller: bool = False,
) -> dict[str, object]:
    """Restore a backup over this device, holding the device maintenance lock.

    The lock lives here rather than in the CLI that happened to call it: a second
    process, a scheduled job or a future route that restores must either hold the
    lock or be refused with a sentence a pharmacist can read. Without it two
    restores ran at once, raced for the same staging port, and the loser died with
    ``pg_ctl start failed (rc=1)`` - which reads as a broken installation rather
    than "another restore is running on this device".
    """
    with maintenance_lock():
        return _restore_to_cluster_locked(
            backup_file,
            pgdata_dir=pgdata_dir,
            live_port=live_port,
            staging_port=staging_port,
            stop_api=stop_api,
            start_api=start_api,
            api_is_caller=api_is_caller,
        )


def _restore_to_cluster_locked(
    backup_file: Path,
    *,
    pgdata_dir: Path,
    live_port: int = LIVE_PORT,
    staging_port: int | None = None,
    stop_api: Callable[[], None] | None = None,
    start_api: Callable[[], None] | None = None,
    api_is_caller: bool = False,
) -> dict[str, object]:
    """Safe cluster-level restore (decision 11).

    Order: decrypt + compatibility gates (live untouched) -> staging cluster
    initdb'd with the runtime contract -> pg_restore -> verify (schema,
    counts, real encrypted-field decrypt) -> ONLY THEN stop the live cluster,
    keep .pgdata.previous, swap contents inside pgdata_dir (so pgdata's parent
    can stay read-only on Windows), import the restored secrets, re-run
    migrate (seeds), restart. Any failure rolls the swap and the keystore back
    — the device ends exactly as it started.
    """
    from pharmaos_api.config import get_settings

    settings = get_settings()
    db_user, db_name = settings.db_user, settings.db_name
    pgdata_dir = pgdata_dir.resolve()
    # BEFORE ANYTHING ELSE: is the API serving? A restore replaces the database under it, and a
    # server that can open a connection mid-swap writes into a cluster that is being moved away.
    # Refusing costs one command; not refusing costs a mixed state nobody can explain afterwards.
    # The route passes api_is_caller=True because it IS the API: it disposes its pool and rebuilds
    # it after the swap, and it cannot refuse a request it is serving.
    if not api_is_caller and _api_is_serving(settings.api_port):
        raise BackupError(
            "the PharmaOS API is running and answering on 127.0.0.1:"
            f"{settings.api_port}{API_HEALTH_PATH} (pharmaos-api.exe). A restore replaces the "
            "database under a running server, so it is refused: close PharmaOS, then run the "
            "restore again. Nothing has been changed."
        )
    # Before anything is decrypted, staged or moved: is this a cluster at all?
    _refuse_foreign_pgdata_target(pgdata_dir)
    recover_interrupted_swap(pgdata_dir)
    _sweep_stale_staging(pgdata_dir)
    # Never depend on one fixed staging port. A postmaster this product cannot
    # see - a leaked staging cluster, something else on the device - otherwise
    # turns every restore into the same bind failure.
    if staging_port is None:
        staging_port = _free_staging_port()
        if not _port_is_free(staging_port):  # pragma: no cover - bind race
            for _ in range(_STAGING_PORT_ATTEMPTS):
                staging_port = _free_staging_port()
                if _port_is_free(staging_port):
                    break
            else:  # pragma: no cover - no free port on the loopback
                raise BackupError("no free loopback port for the staging cluster")
    logger.info("restore staging cluster will listen on 127.0.0.1:%s", staging_port)

    # --- Phase 1: read + gate (the live cluster is NOT touched) -------------
    members = decrypt_backup(backup_file)
    meta = _parse_meta(members)
    # Read BEFORE the live cluster is touched: after the swap the database is the archive's, and
    # the fact that an erasure happened after this file was taken would be gone with it.
    erasure_warning = erasure_restore_warning(meta, live_url=_database_url())
    if erasure_warning is not None:
        logger.warning("restore predates an erasure: %s", erasure_warning)
    our_major = pg_bin.version_major(pg_bin.resolve("initdb"))
    if our_major is not None:
        _check_compatibility(meta, our_pg_major=our_major)
    else:  # pragma: no cover - --version parse failure on bundled binaries
        logger.warning("could not determine bundled PG major — skipping major gate")
    if "db.dump" not in members:
        raise BackupError("backup is missing db.dump")
    keys = _parse_keys(members)
    db_password = str(keys["db_password"])

    # --- Phase 2: build + verify staging (live still serving) ---------------
    # Stage and swap inside the writable pgdata directory (and write logs into
    # logs/) because ProgramData\PharmaOS stays read-only (Users:RX) by design.
    log_dir = _resolve_restore_log_dir(pgdata_dir)
    staging_logfile = log_dir / "pharmaos-pg-staging.log"
    live_logfile = log_dir / "pharmaos-pg.log"
    staging_dir = pgdata_dir / f"{_STAGING_PREFIX}{uuid.uuid4().hex[:8]}"
    previous_dir = pgdata_dir / _INPLACE_PREVIOUS_NAME
    preparing_marker = pgdata_dir / _PREPARING_MARKER_NAME
    promoting_marker = pgdata_dir / _PROMOTING_MARKER_NAME
    swapped = False
    try:
        # NOT mkdir'D FIRST, AND THIS IS THE LAUNCH BLOCKER IT FIXES. initdb accepts a directory
        # that does not exist on both platforms, and on Windows it refuses one that does:
        #   initdb: error: could not create directory ".../.restore-staging-1a2b3c4d": File exists
        # A restore on a Windows device therefore failed at its first step - the pharmacy could not
        # get back to selling from its own backup - and a Linux history could never have seen it,
        # because there an existing empty directory is accepted. initdb makes the directory.
        _init_staging(
            staging_dir,
            db_user=db_user,
            db_password=db_password,
            port=staging_port,
        )
        _pg_ctl_start(staging_dir, staging_logfile)
        _wait_ready(staging_port)

        async def _create_db() -> None:
            conn = await asyncpg.connect(
                _dsn(db_user, db_password, staging_port, "postgres"),
                server_settings=session_server_settings(),
            )
            try:
                await conn.execute(f'CREATE DATABASE "{db_name}"')
            finally:
                await conn.close()

        run_coro_sync(_create_db())
        # Roles first: a dump carries privileges (GRANT ... TO app_user,
        # OWNER TO ...) but not the roles themselves, so pg_restore into a
        # freshly initdb'd cluster fails on a role that does not exist. The role
        # list is read from the dump's own ACL statements, so a backup from
        # another build is covered too. --no-acl is deliberately NOT used: it
        # would make the restore succeed by dropping every GRANT and REVOKE,
        # handing back wider privileges than the backup had.
        dump_roles = _roles_in_dump(members["db.dump"])

        async def _provision_roles() -> list[str]:
            conn = await asyncpg.connect(
                _dsn(db_user, db_password, staging_port, "postgres"),
                server_settings=session_server_settings(),
            )
            try:
                return await provision_restore_roles(
                    conn,
                    dump_roles,
                    app_role=settings.db_app_user,
                    app_password=settings.db_app_password,
                )
            finally:
                await conn.close()

        created_roles = run_coro_sync(_provision_roles())
        logger.info(
            "roles provisioned before restore: created=%s required=%s",
            created_roles,
            sorted(dump_roles),
        )
        _run(
            [
                str(pg_bin.resolve("pg_restore")),
                "--no-owner",
                "--dbname",
                _dsn(db_user, db_password, staging_port, db_name),
            ],
            input=members["db.dump"],
        )
        verification = _verify_staging(
            port=staging_port,
            db_user=db_user,
            db_password=db_password,
            db_name=db_name,
            encryption_key=bytes.fromhex(str(keys["encryption_key_hex"])),
        )
        logger.info("staging verification passed: %s", verification)
        # THE TOTALS, BEFORE ANYTHING MOVES. A restore that cannot say "the same rows came back"
        # can only say "this looks plausible": the schema gate checks that tables exist, this checks
        # that the rows arrived. An archive with no totals (taken before 2 Jan 2027) is reported NOT
        # MEASURED and does not block - refusing an old restore point would be worse than not
        # measuring it, and the archive is often the only thing a pharmacy has left.
        recorded = meta.get("totals")
        staged = verification.get("counts") if isinstance(verification, dict) else None
        mismatched = totals_mismatch(recorded, staged)
        if mismatched is None:
            logger.warning(
                "this archive carries no totals (taken before 2 Jan 2027), so the restored row "
                "counts were NOT MEASURED against the source"
            )
        elif mismatched:
            detail = ", ".join(
                f"{table}: archive {archive}, restored {restored}"
                for table, (archive, restored) in mismatched.items()
            )
            raise BackupError(
                "the restored rows do not match the archive's own totals, so the promotion is "
                f"refused and the live database is untouched: {detail}"
            )
        else:
            logger.info(
                "restore totals match the archive across %d table(s)",
                len(recorded) if isinstance(recorded, dict) else 0,
            )
        # The staging server MUST be down before its contents are moved —
        # a running server holds open handles (rename would fail on Windows)
        # and a copied-under-it data dir would corrupt the promotion.
        _stop_cluster(staging_dir, tolerate_not_running=True)

        # --- Phase 3: swap (the only moment the live cluster is down) -------
        # From here on the database may be older than the mobile device rows the
        # pharmacy approved, so the marker must survive any crash: the API boot
        # path parks every device before it serves a single request.
        _mark_restore_review_pending(pgdata_dir)
        if stop_api is not None:
            stop_api()
        _stop_cluster(pgdata_dir, tolerate_not_running=True)
        saved_secrets = _capture_live_secrets()
        previous_dir.mkdir()
        preparing_marker.write_text("1", encoding="utf-8")
        # Facts that live beside the database (licence high-water mark) must
        # survive the swap: read them before their directory is moved away.
        durable_state = _durable_state_files(pgdata_dir)
        _move_dir_contents(pgdata_dir, previous_dir, skip_internal=True)
        _set_conf_port(staging_dir, port=live_port)
        promoting_marker.write_text("1", encoding="utf-8")
        preparing_marker.unlink(missing_ok=True)
        _move_dir_contents(staging_dir, pgdata_dir)
        _rewrite_durable_state_files(pgdata_dir, durable_state)
        promoting_marker.unlink(missing_ok=True)
        staging_dir.rmdir()
        if os.name != "nt":
            # A freshly recreated empty pgdata_dir (e.g. disaster restore) keeps
            # umask permissions like 0755; PostgreSQL requires 0700 or 0750.
            os.chmod(pgdata_dir, 0o700)
        swapped = True

        # --- Phase 4: restart + restored secrets + post-promotion verify ----
        try:
            _pg_ctl_start(pgdata_dir, live_logfile)
            _wait_ready(live_port)
            _import_restored_secrets(keys)
            from pharmaos_api.migrations_runner import run_migrations

            migrations = run_migrations(
                _dsn(db_user, db_password, live_port, db_name),
                seeds_dir=None,  # default seeds dir — same as the CLI
            )
            # The database is now the snapshot; the numbers this device printed
            # are in the durable mark. Raise every counter to it, so the first
            # sale after a restore cannot reissue a number that is already on a
            # receipt (the UNIQUE index cannot catch that: the restored snapshot
            # no longer holds the row that carried the number).
            from pharmaos_api.services import numbering as _numbering
            from pharmaos_api.utils_async import run_coro_sync as _run_coro_sync

            raised = _run_coro_sync(
                _numbering.reconcile_after_restore(
                    _dsn(db_user, db_password, live_port, db_name), pgdata_dir
                )
            )
            if raised:
                logger.warning("restore raised %s document-number counter(s) to the mark", raised)
            if start_api is not None:
                start_api()
        except Exception as exc:
            # Roll the device back to the exact pre-restore state.
            logger.exception("post-promotion step failed — rolling the swap back")
            _stop_cluster(pgdata_dir, tolerate_not_running=True)
            _rollback_inplace_swap(pgdata_dir, previous_dir)
            if (pgdata_dir / "PG_VERSION").is_file():
                _pg_ctl_start(pgdata_dir, live_logfile)
                _wait_ready(live_port)
            _restore_live_secrets(saved_secrets)
            # The live data is back as it was, so no review is owed.
            _clear_restore_review_marker(pgdata_dir)
            if start_api is not None:
                start_api()
            reason = _restore_rollback_reason(exc)
            if reason is not None:
                # The swap is undone, so this is not an invalid backup: say what
                # happened and that the device is where it started.
                raise RestoreRolledBackError(reason) from exc
            raise
        obsolete_dir = pgdata_dir / f"{_OBSOLETE_PREFIX}{uuid.uuid4().hex[:8]}"
        os.rename(previous_dir, obsolete_dir)
        shutil.rmtree(obsolete_dir, ignore_errors=True)
        logger.info("restore promoted and verified — rollback point removed")
        return {
            "verification": verification,
            "migrations": migrations,
            # THE RESTORE SUCCEEDED AND SOMETHING WAS LOST. Both facts travel together, because a
            # caller that reads only "promoted" would report a clean restore over a patient whose
            # erasure it just undid.
            "erasure_warning": erasure_warning,
        }
    finally:
        if not swapped and staging_dir.exists():
            _stop_cluster(staging_dir, tolerate_not_running=True)
            shutil.rmtree(staging_dir, ignore_errors=True)
        if not swapped:
            preparing_marker.unlink(missing_ok=True)
            promoting_marker.unlink(missing_ok=True)
            _clear_restore_review_marker(pgdata_dir)
            logger.info("restore aborted before promotion — live cluster untouched")


def restore_drill(backup_file: Path, *, drill_database_url: str) -> dict[str, object]:
    """Restore into a DISPOSABLE database and return table counts (sanity check).

    Never points at the live database — the caller supplies a scratch DB URL.
    """
    members = decrypt_backup(backup_file)
    if "db.dump" not in members or not (
        KEYS_ENVELOPE_FILENAME in members or LEGACY_KEYS_FILENAME in members
    ):
        raise BackupError("backup is missing required members")

    _run(
        [
            str(pg_bin.resolve("pg_restore")),
            "--clean",
            "--if-exists",
            "--no-owner",
            "--dbname",
            drill_database_url,
        ],
        input=members["db.dump"],
    )

    # ONE statement returning five named rows, not five statements in one `-c`.
    # psql 14 prints only the LAST result of a multi-statement `-c` while psql 15+
    # prints them all, so on a machine whose PATH psql is older the drill read one
    # line, failed the five-count check, and reported a healthy backup as broken.
    # A UNION ALL is one result set on every version, and the counts stay named.
    out = _run(
        [
            str(pg_bin.resolve("psql")),
            drill_database_url,
            "-tA",
            "-F",
            "|",
            "-c",
            "SELECT 'users', COUNT(*) FROM users "
            "UNION ALL SELECT 'permissions', COUNT(*) FROM permissions "
            "UNION ALL SELECT 'medications', COUNT(*) FROM medications "
            "UNION ALL SELECT 'invoices', COUNT(*) FROM invoices "
            "UNION ALL SELECT 'audit_logs', COUNT(*) FROM audit_logs",
        ]
    ).stdout
    counts: dict[str, int] = {}
    for line in out.decode().strip().splitlines():
        if not line.strip():
            continue
        name, _, raw = line.partition("|")
        counts[name.strip()] = int(raw.strip())
    expected = ("users", "permissions", "medications", "invoices", "audit_logs")
    missing = [name for name in expected if name not in counts]
    if missing:
        raise BackupError(f"restore drill returned an unexpected count set (missing {missing})")
    _parse_keys(members, require_db_password=False)  # keys bundle must parse
    result: dict[str, object] = {name: counts[name] for name in expected}
    # Which shape this archive is, so the drill can say it out loud: a legacy
    # archive restoring is not the same as a legacy archive being safe, and the
    # operator reading this line at 11pm needs to know which they just proved.
    result["keys_envelope"] = "recovery_v1" if KEYS_ENVELOPE_FILENAME in members else "legacy"
    return result


def upload_to_cloud(backup_file: Path) -> bool:
    """One-way encrypted copy to Supabase Storage. Returns False (with a warning)
    when the cloud is not configured yet — backup remains local-only."""
    supabase_url = os.environ.get("SUPABASE_URL", "")
    anon_key = os.environ.get("SUPABASE_ANON_KEY", "")
    bucket = os.environ.get("BACKUP_CLOUD_BUCKET", "")
    if not (supabase_url and anon_key and bucket):
        logger.warning("Cloud backup not configured (SUPABASE_URL/ANON_KEY/BACKUP_CLOUD_BUCKET).")
        return False

    host = urlparse(supabase_url).netloc
    if not host:
        raise BackupError("SUPABASE_URL is not a valid URL")

    object_path = f"{backup_file.name}"
    endpoint = f"{supabase_url.rstrip('/')}/storage/v1/object/{bucket}/{object_path}"
    response = httpx.post(
        endpoint,
        content=backup_file.read_bytes(),
        headers={
            "Authorization": f"Bearer {anon_key}",
            "apikey": anon_key,
            "Content-Type": "application/octet-stream",
            "x-upsert": "false",  # one-way: never overwrite history
        },
        timeout=120,
    )
    if response.status_code not in (200, 201):
        raise BackupError(f"cloud upload failed: HTTP {response.status_code}")
    logger.info("Backup uploaded to cloud bucket '%s' as '%s'.", bucket, object_path)
    return True


# ---------------------------------------------------------------------------
# Wave 1 §2 — destination health, retention policy, free-space guard
# ---------------------------------------------------------------------------

#: The retention rule in one place so the operator docs, the health screen and
#: the prune call cannot drift apart. Every configured destination keeps the
#: newest N encrypted backups (N = settings.backup_keep_count, default 14 ≈ two
#: weeks of daily backups); the newest file is never pruned, and a keep value
#: below 1 is refused rather than treated as "delete everything".
RETENTION_POLICY: dict[str, object] = {
    "unit": "encrypted backup files per destination",
    "default_keep": 14,
    "minimum_keep": 1,
    "destinations": "primary, secondary (USB/external disk), optional cloud copy",
    "rule": (
        "keep the newest N backups on EVERY configured destination; prune oldest first; "
        "never prune the newest file; refuse keep < 1"
    ),
}


def retention_keep() -> int:
    """Effective keep count for this device (never below the policy minimum)."""
    from pharmaos_api.config import get_settings

    configured = int(get_settings().backup_keep_count)
    minimum = RETENTION_POLICY["minimum_keep"]
    return max(configured, minimum if isinstance(minimum, int) else 1)


def read_backup_status(backup_dir: Path) -> dict[str, object] | None:
    """The last recorded backup job outcome, or None when nothing was recorded.

    Read-only and tolerant: a truncated status file (power loss during the
    write is already prevented by the atomic replace) must never raise on the health path.
    """
    target = backup_dir / STATUS_FILENAME
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def free_space_report(path: Path) -> dict[str, object]:
    """Free/total bytes for the volume holding `path` (its nearest existing parent).

    The dashboard and the pre-update gate both need this: a backup that cannot
    be written because the disk is full is the same failure as no backup at all, only later.
    """
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError as exc:
        return {
            "path": str(path),
            "exists": probe.exists(),
            "free_bytes": None,
            "total_bytes": None,
            "free_percent": None,
            "error": str(exc)[:200],
        }
    free_percent = round(100.0 * usage.free / usage.total, 1) if usage.total else 0.0
    return {
        "path": str(path),
        "exists": probe.exists(),
        "free_bytes": usage.free,
        "total_bytes": usage.total,
        "free_percent": free_percent,
        "error": None,
    }


def destination_snapshot(destination: Path, *, now: dt.datetime | None = None) -> dict[str, object]:
    """State of ONE backup destination: newest file, its age, its integrity.

    `newest_checksum_ok` is the honest answer to "is there a usable backup
    here" — a file whose sidecar hash no longer matches is corruption, not a
    backup, and the dashboard must say so instead of showing a green tick.
    """
    moment = now or dt.datetime.now(dt.UTC)
    snapshot: dict[str, object] = {
        "path": str(destination),
        "exists": destination.is_dir(),
        "writable": _is_dir_writable(destination),
        "backup_count": 0,
        "newest_file": None,
        "newest_age_hours": None,
        "newest_checksum_ok": None,
        "newest_size_bytes": None,
    }
    snapshot.update(
        {
            key: value
            for key, value in free_space_report(destination).items()
            if key in ("free_bytes", "total_bytes", "free_percent")
        }
    )
    if not destination.is_dir():
        return snapshot
    files: list[Path] = []
    try:
        files = sorted(
            (p for p in destination.glob(f"*{BACKUP_SUFFIX}") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
        )
    except OSError as exc:
        snapshot["error"] = str(exc)[:200]
        return snapshot
    snapshot["backup_count"] = len(files)
    if not files:
        return snapshot
    newest = files[-1]
    stat = newest.stat()
    snapshot["newest_file"] = newest.name
    snapshot["newest_size_bytes"] = stat.st_size
    snapshot["newest_age_hours"] = round((moment.timestamp() - stat.st_mtime) / 3600, 1)
    snapshot["newest_checksum_ok"] = verify_checksum(newest)
    return snapshot


def backup_health(
    *,
    backup_dir: Path,
    secondary_dir: Path | None,
    min_free_bytes: int,
    max_age_hours: float,
    now: dt.datetime | None = None,
) -> dict[str, object]:
    """One honest verdict over the whole backup subsystem (Wave 1 §2).

    Every problem is listed with a stable code so the dashboard, the alert
    rules and the support bundle can agree without re-deriving the state:
      backup_never_run, backup_job_failed, backup_stale, backup_corrupt,
      disk_space_low, secondary_missing, secondary_stale, secondary_corrupt
    """
    issues: list[dict[str, object]] = []
    primary = destination_snapshot(backup_dir, now=now)
    secondary = destination_snapshot(secondary_dir, now=now) if secondary_dir is not None else None
    status = read_backup_status(backup_dir)

    if status is not None and status.get("status") == "failure":
        issues.append(
            {
                "code": "backup_job_failed",
                "detail": str(status.get("error") or "")[:300],
                "at": status.get("completed_at"),
            }
        )

    if not primary["backup_count"]:
        # THE CODE ALREADY SAYS IT. A detail that repeats its own code is a field a reader learns to
        # skip, and this one is rendered raw on the health screen.
        issues.append({"code": "backup_never_run", "detail": None})
    else:
        if primary["newest_checksum_ok"] is False:
            issues.append(
                {"code": "backup_corrupt", "detail": f"checksum mismatch: {primary['newest_file']}"}
            )
        age = primary["newest_age_hours"]
        if isinstance(age, (int, float)) and age > max_age_hours:
            issues.append(
                {
                    "code": "backup_stale",
                    "detail": f"newest backup is {age}h old (limit {max_age_hours}h)",
                }
            )

    free_bytes = primary.get("free_bytes")
    if isinstance(free_bytes, int) and free_bytes < min_free_bytes:
        issues.append(
            {
                "code": "disk_space_low",
                "detail": f"{free_bytes} bytes free on the backup volume "
                f"(minimum {min_free_bytes})",
            }
        )

    if secondary_dir is not None and secondary is not None:
        if not secondary["exists"]:
            issues.append(
                {"code": "secondary_missing", "detail": f"{secondary_dir} is not reachable"}
            )
        elif not secondary["backup_count"]:
            issues.append(
                {
                    "code": "secondary_stale",
                    "detail": "second destination holds no backup yet",
                }
            )
        else:
            if secondary["newest_checksum_ok"] is False:
                issues.append(
                    {
                        "code": "secondary_corrupt",
                        "detail": f"checksum mismatch: {secondary['newest_file']}",
                    }
                )
            sec_age = secondary["newest_age_hours"]
            if isinstance(sec_age, (int, float)) and sec_age > max_age_hours:
                issues.append(
                    {
                        "code": "secondary_stale",
                        "detail": f"newest copy on the second destination is {sec_age}h old",
                    }
                )

    return {
        "state": "ok" if not issues else "attention",
        "issues": issues,
        "last_job": status,
        "primary": primary,
        "secondary": secondary,
        "policy": dict(RETENTION_POLICY),
        "max_age_hours": max_age_hours,
        "min_free_bytes": min_free_bytes,
    }
