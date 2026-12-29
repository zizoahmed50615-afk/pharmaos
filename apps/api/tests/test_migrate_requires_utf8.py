"""A migrate on a non-UTF8 database is refused at step zero, not at step 72.

WHAT WAS WRONG. 20261210001200_arabic_search_variants converts text between encodings. On a
cluster whose database is SQL_ASCII the documented `cli migrate` applied 72 migrations and then
died with "conversion between UTF8 and SQL_ASCII is not supported" - a half-migrated database and
a message about a conversion, which is an incident rather than a message. The docker image is
UTF8, so the documented path never meets it; a pharmacy restoring onto a hand-built cluster does.

The rule: the encoding is checked before anything is written, and the refusal says what it found
and what to do. This test builds a SQL_ASCII database on the QA cluster and asserts both - the
exit code, the sentence, and that the database is still empty afterwards.
"""

import asyncio
import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import asyncpg

from pharmaos_api.cli import _encoding_refusal, _migrate


def _owner_url() -> str:
    return os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ["TEST_DATABASE_URL"]


def _with_database(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/" + name, parts.query, parts.fragment))


async def _admin(statement: str) -> None:
    parts = urlsplit(_owner_url())
    conn = await asyncpg.connect(urlunsplit((parts.scheme, parts.netloc, "/postgres", "", "")))
    try:
        await conn.execute(statement)
    finally:
        await conn.close()


async def _table_count(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'"
            )
        )
    finally:
        await conn.close()


def test_a_non_utf8_database_is_refused_before_anything_is_applied() -> None:
    name = f"pharmaos_review_qa_ascii_{uuid.uuid4().hex[:8]}"
    # THE PROVIDER IS NAMED BECAUSE ICU REFUSES SQL_ASCII OUTRIGHT. The gate's cluster is
    # initialised with ICU ar-EG (the installer's contract), and on it
    # `CREATE DATABASE ... ENCODING 'SQL_ASCII'` fails with "encoding SQL_ASCII is not supported
    # with ICU provider" - so the fixture could not be built at all and this test could never run
    # where the product is built. libc with the C locale accepts the encoding, which is all this
    # test needs: a database whose encoding is not UTF8.
    asyncio.run(
        _admin(
            f"CREATE DATABASE \"{name}\" WITH ENCODING 'SQL_ASCII' TEMPLATE template0 "
            "LOCALE_PROVIDER libc LOCALE 'C'"
        )
    )
    url = _with_database(_owner_url(), name)
    try:
        refusal = _encoding_refusal(url)
        assert refusal is not None, "a SQL_ASCII database was not refused"
        assert "UTF8" in refusal
        assert "SQL_ASCII" in refusal, refusal
        assert "CREATE DATABASE" in refusal, "the refusal has to say what to do about it"

        code = _migrate(database_url=url, migrations_dir=None, seeds_dir=None)
        assert code == 6, f"migrate answered {code} on a non-UTF8 database"
        assert asyncio.run(_table_count(url)) == 0, "migrations were applied anyway"
    finally:
        asyncio.run(_admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def test_a_utf8_database_is_not_refused() -> None:
    """The control: the same check on the QA database itself must say nothing."""
    assert _encoding_refusal(_owner_url()) is None
