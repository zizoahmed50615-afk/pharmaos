"""A disposable database for a restore drill, named for the run that made it.

The drill used to drop and recreate a FIXED database name. That made it a shared
mutable resource in a suite that can be killed, run twice, or run by two people at
once: a killed run leaves a backend connected to the drill database, the next
run's `DROP DATABASE` waits on it, and the suite wedges - 55 seconds in, before a
single test line is printed, which reads as "the backup path is broken" rather
than "the fixture cannot get a lock".

So the name carries the process id and a random suffix, the fixture drops it in
teardown, the drop carries `WITH (FORCE)` for the case where the test's own
connection is still open, and every statement runs with a `lock_timeout` so a
blocked drop fails loudly in two seconds naming the lock instead of hanging.

The fixed names are still what `docs/backup-restore-ar.md` shows for a manual
drill (`--drill-database-url .../pharmaos_drill`); nothing here depends on them,
and no test uses them.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import uuid
from collections.abc import Iterator

#: A blocked statement fails in two seconds, naming the lock, instead of waiting.
_PSQL_ENV = {**os.environ, "PGOPTIONS": "-c lock_timeout=2s"}


def _psql(url: str, statement: str, *, check: bool = True) -> None:
    subprocess.run(["psql", url, "-qc", statement], check=check, env=_PSQL_ENV, timeout=120)


@contextlib.contextmanager
def drill_database(prefix: str) -> Iterator[str]:
    """Create a drill database nobody else can be holding, and drop it after."""
    # CREATING A DRILL DATABASE IS AN INSTALLER ACTION. On a device the drill is run by the
    # installer, not by the serving role, so the admin connection is the owner's: app_user is
    # forbidden to CREATE DATABASE and must be. PHARMAOS_QA_OWNER_URL names it when the suite
    # runs as app_user; without it the two are the same connection, as they always were.
    base = os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ["DATABASE_URL"]
    admin_url = base.rsplit("/", 1)[0] + "/postgres"
    name = f"{prefix}_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    _psql(admin_url, f'CREATE DATABASE "{name}";')
    try:
        yield base.rsplit("/", 1)[0] + "/" + name
    finally:
        _psql(admin_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);', check=False)
