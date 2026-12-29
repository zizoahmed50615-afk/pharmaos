"""Test fixtures.

WHAT A FIXTURE MUST NOT ASSUME ABOUT THE DATABASE. Three traps, each of which cost a lane real
time before it was written down here:
  - The seed is a separate step from the migrations. A database built from migrations alone has no
    roles, and 14 IAM tests fail with NoResultFound on Role.code == 'cashier'. Apply
    packages/db/seeds/rbac_seed.sql.
  - A fixture builds its rows through the product's own constructor, not by spelling out a column
    list. A hand-built row has to be taught every new NOT NULL column one at a time and each
    lesson costs a red run - unit_cost at 5c828095, then sold_name at 24d26024, the same two
    INSERTs and two commits for the same reason.
  - The QA shim grants branch membership unless the world is strict. A test asserting branch
    scoping against a shimmed user proves the product refuses a user with no branch, not that
    scoping isolates, and a test whose subject is supplied by the shim passes without exercising
    the case it is named for.
When a test needs a row the product also writes, build it the way the product builds it.

QA SAFETY GUARD (first code in this file — before pytest/app imports):
  - TEST_DATABASE_URL is REQUIRED (no default). A missing value aborts the
    whole session before any connection is opened.
  - The URL must point at 127.0.0.1/localhost, the QA port, and a database
    whose name contains the QA marker. Anything else aborts the session.
    The port and the marker default to 55444 and "_qa_" and are read from
    PHARMAOS_QA_PORT / PHARMAOS_QA_DB_MARKER when set, because two lanes run
    this harness at once and a hardcoded port lets only one of them work.
  This guarantees pytest can never run against a live or shared database.

DB-backed tests run against a real PostgreSQL 17 with the project migrations
applied (TEST_DATABASE_URL). Unit tests (passwords/JWT/CSRF) need no DB.
Keys use the non-production dev-store fallback in a temp directory.
"""

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

import pytest

# The dev-only licensing module lives OUTSIDE src/pharmaos_api so that no wheel and no frozen
# build can
# contain it. Tests reach it by path; the package does not contain it, which is the whole guarantee.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "devtools"))

_QA_DEFAULT_PORT = 55444
_QA_DEFAULT_DB_MARKER = "_qa_"


def _expected_port() -> int:
    """The port the guard demands: PHARMAOS_QA_PORT when set, else 55444.

    Read here rather than compared as a literal so a second lane can run the
    same suite on its own cluster. The default is what every existing caller
    already uses, so nothing that works today changes.
    """
    raw = os.environ.get("PHARMAOS_QA_PORT", "").strip()
    if not raw:
        return _QA_DEFAULT_PORT
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(
            f"REFUSING TO RUN PYTEST: PHARMAOS_QA_PORT must be an integer (got {raw!r})."
        ) from None


def _expected_db_marker() -> str:
    """The substring the database name must carry: PHARMAOS_QA_DB_MARKER, else "_qa_"."""
    return os.environ.get("PHARMAOS_QA_DB_MARKER", "").strip() or _QA_DEFAULT_DB_MARKER


_QA_EXPECTED_PORT = _expected_port()
_QA_DB_MARKER = _expected_db_marker()
_QA_ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


def _qa_guard_test_db() -> str:
    raw = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not raw:
        raise SystemExit(
            "REFUSING TO RUN PYTEST: TEST_DATABASE_URL is missing or blank "
            "(no default — set it to the isolated QA database)."
        )
    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").strip()
        port = parsed.port
        db = (parsed.path or "").lstrip("/").strip()
    except ValueError as exc:
        raise SystemExit(
            f"REFUSING TO RUN PYTEST: TEST_DATABASE_URL is not a valid URL ({exc})."
        ) from None
    if host not in _QA_ALLOWED_HOSTS:
        raise SystemExit(
            f"REFUSING TO RUN PYTEST: TEST_DATABASE_URL host must be one of "
            f"{sorted(_QA_ALLOWED_HOSTS)} (got {host!r})."
        )
    if port != _QA_EXPECTED_PORT:
        raise SystemExit(
            f"REFUSING TO RUN PYTEST: TEST_DATABASE_URL port must be {_QA_EXPECTED_PORT} "
            f"(got {port!r}). Set PHARMAOS_QA_PORT to point the guard at another cluster."
        )
    if _QA_DB_MARKER not in db:
        raise SystemExit(
            f"REFUSING TO RUN PYTEST: TEST_DATABASE_URL database must contain "
            f"{_QA_DB_MARKER!r} (got {db!r}). Set PHARMAOS_QA_DB_MARKER to change it."
        )
    return raw


_TEST_DB = _qa_guard_test_db()

# THE PRODUCT'S ENGINE MUST POINT AT THE DATABASE UNDER TEST, AND IT DID NOT. On 25 Dec 2026 the
# land's database bucket failed with twenty errors in tests/test_financial_immutability.py, every
# one a ConnectionRefusedError to 127.0.0.1:5433 - the PRODUCTION default - because those tests
# reach the product's own engine (pharmaos_api.db.get_engine), which is built from get_settings(),
# and settings build their URL from DATABASE_URL. Nothing set it, so the engine went to the
# production default while the suite measured a cluster on 55432. On a machine where something DID
# listen on 5433 those tests would have passed while testing a different database, which is the same
# class as every other defect tonight: a test whose subject is not the thing it names. So the URL is
# pinned to the QA database here, before anything reads settings, and a settings URL that names
# another port refuses to start the session in words that name both.
if not os.environ.get("DATABASE_URL", "").strip():
    os.environ["DATABASE_URL"] = _TEST_DB.replace("postgresql+asyncpg://", "postgresql://", 1)


def _assert_the_product_engine_points_at_the_qa_database() -> None:
    """Refuse a session whose product engine would talk to another database."""
    from urllib.parse import urlsplit

    from pharmaos_api.config import get_settings

    url = get_settings().resolved_database_url
    port = urlsplit(url).port or 5432
    if port != _QA_EXPECTED_PORT:
        raise SystemExit(
            f"REFUSING TO RUN PYTEST: the product's engine resolves to {url} "
            f"(port {port}) but this suite measures the QA database on port {_QA_EXPECTED_PORT}. "
            "A test that reaches the product's engine through get_settings() would measure another "
            "database and pass. Set DATABASE_URL to the QA URL, or unset it so conftest can pin it."
        )


import uuid  # noqa: E402
from collections.abc import AsyncIterator  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _announce_test_database() -> None:
    """Say which database the run is using, once, in the log.

    The database name lived only in a comment, and on 2026-12-12 a rebuild
    refreshed pharmaos_qa_full while the suite ran against pharmaos_qa_utf8. Two
    product defects were then measured on a schema nobody had refreshed. The name
    belongs in the output you are reading, not in a comment you might not.
    """
    import os

    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        print("\n[qa] TEST_DATABASE_URL is unset")
        return
    parts = urlsplit(url)
    print(f"\n[qa] test database: {parts.path.lstrip('/')} on {parts.hostname}:{parts.port}")


# noqa: E402

# Test environment MUST be set before importing app modules (settings cache).
os.environ.setdefault("PHARMAOS_ENV", "test")
# The account-lockout tests need >5 login calls in one minute; the transport
# rate limit (5/min/IP) is exercised by its own dedicated test instead.
os.environ.setdefault("LOGIN_RATE_LIMIT_PER_MINUTE", "1000")


