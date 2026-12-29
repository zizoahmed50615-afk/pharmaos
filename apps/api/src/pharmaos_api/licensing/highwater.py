"""The licence high-water mark, mirrored outside the database (audit finding).

The high-water mark is what stops a clock rollback from un-expiring a licence:
status is decided against `max(now, high_water)`. It lived only in the database
(license_state.high_water_utc and the head of the license_clock_events chain),
so restoring an older backup rolled it back with everything else and a restore
could un-expire a licence the owner had let lapse.

This mirrors it to a file in the pgdata directory, outside the restored
contents, exactly like the restore-review marker (services/restore_marker.py):
the database copy is the working value, the file is the durable fact. On every
evaluation the effective high-water is the LATER of the two, and a database
value behind the file is reported as a rollback incident instead of silently
winning.

Deliberately dependency-free: the licensing evaluation imports it and nothing
else should need to.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
from datetime import UTC, datetime
from pathlib import Path

FILE_NAME = ".license-highwater"


def path(pgdata_dir: Path) -> Path:
    return pgdata_dir / FILE_NAME


def read(pgdata_dir: Path) -> datetime | None:
    """The durable high-water, or None when the file is absent or unreadable."""
    try:
        raw = path(pgdata_dir).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    # A SIGNED LINE IS "value mac". `read` is the value-only reader the rest of the
    # tree uses, so it must understand both formats: a bare timestamp from an older
    # build, and a signed one from this one. `read_checked` is what decides whether
    # the line's integrity holds.
    value_part = raw.split(" ", 1)[0]
    try:
        value = datetime.fromisoformat(value_part)
    except ValueError:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _write_private(target: Path, text: str) -> None:
    """Write a licence artefact with the permissions the key store already uses.

    THE STATE DIRECTORY HOLDS LICENCE HISTORY, NOT A CACHE. Until 25 Dec 2026 these files were
    written with the process umask - 0o644 on a default install, inside a directory the installer
    created world-traversable - so every local account could read the device's high-water mark, its
    revocation mirror and its restore marker. The MAC on the line makes them unforgeable, not
    private: an HMAC over a timestamp still tells the reader the timestamp, and "this pharmacy's
    licence was restored on the 12th" is exactly the kind of fact a licence file should not leak to
    whatever else runs on a shared till.

    The directory is tightened as well as created: an install that already exists keeps the mode it
    was made with, and fixing it only on new installs would leave every existing device readable.
    A filesystem without POSIX modes (Windows) answers OSError and keeps the ACL the installer set;
    this must never be the reason a boot fails, so both chmods are best-effort and the write itself
    is not.
    """
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(target.parent, 0o700)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)
    with contextlib.suppress(OSError):
        os.chmod(target, 0o600)


def record(pgdata_dir: Path, value: datetime | None) -> None:
    """Advance the durable high-water to `value`. It is NEVER lowered: a lower
    value means the database was restored from an older backup, which is exactly
    what this file exists to survive."""
    if value is None:
        return
    current = read(pgdata_dir)
    if current is not None and current >= value:
        return
    _write_private(path(pgdata_dir), value.isoformat())


# --- SIGNED MIRROR (the file has no integrity of its own) -------------------
#
# A bare ISO timestamp cannot be told apart from an edited one, so the mirror
# could not answer the only question that matters: was this file rewritten? It is
# signed with the device's clock key - the same key that signs the external stores
# - and the MAC travels on the same line as the value.
#
# WHY THIS DOES NOT RE-CREATE THE FALSE ACCUSATION IT EXISTS TO STOP. The clock
# key rides the backup envelope (backup_service._LIVE_SECRETS / clock_hmac_key_hex),
# so a restore brings back the key the mirror was written under. It does not always:
# a backup older than the clock key restores none, and a rotated key restores the
# old one. So a MAC mismatch is NOT proof of forgery, and the caller decides by
# DIRECTION: a file that reads AHEAD can only expire a licence early and is re-signed
# at the next boot; a file that reads BEHIND is the attack direction and is a finding.
#
# The four states a caller has to handle, and what each means:
#   valid      - the file was written by this installation's key
#   unsigned   - written before this build; re-sign it, do not accuse the upgrade
#   forged     - parseable, but the MAC does not match
#   unreadable - present and not parseable (an I/O error or a truncated write: the
#                only case where "we do not know" is the honest answer)
#   absent     - no file at all (an upgrade, or a deleted file: indistinguishable)


def _mac(key: bytes, value: str) -> str:
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()


def read_checked(pgdata_dir: Path, key: bytes) -> tuple[datetime | None, str]:
    """The durable high-water and what the file's own integrity says about it."""
    try:
        raw = path(pgdata_dir).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None, "absent"
    except OSError:
        return None, "unreadable"
    if not raw:
        return None, "absent"
    value_part, _, mac_part = raw.partition(" ")
    try:
        value = datetime.fromisoformat(value_part)
    except ValueError:
        return None, "unreadable"
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    if not mac_part:
        return value, "unsigned"
    return (
        (value, "valid")
        if hmac.compare_digest(mac_part, _mac(key, value_part))
        else (
            value,
            "forged",
        )
    )


def record_signed(pgdata_dir: Path, value: datetime | None, key: bytes) -> None:
    """Advance the durable high-water, signed. Never lowers."""
    if value is None:
        return
    current, _ = read_checked(pgdata_dir, key)
    if current is not None and current >= value:
        # Re-sign an unsigned or unreadable-but-parseable file in place, without
        # lowering it: the upgrade path writes its signature on the first boot.
        existing, status = read_checked(pgdata_dir, key)
        if existing is not None and status != "valid":
            _write_private(
                path(pgdata_dir), f"{existing.isoformat()} {_mac(key, existing.isoformat())}"
            )
        return
    body = value.isoformat()
    _write_private(path(pgdata_dir), f"{body} {_mac(key, body)}")
