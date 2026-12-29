"""Role provisioning: a dump restored into a cluster that has none of its roles.

A PostgreSQL dump carries privileges, not roles. Restoring a device backup into a
freshly initdb'd cluster therefore fails on the first `GRANT ... TO app_user` —
unless the roles are created first. These tests hold both halves of the fix:

1. the role list is read from the dump itself (`required_roles`), so a dump from
   another build brings its own roles;
2. a clean cluster with no `app_user` at all restores successfully, keeps the
   ACLs the dump carried, and still refuses the application role the things item
   4 took away (rewriting the audit ledger, TRUNCATE).

The application role's password is device state and is never in the dump: it is
supplied by configuration at provisioning time. The last test pins that.
"""

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import asyncpg
import pytest

from pharmaos_api.services import db_roles

# --- unit: what a dump says it needs -------------------------------------


def test_required_roles_reads_grants_revokes_and_owners() -> None:
    dump_sql = """
    GRANT USAGE ON SCHEMA public TO app_user;
    REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs FROM app_user;
    GRANT SELECT ON TABLE public.invoices TO app_user WITH GRANT OPTION;
    ALTER TABLE public.invoices OWNER TO pharmaos;
    SET search_path TO public;
    """
    assert db_roles.required_roles(dump_sql) == {"app_user", "pharmaos"}


def test_required_roles_ignores_public_and_pseudo_roles() -> None:
    dump_sql = (
        "GRANT SELECT ON TABLE public.x TO PUBLIC; GRANT EXECUTE ON FUNCTION f() TO CURRENT_USER;"
    )
    assert db_roles.required_roles(dump_sql) == set()


def test_required_roles_handles_multiple_roles_in_one_clause() -> None:
    dump_sql = "GRANT SELECT, INSERT ON TABLE public.x TO app_user, backup_reader;"
    assert db_roles.required_roles(dump_sql) == {"app_user", "backup_reader"}


def test_required_roles_ignores_statements_that_only_mention_to() -> None:
    dump_sql = "ALTER DATABASE pharmaos SET timezone TO 'Africa/Cairo';"
    assert db_roles.required_roles(dump_sql) == set()


def test_quote_identifier_refuses_anything_that_is_not_a_plain_name() -> None:
    with pytest.raises(ValueError):
        db_roles.quote_identifier('app_user"; DROP ROLE postgres; --')
    assert db_roles.quote_identifier("app_user") == '"app_user"'


# --- cluster-level: restore into a cluster that has no app_user ----------

_PORT_SOURCE = 55461
_PORT_TARGET = 55462


def _bin(name: str) -> str | None:
    env = os.environ.get("PG_BIN_DIR")
    candidates = []
    if env:
        candidates.append(Path(env) / name)
    found = shutil.which(name)
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _require_cluster_tools() -> tuple[str, str, str, str]:
    initdb, pg_ctl = _bin("initdb"), _bin("pg_ctl")
    dump, restore = _bin("pg_dump"), _bin("pg_restore")
    if not all((initdb, pg_ctl, dump, restore)):
        pytest.skip("needs PostgreSQL server binaries (initdb/pg_ctl/pg_dump/pg_restore)")
    return str(initdb), str(pg_ctl), str(dump), str(restore)


def _run(
    cmd: list[str], *, input: bytes | None = None, timeout: float = 180.0, capture: bool = True
) -> subprocess.CompletedProcess[bytes]:
    """Run one cluster tool. Bounded, because an unbounded one is a silence, not a failure.

    THE DEADLINE IS NOT THE FIX FOR THE HANG OF 24 DEC 2026, the redirect is. `pg_ctl start` on
    Windows leaves the started server holding the inherited stdout and stderr handles, so
    communicate() waits for an EOF that arrives only when the server stops - which it does not. The
    call sat there for 900 seconds until pytest-timeout killed the run (51571783411, test
    test_a_clean_cluster_without_app_user_restores_with_its_acl_intact). The start now passes
    -l <data>/server.log, so the server writes to a file instead of the parent's pipes, and this
    deadline turns any other stuck child into a named failure instead of a wait. -l ALONE WAS NOT
    ENOUGH: pg_ctl was still handed pipes by capture_output, and something it leaves behind held
    both of them open - the stack showed two _readerthreads blocked in fh.read(). So the start
    command is run with capture=False, which is DEVNULL on all three streams: no pipe exists for a
    descendant to inherit, and the failure path already reads the tail of server.log instead.
    """
    if not capture:
        return subprocess.run(  # noqa: S603
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            input=input,
            check=False,
            timeout=timeout,
        )
    return subprocess.run(  # noqa: S603
        cmd, capture_output=True, input=input, check=False, timeout=timeout
    )


