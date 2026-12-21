"""A restored cluster's chain_writer role can log in, with the device's password.

Activation appends to the clock chain as chain_writer (licensing/activation.py), through the
password in the device keystore. `migrate` sets that password (migrations_runner.py), but the
restore path built the roles without it, so a device that restored a backup and activated
without running migrate failed at the append with E-SYS-001 and no cause.

This runs the restore's own role provisioning (backup_service.provision_restore_roles) against a
real Postgres, with a probe role name so it never touches the cluster's real chain_writer.
"""

import os
import uuid
from urllib.parse import urlsplit

import asyncpg

from pharmaos_api.security import keystore
from pharmaos_api.services.backup_service import provision_restore_roles


def _admin_dsn() -> str:
    # OWNER CONNECTION, deliberately (2026-12-21): provisioning restore roles is
    # CREATE ROLE, which the serving role may not do; the claim is about what a
    # restore leaves behind, not about what app_user is allowed to create.
    url = (
        os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip()
        or os.environ["TEST_DATABASE_URL"]
    ).replace("postgresql+asyncpg://", "postgresql://", 1)
    parts = urlsplit(url)
    return f"postgresql://{parts.username}:{parts.password}@{parts.hostname}:{parts.port}/postgres"


async def test_the_restore_leaves_chain_writer_able_to_log_in_with_the_keystore_password() -> None:
    probe = f"chain_writer_probe_{uuid.uuid4().hex[:8]}"
    app = f"app_probe_{uuid.uuid4().hex[:8]}"
    conn = await asyncpg.connect(_admin_dsn())
    try:
        created = await provision_restore_roles(
            conn, {probe}, app_role=app, app_password="x", chain_writer_role=probe
        )
        assert probe in created
        row = await conn.fetchrow(
            "select rolcanlogin, rolpassword is not null as has_password "
            "from pg_authid where rolname = $1",
            probe,
        )
        assert row["rolcanlogin"] is True
        assert row["has_password"] is True, "the restored role can log in but has no password"
        assert keystore.get_chain_writer_password(), "and the device keystore holds the password"
    finally:
        for role in (probe, app):
            await conn.execute(f'DROP ROLE IF EXISTS "{role}"')
        await conn.close()
