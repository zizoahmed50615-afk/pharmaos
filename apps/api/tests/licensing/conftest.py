# THE TEMPLATE IS CLONED BY THE OWNER. Every test in this directory builds a template database
# and clones it with CREATE DATABASE, which the serving role is forbidden to do and must be.
# PHARMAOS_QA_OWNER_URL names the owner's connection when the suite runs as app_user; without it
# the two are the same URL, which is how this ran before.
"""Licensing test isolation (P4-M1).

`license_clock_events` forbids DELETE/TRUNCATE (by design), so tests that write
the chain need a FRESH database per test. Applying all migrations per test
would cost seconds each — instead a session-scoped TEMPLATE database is
migrated once, and every test clones it instantly (CREATE DATABASE … TEMPLATE).

* `licensing_fresh` — per-test cloned DB for the state/activation modules
  (each test gets its own keystore too, so the key_lost / virgin-generation /
  tamper matrix is fully independent).
* `chain_scratch` — a dedicated session-scoped fresh DB for the chain module's
  absolute assertions (genesis, N=50 ⇒ exactly 50 rows, seq 1..50); the chain
  tests are order-independent via relative assertions after the first.
* Keystore: function-scoped dev-store dirs (the root conftest provides the
  session-wide default that mirrors a real device).
"""

import asyncio
import contextlib
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest


def _repo_root() -> Path:
    # tests/licensing/conftest.py → [0]=licensing, [1]=tests, [2]=api, [3]=apps, [4]=repo
    return Path(__file__).resolve().parents[4]


def _admin_url(base_url: str) -> str:
    return base_url.rsplit("/", 1)[0] + "/postgres"


def _run_async(coro: Any) -> Any:
    return asyncio.run(coro)


def _apply_migrations(db_url: str) -> None:
    """Apply every migration + seed to a FRESH scratch DB via asyncpg's simple
    query protocol (multi-statement safe, platform-independent — no bash/psql
    needed). Tracking via _pharmaos_migrations is unnecessary: scratch DBs are
    born empty, fully migrated, and dropped whole."""
    repo = _repo_root()
    migrations = sorted((repo / "supabase" / "migrations").glob("*.sql"))
    seeds = sorted((repo / "packages" / "db" / "seeds").glob("*.sql"))
    if not migrations:
        raise RuntimeError(f"no migrations found under {repo / 'supabase' / 'migrations'}")

    async def _run() -> None:
        import asyncpg

        conn = await asyncpg.connect(db_url)
        try:
            for path in [*migrations, *seeds]:
                await conn.execute(path.read_text(encoding="utf-8"))
        finally:
            await conn.close()

    _run_async(_run())


def _sql(admin_url: str, statement: str) -> None:
    async def _run() -> None:
        import asyncpg

        conn = await asyncpg.connect(admin_url)
        try:
            await conn.execute(statement)
        finally:
            await conn.close()

    _run_async(_run())


class ClonedDb:
    """A per-test clone of the migrated template database."""

    def __init__(self, base_url: str, template: str) -> None:
        self._admin_url = _admin_url(base_url)
        self.name = f"pharmaos_lic_{uuid.uuid4().hex[:10]}"
        self.url = base_url.rsplit("/", 1)[0] + "/" + self.name
        self._template = template
        self._factory: Any = None

    def create(self) -> None:
        _sql(self._admin_url, f'CREATE DATABASE "{self.name}" TEMPLATE "{self._template}"')

    def session_factory(self) -> Any:
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        if self._factory is None:
            # TEST_DATABASE_URL uses the bare postgresql:// scheme — the async
            # engine needs the asyncpg driver spelled explicitly.
            url = self.url.replace("postgresql://", "postgresql+asyncpg://", 1)
            engine = create_async_engine(url, pool_pre_ping=True)
            self._factory = async_sessionmaker(engine, expire_on_commit=False)
        return self._factory

    def dispose_and_drop(self) -> None:
        if self._factory is not None:
            engine = self._factory.kw["bind"]
            # connections on a closed test loop may refuse to close — the
            # FORCE drop below terminates them regardless
            with contextlib.suppress(Exception):
                _run_async(engine.dispose())
        _sql(self._admin_url, f'DROP DATABASE IF EXISTS "{self.name}" WITH (FORCE)')


def _base_url() -> str:
    return os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ.get(
        "TEST_DATABASE_URL", "postgresql://postgres@127.0.0.1:5433/pharmaos_test"
    )


