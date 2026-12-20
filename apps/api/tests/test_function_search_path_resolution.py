"""Every function a migration creates must resolve its own dependencies.

The failure this file pins: a body that names a table or a helper without its
schema. Under a pinned `search_path` - `''` is what the dump preamble and an index
build both set - the name does not resolve and the error lands on the caller:
"relation audit_logs does not exist" in the middle of a restore, or on the INSERT
that fires a trigger. A backup that restores into a cluster where half the
functions raise is decorative.

Each test runs its function with `SET LOCAL search_path = ''` inside a transaction
that is rolled back, and fails if the body raises a resolution state
(42P01/42883/42704/3F000/42702). Any other state a body raises is the product
refusing on purpose - a guard doing its job - and the test names the one it
expects, so a guard cannot quietly stand in for a missing table.

Trigger functions cannot be called directly, so they are fired through a temporary
clone of the real table (CTAS, which copies no constraints, so a row can exist with
NULLs), reproducing the real trigger's timing and events. The clone is deliberate:
it proves the body resolves its own names, which is the property under audit, and
it does not need a fully valid business row to get there.

Measured on a freshly migrated cluster of this tree: 22 of the 59 functions the
migrations create raised; after the qualification migration, none do. The audit
that found them is apps/api/scripts/audit-function-search-path.py.
"""

import os

import asyncpg
import pytest

# The states a name that did not resolve arrives as.
UNRESOLVED = {"42P01", "42883", "42704", "3F000", "42702"}

# 23514 check_violation: what this product's guards raise when they refuse.
CHECK_VIOLATION = "23514"


@pytest.fixture
async def conn():
    connection = await asyncpg.connect(os.environ["DATABASE_URL"])
    try:
        yield connection
    finally:
        await connection.close()


async def _pinned(conn, statements: list[str], refusal: str | None = None) -> None:
    """Run statements with search_path pinned to nothing, then roll back."""
    tx = conn.transaction()
    await tx.start()
    try:
        await conn.execute("SET LOCAL search_path = ''")
        for statement in statements:
            await conn.execute(statement)
    except asyncpg.PostgresError as exc:
        if exc.sqlstate in UNRESOLVED:
            raise AssertionError(f"did not resolve under a pinned search_path: {exc}") from exc
        if refusal is None or exc.sqlstate != refusal:
            raise
    else:
        assert refusal is None, f"the guard was expected to refuse with {refusal}"
    finally:
        await tx.rollback()


async def _pinned_value(conn, sql: str):
    """One value back from a statement run with search_path pinned to nothing."""
    tx = conn.transaction()
    await tx.start()
    try:
        await conn.execute("SET LOCAL search_path = ''")
        return await conn.fetchval(sql)
    finally:
        await tx.rollback()


async def _fire(
    conn,
    function: str,
    table: str,
    timing: str,
    events: str,
    statements: list[str],
    refusal: str | None = None,
) -> None:
    """Fire `function` as a trigger on a clone of `table` under a pinned path."""
    await _pinned(
        conn,
        [
            # noqa: S608 - table and function names are literals chosen by each test.
            f"CREATE TEMP TABLE pg_temp.probe AS SELECT * FROM {table} WITH NO DATA",  # noqa: S608
            f"CREATE TRIGGER probe_tg {timing} {events} ON pg_temp.probe "  # noqa: S608
            f"FOR EACH ROW EXECUTE FUNCTION public.{function}()",
            *statements,
        ],
        refusal=refusal,
    )


# --- the audit ledger: bodies that named audit_logs and each other unqualified ---


async def test_audit_chain_append_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "audit_chain_append",
        "public.audit_logs",
        "BEFORE",
        "INSERT",
        ["INSERT INTO pg_temp.probe DEFAULT VALUES"],
    )


async def test_audit_chain_verify_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(conn, ["SELECT * FROM public.audit_chain_verify()"])


async def test_audit_chain_anchor_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(
        conn,
        [
            "SELECT * FROM public.audit_chain_anchor("
            "NULL::uuid, NULL::uuid, NULL::varchar, NULL::uuid)"
        ],
    )


async def test_audit_chain_anchor_check_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(conn, ["SELECT * FROM public.audit_chain_anchor_check()"])


async def test_audit_chain_anchor_gap_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(conn, ["SELECT * FROM public.audit_chain_anchor_gap()"])


async def test_audit_chain_anchor_if_due_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(
        conn,
        [
            "SELECT * FROM public.audit_chain_anchor_if_due("
            "NULL::varchar, NULL::int, NULL::bigint, NULL::int)"
        ],
    )


async def test_audit_row_hash_resolves_under_pinned_search_path(conn) -> None:
    """The row hash is a pgcrypto digest; the body must name the schema it lives in."""
    digest = await _pinned_value(
        conn,
        "SELECT public.audit_row_hash(1, gen_random_uuid(), 'insert', NULL, NULL, NULL, "
        "'invoice', NULL, NULL, NULL, now(), repeat('0', 64))",
    )
    assert digest is not None and len(digest) == 64


async def test_pgcrypto_is_in_the_schema_audit_row_hash_names(conn) -> None:
    """The body says public.digest; that is only true where pgcrypto lives in public."""
    schema = await conn.fetchval(
        "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
        "WHERE e.extname = 'pgcrypto'"
    )
    assert schema == "public", (
        "audit_row_hash() calls public.digest(...) and pgcrypto is in "
        f"{schema!r}: qualify the call to the schema the extension actually uses"
    )