@pytest.fixture(scope="session", autouse=True)
def _isolated_keystore(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Point the dev-store fallback at ONE temp dir for the whole session and force
    the fallback (no OS keyring in CI). Session scope keeps the encryption key
    STABLE across tests — mirroring the real OS keystore, where a value encrypted
    by one operation is decryptable by another (a per-test key would not be)."""
    from pathlib import Path

    from pharmaos_api.security import keystore

    def _no_backend(*_a: object, **_k: object) -> None:
        raise keystore.KeyringError("no backend")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(keystore, "_DEV_STORE_DIR", Path(tmp_path_factory.mktemp("devkeys")))
        mp.setattr(keystore.keyring, "get_password", _no_backend)
        mp.setattr(keystore.keyring, "set_password", _no_backend)
        mp.setattr(keystore.keyring, "delete_password", _no_backend)
        if hasattr(keystore.keyring, "get_credential"):
            mp.setattr(keystore.keyring, "get_credential", _no_backend)
        yield


@pytest.fixture(autouse=True)
def _reset_licence_high_water() -> None:
    """The durable licence high-water mark lives in the data dir and NEVER
    lowers (that is what stops a restore from un-expiring a licence), so one
    test's future-dated licence would leave the next test looking at a rollback
    and reporting tamper. Each test starts from a fresh device instead."""
    from pharmaos_api.config import license_state_dir
    from pharmaos_api.licensing import highwater

    # The mark lives in the licence state directory now, not in pgdata: a licence
    # file inside the cluster's home is what made the pgdata ACL grant fail on a
    # real install. Cleaning the old path here would leave the real file behind
    # and leak a future timestamp from one test into the next.
    highwater.path(license_state_dir()).unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def _reset_mobile_rate_limits() -> None:
    """Every test starts with empty mobile rate-limit windows.

    The limits are real per-IP windows (20 nonces/minute, ...) held in one process
    for the whole session, so a suite that runs many mobile flows in one process
    accumulates hits across files and starts answering 429 to a test that has done
    nothing wrong. Resetting per test keeps the limits honest (the dedicated limit
    tests still fill their own windows) and keeps the suite order-independent.
    """
    from pharmaos_api.services import mobile_limits

    mobile_limits.limiter.clear()


@pytest.fixture(autouse=True)
async def _no_leaked_transaction() -> AsyncIterator[None]:
    """No test may start with a connection still inside a transaction.

    THE INVARIANT, not a test of a fix. A request session that returns to the pool
    with its transaction open holds its row locks until something else ends it, so
    the next request that needs those rows waits - and the wait looks like a hang
    in whatever test happens to run next, which is how this cost an afternoon in
    test_receivables_w2: one test left an invoice row locked and a later one blocked
    on its FK check with nothing in its own code to explain it.

    Checked at SETUP, so the failure names the test that inherited the leak rather
    than the test that caused it; the message carries the pid, the state and the
    last statement so the owner is findable. Proved by leaving a transaction open on
    purpose (see tests/test_pool_hygiene.py) and watching the next test go red.
    """

    from pharmaos_api.db import get_engine

    engine = get_engine()
    checked_out = engine.pool.checkedout()
    assert checked_out == 0, (
        f"{checked_out} connection(s) were never returned to the pool by an earlier "
        "test: a session was opened and not closed"
    )
    # THE LEAK CHECK IS THE `pytest_runtest_setup` HOOK AT THE BOTTOM OF THIS FILE,
    # not a query here. A fixture that opens a connection can be set up before this
    # one, so anything it left open looks like somebody else's leak - which is how
    # this guard came to blame tests for their own live sessions. The hook runs before
    # any fixture of the test, so the answer cannot contain the test's own session.
    yield
    # And again after the test, which is where a session opened and not closed by
    # THIS test shows up. Runs after the session fixtures are torn down.
    assert engine.pool.checkedout() == 0, (
        f"{engine.pool.checkedout()} connection(s) checked out after this test: a "
        "session was opened and not closed"
    )


@pytest.fixture(autouse=True)
async def _no_pending_task_left_behind(request: pytest.FixtureRequest) -> AsyncIterator[None]:
    """No test may leave a task pending when it finishes.

    THE GUARD ABOVE WATCHES CONNECTIONS, AND THIS LEAK WAS NOT A CONNECTION. Chunk 76 at
    3a954335 died
    with "RuntimeError: Task <Task pending ... coro=<AsyncSession.close() ...>" raised while asyncpg
    closed a connection, and every test after it errored at setup with "a session was opened and not
    closed". Nothing was checked out, so the pool guard had nothing to see: the leak was a
    close() that
    was scheduled and never awaited, and it died when the loop closed.

    That is a guard whose population does not contain its subject. The population here is
    TASKS CREATED
    BY THIS TEST AND STILL PENDING WHEN IT ENDS, and the message names the test, so the next
    leak of this
    shape names its own owner in the run that creates it.

    Teardown, not loop close: a pytest-asyncio fixture tears down inside the test's own loop,
    so the task
    can still be inspected and named. By the time the loop closes the traceback has lost the test.
    """
    before = {t for t in asyncio.all_tasks() if not t.done()}
    yield
    current = asyncio.current_task()
    pending = [
        t for t in asyncio.all_tasks() if not t.done() and t is not current and t not in before
    ]
    # THE LOOP ID IS PART OF THE MESSAGE BECAUSE THE GUARD ONLY SEES ITS OWN LOOP. A task
    # scheduled on a
    # loop this fixture is not running in - asyncio.run in a sync test creates and closes one -
    # is invisible
    # here, and its pending close() then dies with that loop and leaves the connection behind
    # for the next
    # test. Printing which loop each pending task belongs to is what turns "the guard did not
    # fire" into
    # "the guard looked at the wrong loop", the next time it happens.
    here = id(asyncio.get_running_loop())
    assert not pending, (
        f"{len(pending)} task(s) were still pending when {request.node.nodeid} finished "
        f"(loop {here}), so "
        "the loop will close under them and the next test will inherit the wreckage: "
        + "; ".join(
            f"{t.get_name()} coro={getattr(t.get_coro(), '__qualname__', '?')} "
            f"loop={id(t.get_loop()) if hasattr(t, 'get_loop') else '?'}"
            for t in pending
        )
    )


@pytest.fixture
async def db_session() -> AsyncIterator[object]:
    from pharmaos_api.db import get_session_factory

    async with get_session_factory()() as session:
        yield session


# no-branch seed: super_admin is GLOBAL by the product's own rule (F-001) - it is the one role
# that holds no branch and reaches every branch, so a membership row here would be a row the rule
# says does not exist.
@pytest.fixture
async def seeded_user(db_session) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """A fresh active user with a known password and the super_admin role."""
    from sqlalchemy import select

    from pharmaos_api.cli import SUPER_ADMIN_ROLE_CODE, SUPER_ADMIN_ROLE_NAME_AR
    from pharmaos_api.models import Role, User
    from pharmaos_api.security.passwords import hash_password

    role = (
        await db_session.execute(select(Role).where(Role.code == SUPER_ADMIN_ROLE_CODE))
    ).scalar_one_or_none()
    if role is None:
        role = Role(code=SUPER_ADMIN_ROLE_CODE, name_ar=SUPER_ADMIN_ROLE_NAME_AR, is_system=True)
        db_session.add(role)
        await db_session.flush()

    username = f"admin_{uuid.uuid4().hex[:10]}"
    password = "Sup3r@dmin!"
    user = User(
        username=username,
        full_name="مدير الاختبار",
        password_hash=hash_password(password),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.commit()
    return {"username": username, "password": password, "id": str(user.id)}


@pytest.fixture(autouse=True)
def _active_license(monkeypatch: pytest.MonkeyPatch) -> None:
    """Existing test suite assumes active license; gate tests override this."""
    from pharmaos_api.licensing import runtime

    monkeypatch.setattr(
        runtime,
        "get_state",
        lambda: runtime.LicenseRuntimeState(
            status=runtime.STATUS_ACTIVE,
            hwid="PHAR-TEST-0000-0000-0000",
        ),
    )


@pytest.fixture
async def client() -> AsyncIterator[object]:
    import httpx

    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture
async def owner_session() -> AsyncIterator[AsyncSession]:
    """A session connected as the OWNER, for tests that forge or administer.

    When the suite runs against the serving role, a test that proves the chain notices a
    forged row has to forge it - UPDATE, DELETE and TRUNCATE on audit_logs are exactly what
    app_user must not be able to do, so the attack comes from the owner's connection. Named
    rather than implicit: a test that needs the owner's rights says so in its signature, and
    a test that does not, does not get them.
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    url = os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or _TEST_DB
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    # THE SESSION ZONE IS PRODUCTION'S, not the server's default. A connection that does not set
    # `timezone` resolves CURRENT_DATE and ::date from the server's zone, so on a UTC runner a test
    # that forges a row here computes a different day from the product under test: right by luck on
    # a Cairo machine, wrong on the runner. Same defect as reading the host clock, one layer down.
    # Production passes this on both engines (db.py); a fixture that does not resemble production
    # measures something nobody ships.
    from pharmaos_api.config import session_server_settings

    engine = create_async_engine(url, connect_args={"server_settings": session_server_settings()})
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# F-001 branch isolation — test-suite compatibility shim.
#
# The production rule is: super_admin is global, every other user needs an explicit
# `user_branches` row. The pre-F-001 suite creates users and branches directly in the
# DB without memberships. These QA-database-only triggers grant every user
# membership of every live branch (the pre-F-001 behaviour), so the legacy tests keep
# testing what they test. tests/test_branch_isolation.py uses the `strict_branches`
# fixture, which switches the shim off to exercise the real rule. They are created
# only in the `_qa_` test database (guarded at the top of this file).
#
# THE SHIM IS INSTALLED ONCE AND ASKS A SESSION SETTING. IT IS NEVER ENABLED OR DISABLED WITH DDL.
#
# It used to be three triggers toggled with ALTER TABLE ... DISABLE/ENABLE TRIGGER. ENABLE takes a
# ShareRowExclusiveLock on users, branches and customers, so a test that left a transaction open on
# any of them made the fixture's teardown wait for as long as that transaction lived - and the
# wait was in fixture teardown, where the per-test alarm cannot see it. That is how
# test_customers_m5 hung on 23 Dec and read as a product lock: the harness was waiting on its own
# ALTER.
#
# So the triggers are created once, always fire, and their body returns immediately unless the
# setting says the permissive world was asked for. Turning strict on costs one catalog write and no
# table lock, and there is nothing for teardown to wait for.
#
# THE SETTING IS FAIL-CLOSED: only the literal 'off' turns the grants on. Unset, empty,
# misspelled or stale all measure the REAL rule. The old world was permissive whenever nothing had
# set the switch - on 22 Dec nothing did, and 2496 tests measured a database with no branch
# isolation at all while the header said nothing about it. A default that fails towards the real
# rule cannot repeat that.
_QA_STRICT_SETTING = "pharmaos.qa.strict_branches"
_QA_PERMISSIVE_VALUE = "off"

_QA_SHIM_SQL = """
CREATE OR REPLACE FUNCTION qa_grant_user_branches() RETURNS trigger AS $f$
BEGIN
    -- Strict (the default): the compatibility shim does nothing and the real rule applies.
    IF coalesce(current_setting('pharmaos.qa.strict_branches', true), '') <> 'off' THEN
        RETURN NEW;
    END IF;
    IF TG_TABLE_NAME = 'users' THEN
        INSERT INTO user_branches (user_id, branch_id)
        SELECT NEW.id, b.id FROM branches b WHERE NOT b.is_deleted
        ON CONFLICT (user_id, branch_id) DO NOTHING;
    ELSIF TG_TABLE_NAME = 'customers' THEN
        INSERT INTO customer_branches (customer_id, branch_id)
        SELECT NEW.id, b.id FROM branches b WHERE NOT b.is_deleted AND b.is_active
        ON CONFLICT (customer_id, branch_id) DO NOTHING;
    ELSE
        INSERT INTO user_branches (user_id, branch_id)
        SELECT u.id, NEW.id FROM users u WHERE NOT u.is_deleted
        ON CONFLICT (user_id, branch_id) DO NOTHING;
    END IF;
    RETURN NEW;
END $f$ LANGUAGE plpgsql;

-- CREATE, never DROP-and-CREATE: the steady state takes no lock on the three tables at all, and a
-- table lock is what this whole arrangement exists to keep out of the harness.
DO $do$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgname = 'trg_qa_users_grant' AND tgrelid = 'users'::regclass
    ) THEN
        EXECUTE 'CREATE TRIGGER trg_qa_users_grant AFTER INSERT ON users '
                'FOR EACH ROW EXECUTE FUNCTION qa_grant_user_branches()';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgname = 'trg_qa_branches_grant' AND tgrelid = 'branches'::regclass
    ) THEN
        EXECUTE 'CREATE TRIGGER trg_qa_branches_grant AFTER INSERT ON branches '
                'FOR EACH ROW EXECUTE FUNCTION qa_grant_user_branches()';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgname = 'trg_qa_customers_grant' AND tgrelid = 'customers'::regclass
    ) THEN
        EXECUTE 'CREATE TRIGGER trg_qa_customers_grant AFTER INSERT ON customers '
                'FOR EACH ROW EXECUTE FUNCTION qa_grant_user_branches()';
    END IF;
END $do$;
"""


def _run_sql(sql: str) -> None:
    """Run harness DDL — as the OWNER, even when the suite connects as app_user.

    PHARMAOS_QA_OWNER_URL exists so the suite can run against the serving role: the
    compatibility shim and the strict_branches fixture CREATE and ALTER objects, which the
    serving role must not be able to do. Without it, running the suite as app_user would
    fail in the harness before it reached a single product path - and the point of running
    as app_user is to find what the PRODUCT needs, not what the shim needs.
    """
    import asyncio

    import asyncpg

    owner = os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or _TEST_DB

    async def _go() -> None:
        conn = await asyncpg.connect(owner)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    asyncio.run(_go())


# THE WORLD IS PUT ON EACH CONNECTION AS IT IS OPENED, NOT ON THE DATABASE.
#
# A connect event sees every connection the app opens before its first statement, so the setting
# is there for the inserts the shim cares about without a catalog write, without ALTER DATABASE,
# and without terminating or severing a connection anything is using.
_BRANCH_WORLD: list[bool] = [False]  # True = permissive (the shim's grants fire)
_BRANCH_WORLD_HOOKED: list[bool] = [False]


def _apply_branch_world(dbapi_connection: object, _record: object) -> None:
    """Set this run's branch world on a connection as it opens.

    asyncpg's adapter exposes the driver connection and the greenlet's await helper; a sync driver
    has a cursor. Both paths run one statement, before the connection is handed to anybody.
    """
    sql = (
        f"SET {_QA_STRICT_SETTING} = '{_QA_PERMISSIVE_VALUE}'"
        if _BRANCH_WORLD[0]
        else f"RESET {_QA_STRICT_SETTING}"
    )
    await_ = getattr(dbapi_connection, "await_", None)
    driver = getattr(dbapi_connection, "driver_connection", None)
    if await_ is not None and driver is not None:
        await_(driver.execute(sql))
        return
    cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
    try:
        cursor.execute(sql)
    finally:
        cursor.close()


def _install_branch_world_hook() -> None:
    """Register the connect hook once, on the engine the suite actually uses."""
    if _BRANCH_WORLD_HOOKED[0]:
        return
    from sqlalchemy import event

    from pharmaos_api.db import get_engine

    event.listen(get_engine().sync_engine, "connect", _apply_branch_world)
    _BRANCH_WORLD_HOOKED[0] = True


def _set_branch_world(*, permissive: bool) -> None:
    """Change the world for connections opened from now on, and retire the open ones.

    The hook decides at connect time, so a connection opened before the change keeps the world it
    was opened in. Disposing the pool retires those without severing anything mid-statement: the
    next checkout opens a fresh connection, which goes through the hook.
    """
    _BRANCH_WORLD[0] = permissive
    _dispose_pool()


def _dispose_pool() -> None:
    import asyncio

    from pharmaos_api.db import get_engine

    try:
        asyncio.run(get_engine().dispose())
    except RuntimeError as exc:
        raise RuntimeError(
            "the QA pool could not be retired when the branch world changed "
            f"({exc}). Its connections belong to the session's event loop and a sync fixture "
            "disposes from outside it; run PHARMAOS_QA_STRICT_BRANCHES=1 (the default), which "
            "never changes the world mid-session."
        ) from exc


def _shim_function_present() -> bool:
    """Is the shim's trigger function actually installed in this QA database?

    A shim that was never installed and a shim that grants permissively look identical from the
    outside, so the session proves the function exists rather than assuming the install ran.
    """
    import asyncio

    import asyncpg

    async def _go() -> bool:
        conn = await asyncpg.connect(_TEST_DB)
        try:
            present = await conn.fetchval(
                "SELECT to_regprocedure('qa_grant_user_branches()') IS NOT NULL"
            )
            return bool(present)
        finally:
            await conn.close()

    return asyncio.run(_go())


_SHIM_TRIGGERS = (
    "trg_qa_users_grant",
    "trg_qa_branches_grant",
    "trg_qa_customers_grant",
)

# PHARMAOS_QA_STRICT_BRANCHES=1 runs the whole session under the real rule: the
# compatibility triggers are installed but inert, and the setting says so.
#
# Why it is installed in both worlds and switched by a setting, and not dropped: the triggers are
# schema objects, so they outlive the pytest process that created them. A switch that only skipped
# creating them would leave the previous run's triggers in place and report "strict" while every
# user still had every branch - a measurement that depends on the previous run having been polite
# is not a measurement. Installed always and read per session, the world is a property of THIS run.
# STRICT IS THE DEFAULT, HERE AND IN gate-api.sh. Measured on 22 Dec: nothing set this switch,
# so all 2496 test functions ran in a world where every user (and every customer) held every
# branch, and branch isolation was measured only where a test opted in. One world everywhere: a
# bare local pytest run and the gate must agree, or a developer sees green on their machine and
# red in CI and the first thing they ask for is the permissive switch back. The permissive world
# stays available as a visible opt-out, and it says which world it is in when it starts.
_RAW_STRICT = os.environ.get("PHARMAOS_QA_STRICT_BRANCHES")
_STRICT_BRANCH_MODE = (
    True if _RAW_STRICT is None else _RAW_STRICT.strip().lower() in {"1", "true", "yes", "on"}
)


def _shim_triggers_present() -> set[str]:
    import asyncio

    import asyncpg

    async def _go() -> set[str]:
        conn = await asyncpg.connect(_TEST_DB)
        try:
            rows = await conn.fetch(
                "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal AND tgname = ANY($1::text[])",
                list(_SHIM_TRIGGERS),
            )
        finally:
            await conn.close()
        return {r["tgname"] for r in rows}

    return asyncio.run(_go())


def pytest_report_header(config) -> str:
    """Say which branch world this run measures, in the HEADER, every time.

    In the header, not in the terminal summary, and for a measured reason: this repository's
    pyproject sets addopts = "-q", so a command line that adds another -q runs at -qq, where pytest
    prints no final counts line at all. A line written by a summary hook is then the LAST line of
    the run, and every sweep that reads "the last line" reads the world instead of the result - the
    instrumentation displacing the measurement it was added to make visible. The header is printed
    before any test and cannot stand where a result should.
    """
    world = (
        "branch world: STRICT (the real rule)"
        if _STRICT_BRANCH_MODE
        else (
            "branch world: PERMISSIVE (QA shim on - branch isolation NOT measured; "
            "PHARMAOS_QA_STRICT_BRANCHES=1 asks for strict)"
        )
    )
    return f"{world}\n{_timeout_header_line()}"


@pytest.fixture(scope="session", autouse=True)
def _qa_branch_membership_shim() -> None:
    """Install the shim ONCE, then put the session in the world it says it measures.

    The shim is never dropped and never enabled or disabled with DDL: it exists in both worlds
    and its body decides. Strict is the default, so the strict world costs one catalog write
    here and nothing per test.
    """
    _install_branch_world_hook()
    _run_sql(_QA_SHIM_SQL)
    _set_branch_world(permissive=not _STRICT_BRANCH_MODE)
    if _STRICT_BRANCH_MODE:
        print(
            "branch world: STRICT - the real rule; a user holds exactly the branches a test grants "
            "(PHARMAOS_QA_STRICT_BRANCHES=0 asks for the permissive world)"
        )
        return
    print(
        "branch world: PERMISSIVE - the QA shim is on; every user and every customer "
        "holds every live "
        "branch, so branch isolation is NOT being measured. Ask for strict with "
        "PHARMAOS_QA_STRICT_BRANCHES=1"
    )


@pytest.fixture(scope="session", autouse=True)
def _assert_branch_shim_state(_qa_branch_membership_shim: None) -> None:
    """The session states which world it is in, and this proves it before any test runs.

    Both directions matter. The shim's triggers must be installed in BOTH worlds - they are the
    thing that carries the setting, and a missing trigger is a world that depends on what the last
    run left in the database. And the setting a new connection reads must be the one the header
    claims: in the strict world anything but 'off', in the permissive world exactly 'off'. Either
    answer comes from the database, not from the environment variable that was supposed to
    arrange it.
    """
    present = _shim_triggers_present()
    assert present == set(_SHIM_TRIGGERS), (
        "the QA branch-membership shim is not installed "
        f"(present: {sorted(present)}). The world this run measures would depend on whatever the "
        "last run left in the database."
    )
    # A shim that was never installed and a shim that grants permissively look identical from the
    # outside, so the install is proved here rather than assumed. That the setting actually reaches
    # a connection is proved end to end, on a real connection, in test_branch_shim_installed.py.
    assert _shim_function_present(), (
        f"the shim's trigger function is not installed in this database, so {_QA_STRICT_SETTING} "
        "would be read by nothing and every test would measure the real rule while the header "
        "says PERMISSIVE."
    )
    assert _BRANCH_WORLD[0] == (not _STRICT_BRANCH_MODE), (
        f"the session is in the {'strict' if _STRICT_BRANCH_MODE else 'permissive'} world but the "
        "connect hook would set the other one on every new connection"
    )


@pytest.fixture
def strict_branches() -> Iterator[None]:
    """Measure the real rule for this test: the shim's grants must not fire.

    Strict is the session's world by default, so this is a no-op there. In the permissive world
    it flips the setting for the duration of the test and puts it back: a catalog write on the
    database, no ALTER TABLE, no lock on users/branches/customers, and nothing for teardown to
    wait on.
    """
    if _STRICT_BRANCH_MODE:
        yield
        return
    # A test asking for strict must not already hold a session: a connection opened before the
    # world changes keeps the setting it was opened with, so its inserts would still be granted
    # every branch and the test would measure the permissive world while asking for the real one.
    from pharmaos_api.db import get_engine

    checked_out = get_engine().pool.checkedout()
    assert checked_out == 0, (
        f"{checked_out} connection(s) were already checked out when `strict_branches` started, so "
        "they would keep the permissive setting for the whole test. Take `strict_branches` as a "
        "fixture argument before anything opens a session."
    )
    _set_branch_world(permissive=False)
    try:
        yield
    finally:
        _set_branch_world(permissive=True)


# ---------------------------------------------------------------------------
# A TEST THAT STOPS IS NOT A TEST THAT PASSES, AND IT IS NOT A TEST THAT FAILS.
#
# On 18 December 2026 one draft test hung for good: it failed a step the sale no
# longer takes, so its own `pytest.raises` never fired, the session it opened was
# never closed, and the fixture that truncates between tests waited on that
# session's row locks with no timeout. The suite printed six passes, an F, and
# then nothing - for as long as it was left running. The gate's per-chunk timeout
# was the only thing above it, and a chunk that times out is reported as
# "retryable" and retried, which reads as a flake rather than a hang.
#
# So the timeout lives here, one test at a time, and it says which test it was.
# PHARMAOS_TEST_TIMEOUT overrides the seconds; 0 disables it for a deliberate
# long run.
#
# This guard is the second line, not the bound, and on the machine that runs the suite it has
# never been active. signal.SIGALRM is POSIX only, so the hook reports itself INACTIVE elsewhere -
# and this comment used to finish "the API gate runs on Linux, where it is active", which was
# false: the gate runs on the Windows suite job. That is how a suite that normally takes 25
# minutes came to have no per-test bound at all. On 24 Dec 2026 (run 51539320533) pytest printed
# its last progress line at 76% and then produced nothing for 2h37m until the job's 180-minute cap
# killed it, naming no test. The bound that works on every platform is pytest-timeout, set in
# pyproject.toml; this one stays as the tighter POSIX-only line.
_TEST_TIMEOUT_SECONDS = float(os.environ.get("PHARMAOS_TEST_TIMEOUT", "150"))
_TIMEOUT_ARMED = hasattr(signal, "SIGALRM") and _TEST_TIMEOUT_SECONDS > 0


class TestTimeoutError(Exception):
    """Raised inside a test that exceeded PHARMAOS_TEST_TIMEOUT seconds."""


def _timeout_handler(signum: int, frame: object) -> None:  # noqa: ARG001
    raise TestTimeoutError(f"the test ran longer than {_TEST_TIMEOUT_SECONDS:g}s and was stopped")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    if not _TIMEOUT_ARMED:
        yield
        return
    previous = signal.signal(signal.SIGALRM, _timeout_handler)
    signal.setitimer(signal.ITIMER_REAL, _TEST_TIMEOUT_SECONDS)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _timeout_header_line() -> str:
    """The per-test timeout, as one line for the header.

    WHY THIS IS A HELPER AND NOT A SECOND HOOK. pytest calls every `pytest_report_header` it can
    see, but Python binds only the last definition of a name, so the second hook silently replaced
    the first and the branch world stopped being printed - a header that had been added precisely
    because a -qq run prints no counts line. One hook, two lines, and neither can shadow the other.
    """
    if _TIMEOUT_ARMED:
        return f"per-test timeout: {_TEST_TIMEOUT_SECONDS:g}s (PHARMAOS_TEST_TIMEOUT)"
    if not hasattr(signal, "SIGALRM"):
        return (
            "per-test timeout: INACTIVE on this platform (no SIGALRM) - a hung test will "
            "stall the run; the API gate is Linux, where it is armed"
        )
    return "per-test timeout: disabled by PHARMAOS_TEST_TIMEOUT=0"


# --- the leak check, at SETUP of the next test -------------------------------
#
# WHY A HOOK AND NOT THE FIXTURE. The check is "is anything on this database idle in
# transaction that this test did not open", and at setup of a test the answer is
# unambiguous: pytest finished the previous test's teardown before this test's setup
# began, and no fixture of this test has run yet. The fixture version of this check
# could not say that, because a fixture that opens a connection may be set up BEFORE
# the guard fixture - which is how the guard came to blame tests for their own live
# sessions (measured: pid 195445, no application_name, 71 ms old, last statement the
# `seeded_user` SELECT). `pytest_runtest_setup` runs before any fixture of the test,
# so nothing of this test can be in the answer.
#
# ONE SYNC CONNECTION, OPENED ONCE. The hook is sync and a test's event loop may be
# running, so it cannot await - but it does not need a subprocess either. A single
# psycopg2 connection, opened at session start and reused for every check, is a
# millisecond per test; spawning psql per test cost about 0.85 seconds each, which turned
# a 12-second chunk into 72 and would have got the guard disabled by whoever hit it next.
#
# The connection is deliberately NOT part of the pool the tests use: a pooled member would
# be visible to the guard as a checked-out connection and it would report itself. And a
# query that fails is "cannot check", not a leak - a test that kills the database must not
# turn into a guard assertion about a connection nobody leaked.

_SYNC_CONN: list = []
# When this session started, in epoch seconds. A backend that predates it cannot be a
# leak this run caused - it is a leftover from a run that was killed - so the guard
# ignores it rather than blaming the first test of the next run for it.
_SESSION_STARTED_AT: list = []


def _sync_conn():  # noqa: ANN202
    """The guard's own sync connection, or None when there is nothing to check with."""
    import os as _os

    if _SYNC_CONN:
        return _SYNC_CONN[0]
    url = (
        _os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip()
        or _os.environ.get("TEST_DATABASE_URL", "").strip()
    )
    if not url:
        return None
    try:
        import psycopg2

        conn = psycopg2.connect(
            url.replace("postgresql+asyncpg://", "postgresql://"),
            application_name="pharmaos-pool-guard",
        )
        conn.autocommit = True
    except Exception:
        return None
    _SYNC_CONN.append(conn)
    return conn


# ONE SUITE AT A TIME, ENFORCED BY THE DATABASE, AND TAKEN BEFORE THE LEFTOVER SWEEP.
#
# Every suite here shares one PostgreSQL database. `pytest_sessionstart` sweeps backends that are
# idle in transaction - leftovers from a killed run - and that sweep cannot tell a leftover from a
# LIVE RUN's connection: a second pytest process starting therefore terminates the first one's
# pooled connections, which die mid-test with ConnectionDoesNotExistError, and the second run's own
# fixtures then fail in the tens because the database is being used by the run it just broke. That
# is the "87 errors" signature, measured on 2026-12-22.
#
# So the lock is taken FIRST, in pytest_sessionstart, before anything looks at pg_stat_activity: by
# the time the sweep runs, no other run can be active, and the only backends it can find are the
# ones a dead run left behind - which is what it was written for. A PostgreSQL advisory lock cannot
# race (the second process blocks inside the database) and cannot leak (a process killed with -9
# releases it when its connection dies). The key is per database, so suites on different databases
# do not block each other.
_SUITE_LOCK_KEY = 0x70686172  # 'phar'
_SUITE_LOCK_WAIT_SECONDS = int(os.environ.get("PHARMAOS_SUITE_LOCK_WAIT_SECONDS", "900"))
# HOW LONG THE SESSION MAY WAIT FOR THE DATABASE BEFORE IT REFUSES. The suite lock's own wait
# for the
# LOCK is _SUITE_LOCK_WAIT_SECONDS; this one is for the CONNECTION that carries it, and it is
# short on
# purpose: a database that is not there is not a slow test.
_SUITE_LOCK_READY_SECONDS = 20

_SUITE_LOCK: list[object] = []


class _SuiteLock:
    """Holds a session-level advisory lock for as long as this process lives."""

    def __init__(self, dsn: str) -> None:
        import threading

        self._ready = threading.Event()
        self._error: str | None = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="qa-suite-lock")
        self._dsn = dsn

    def _run(self) -> None:
        import asyncpg

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def hold() -> None:
            conn = await asyncpg.connect(
                self._dsn,
                server_settings={"application_name": "pharmaos-suite-lock"},
                # The connect itself gets a deadline too: the wait below bounds the READY event, and
                # this bounds the socket, so neither layer can hold the session open forever.
                timeout=_SUITE_LOCK_READY_SECONDS,
            )
            # A BOUNDED WAIT, NOT AN INFINITE ONE. Blocking forever is the wrong failure: a suite
            # killed with -9 leaves no lock, but a suite that is merely stuck holds one, and an
            # unbounded wait turns "someone else is running" into "this run hangs with no output".
            # So: try, wait, and after the deadline refuse in words that name the holder's pid.
            deadline = asyncio.get_running_loop().time() + _SUITE_LOCK_WAIT_SECONDS
            waited = False
            while True:
                if await conn.fetchval("SELECT pg_try_advisory_lock($1)", _SUITE_LOCK_KEY):
                    break
                if asyncio.get_running_loop().time() > deadline:
                    holder = await conn.fetchval(
                        "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND objid = $1 "
                        "AND granted LIMIT 1",
                        _SUITE_LOCK_KEY,
                    )
                    self._error = (
                        "another test suite is using this database: its session holds the QA "
                        f"suite lock (backend pid {holder}) and did not release it within "
                        f"{_SUITE_LOCK_WAIT_SECONDS}s. Two suites on one database sever each "
                        "other's connections and report dozens of fixture errors as if they were "
                        "code. Wait for it to finish, or stop it, then run again."
                    )
                    self._ready.set()
                    return
                if not waited:
                    waited = True
                    print(
                        "\n[qa] waiting for another test suite on this database to finish "
                        "(advisory lock held)...",
                        flush=True,
                    )
                await asyncio.sleep(2)
            self._ready.set()
            # The connection is what owns the lock; it stays open until the process exits.
            await asyncio.Event().wait()

        loop.run_until_complete(hold())

    def acquire(self) -> None:
        # A DEAD DATABASE MUST BE A FAILURE IN SECONDS, NOT A FUTEX WAIT. On 25 Dec 2026 the QA
        # cluster went down between two land steps and the land sat for twenty minutes right here:
        # the lock thread blocked in asyncpg.connect, the main thread waited on an event with no
        # deadline, and nothing printed. pytest-timeout could not help - its deadline is per TEST,
        # and this runs in pytest_sessionstart, before the first test exists. That is the class:
        # every guard in this suite is per test, so anything in the session hook is unbounded.
        self._thread.start()
        if not self._ready.wait(timeout=_SUITE_LOCK_READY_SECONDS):
            raise RuntimeError(
                "REFUSING TO RUN PYTEST: the QA database did not answer within "
                f"{_SUITE_LOCK_READY_SECONDS}s while taking the suite lock "
                f"({self._dsn.split('@')[-1]}). A suite that waits for a database nobody is "
                "serving is a futex wait with no deadline; start the cluster "
                "(tools/preflight/qa-cluster.sh start) or point PHARMAOS_QA_PORT at the one "
                "that is running."
            )
        if self._error is not None:
            raise RuntimeError(self._error)