def _provision_chain_writer(db_url: str) -> None:
    """Mint the chain_writer login for a cloned database and point the append at it.

    Activation appends to the clock chain through the chain-writer credential, not
    through the serving role (which is REVOKEd from the chain on purpose), so a test
    database needs one exactly as a device does. Each clone gets its own URL, so a
    test's chain rows land in the database it owns.
    """
    import secrets
    from urllib.parse import quote, urlsplit

    from pharmaos_api import db as db_mod
    from pharmaos_api.config import get_settings
    from pharmaos_api.security import keystore

    password = secrets.token_urlsafe(24)
    _sql(_admin_url(db_url), f"ALTER ROLE chain_writer WITH LOGIN PASSWORD '{password}'")
    keystore.set_chain_writer_password(password)
    parts = urlsplit(db_url.replace("postgresql+asyncpg://", "postgresql://", 1))
    url = (
        f"postgresql+asyncpg://chain_writer:{quote(password, safe='')}"
        f"@{parts.hostname}:{parts.port}/{parts.path.lstrip('/')}"
    )
    os.environ["PHARMAOS_CHAIN_WRITER_URL"] = url
    get_settings.cache_clear()
    db_mod._chain_writer_factory = None


def _deprovision_chain_writer() -> None:
    from pharmaos_api import db as db_mod
    from pharmaos_api.config import get_settings

    os.environ.pop("PHARMAOS_CHAIN_WRITER_URL", None)
    get_settings.cache_clear()
    db_mod._chain_writer_factory = None


@pytest.fixture(scope="session")
def licensing_template() -> Iterator[str]:
    """Migrate ONE template database per session; every test clones it."""
    base = _base_url()
    template = f"pharmaos_lic_tpl_{uuid.uuid4().hex[:10]}"
    _sql(_admin_url(base), f'CREATE DATABASE "{template}"')
    try:
        _apply_migrations(base.rsplit("/", 1)[0] + "/" + template)
        yield template
    finally:
        _sql(_admin_url(base), f'DROP DATABASE IF EXISTS "{template}" WITH (FORCE)')


@pytest.fixture
def licensing_fresh(licensing_template: str, keystore_per_test: Path) -> Iterator[Any]:
    """A per-test licensing world: cloned DB + the caller's keystore fixture.
    SYNC fixture on purpose — setup/teardown run outside the session event
    loop, so asyncio.run is safe there while the async tests use the loop."""
    db = ClonedDb(_base_url(), licensing_template)
    db.create()
    _provision_chain_writer(db.url)
    try:
        yield db.session_factory()
    finally:
        _deprovision_chain_writer()
        db.dispose_and_drop()


def _switch_chain_writer(url: str | None) -> None:
    """Point the clock-chain append at one installation's database."""
    from pharmaos_api import db as db_mod
    from pharmaos_api.config import get_settings

    if url is None:
        os.environ.pop("PHARMAOS_CHAIN_WRITER_URL", None)
    else:
        os.environ["PHARMAOS_CHAIN_WRITER_URL"] = url
    get_settings.cache_clear()
    db_mod._chain_writer_factory = None


class SecondInstallation:
    """A second installation's database, and the switch that makes appends its own."""

    def __init__(self, db: ClonedDb, first_url: str | None, second_url: str) -> None:
        self._db = db
        self._first_url = first_url
        self._second_url = second_url

    def session_factory(self) -> Any:
        return self._db.session_factory()

    def use(self) -> Any:
        _switch_chain_writer(self._second_url)
        return self._db.session_factory()

    def use_first(self) -> None:
        _switch_chain_writer(self._first_url)


@pytest.fixture
def licensing_second_db(
    licensing_template: str, licensing_fresh: Any
) -> Iterator[SecondInstallation]:
    """A SECOND migrated clone, provisioned as its own chain writer on demand."""
    first_url = os.environ.get("PHARMAOS_CHAIN_WRITER_URL")
    db = ClonedDb(_base_url(), licensing_template)
    db.create()
    try:
        _provision_chain_writer(db.url)
        second_url = os.environ["PHARMAOS_CHAIN_WRITER_URL"]
        _switch_chain_writer(first_url)
        yield SecondInstallation(db, first_url, second_url)
    finally:
        _deprovision_chain_writer()
        db.dispose_and_drop()


@pytest.fixture(scope="session")
def chain_scratch() -> Iterator[ClonedDb]:
    """A dedicated session-scoped fresh (fully migrated) DB for the chain
    module's absolute assertions."""
    db = ClonedDb(_base_url(), "")
    _sql(_admin_url(_base_url()), f'CREATE DATABASE "{db.name}"')
    try:
        _apply_migrations(db.url)
        _provision_chain_writer(db.url)
        yield db
    finally:
        _deprovision_chain_writer()
        db.dispose_and_drop()


@pytest.fixture
def keystore_per_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh dev-keystore directory per test — the key_lost / virgin
    generation matrix needs independent stores.

    The durable file is isolated too, and not only the dev store: since
    get_clock_hmac_key() reads <data_dir>/licence-clock.key, a file left by one test
    is a key the next test's "fresh store" assertion would find. A suite that shares
    a clock key across tests cannot tell a real failure from a leaked one."""
    from pharmaos_api.security import keystore

    store_dir = tmp_path / "devkeys"
    monkeypatch.setattr(keystore, "_DEV_STORE_DIR", store_dir)
    monkeypatch.setattr(keystore, "durable_clock_key_path", lambda: tmp_path / "licence-clock.key")
    return store_dir
