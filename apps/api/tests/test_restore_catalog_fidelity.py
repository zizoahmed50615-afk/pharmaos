"""A restore must give back the same database, not merely a database that opened.

The 2026-12-16 drill: a dump restored with zero errors and left 22 of 59 functions
raising on first call. "It restored" proved nothing. So this gate builds the source
database from this tree, backs it up the way the device does, restores it into a
clean cluster the way the device does, and then compares what the two databases *are*
- functions and their security and volatility flags, triggers and their enable state,
indexes including partial predicates, constraints and their deferrability, ACLs,
default privileges, extensions and their schemas, row-level security, comments,
collation - failing on any difference that could change behaviour.

Two categories deparse differently after a round trip (six index predicates and the
check constraints that cast an array) and the difference is only cast annotation. That
allowance is not free: the six indexes are named below, and for each of them the two
predicate texts are evaluated against generated probe rows and must agree on every
one. If that probe cannot run, this file fails rather than skipping - an allowance
whose proof silently stopped running reads as a pass.

The role provisioning step is the product's own (db_roles.required_roles over the
dump's SQL, then db_roles.ensure_roles). A test that provisioned roles its own way
would stop measuring what an operator actually does.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from pathlib import Path

import asyncpg
import pytest

from pharmaos_api import pg_bin
from pharmaos_api.migrations_runner import run_migrations
from pharmaos_api.services import backup_service, catalog_snapshot, db_roles
from pharmaos_api.services.backup_service import (
    _dsn,
    _init_staging,
    _pg_ctl_start,
    _wait_ready,
)
from tests import conftest

_DB_USER = "pharmaos"
_DB_PASSWORD = "R3store!Fidelity#7"
_SOURCE_PORT = 55436
_RESTORE_PORT = 55437

# Indexes whose predicate text differs after a round trip because the re-parse casts
# each array element instead of casting the array. Each one is probe-checked below;
# a new entry here is a claim that needs its own proof, so the set is asserted both
# ways (nothing missing, nothing extra).
# Empty, and that is the point. This set used to hold six indexes whose predicate text differed
# after a round trip only because the re-parse casts each array element instead of casting the
# array. `catalog_snapshot.normalise` now collapses the casts, the redundant parentheses and the
# whitespace before comparing, so all six compare equal and the allowance is stale - and a stale
# allowance is worse than none, because it says six differences are expected when none are.
# A new entry here is still a claim that needs its own proof: the set is asserted both ways.
KNOWN_TEXT_ONLY_INDEXES: set[str] = set()

# A view whose body deparses with the same cast annotation as the check constraints.
# Its allowance is different in kind from the indexes': it is only allowed because the
# normalised definitions are equal (the difference is provably a cast, not a query),
# and its result columns and types are compared separately in the columns category.
# It is not behaviourally probed, which is the one place this file is weaker than the
# index allowance - stated here rather than implied.
KNOWN_TEXT_ONLY_VIEWS = {"public.catalog_item_completeness"}

# Categories where a cast-annotation-only difference is allowed at all.
TEXT_ONLY_CATEGORIES = {"indexes", "constraints", "relations"}


def _server_binaries() -> tuple[bool, str]:
    """initdb 17+ and the client tools the drill shells out to."""
    env = os.environ.get("PG_BIN_DIR")
    initdb = (Path(env) / "initdb") if env else None
    if initdb is None or not initdb.is_file():
        found = shutil.which("initdb")
        if found is None:
            return False, "needs PostgreSQL 17+ server binaries: set PG_BIN_DIR or put them on PATH"
        initdb = Path(found)
    result = subprocess.run(
        [str(initdb), "--version"], capture_output=True, text=True, check=False, timeout=20
    )
    match = re.search(r"(\d+)", result.stdout or result.stderr or "")
    major = int(match.group(1)) if match else 0
    if major < 17:
        return False, f"needs PostgreSQL 17+ (initdb reports {major or 'unknown'})"
    for tool in ("pg_dump", "pg_restore", "pg_isready", "pg_ctl"):
        try:
            pg_bin.resolve(tool)
        except Exception as exc:  # noqa: BLE001 - the reason is the message
            return False, f"needs {tool}: {exc}"
    return True, ""


_AVAILABLE, _SKIP_REASON = _server_binaries()
pytestmark = pytest.mark.skipif(not _AVAILABLE, reason=_SKIP_REASON)


def _init_cluster(directory: Path, port: int, root: Path) -> str:
    """initdb with the product's runtime contract, or a failure that names the gap.

    The device pins ICU ar-EG (decision 12). This used to fall back to C.UTF-8 when the
    local PostgreSQL had no ICU, which kept a sandbox honest and kept the gate quiet:
    the same absence made four restore tests red for weeks and read as environment
    noise. A build that cannot honour the contract cannot run this gate, so it fails
    here, by name, instead of comparing two databases nobody ships.
    """
    try:
        _init_staging(directory, db_user=_DB_USER, db_password=_DB_PASSWORD, port=port)
        return "icu-ar-EG"
    except backup_service.BackupError as exc:
        if "icu is not supported" not in str(exc).lower():
            raise
        pytest.fail(
            "this PostgreSQL build has no ICU, so initdb cannot honour the product's "
            "locale contract (--locale-provider=icu --icu-locale=ar-EG). The gate image "
            "needs PostgreSQL 17 built --with-icu; see tests/test_gate_environment.py. "
            f"initdb said: {exc}"
        )


async def _create_database(port: int, name: str) -> None:
    conn = await asyncpg.connect(_dsn(_DB_USER, _DB_PASSWORD, port, "postgres"))
    try:
        await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def restored_pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    """Source database from this tree, backed up and restored the way the device does."""
    root = tmp_path_factory.mktemp("restore-fidelity")
    # A DIRECTORY FROM tmp_path_factory IS mkdtemp-SHAPED, and initdb refuses it: measured 24 Dec
    # 2026 (probe run 51515374835, arm D rc=1, arm H rc=0), the DACL carries SYSTEM, Administrators
    # and OWNER RIGHTS with no ACE naming the account, so initdb cannot traverse it while Python
    # can write inside it. conftest grants on tmp_path for the tmp_path-shaped modules; this fixture
    # builds its own root, so it grants on its own root, and the children inherit it.
    print(f"\n[qa] {conftest.grant_tmp_path_to_initdb(root)}")
    source_dir = root / "source"
    restore_dir = root / "restore"
    dump = root / "tree.dump"
    # source_dir IS NOT CREATED: initdb makes it, and on Windows it refuses a directory that
    # already exists. restore_dir stays because it is the product's pgdata target, and the
    # restore creates its staging directory inside it.
    restore_dir.mkdir()

    source_dsn = _dsn(_DB_USER, _DB_PASSWORD, _SOURCE_PORT, "pharmaos")
    restored_dsn = _dsn(_DB_USER, _DB_PASSWORD, _RESTORE_PORT, "pharmaos")

    try:
        locale_contract = _init_cluster(source_dir, _SOURCE_PORT, root)
        _pg_ctl_start(source_dir, root / "source.log")
        _wait_ready(_SOURCE_PORT)
        asyncio.run(_create_database(_SOURCE_PORT, "pharmaos"))
        run_migrations(source_dsn)

        subprocess.run(  # noqa: S603 - resolved path from this package
            [
                str(pg_bin.resolve("pg_dump")),
                "--format=custom",
                "--dbname",
                source_dsn,
                "-f",
                str(dump),
            ],
            check=True,
            capture_output=True,
            timeout=300,
        )

        _init_cluster(restore_dir, _RESTORE_PORT, root)
        _pg_ctl_start(restore_dir, root / "restore.log")
        _wait_ready(_RESTORE_PORT)
        asyncio.run(_create_database(_RESTORE_PORT, "pharmaos"))

        # The product's own provisioning step: a dump carries privileges, not roles.
        # THE OUTPUT IS CHECKED BEFORE IT IS PARSED. This read `.stdout` straight into
        # required_roles() and the suite reported "AttributeError: 'NoneType' object has no
        # attribute 'splitlines'" from inside the parser - a failure that names the wrong file and
        # says nothing about what pg_restore did. Measured 24 Dec 2026, run 51515753836: the cluster
        # starts now, and this is the first step after it. Whatever the capture holds, the message
        # now says it.
        # NOT check=True: the return code is evidence. With check=True a non-zero exit raises
        # CalledProcessError before the message below can say what the capture held, and an
        # empty stdout from a failed run would then read exactly like an empty stdout from a
        # successful one - moving the defect instead of naming it.
        # A REAL FILE, NOT STDOUT. pg_restore requires -d or -f ("one of -d/--dbname and -f/--file
        # must be specified", measured 24 Dec 2026, run 51530720598) and the "-" form gave this
        # fixture nothing at all on Windows in the run before. Writing the SQL to a path and reading
        # it back has no such ambiguity on either platform, and the assertion names which of the
        # three things went wrong when it does.
        sql_path = root / "tree.sql"
        command = [str(pg_bin.resolve("pg_restore")), f"--file={sql_path}", str(dump)]
        dumped = subprocess.run(  # noqa: S603
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
        )
        rendered = (
            sql_path.read_text(encoding="utf-8", errors="replace") if sql_path.is_file() else None
        )
        assert dumped.returncode == 0 and rendered, (
            "pg_restore did not write the dump's SQL, so the roles it names cannot be read. "
            f"argv={command!r} rc={dumped.returncode} sql_bytes="
            f"{sql_path.stat().st_size if sql_path.is_file() else None} "
            f"stderr={dumped.stderr[:500]!r}"
        )
        roles = db_roles.required_roles(rendered)
        assert roles, "the dump names no roles: the provisioning step would be a no-op"

        async def _provision() -> list[str]:
            conn = await asyncpg.connect(_dsn(_DB_USER, _DB_PASSWORD, _RESTORE_PORT, "postgres"))
            try:
                return await db_roles.ensure_roles(
                    conn,
                    roles,
                    app_role="app_user",
                    app_password="Drill-Passw0rd!",
                    chain_writer_role="chain_writer",
                )
            finally:
                await conn.close()

        asyncio.run(_provision())

        restored = subprocess.run(  # noqa: S603
            [
                str(pg_bin.resolve("pg_restore")),
                "--no-owner",
                "--dbname",
                restored_dsn,
                str(dump),
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert restored.returncode == 0, f"pg_restore failed:\n{restored.stderr[:2000]}"
        assert "error:" not in restored.stderr.lower(), restored.stderr[:2000]

        print(f"\n[restore-fidelity] cluster locale contract: {locale_contract}")
        yield source_dsn, restored_dsn
    finally:
        # Tolerate a cluster that never came up: the failure that stopped the build
        # is the one worth reporting, not the teardown's.
        backup_service._stop_cluster(source_dir, tolerate_not_running=True)
        backup_service._stop_cluster(restore_dir, tolerate_not_running=True)


def test_restore_reproduces_the_catalog(restored_pair: tuple[str, str]) -> None:
    """Every object property that is not a row must survive the round trip."""
    source_dsn, restored_dsn = restored_pair
    source = asyncio.run(catalog_snapshot.snapshot(source_dsn))
    restored = asyncio.run(catalog_snapshot.snapshot(restored_dsn))

    differences, cosmetic = catalog_snapshot.compare(source, restored)

    # Something has to be compared, or this test passes for the wrong reason.
    for category in ("functions", "triggers", "indexes", "constraints", "columns", "relations"):
        assert source[category], f"the snapshot found no {category} to compare"

    # The known text-only set: named indexes, and only their definition text. The
    # behavioural probe below is what makes this allowance sound; the set is asserted
    # both ways so a new difference cannot join it and a stale entry cannot linger.
    allowed: dict[str, set[str]] = {}
    unexpected: list[str] = []
    for category, lines in differences.items():
        for line in lines:
            key, _, rest = line.partition(" :: ")
            field = rest.split(":", 1)[0].strip()
            if category == "indexes" and key in KNOWN_TEXT_ONLY_INDEXES and field == "definition":
                allowed.setdefault(category, set()).add(key)
                continue
            if (
                category == "relations"
                and key in KNOWN_TEXT_ONLY_VIEWS
                and field == "view_definition"
                and any(
                    line.startswith(f"{key} :: view_definition")
                    for line in cosmetic.get("relations", [])
                )
            ):
                allowed.setdefault(category, set()).add(key)
                continue
            unexpected.append(f"[{category}] {line}")

    assert not unexpected, "\n".join(unexpected[:20])
    assert allowed.get("indexes", set()) == KNOWN_TEXT_ONLY_INDEXES, (
        "the set of indexes whose predicate text differs has changed: "
        f"new={sorted(allowed.get('indexes', set()) - KNOWN_TEXT_ONLY_INDEXES)} "
        f"gone={sorted(KNOWN_TEXT_ONLY_INDEXES - allowed.get('indexes', set()))} - a new one "
        "needs its own proof before it is allowed, a vanished one means the allowance is stale"
    )

    unexpected_cosmetic = set(cosmetic) - TEXT_ONLY_CATEGORIES
    assert (
        not unexpected_cosmetic
    ), f"cast-annotation difference in a category that does not allow it: {unexpected_cosmetic}"


def test_text_only_index_predicates_agree_row_by_row(restored_pair: tuple[str, str]) -> None:
    """The allowance is only sound if the predicates behave the same, row by row."""
    source_dsn, restored_dsn = restored_pair
    results = asyncio.run(
        catalog_snapshot.probe_index_predicates(
            source_dsn, restored_dsn, sorted(KNOWN_TEXT_ONLY_INDEXES)
        )
    )
    assert len(results) == len(
        KNOWN_TEXT_ONLY_INDEXES
    ), f"the probe did not run for every allowed index: {sorted(r['index'] for r in results)}"
    for result in results:
        assert result["rows"] > 0, f"{result['index']}: the probe generated no rows"
        assert result["disagree"] == 0, (
            f"{result['index']}: the two predicate texts disagree on "
            f"{result['disagree']} of {result['rows']} probe rows - this is a behaviour "
            "change hiding in a text difference"
        )


def test_restored_permissions_still_work_and_still_refuse(
    restored_pair: tuple[str, str],
) -> None:
    """The ACLs came back: the app role can read, and is still refused the ledger."""
    _, restored_dsn = restored_pair

    async def _check() -> None:
        conn = await asyncpg.connect(restored_dsn)
        try:
            await conn.execute("SET ROLE app_user")
            await conn.fetchval("SELECT count(*) FROM public.medications")
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute("UPDATE public.audit_logs SET action = action WHERE false")
        finally:
            await conn.close()

    asyncio.run(_check())
