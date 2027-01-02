"""The index-predicate allowlist that stands between a restored backup and a query.

`probe_index_predicates` reads `pg_get_expr` output and evaluates it. That text is
stored in the database being compared, so a database restored from someone else's
backup carries someone else's text. These tests pin the shapes the allowlist accepts
(every predicate this schema actually uses) and the ones it refuses.
"""

from __future__ import annotations

import pytest

from pharmaos_api.services import catalog_snapshot
from pharmaos_api.services.catalog_snapshot import _checked_predicate

COLUMNS = {"id", "is_active", "is_deleted", "status", "deleted_at", "customer_id", "amount"}


@pytest.mark.parametrize(
    "predicate",
    [
        "NOT is_deleted",
        "(NOT is_deleted)",
        "NOT is_deleted AND is_active",
        "deleted_at IS NULL",
        "customer_id IS NOT NULL",
        "(status)::text = 'voided'::text",
        "(amount > (0)::numeric)",
        (
            "((status)::text = ANY ((ARRAY['voided'::character varying, "
            "'draft'::character varying])::text[]))"
        ),
        "(deleted_at IS NULL) AND (amount >= 10)",
        "status IN ('a', 'b')",
        "((status)::text <> 'x'::text)",
    ],
)
def test_the_shapes_this_schema_uses_are_accepted(predicate: str) -> None:
    assert _checked_predicate(predicate, COLUMNS, "public.some_index") == predicate


@pytest.mark.parametrize(
    ("predicate", "because"),
    [
        ("true; DROP TABLE customers", "statement separator"),
        ("is_active -- comment", "line comment"),
        ("is_active /* comment */", "block comment"),
        ("(SELECT is_active FROM customers)", "subquery"),
        ("is_active AND pg_sleep(10) IS NULL", "function call"),
        ("$q$is_active$q$", "dollar quoting"),
        ("is_active AND password_hash IS NOT NULL", "a column the table does not have"),
        ("status = 'unterminated", "a literal the tokenizer cannot finish"),
        ("status::", "a cast with no type"),
    ],
)
def test_everything_else_is_refused(predicate: str, because: str) -> None:
    with pytest.raises(AssertionError) as raised:
        _checked_predicate(predicate, COLUMNS, "public.some_index")
    assert "public.some_index" in str(raised.value), "the refusal must name the index"
    assert because  # documents the case; the message names the index


def test_a_refusal_names_the_offending_word() -> None:
    with pytest.raises(AssertionError, match="'password_hash'"):
        _checked_predicate("password_hash IS NOT NULL", COLUMNS, "public.ix")


async def test_the_probe_runs_against_a_real_partial_index() -> None:
    """The branch that builds the column set, reached with a predicate present.

    The allowlist tests above never enter `probe_index_predicates`'s loop, and the
    restore-fidelity probe runs over KNOWN_TEXT_ONLY_INDEXES, which is empty in this
    repository - so a column set built wrongly there would have gone unnoticed until
    the first restore that had an index predicate to compare. This creates one, on a
    throwaway table in the QA database, and probes it end to end.
    """
    import os
    import uuid

    import asyncpg

    dsn = os.environ["TEST_DATABASE_URL"]
    suffix = uuid.uuid4().hex[:8]
    table = f"zz_predicate_probe_{suffix}"
    index = f"zz_predicate_probe_{suffix}_idx"
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            f"CREATE TABLE {table} (id serial primary key, status text, amount numeric)"
        )
        await conn.execute(
            f"CREATE INDEX {index} ON {table} (status) "
            "WHERE (status)::text = 'voided'::text AND amount IS NOT NULL"
        )
        results = await catalog_snapshot.probe_index_predicates(dsn, dsn, [index])
    finally:
        await conn.execute(f"DROP TABLE IF EXISTS {table}")
        await conn.close()

    assert len(results) == 1, results
    assert results[0]["rows"] > 0, "the probe generated no rows"
    assert results[0]["disagree"] == 0, "the same predicate compared with itself disagreed"