def _cluster(tmp_path: Path, name: str, port: int, pg_ctl: str) -> Path:
    data = tmp_path / name
    # NOT mkdir'D: initdb makes it. It accepts a path that does not exist on both platforms and
    # refuses one that does on Windows - the same line the restore tests died on.
    initdb = _bin("initdb")
    assert initdb is not None
    created = _run([initdb, "-D", str(data), "-U", "pharmaos", "--auth=trust", "-E", "UTF8"])
    assert created.returncode == 0, created.stderr.decode()[:400]
    started = _run(
        [
            pg_ctl,
            "-D",
            str(data),
            "-o",
            # NO -k ON WINDOWS. -k is the Unix-domain socket directory, and Windows PostgreSQL has
            # none: handed one, the server tries to bind a socket at <data>/.s.PGSQL.<port> and
            # dies with "FATAL: could not create any Unix-domain sockets", which reads as a broken
            # cluster rather than an option that does not apply. Measured 24 Dec 2026, run
            # 51530720598, from the server.log this assertion now carries.
            (
                f"-p {port} -c listen_addresses=127.0.0.1 -c fsync=off"
                if os.name == "nt"
                else f"-p {port} -k {data} -c listen_addresses=127.0.0.1 -c fsync=off"
            ),
            "-l",
            str(data / "server.log"),
            "-w",
            "start",
        ],
        # No pipe for the server to inherit: see the docstring of _run.
        capture=False,
    )
    # THE SERVER'S OWN LOG, NOT pg_ctl's ADVICE. pg_ctl says "could not start server / Examine the
    # log output" and nothing else, so this assertion used to fail with the one sentence that says
    # where to look and not what happened. Measured 24 Dec 2026, run 51522644578: initdb succeeded
    # here for the first time and the row moved on to this line. The tail of the log is the reason.
    if started.returncode != 0:
        log = data / "server.log"
        tail = ""
        try:
            tail = "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-25:])
        except OSError as exc:
            tail = f"<no server.log: {exc}>"
        raise AssertionError(
            f"pg_ctl could not start the cluster at {data} on port {port}: "
            f"rc={started.returncode} stderr={started.stderr.decode(errors='replace')[:400]!r} "
            f"server.log tail:\n{tail}"
        )
    return data


def _stop(pg_ctl: str, data: Path) -> None:
    _run([pg_ctl, "-D", str(data), "-m", "immediate", "stop"])


def _dsn(port: int, db: str) -> str:
    return f"postgresql://pharmaos@127.0.0.1:{port}/{db}"


def _apply_sql(port: int, db: str, sql: str) -> None:
    async def _go() -> None:
        conn = await asyncpg.connect(_dsn(port, db))
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    import asyncio

    asyncio.run(_go())


def _fetch(port: int, db: str, sql: str) -> list[object]:
    import asyncio

    async def _go() -> list[object]:
        conn = await asyncpg.connect(_dsn(port, db))
        try:
            return [row[0] for row in await conn.fetch(sql)]
        finally:
            await conn.close()

    return asyncio.run(_go())


def _error_of(port: int, db: str, sql: str, role: str) -> str:
    """Run one statement as `role` and return the refusal text (or "ALLOWED")."""
    import asyncio

    async def _go() -> str:
        conn = await asyncpg.connect(_dsn(port, db))
        try:
            await conn.execute(f"SET ROLE {db_roles.quote_identifier(role)}")
            try:
                await conn.execute(sql)
            except Exception as exc:  # noqa: BLE001 - the message is the assertion
                return str(exc)
            return "ALLOWED"
        finally:
            await conn.close()

    return asyncio.run(_go())


