"""A boot migration that hit its deadline must say so through readiness.

Without this, a device whose migration ran out of time is reported exactly like
a device nobody has upgraded yet: `unavailable`, `schema_mismatch`. The installer
then has no way to tell a slow migration from a pending one, and the deadline
lives only in a log line nobody at the till reads.

Two halves, because they fail differently. The first runs the real gate and the
real readiness check. The second reads the boot handler's own source, because the
handler is what decides whether the deadline reaches the gate at all, and a
handler that records every migration failure would drown the deadline in
malformed-migration reports.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from pharmaos_api.migrations_runner import MigrationTimeoutError
from pharmaos_api.services import upgrade_gate
from pharmaos_api.services.readiness import check_readiness

MAIN_PY = Path(__file__).resolve().parents[1] / "src" / "pharmaos_api" / "main.py"

VERSION = "20261212009900_add_sales_day_index"
DEADLINE_SECONDS = 30
STATEMENT_HEAD = "CREATE INDEX CONCURRENTLY idx_sales_day ON sales (day)"


@pytest.fixture(autouse=True)
def _no_block_leaks() -> object:
    upgrade_gate.clear_block()
    yield
    upgrade_gate.clear_block()


def _record_boot_error_calls(node: ast.AST) -> list[ast.Call]:
    return [
        call
        for call in ast.walk(node)
        if isinstance(call, ast.Call) and ast.unparse(call.func).endswith("record_boot_error")
    ]


def _timeout_error() -> MigrationTimeoutError:
    return MigrationTimeoutError(
        f"migration {VERSION} ran longer than the statement deadline "
        f"({DEADLINE_SECONDS}s, statement_timeout) and rolled back; "
        f"statement: {STATEMENT_HEAD}",
        version=VERSION,
        kind="statement",
        deadline_seconds=DEADLINE_SECONDS,
        statement_head=STATEMENT_HEAD,
    )


async def test_readiness_names_the_deadline_instead_of_a_schema_mismatch() -> None:
    """A deadline block outranks the version comparison, so the reason is the
    deadline and the detail carries the three things a support call needs."""

    upgrade_gate.record_boot_error(_timeout_error())

    report = await check_readiness()

    assert report["status"] == "unavailable"
    assert report["reason"] == upgrade_gate.BOOT_MIGRATION_ERROR
    detail = str(report["detail"])
    assert VERSION in detail, "the version the device stopped at"
    assert (
        f"{DEADLINE_SECONDS}s" in detail and "statement_timeout" in detail
    ), "which deadline fired"
    assert STATEMENT_HEAD in detail, "the first line of the statement"


def test_the_boot_handler_records_a_deadline_and_nothing_else() -> None:
    """The handler calls the gate for a deadline only.

    A malformed migration and a slow one are different conversations with a
    customer, so the record is guarded by the exception type rather than applied
    to every MigrationError.
    """

    tree = ast.parse(MAIN_PY.read_text(encoding="utf-8"))
    boot = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_run_boot_migrations"
    )
    handlers = [
        handler for node in ast.walk(boot) if isinstance(node, ast.Try) for handler in node.handlers
    ]
    migration_handler = next(
        handler
        for handler in handlers
        if handler.type is not None and "MigrationError" in ast.unparse(handler.type)
    )

    guards = [
        node
        for node in ast.walk(migration_handler)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Call)
        and ast.unparse(node.test).startswith("isinstance(")
        and "MigrationTimeoutError" in ast.unparse(node.test)
    ]
    assert guards, "the handler does not check the exception type before recording"

    recorded_inside_guard = [
        call
        for guard in guards
        for call in _record_boot_error_calls(ast.Module(body=guard.body, type_ignores=[]))
    ]
    assert recorded_inside_guard, "the deadline is not recorded for readiness"

    everywhere = _record_boot_error_calls(migration_handler)
    assert len(everywhere) == len(recorded_inside_guard), (
        "record_boot_error is also called outside the deadline guard, which would "
        "report a malformed migration as a deadline"
    )