async def test_audit_ledger_round_trip_resolves_under_pinned_search_path(conn) -> None:
    """The restore-touches-rows path: write two ledger rows and run every reader.

    This is the shape the drill hits. The INSERT fires audit_chain_append, which
    hashes the row through pgcrypto; the readers then walk the chain and seal an
    anchor. All of it has to resolve with nothing on the path, because that is the
    path a restore, an index build and a repair script all use.
    """
    await _pinned(
        conn,
        [
            "INSERT INTO public.audit_logs (action, entity_type) VALUES ('probe', 'invoice')",
            "INSERT INTO public.audit_logs (action, entity_type) VALUES ('probe', 'invoice')",
            "SELECT * FROM public.audit_chain_verify()",
            "SELECT * FROM public.audit_chain_anchor(NULL::uuid, NULL::uuid, 'probe', NULL::uuid)",
            "SELECT * FROM public.audit_chain_anchor_check()",
            "SELECT * FROM public.audit_chain_anchor_gap()",
            "SELECT * FROM public.audit_chain_anchor_if_due('probe', 0, 100, 0)",
        ],
    )


# --- catalog pipeline guards ---


async def test_catalog_field_provenance_open_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "catalog_field_provenance_open",
        "public.catalog_field_provenance",
        "BEFORE",
        "INSERT",
        ["INSERT INTO pg_temp.probe DEFAULT VALUES"],
    )


async def test_catalog_identity_mirror_guard_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "catalog_identity_mirror_guard",
        "public.medications",
        "BEFORE",
        "UPDATE",
        [
            "INSERT INTO pg_temp.probe (trade_name, requires_prescription, controlled_substance, "
            "is_active, is_deleted, is_medicine, is_cold_chain) "
            "VALUES ('probe', false, false, true, false, true, false)",
            "UPDATE pg_temp.probe SET trade_name = 'changed'",
        ],
    )


async def test_catalog_price_mirror_guard_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "catalog_price_mirror_guard",
        "public.medication_packaging",
        "BEFORE",
        "UPDATE",
        [
            "INSERT INTO pg_temp.probe (selling_price) VALUES (1)",
            "UPDATE pg_temp.probe SET selling_price = 9",
        ],
    )


async def test_catalog_price_mirror_sync_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "catalog_price_mirror_sync",
        "public.catalog_price_versions",
        "AFTER",
        "INSERT",
        ["INSERT INTO pg_temp.probe DEFAULT VALUES"],
    )


async def test_catalog_price_version_open_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "catalog_price_version_open",
        "public.catalog_price_versions",
        "BEFORE",
        "INSERT",
        ["INSERT INTO pg_temp.probe DEFAULT VALUES"],
    )


async def test_catalog_demo_stock_purge_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(conn, ["SELECT public.catalog_demo_stock_purge(gen_random_uuid())"])


async def test_catalog_demo_stock_purge_all_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(conn, ["SELECT public.catalog_demo_stock_purge_all()"])


# --- invoice and return invariants ---


async def test_check_invoice_subtotal_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(conn, ["SELECT public.check_invoice_subtotal(NULL::uuid)"])


async def test_check_return_subtotal_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(conn, ["SELECT public.check_return_subtotal(NULL::uuid)"])


async def test_ledger_subtotal_mismatches_resolves_under_pinned_search_path(conn) -> None:
    await _pinned(conn, ["SELECT * FROM public.ledger_subtotal_mismatches()"])


async def test_forbid_completed_invoice_line_change_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "forbid_completed_invoice_line_change",
        "public.invoice_items",
        "BEFORE",
        "UPDATE OR DELETE",
        [
            "INSERT INTO pg_temp.probe DEFAULT VALUES",
            "UPDATE pg_temp.probe SET quantity = 2",
        ],
    )


async def test_return_branch_guard_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "return_branch_guard",
        "public.returns",
        "BEFORE",
        "INSERT",
        ["INSERT INTO pg_temp.probe DEFAULT VALUES"],
        refusal=CHECK_VIOLATION,
    )


async def test_return_item_scope_guard_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "return_item_scope_guard",
        "public.return_items",
        "BEFORE",
        "INSERT",
        ["INSERT INTO pg_temp.probe DEFAULT VALUES"],
        refusal=CHECK_VIOLATION,
    )


# --- licensing clock and the DDI attestation binding ---


async def test_validate_license_clock_chain_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "validate_license_clock_chain",
        "public.license_clock_events",
        "BEFORE",
        "INSERT",
        ["INSERT INTO pg_temp.probe (seq) VALUES (1)"],
    )


async def test_ref_attestation_validate_resolves_under_pinned_search_path(conn) -> None:
    await _fire(
        conn,
        "ref_attestation_validate",
        "ref.attestation",
        "BEFORE",
        "INSERT",
        ["INSERT INTO pg_temp.probe (reviewer_user_id) VALUES (gen_random_uuid())"],
        refusal=CHECK_VIOLATION,
    )


# --- the helpers that pin their own path instead of qualifying ---


@pytest.mark.parametrize(
    "function",
    [
        "medications_set_name_key",
        "trg_invoices_subtotal",
        "trg_invoice_items_subtotal",
        "trg_returns_subtotal",
        "trg_return_items_subtotal",
        "trg_normalize_shelf",
    ],
)
async def test_trigger_helper_pins_the_path_it_needs(conn, function: str) -> None:
    """These six call a sibling unqualified and resolve because they pin their own path."""
    config = await conn.fetchval(
        "SELECT proconfig FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'public' AND p.proname = $1",
        function,
    )
    assert config is not None and "search_path=public" in " ".join(config)
