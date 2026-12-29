"""The backup runs as app_user, so app_user must be able to read every schema.

Run 49319780057, step 9: the first backup on a fresh install answered 500 and
api.log carried "pg_dump: error: query failed: ERROR: permission denied for schema
ref". Schema ref was created after the migration that granted app_user USAGE on
public, and nothing granted it anything on ref, so pg_dump could not dump the
database and no pharmacy could take a backup at all.

The check is per schema and per table rather than a list written down here, so a
schema added later fails this test instead of failing a backup.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Everything PostgreSQL and the extensions own. The application never reads these.
SYSTEM_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast")


@pytest.mark.asyncio
async def test_app_user_can_use_every_application_schema(db_session: AsyncSession) -> None:
    rows = (
        (
            await db_session.execute(
                text("""
                SELECT n.nspname
                FROM pg_namespace n
                WHERE n.nspname NOT LIKE 'pg_%'
                  AND n.nspname <> ALL(:system)
                  AND NOT has_schema_privilege('app_user', n.oid, 'USAGE')
                ORDER BY n.nspname
                """),
                {"system": list(SYSTEM_SCHEMAS)},
            )
        )
        .scalars()
        .all()
    )
    assert not rows, (
        "app_user has no USAGE on these schemas, so pg_dump cannot back the database " f"up: {rows}"
    )


@pytest.mark.asyncio
async def test_app_user_can_select_every_application_table(db_session: AsyncSession) -> None:
    rows = (
        (
            await db_session.execute(
                text("""
                SELECT c.oid::regclass::text AS name
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE c.relkind IN ('r', 'p')
                  AND n.nspname NOT LIKE 'pg_%'
                  AND n.nspname <> ALL(:system)
                  AND NOT has_table_privilege('app_user', c.oid, 'SELECT')
                ORDER BY 1
                """),
                {"system": list(SYSTEM_SCHEMAS)},
            )
        )
        .scalars()
        .all()
    )
    assert not rows, (
        "app_user cannot SELECT these tables, so pg_dump cannot back them up: " f"{rows}"
    )