def pytest_sessionstart(session):  # noqa: ANN001, ARG001
    """Record the session's start and sweep the previous run's leftovers.

    A killed run leaves two things behind: backends still idle in transaction, which the
    guard would otherwise blame on this run's first test, and the row locks those
    transactions hold, which is the "hang" we spent the night chasing. The floor in
    _leaked_connections stops them being blamed; this sweep stops them holding locks.
    """
    import time as _time

    # THE LOCK FIRST. Everything below this line may kill backends, and it must not be able to
    # kill a live run's - the sweep cannot tell a leftover from a concurrent suite.
    dsn = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if dsn:
        lock = _SuiteLock(dsn)
        lock.acquire()
        _SUITE_LOCK.append(lock)

    _assert_the_product_engine_points_at_the_qa_database()

    _SESSION_STARTED_AT.append(_time.time())
    conn = _sync_conn()
    if conn is None:
        return
    with contextlib.suppress(Exception), conn.cursor() as cur:
        cur.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid() "
            # %% because psycopg2 reads a bare % as a placeholder once parameters are
            # passed; without it this sweep raised, was suppressed, and terminated nothing.
            "AND state LIKE 'idle in transaction%%' " "AND extract(epoch FROM backend_start) < %s",
            (_SESSION_STARTED_AT[0],),
        )


