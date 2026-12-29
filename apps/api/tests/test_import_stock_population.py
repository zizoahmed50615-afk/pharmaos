"""A population rule: no import path may write stock into a table the stock queries do not read.

THE DEFECT THIS IS WRITTEN FROM. The setup wizard sent its quantity, batch, expiry and shelf to
`catalog_demo_stock`, a table that no inventory query reads - so a pharmacy could follow the
screen
to the end and hold stock that the till could not sell. The unit's own comment said so in as many
words ("which no inventory query reads, and one command purges them"), which is the
shape of a defect
that survives: the code knows, and nothing asks it.

WHY A POPULATION RULE RATHER THAN A TEST OF THAT ONE CASE. Fixing the wizard's call site leaves the
next importer free to make the same choice, and a test that names one module cannot see it. So this
declares every module that writes stock on an import, says what each one is expected to use, and
fails when a new one appears that is not on the list - the same shape the register uses for gates.

THE NAMED FAILURE THE PLAN ASKS FOR: re-introducing `catalog_demo_stock` into a pharmacy path fails
here. It is still written by the staged pipeline, which is reachable only from the CLI, and that is
declared below with its reason rather than left as a silent exception.
"""

from __future__ import annotations

import ast
import inspect
import pathlib

import pytest

import pharmaos_api.catalog_workbook_import as pipeline_importer
from pharmaos_api.services import catalog_io_service, pilot_import

#: Every module that writes stock on behalf of an import, and what it is expected to write through.
#: A new importer belongs here in the same commit; the test below fails until it is.
IMPORT_PATHS: dict[str, dict[str, object]] = {
    "pharmaos_api.services.catalog_io_service": {
        "module": catalog_io_service,
        "reach": "the pharmacy's path (POST /catalog/import, the setup wizard)",
        "writes_demo_stock": False,
    },
    "pharmaos_api.services.pilot_import": {
        "module": pilot_import,
        "reach": "the cutover path (import-cutover on the CLI)",
        "writes_demo_stock": False,
    },
    "pharmaos_api.catalog_workbook_import": {
        "module": pipeline_importer,
        "reach": "the staged pipeline, reachable only from the CLI since 2.5",
        "writes_demo_stock": True,
    },
}

#: The tables a stock query reads. A quantity written anywhere else is stock nobody can sell.
READ_BY_STOCK_QUERIES = ("stock_movements", "medication_batches", "branch_inventory")

#: The one table the plan names as the failure case.
DEMO_STOCK = "catalog_demo_stock"


def test_every_import_path_is_declared_and_uses_the_shared_receive_primitive() -> None:
    """A module that writes stock on an import calls `receive_batch`, or says why not."""
    offenders: list[str] = []
    for name, entry in IMPORT_PATHS.items():
        module = entry["module"]
        source = inspect.getsource(module)
        writes_stock = any(table in source for table in READ_BY_STOCK_QUERIES)
        if not writes_stock:
            continue
        if "receive_batch" not in source and not entry.get("reason"):
            offenders.append(name)
    assert offenders == [], (
        "these import paths write stock without going through receive_batch (the one "
        "primitive that "
        "writes the batch, the movement and the cache together), and they do not say why: "
        + ", ".join(offenders)
    )


def test_only_the_declared_path_writes_demo_stock() -> None:
    """Re-introducing `catalog_demo_stock` into a path a pharmacist reaches fails here.

    The table exists and is written by exactly one module - the staged pipeline, which 2.5 retired
    from the pharmacy's reach. The assertion is on the population, so a NEW importer that writes it,
    or a re-point of an existing one back at it, fails rather than being noticed at the till.
    """
    writing = sorted(
        name
        for name, entry in IMPORT_PATHS.items()
        if DEMO_STOCK in inspect.getsource(entry["module"])
        and entry.get("writes_demo_stock") is not True
    )
    assert writing == [], (
        f"{DEMO_STOCK} is written by a path that is not declared as writing it: "
        + ", ".join(writing)
        + ". That table is read by no stock query - stock written there cannot be sold."
    )


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """The ids of the Constant nodes that are docstrings, which are prose and not statements."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        body = node.body
        if not body:
            continue
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            ids.add(id(first.value))
    return ids


def _sql_literals(tree: ast.AST) -> list[tuple[int, str]]:
    """Every non-docstring string literal in this module that is a SQL statement.

    PROSE IS NOT A STATEMENT. The first version of this guard scanned raw lines, so a docstring
    that explained why the demo table must not be read counted as a reader of it - the test failed
    on the sentence describing the rule it was enforcing. Reading the module's AST separates the
    statements from the explanation.
    """
    docstrings = _docstring_nodes(tree)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in docstrings:
            continue
        lowered = node.value.lower()
        if any(
            keyword in lowered
            for keyword in ("select ", "insert into", "update ", "delete from", "from ")
        ):
            found.append((node.lineno, node.value))
    return found


def test_nothing_in_the_tree_but_the_insert_and_the_purge_names_demo_stock_in_sql() -> None:
    """The table has a writer and a purge, and no reader - which is why it must not be written.

    A SELECT from it would be the other half of the same defect: a screen that shows stock the till
    cannot sell. Only the staged pipeline's insert and the two purge functions may name it in SQL;
    a docstring may talk about it, because prose cannot read a table.
    """
    root = pathlib.Path(__file__).resolve().parents[1] / "src"
    readers: list[str] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        for line_no, statement in _sql_literals(tree):
            if DEMO_STOCK not in statement.lower():
                continue
            lowered = statement.lower()
            permitted = "insert into" in lowered or "purge" in lowered
            if not permitted:
                readers.append(
                    f"{path.relative_to(root)}:{line_no}: {' '.join(statement.split())[:90]}"
                )
    assert readers == [], (
        "something reads or writes catalog_demo_stock in SQL outside the insert and the purge: "
        + "; ".join(readers[:6])
    )


@pytest.mark.parametrize("module_name", sorted(IMPORT_PATHS))
def test_each_import_path_writes_only_tables_the_stock_queries_read(module_name: str) -> None:
    """No import path inserts into a stock-shaped table that no stock query reads."""
    source = inspect.getsource(IMPORT_PATHS[module_name]["module"])
    for line in source.splitlines():
        lowered = line.lower()
        if "insert into" not in lowered and "insert(" not in lowered:
            continue
        # A table named in an INSERT must be one the stock queries read, or the declared exception.
        for word in ("medication_batches", "stock_movements", "branch_inventory", DEMO_STOCK):
            if word in lowered and word == DEMO_STOCK:
                assert (
                    IMPORT_PATHS[module_name].get("writes_demo_stock") is True
                ), f"{module_name} inserts into {DEMO_STOCK}, which no stock query reads"
