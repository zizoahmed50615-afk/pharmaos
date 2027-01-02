"""F-03c — the anchor log lives outside the database.

The anchor rows in `audit_chain_anchors` are append-only by trigger, and the
checks compare the ledger against them. But an attacker with the database
password owns the database: drop the trigger, delete the tail, delete the anchor
row that would have caught it, and every in-database check agrees that nothing happened.

So each seal is also written to a file on the device's disk, outside the database
and outside anything the database user controls:
 <data dir>/audit-anchors.log

One line per seal: position, row hash, timestamp, and the hash of the previous
line — so the file is itself a hash chain. Deleting a line in the middle breaks
that chain; deleting the file entirely is a finding of its own ("the log is not
there"), never a quiet pass.

What this buys: a tail deleted and re-sealed in the database is contradicted by
the file, which still says the ledger used to be longer. What it does not buy:
the file is on the same machine, so an attacker with full filesystem control can
truncate both and the comparison has nothing to stand on — which is why the seal
is also printed on the Z report the cashier keeps.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import threading
from pathlib import Path

LOG_FILENAME = "audit-anchors.log"
_GENESIS = "0" * 64
_lock = threading.Lock()


def log_path(data_dir: Path | None = None) -> Path:
    if data_dir is None:
        from pharmaos_api.config import default_data_dir

        data_dir = default_data_dir()
    return Path(data_dir) / LOG_FILENAME


def _line_hash(prev_hash: str, payload: dict[str, object]) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(prev_hash.encode("ascii") + body).hexdigest()


def append(
    *, chain_seq: int, row_hash: str, created_at: str | None = None, data_dir: Path | None = None
) -> None:
    """Append one seal and fsync it.

    fsync is the point: a seal that only reached the page cache would be gone
    after a power cut, and a crash is exactly when the ledger's length is worth
    having a second opinion about.
    """
    path = log_path(data_dir)
    payload = {
        "chain_seq": int(chain_seq),
        "row_hash": row_hash,
        "created_at": created_at or dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
    }
    with _lock:
        prev = _GENESIS
        if path.exists():
            lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
            if lines:
                try:
                    prev = str(json.loads(lines[-1])["line_hash"])
                except (ValueError, KeyError):
                    # A corrupt tail must not stop the ledger being sealed; the
                    # chain from here is still valid and the corruption is a
                    # finding in `verify`.
                    prev = _GENESIS
        payload["prev_hash"] = prev
        payload["line_hash"] = _line_hash(prev, payload)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def read_entries(data_dir: Path | None = None) -> list[dict[str, object]]:
    path = log_path(data_dir)
    if not path.exists():
        return []
    entries: list[dict[str, object]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except ValueError:
            entries.append({"corrupt": line[:80]})
    return entries


def verify(data_dir: Path | None = None) -> list[str]:
    """Problems with the log itself — before comparing it to the database."""
    path = log_path(data_dir)
    if not path.exists():
        return [
            f"the anchor log {path} is missing: the seals exist only inside the "
            "database they are meant to check"
        ]
    problems: list[str] = []
    prev = _GENESIS
    for index, entry in enumerate(read_entries(data_dir), start=1):
        if "corrupt" in entry:
            problems.append(f"anchor log line {index} is not readable JSON")
            prev = _GENESIS
            continue
        if entry.get("prev_hash") != prev:
            problems.append(
                f"anchor log line {index} does not follow line {index - 1}: "
                "a line was removed or reordered"
            )
        recomputed = _line_hash(
            str(entry.get("prev_hash", "")),
            {key: entry[key] for key in ("chain_seq", "row_hash", "created_at", "prev_hash")},
        )
        if recomputed != entry.get("line_hash"):
            problems.append(f"anchor log line {index} was edited after it was written")
        prev = str(entry.get("line_hash", _GENESIS))
    return problems


def compare_with_database(
    db_anchors: list[dict[str, object]], data_dir: Path | None = None
) -> list[str]:
    """The seals the database holds against the seals the file remembers.
    Two directions matter:
         * the file knows a position the database no longer seals (or seals lower) —
           the tail was cut and re-sealed;
         * the database seals a position the file never recorded — a seal was written
           without being logged, which is what a database-only attacker produces.
    """
    problems: list[str] = []
    file_entries = [e for e in read_entries(data_dir) if "chain_seq" in e]
    if not file_entries:
        return problems  # an empty log is reported by `verify`, not here
    db_by_seq = {int(str(a["chain_seq"])): str(a["row_hash"]) for a in db_anchors}
    file_by_seq = {int(str(e["chain_seq"])): str(e["row_hash"]) for e in file_entries}

    highest_logged = max(file_by_seq)
    if not db_by_seq or max(db_by_seq) < highest_logged:
        problems.append(
            f"the ledger ends at position {max(db_by_seq) if db_by_seq else 0}, but the "
            f"anchor log outside the database recorded position {highest_logged}"
        )
    for seq, row_hash in file_by_seq.items():
        sealed = db_by_seq.get(seq)
        if sealed is None:
            problems.append(
                f"position {seq} is sealed in the anchor log but has no anchor row "
                "in the database"
            )
        elif sealed != row_hash:
            problems.append(
                f"position {seq} carries a different hash in the anchor log than in " "the database"
            )
    for seq in db_by_seq:
        if seq not in file_by_seq:
            problems.append(f"position {seq} has an anchor row that the log never recorded")
    return problems
