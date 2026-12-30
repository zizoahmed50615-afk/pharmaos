"""The PostgreSQL durability contract, in one place and in the operator's words.

WHY THIS FILE EXISTS. `postgres-settings --assert` reads wal_level, synchronous_commit, fsync and
full_page_writes off the running server and fails when they are not the contract this product
needs. Until 30 Dec 2026 the only caller in the whole repository was `installer/smoke-test.ps1`, so
the sentence "the installer refuses a non-durable server" was true of the smoke test and false of
every machine a pharmacy actually installed.

AND NOTHING ELSE CHECKED EITHER. `_pin_cluster_config` (services/backup_service.py:988) has exactly
one caller - the restore's staging cluster (backup_service.py:1513) - so a fresh cluster is never
pinned at creation in this tree. What a pharmacy runs on is initdb's defaults, which happen to be
the four values below; that is why nobody has been hurt, not because anything asserted them.

WHERE IT RUNS NOW. The API's lifespan, before the boot migrations (main.py), so it runs on every
start of an installed machine and before anything is written into a cluster that may already hold
data. It REFUSES to serve rather than warning, and that is a decision: a product that keeps selling
while committed sales sit in the operating system's page cache is the failure this file exists to
prevent. A machine that will not start is loud and fixable in a minute; a machine that starts and
quietly risks the day's money is not.

THE MESSAGE IS FOR THE PERSON STANDING AT THE COUNTER AT NINE IN THE MORNING: which setting, what
it found, what it expected, the file it lives in, and the lines to change. A refusal whose text a
pharmacist cannot act on has replaced a silent risk with an outage.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

# The four settings that decide whether a committed sale survives a power cut. wal_level=replica is
# what archiving and a restore of the day need; fsync and full_page_writes are what put the write on
# the disk; synchronous_commit=on is what waits for it before the sale is acknowledged.
EXPECTED: dict[str, str] = {
    "wal_level": "replica",
    "synchronous_commit": "on",
    "fsync": "on",
    "full_page_writes": "on",
}


def mismatches(actual: Mapping[str, str]) -> dict[str, tuple[str, str]]:
    """{setting: (found, expected)} for every setting that is not the contract. Empty means fine."""
    return {
        name: (str(actual.get(name, "missing")), want)
        for name, want in EXPECTED.items()
        if str(actual.get(name, "missing")) != want
    }


def refusal(actual: Mapping[str, str], config_path: Path) -> str | None:
    """The operator's sentence, or None when the server may serve.

    Pure on purpose: the decision is testable without a database, and the same function is what the
    CLI, the smoke test and the API's startup all run, so the three cannot drift apart.
    """
    bad = mismatches(actual)
    if not bad:
        return None
    rows = "\n".join(
        f"  {name:<19}{found:<13}must be {want}" for name, (found, want) in bad.items()
    )
    fixes = "\n".join(f"       {name} = {want}" for name, (_found, want) in bad.items())
    return (
        "PharmaOS did not start: PostgreSQL on this machine is set up in a way that can lose a day "
        "of sales.\n"
        "\n"
        "  setting            found        must be\n"
        f"{rows}\n"
        "\n"
        "PostgreSQL reads these from this file:\n"
        f"  {config_path}\n"
        "\n"
        "To fix it, on this computer:\n"
        "  1. Open that file with Notepad, running Notepad as Administrator.\n"
        "  2. Change these lines (add a line if it is missing):\n"
        f"{fixes}\n"
        "  3. Save the file.\n"
        "  4. Close PharmaOS completely and start it again. If it still refuses, restart the\n"
        "     computer and start PharmaOS.\n"
        "\n"
        "No data was changed by this check. If you did not change these settings yourself, ask "
        "whoever did before changing them back.\n"
    )


async def read(dsn: str) -> dict[str, str]:
    """The four settings as the running server reports them.

    `current_setting` on a connection that carries nothing but a timezone, so what comes back is
    the server's own value rather than anything this process set.
    """
    import asyncpg

    from pharmaos_api.config import session_server_settings

    conn = await asyncpg.connect(dsn, server_settings=session_server_settings())
    try:
        return {
            name: str(await conn.fetchval("SELECT current_setting($1)", name))
            for name in EXPECTED
        }
    finally:
        await conn.close()