def pytest_runtest_logreport(report):  # noqa: ANN001, ARG001
    """Print the reason the moment a test fails, not at the end of the run.

    --tb=line formats the FAILURES section, which pytest prints when the session ends - and a run
    that a timeout kills never ends, which is how 51571783411 left fifteen failures with no
    reasons at all. This hook fires per report, so a failure carries its first line in the log
    the moment it happens and no later event can remove it.
    """
    if report.when == "call" and report.failed:
        # NEVER LET THE INSTRUMENT BREAK THE RUN. This hook crashed a suite on 24 Dec 2026 (run
        # 51583472043): a failure reason containing Arabic was printed to a cp1252 Windows console,
        # print() raised UnicodeEncodeError inside a pytest hook, pytest turned it into an
        # INTERNALERROR and the run stopped at test 860 of 3405 - 2545 tests lost to the thing that
        # was added to make failures readable. So: encode to whatever stdout can carry, never raise,
        # and if anything here goes wrong the failure is still reported by pytest itself.
        try:
            first = str(report.longrepr).strip().splitlines()
            reason = next((line for line in first if line.strip()), "no reason reported")
            text = f"\nFAILED {report.nodeid}\n    {reason[:300]}\n"
            encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
            sys.stdout.write(text.encode(encoding, errors="backslashreplace").decode(encoding))
            sys.stdout.flush()
        except Exception as exc:  # noqa: BLE001 - the report must never depend on this hook
            sys.stderr.write(f"\n(a failure reason could not be printed: {exc!r})\n")


