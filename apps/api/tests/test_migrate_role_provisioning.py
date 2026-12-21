"""Migrating must provision the device roles, and must fail loudly when it cannot.

A database migrated by SQL alone (apply-migrations.sh) has no chain-writer
credential: the role exists NOLOGIN and the password is minted in Python. A device
in that state looks healthy and cannot append to its clock chain, so activation
fails later - after the install looked fine. The provisioning step used to swallow
its own failure with a warning on stderr and exit 0, which is how that device gets
shipped.

These tests hold both halves: a failed provisioning raises, and a successful
migrate leaves roles that can actually log in.
"""

import os

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.migrations_runner import MigrationError, run_migrations_async


def _owner_url() -> str:
    """The OWNER connection for the migration calls in this file (2026-12-21).

    Migrating is DDL and role provisioning; the claim is what a successful migrate
    leaves behind, not what the serving role may do. When PHARMAOS_QA_OWNER_URL is
    unset the suite already runs as the owner and TEST_DATABASE_URL is the same.
    """
    return (
        os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip()
        or os.environ["TEST_DATABASE_URL"]
    )


async def test_failed_role_provisioning_stops_the_migrate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pharmaos_api.services import db_roles

    async def _explode(*_a: object, **_k: object) -> list[str]:
        raise RuntimeError("permission denied to create role")

    monkeypatch.setattr(db_roles, "ensure_roles", _explode)
    # OWNER CONNECTION, deliberately (2026-12-21): this runs the migration runner,
    # which is DDL plus role provisioning - the owner's work. On app_user it failed
    # with "permission denied for schema public" before the provisioning step it is
    # testing was ever reached, and the keystore assertions below then failed as a
    # cascade rather than as findings.
    dsn = _owner_url()
    with pytest.raises(MigrationError) as caught:
        await run_migrations_async(dsn, migrations=[], seeds=[])
    message = str(caught.value)
    assert "chain-writer" in message
    assert "activation will fail" in message
    assert "permission denied to create role" in message


async def test_a_migrated_database_can_log_in_as_the_chain_writer(
    db_session: AsyncSession,
) -> None:
    """The property the device needs: the role exists AND can authenticate."""
    row = (
        await db_session.execute(
            text(
                "SELECT rolcanlogin, rolpassword IS NOT NULL AS has_password "
                "FROM pg_roles WHERE rolname = 'chain_writer'"
            )
        )
    ).one_or_none()
    assert row is not None, "chain_writer was never provisioned"
    assert row[0] is True, "chain_writer cannot log in: the clock chain cannot be written"
    assert row[1] is True, "chain_writer has no password: the device cannot authenticate"

    app_user = (
        await db_session.execute(
            text("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'app_user'")
        )
    ).scalar_one_or_none()
    assert app_user is not None, "app_user was never provisioned"


async def test_the_chain_writer_password_is_the_one_in_the_keystore() -> None:
    """The credential the migrate minted is the credential the device will use."""
    from pharmaos_api.security import keystore

    password = keystore.get_chain_writer_password()
    assert password, "no chain-writer password in the keystore after a migrate"

    # The probe swaps the owner's user for chain_writer's, so it needs a URL whose
    # user IS the owner - the serving role's URL cannot be rewritten this way.
    base = _owner_url()
    conn = await asyncpg.connect(base)
    try:
        # A successful login proves the stored secret and the role agree.
        conn2 = await asyncpg.connect(
            base.replace("postgresql://postgres@", f"postgresql://chain_writer:{password}@")
        )
        await conn2.close()
    finally:
        await conn.close()


async def test_a_migrate_stores_an_app_user_password() -> None:
    """The documented migrate is the whole setup: no hand-run ALTER ROLE anywhere."""
    from pharmaos_api.security import keystore

    password = keystore.get_db_app_password()
    assert password, (
        "no app_user password in the keystore after a migrate: the API cannot connect "
        "as app_user and readiness answers db_unreachable"
    )