def test_a_clean_cluster_without_app_user_restores_with_its_acl_intact(tmp_path: Path) -> None:
    initdb, pg_ctl, pg_dump, pg_restore = _require_cluster_tools()

    # --- source cluster: a real database with the roles and ACLs a device has
    source = _cluster(tmp_path, "source", _PORT_SOURCE, pg_ctl)
    try:
        _apply_sql(_PORT_SOURCE, "postgres", "CREATE DATABASE pharmaos")
        _apply_sql(
            _PORT_SOURCE,
            "pharmaos",
            """
            CREATE TABLE audit_logs (id serial primary key, action text not null);
            CREATE ROLE app_user;
            GRANT SELECT, INSERT ON TABLE audit_logs TO app_user;
            REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit_logs FROM app_user;
            INSERT INTO audit_logs (action) VALUES ('probe');
            """,
        )
        dumped = _run([pg_dump, "-Fc", "-d", _dsn(_PORT_SOURCE, "pharmaos")])
        assert dumped.returncode == 0, dumped.stderr.decode()[:400]
        dump_bytes = dumped.stdout
    finally:
        _stop(pg_ctl, source)

    # --- target cluster: fresh initdb, no app_user at all
    target = _cluster(tmp_path, "target", _PORT_TARGET, pg_ctl)
    try:
        assert "app_user" not in _fetch(_PORT_TARGET, "postgres", "SELECT rolname FROM pg_roles")

        # the provisioning step reads the roles out of the dump itself
        rendered = _run([pg_restore, "--file=-"], input=dump_bytes)
        assert rendered.returncode == 0, rendered.stderr.decode()[:400]
        sql_text = rendered.stdout.decode("utf-8", errors="replace")
        assert "app_user" in db_roles.required_roles(sql_text)
        assert "PASSWORD" not in sql_text.upper(), "a dump must never carry a role password"

        async def _provision() -> list[str]:
            conn = await asyncpg.connect(_dsn(_PORT_TARGET, "postgres"))
            try:
                return await db_roles.ensure_roles(
                    conn,
                    db_roles.required_roles(sql_text),
                    app_role="app_user",
                    app_password="Device!Secret#1",
                )
            finally:
                await conn.close()

        import asyncio

        created = asyncio.run(_provision())
        assert "app_user" in created

        _apply_sql(_PORT_TARGET, "postgres", "CREATE DATABASE pharmaos")
        restored = _run(
            [pg_restore, "--no-owner", "--dbname", _dsn(_PORT_TARGET, "pharmaos")], input=dump_bytes
        )
        assert restored.returncode == 0, restored.stderr.decode()[:600]

        # ACLs survived the round trip: the application role can read and insert,
        # and still cannot rewrite history or empty the table.
        assert _error_of(
            _PORT_TARGET, "pharmaos", "SELECT count(*) FROM audit_logs", "app_user"
        ) == ("ALLOWED")
        assert (
            "permission denied"
            in _error_of(
                _PORT_TARGET, "pharmaos", "UPDATE audit_logs SET action = 'x'", "app_user"
            ).lower()
        )
        assert (
            "permission denied"
            in _error_of(_PORT_TARGET, "pharmaos", "TRUNCATE audit_logs", "app_user").lower()
        )

        # the role is a real login with the password the caller supplied, and it is
        # not a superuser just because it was created by one
        flags = _fetch(
            _PORT_TARGET,
            "postgres",
            "SELECT rolcanlogin::text || ',' || rolsuper::text "
            "FROM pg_roles WHERE rolname='app_user'",
        )
        assert flags == ["true,false"]
    finally:
        _stop(pg_ctl, target)


def test_provisioning_is_idempotent_and_creates_only_what_is_missing(tmp_path: Path) -> None:
    _require_cluster_tools()
    import asyncio

    # Uses the QA database (already migrated) rather than a new cluster: the point
    # is the CREATE-IF-MISSING behaviour, not the restore.
    # CREATING A ROLE IS AN INSTALLER ACTION. app_user is forbidden to CREATE ROLE and must
    # be, so this test runs its provisioning on the owner's connection when the suite itself
    # runs as the serving role.
    qa = os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ.get("TEST_DATABASE_URL")
    if not qa:
        pytest.skip("needs TEST_DATABASE_URL")

    probe = f"restore_probe_{uuid.uuid4().hex[:8]}"

    async def _go() -> tuple[list[str], list[str], list[str]]:
        conn = await asyncpg.connect(qa)
        try:
            first = await db_roles.ensure_roles(conn, {probe}, app_role=probe)
            second = await db_roles.ensure_roles(conn, {probe}, app_role=probe)
            exists = [
                row[0]
                for row in await conn.fetch(
                    "SELECT rolname FROM pg_roles WHERE rolname = $1", probe
                )
            ]
            await conn.execute(f"DROP ROLE {db_roles.quote_identifier(probe)}")
            return first, second, exists
        finally:
            await conn.close()

    first, second, exists = asyncio.run(_go())
    assert probe in first
    assert second == []  # idempotent: nothing new to create
    assert exists == [probe]