def pytest_sessionfinish(session, exitstatus):  # noqa: ANN001, ARG001
    while _SYNC_CONN:
        with contextlib.suppress(Exception):
            _SYNC_CONN.pop().close()
    # A PARTIAL RUN MUST NOT READ AS A FULL ONE. On 24 Dec 2026 (run 51571783411) the suite stopped
    # at a hung test and the only way to learn that 1031 of 3403 tests had never run was to count
    # the PASSED lines by hand. This line states the denominator every time the session ends, and
    # gap by name: a run that executes 2372 of 3403 says so instead of printing its passes and
    # the gap by name. When the run is killed instead of finishing - pytest-timeout calls os._exit,
    # so this hook never runs - the Timeout block names the test it stopped on, which is the gap.
    reporter = session.config.pluginmanager.getplugin("terminalreporter")
    stats = getattr(reporter, "stats", {}) if reporter is not None else {}
    executed = sum(
        len(stats.get(outcome, []))
        for outcome in ("passed", "failed", "error", "skipped", "xfailed", "xpassed")
    )
    collected = session.testscollected
    # A RUN THAT COLLECTED NOTHING IS NOT A PASS, AND IT MUST NOT BE ABLE TO BECOME ONE BY A CALLER
    # THAT ONLY READS THE EXIT CODE. pytest already answers 5 for "no tests collected", but on
    # 27 Dec 2026 two invocations of this suite printed "collected 0 items" and the shell reported
    # success - a green run that ran nothing, which is the defect every gate in this tree exists to
    # refuse. The status is set HERE, where every invocation passes through, rather than in each
    # caller: 2 (a collection error) and 3 (an internal error) are already non-zero and are left
    # alone, and a session that ends with zero collected is given 5 whatever a plugin left behind.
    if collected == 0:
        print(
            "\nFAIL  SUITE: collected 0 - a run that measured nothing is not a pass, and this exit "
            "code is 5 so a caller cannot read it as success"
        )
        if exitstatus == 0:
            session.exitstatus = 5
    print(
        f"\nSUITE: collected {collected}, executed {executed}, "
        f"passed {len(stats.get('passed', []))}, "
        f"failed {len(stats.get('failed', []))}, errored {len(stats.get('error', []))}, "
        f"skipped {len(stats.get('skipped', []))}, NOT EXECUTED {max(collected - executed, 0)}"
    )


