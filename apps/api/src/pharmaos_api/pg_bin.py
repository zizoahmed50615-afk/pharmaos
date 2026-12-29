"""Central resolver for PostgreSQL client binaries (installer decision 6).

The device bundle ships PG17 binaries under <install>\\resources\\pg\\bin and
points PG_BIN_DIR at them; dev/CI resolves from PATH. ONE resolver for
backup/restore/migrate/diagnostics — never scattered per-call lookups — and
it exposes version parsing so a client/server mismatch is detectable (the
CI "pg_dump refuses a newer server" lesson, made structural).
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

from pharmaos_api.config import get_settings

# Everything the device runtime may need, resolved through this module only.
CLIENT_TOOLS = (
    "initdb",
    "pg_ctl",
    "postgres",
    "pg_dump",
    "pg_restore",
    "pg_isready",
    "psql",
)

_VERSION_RE = re.compile(r"\(PostgreSQL\) (\d+)\.")


class PgBinaryNotFoundError(RuntimeError):
    """A required PostgreSQL binary is neither in PG_BIN_DIR nor on PATH."""


def configured_pg_bin_dir() -> Path | None:
    raw = get_settings().pg_bin_dir
    return Path(raw) if raw else None


def exe_name(tool: str) -> str:
    """The name a PostgreSQL binary has on this platform.

    PUBLIC because there is a second reader of the same rule: services/gate_environment.py
    checks that PG_BIN_DIR holds the binaries the gate image needs, and it looked for the bare
    name - so on Windows it asked for `initdb` while the directory holds `initdb.exe`, and four
    checks failed on the runner on 24 Dec 2026 saying the bundled binaries were incomplete when
    they were complete. One rule, one implementation; a copy of a rule is a copy that drifts.
    """
    return f"{tool}.exe" if os.name == "nt" else tool


def resolve(tool: str) -> Path:
    """Absolute path to a PostgreSQL client binary. PG_BIN_DIR (the bundled
    device binaries) wins over PATH; a configured dir that lacks the binary
    is an error, not a silent PATH fallback — the bundle must be complete."""
    if tool not in CLIENT_TOOLS:
        raise ValueError(f"unknown PostgreSQL tool: {tool}")
    override = configured_pg_bin_dir()
    if override is not None:
        candidate = override / exe_name(tool)
        if candidate.is_file():
            return candidate
        raise PgBinaryNotFoundError(
            f"{tool} not found in PG_BIN_DIR ({override}) — the bundled "
            "PostgreSQL binaries are incomplete."
        )
    found = shutil.which(tool)
    if found:
        return Path(found)
    raise PgBinaryNotFoundError(
        f"{tool} not found on PATH — on a device, PG_BIN_DIR must point at "
        "the bundled PostgreSQL binaries."
    )


def version_major(tool_path: Path) -> int | None:
    """Major version of a PG binary, e.g. 'pg_dump (PostgreSQL) 17.2' -> 17."""
    # A --version probe should answer in milliseconds; a deadline here means a
    # broken or blocked binary fails the version check instead of hanging the
    # process that is booting. Every subprocess call in this package carries one
    # except the detached postgres start, which is meant to outlive its parent.
    result = subprocess.run(  # noqa: S603  (resolved path from this module)
        [str(tool_path), "--version"], capture_output=True, text=True, check=False, timeout=10
    )
    match = _VERSION_RE.search(result.stdout)
    return int(match.group(1)) if match else None
