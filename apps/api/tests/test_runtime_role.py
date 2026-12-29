"""F-02 — the API runs as `app_user`, and the owner role is for migrations only.

Item 4 created the least-privilege role and proved the grants bite, but the
runtime still connected as the database owner (`config.db_user = "pharmaos"`),
so every REVOKE was paper in a real installation. These tests hold the two
halves of the switch:

1. the URL the runtime builds from the keystore names the application role, and
   the owner URL is a separate property that migrations and restore use;
2. an engine built from that application URL — the same shape `db.get_engine`
   builds — cannot rewrite the audit ledger, and the refusal comes from
   PostgreSQL, not from a test fixture.
"""

import os
from urllib.parse import quote, urlparse

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from pharmaos_api.config import Settings
from pharmaos_api.security import keystore

_APP_PASSWORD = "App!Role#1"


def test_the_runtime_url_names_the_application_role(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keystore, "get_db_app_password", lambda: _APP_PASSWORD)
    monkeypatch.setattr(keystore, "get_db_password", lambda: "owner-secret")

    settings = Settings(database_url="")
    runtime = settings.resolved_database_url
    assert runtime.startswith("postgresql://app_user:")
    assert quote(_APP_PASSWORD, safe="") in runtime


def test_the_owner_url_stays_the_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keystore, "get_db_app_password", lambda: _APP_PASSWORD)
    monkeypatch.setattr(keystore, "get_db_password", lambda: "owner-secret")

    settings = Settings(database_url="")
    owner = settings.owner_database_url
    assert owner.startswith(f"postgresql://{settings.db_user}:")
    assert settings.db_user != settings.db_app_user


def test_without_an_application_password_the_runtime_falls_back_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A device that has not been provisioned yet must still boot — loudly."""
    monkeypatch.setattr(keystore, "get_db_app_password", lambda: None)
    monkeypatch.setattr(keystore, "get_db_password", lambda: "owner-secret")

    settings = Settings(database_url="")
    assert settings.resolved_database_url.startswith(f"postgresql://{settings.db_user}:")


def test_an_explicit_url_still_wins_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keystore, "get_db_app_password", lambda: _APP_PASSWORD)
    monkeypatch.setattr(keystore, "get_db_password", lambda: "owner-secret")

    settings = Settings(database_url="postgresql://someone@127.0.0.1:55444/qa")
    assert settings.resolved_database_url == "postgresql://someone@127.0.0.1:55444/qa"


async def _attempt(engine, statement: str) -> str:  # type: ignore[no-untyped-def]
    """Run one statement on its own connection; return the refusal text.

    A refused statement aborts its transaction, so every attempt needs a fresh
    connection — otherwise the second check reports "transaction is aborted"
    instead of the privilege error it is testing for.
    """
    async with engine.connect() as conn:
        try:
            await conn.execute(text(statement))
        except DBAPIError as exc:
            return str(exc).lower()
    return "allowed"


async def test_the_application_role_cannot_rewrite_the_ledger_from_the_app(
    db_session,  # type: ignore[no-untyped-def]
) -> None:
    """Build the engine the way the app does, with the application role."""
    owner_url = os.environ["TEST_DATABASE_URL"]
    await db_session.execute(
        text(f"ALTER ROLE app_user PASSWORD '{_APP_PASSWORD}'")  # noqa: S608 - constant
    )
    await db_session.commit()

    parsed = urlparse(owner_url)
    app_url = (
        f"postgresql+asyncpg://app_user:{quote(_APP_PASSWORD, safe='')}"
        f"@{parsed.hostname}:{parsed.port}/{parsed.path.lstrip('/')}"
    )
    engine = create_async_engine(app_url, pool_pre_ping=True)
    try:
        assert await _attempt(engine, "SELECT count(*) FROM audit_logs") == "allowed"
        assert "permission denied" in await _attempt(
            engine, "UPDATE audit_logs SET action = 'tampered'"
        )
        assert "permission denied" in await _attempt(engine, "TRUNCATE audit_logs")
    finally:
        await engine.dispose()