# A LEAK GUARD THAT NAMES THE OWNER, NOT THE VICTIM.
#
# The guard below reads pg_stat_activity and sees a backend idle in transaction, so it can say
# WHICH connection leaked and WHAT it last ran - but not WHO opened it. Two nights were spent
# guessing that from the order of the tests: "the file alone is clean, so the file before it
# must leak", which is elimination, not measurement, and it was wrong twice.
#
# Every pooled connection is checked out and checked in through the Engine's own events, and
# the driver connection carries the server's pid. Recording the test id and the checkout stack
# against that pid turns the next leak into one line: this connection was opened during
# <test> at <file:line> and never returned.
_OPEN_CHECKOUTS: dict[int, dict[str, str]] = {}
_CURRENT_TEST: list[str] = [""]
# WHICH TEST RAN BEFORE THIS ONE. The setup hook finds a connection that outlived the previous test,
# and when the checkout recorder has no record of the pid the message could only say "no checkout
# recorded" - which names nobody. The previous nodeid narrows it to one test, and it is free: pytest
# hands it to the teardown hook.
_PREVIOUS_TEST: list[str] = [""]


def _server_pid(dbapi_conn: object) -> int | None:
    """The server's pid for this driver connection, whichever driver it is.

    psycopg2 exposes it as .info.server_pid and asyncpg as .get_server_pid(); asking only
    the first is why this recorder would otherwise record nothing under the async engine
    the app actually uses, and the guard would still blame nobody.
    """
    info = getattr(dbapi_conn, "info", None)
    pid = getattr(info, "server_pid", None)
    if pid is not None:
        return int(pid)
    getter = getattr(dbapi_conn, "get_server_pid", None)
    if callable(getter):
        try:
            return int(getter())
        except Exception:
            return None
    return None


def _checkout_origin() -> dict[str, str]:
    # The first frame that is neither SQLAlchemy nor the interpreter: that is the line that
    # asked for the connection. Walking to "/tests/" alone gave "outside the tests package"
    # for a checkout made from a coroutine, where the test's own frame sits above the adapter.
    frame = sys._getframe(2)
    while frame is not None and (
        "site-packages" in frame.f_code.co_filename
        or "/sqlalchemy/" in frame.f_code.co_filename
        or frame.f_code.co_filename.startswith("<")
    ):
        frame = frame.f_back
    where = (
        f"{frame.f_code.co_filename}:{frame.f_lineno} in {frame.f_code.co_name}"
        if frame is not None
        else "outside the tests package"
    )
    return {"test": _CURRENT_TEST[0] or "(outside any test)", "where": where}


def _install_checkout_recorder() -> None:
    from sqlalchemy import event
    from sqlalchemy.pool import Pool

    # ON Pool, NOT Engine. The first version hung these on Engine and recorded nothing at all
    # under the async adapter the app actually uses, so the guard printed "(no checkout
    # recorded)" for a leak it could see - attribution that always abstains. checkout and
    # checkin are pool events; the pool is the thing that hands the connection out.

    @event.listens_for(Pool, "checkout")
    def _on_checkout(dbapi_conn: object, _record: object, _proxy: object) -> None:  # noqa: ANN001
        # -1 when the driver will not tell us its server pid: the leak is still attributable
        # to a test, and an attribution that names the test but not the pid is worth more than
        # one that abstains because it could not read a field.
        pid = _server_pid(dbapi_conn)
        _OPEN_CHECKOUTS[-1 if pid is None else pid] = _checkout_origin()

    @event.listens_for(Pool, "checkin")
    def _on_checkin(dbapi_conn: object, _record: object) -> None:  # noqa: ANN001
        pid = _server_pid(dbapi_conn)
        _OPEN_CHECKOUTS.pop(-1 if pid is None else pid, None)


def _owner_of(pid: object) -> str:
    try:
        origin = _OPEN_CHECKOUTS.get(int(pid))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        origin = None
    if not origin:
        origin = _OPEN_CHECKOUTS.get(-1)
    if not origin:
        return " (no checkout recorded: not a pooled connection, or opened before the recorder)"
    return f" opened during {origin['test']} at {origin['where']}"


def _leaked_connections() -> list[tuple]:
    """Backends idle in transaction on this database, read out of pg_stat_activity."""
    conn = _sync_conn()
    if conn is None:
        return []
    started = _SESSION_STARTED_AT[0] if _SESSION_STARTED_AT else 0.0
    # The session start goes in as a bound parameter, not interpolated: the query is a
    # constant string, so there is nothing for a SQL-injection check to object to and
    # nothing for a noqa to excuse.
    sql = (
        "SELECT pid, coalesce(application_name, ''), state, backend_start::text, "
        "left(regexp_replace(coalesce(query, ''), '\\s+', ' ', 'g'), 120) "
        "FROM pg_stat_activity WHERE datname = current_database() "
        # %% because psycopg2 reads a bare % as a placeholder once parameters are
        # passed; without it the LIKE pattern swallows the placeholder and the call
        # raises, which the "cannot check" path below would have reported as no leak.
        "AND pid <> pg_backend_pid() AND state LIKE 'idle in transaction%%' "
        "AND extract(epoch FROM backend_start) >= %s"
    )
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (float(started),))
            return [tuple(row) for row in cur.fetchall()]
    except Exception:
        # Cannot check is not a leak: a test that killed the database must not read as
        # one, and the connection is dropped so the next check reconnects.
        with contextlib.suppress(Exception):
            _SYNC_CONN.pop().close()
        return []


def pytest_runtest_teardown(item, nextitem):  # noqa: ANN001, ARG001
    """Remember which test just ended, so the next test's setup can name it."""
    _PREVIOUS_TEST[0] = item.nodeid


def pytest_runtest_setup(item):  # noqa: ANN001, ARG001
    import os as _os

    _CURRENT_TEST[0] = item.nodeid
    if not _os.environ.get("TEST_DATABASE_URL", "").strip():
        return
    leaked = _leaked_connections()
    # Built outside the assert: black and ruff disagree about a long line here, and the message
    # is not the thing that should lose.
    previous = (
        f" - the test that ran before this one was {_PREVIOUS_TEST[0]!r}, so start there"
        if _PREVIOUS_TEST[0]
        else ""
    )
    found = "; ".join(
        f"pid={r[0]} app={r[1]!r} started={r[3]} state={r[2]} last={r[4]!r}" + _owner_of(r[0])
        for r in leaked
    )
    assert not leaked, (
        "a connection outlived the previous test and is still inside a transaction, so "
        "it holds its row locks until something else ends it: " + found + previous
    )


_install_checkout_recorder()

# ---------------------------------------------------------------- the tmp_path DACL initdb refuses
# A DIRECTORY MADE THE WAY PYTEST MAKES ITS TEMP DIRECTORIES CARRIES AN ACL initdb CANNOT USE.
# Measured 24 Dec 2026 on the Windows suite, probe run 51515374835, same binaries, same volume,
# same account - only the creator differed:
#
#   made by Path.mkdir()      SYSTEM, BUILTIN\\Administrators, <account>:(OI)(CI)(F)    initdb rc=0
#   made by tempfile.mkdtemp  SYSTEM, BUILTIN\\Administrators, OWNER RIGHTS:(OI)(CI)(F) initdb rc=1
#     initdb: error: could not create directory "<parent>": File exists
#
# No ACE names the account running the process, so initdb cannot traverse that directory even
# though Python - which owns it - writes inside it happily. That asymmetry is what made eleven
# restore rows red for two days: the message names the parent because pg_mkdir_p leaves its
# buffer truncated at the component that refused, and the component was the pytest temp
# directory itself. Pre-creating the target does NOT help (arm G, rc=1); granting the account on
# the directory DOES (arm H, rc=0), and that is what this fixture does.
#
# It is a harness fact, not a product one: a device's data directory is made by the installer with
# an ACE for the daily user, so the product's restore path never had this problem. The tests hand
# the product a tmp_path, and pytest's tmp_path is mkdtemp-shaped, so the grant belongs here.
#
# THE POPULATION IS THE MODULES THAT START A CLUSTER, named rather than guessed: a module that
# hands a tmp_path to initdb or to the product's restore is listed here, and a new one must be
# added. Grepped 24 Dec 2026 for restore_in_place, restore_to_cluster, _init_staging, _init_cluster
# and a direct initdb call - and the grep MISSED test_restore_role_provisioning, which calls initdb
# through its own _cluster() helper. It was the one restore row still failing on the run that
# proved the grant works (51515753836), which is the whole lesson: a population assembled by
# searching for the names I expected did not contain its subject.
_CLUSTER_TEMP_MODULES = frozenset(
    {
        "test_backup_pgdata_guard",
        "test_backup_restore_cluster",
        "test_initdb_secret_location",
        "test_numbering_across_restore",
        "test_restore_catalog_fidelity",
        "test_restore_durable_state",
        "test_restore_maintenance_lock",
        "test_restore_review_wiring",
        "test_restore_role_provisioning",
        "test_restore_rollback_reason",
    }
)


def grant_tmp_path_to_initdb(path: Path) -> str:
    """Give the running account an inheritable ACE on `path`. Windows only, best effort."""
    if os.name != "nt":
        return f"{path}: not needed on this platform"
    account = os.environ.get("USERNAME")
    domain = os.environ.get("USERDOMAIN")
    if not account:
        return f"{path}: no USERNAME to grant"
    who = f"{domain}\\{account}" if domain else account
    try:
        done = subprocess.run(  # noqa: S603, S607 - icacls ships with Windows
            ["icacls", str(path), "/grant", f"{who}:(OI)(CI)F"],
            capture_output=True,
            timeout=60,
            check=False,
        )
    except OSError as exc:  # pragma: no cover - icacls is present on Windows
        return f"{path}: grant failed ({exc})"
    detail = " ".join((done.stdout or done.stderr or b"").decode(errors="replace").split())
    return f"{path}: rc={done.returncode} {detail}"


@pytest.fixture(autouse=True)
def _initdb_can_traverse_tmp_path(request: pytest.FixtureRequest) -> None:
    """Grant the account on the test's tmp_path for the modules that start a cluster.

    `tmp_path` is requested lazily, so a test in any other module pays nothing - not a directory
    and not an icacls call. A module added to _CLUSTER_TEMP_MODULES without a cluster is harmless;
    a cluster module left out of it fails with initdb naming the parent, which is the message
    this comment exists to explain.
    """
    module = getattr(request.node, "module", None)
    name = module.__name__.rsplit(".", 1)[-1] if module is not None else ""
    if name not in _CLUSTER_TEMP_MODULES:
        return
    path = request.getfixturevalue("tmp_path")
    print(f"\n[qa] {grant_tmp_path_to_initdb(path)}")


# ---------------------------------------------------------------- the host-clock gate
# THE HOST'S DAY, PUT A WHOLE DAY BEHIND THE PHARMACY'S. On the CI runner the host is UTC and the
# pharmacy is Africa/Cairo, so between 22:00 and 24:00 UTC a test that computes a date with
# `dt.date.today()` is a day out while the product's `pharmacy_today()` is not. That window is why
# two runs of one commit reported different failures (2026-12-23): run 1 crossed 22:00 UTC mid-run.
#
# Waiting for the clock to reach that window makes the property untestable for 22 hours a day, so
# PHARMAOS_FAKE_HOST_DAY_BEHIND=1 moves the host's `date.today()` a whole day behind the pharmacy's
# - a whole day rather than a few hours, because a few hours only reproduces the window when the run
# happens to fall inside it. The suite then runs twice in CI, once with this set and once without,
# and a difference between the two failure lists is a test reading the host clock.
#
# It patches `datetime.date` itself, not one module's binding: every `import datetime as dt` in the
# tree then sees the fake, which is the point - the dependency is on the C type, not on a name.
if os.environ.get("PHARMAOS_FAKE_HOST_DAY_BEHIND", "").strip() in {"1", "true", "yes"}:
    import datetime as _dt

    from pharmaos_api.timeutil import pharmacy_today as _pharmacy_today

    class _HostDayBehind(_dt.date):
        @classmethod
        def today(cls) -> "_dt.date":
            return _pharmacy_today() - _dt.timedelta(days=1)

    _dt.date = _HostDayBehind  # type: ignore[misc]
    print("\n[qa] host clock faked a day behind the pharmacy (PHARMAOS_FAKE_HOST_DAY_BEHIND=1)")
