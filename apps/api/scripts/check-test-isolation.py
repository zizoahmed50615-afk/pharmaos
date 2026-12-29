#!/usr/bin/env python3
"""Two tests must not share an identifier that one of them commits.

Why: the API gate runs many chunks against ONE database. A test that commits a row
carrying a fixed identifier leaves it behind for whatever runs next, and whether the
next test sees it is decided by a batch boundary - so the same tree goes red or green
depending on where the run started. Chunk 53 of the 2026-12-23 pass was exactly that:
test_customer_branch_scope committed a customer with phone 01000000001 and
test_customers_m5 created a customer with the same phone inside a transaction that
never commits.

The rule this check enforces, stated so it can be argued with:

  a literal whose VALUE the assertion is about stays a literal, in a transaction that
  never commits; a literal whose ROW is committed becomes unique per run.

So a collision is: the same identifier value, reaching the same column, from two tests
where at least one commits. The column is read from the call - the keyword name, or the
dict key - not guessed from the literal's shape. That distinction matters: a GS1 barcode
in a parser test and the same barcode as a batch's gtin are not a collision, and neither
is a price sentinel that happens to be fourteen digits.

Limitations, stated rather than hidden:
  * identifiers passed positionally carry no column name and are not paired;
  * values built by f-string or concatenation are not literals and are not seen;
  * SQL string literals inside text() are not parsed;
  * shared FIXTURE state (a fixture that commits a row two tests both use) is not
    modelled here - only literals in the test body;
  * a dict under metadata=/json=/payload= is a document, not a row, and its keys are not
    columns - test_event_links and test_hardening_m11 both carry "invoice_number": "INV-1"
    in payloads and collide with nothing.
A clean run means "no literal collision this check can see", not "the suite is isolated".
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import sys
from collections import defaultdict

# The columns that carry an identity a database can refuse a second time.
IDENTITY_KEYS = {
    "phone",
    "phone_number",
    "mobile",
    "email",
    "national_id",
    "insurance_number",
    "tax_number",
    "username",
    "idempotency_key",
    "invoice_number",
    "return_number",
    "barcode",
    "gtin",
    "serial",
    "sku",
    "external_id",
    "customer_phone",
}

# Keys that are deliberately NOT identities even though their values look like one.
NOT_IDENTITY = {"purchase_price", "selling_price", "price", "amount", "quantity", "total"}

# A dict under one of these is a DOCUMENT (audit metadata, a request body, an expected payload),
# not a row: its keys are not columns and two tests sharing one collide with nothing.
DOCUMENT_KEYS = {"metadata", "json", "payload", "body", "expected", "want", "headers", "params"}


def _commits(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"commit", "flush_and_commit"}
        ):
            return True
    return False


def _string(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.strip()
    return None


def _inside_a_document(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    current = node
    while current in parents:
        current = parents[current]
        if isinstance(current, ast.keyword) and current.arg in DOCUMENT_KEYS:
            return True
    return False


def _pairs(fn: ast.AST):
    """(column, value) for every identifier literal the call or dict itself names."""
    parents = {child: node for node in ast.walk(fn) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg in IDENTITY_KEYS:
                    value = _string(kw.value)
                    if value:
                        yield kw.arg, value
        elif isinstance(node, ast.Dict):
            if _inside_a_document(node, parents):
                continue
            for key, value in zip(node.keys, node.values, strict=True):
                name = _string(key) if key is not None else None
                if name in IDENTITY_KEYS and name not in NOT_IDENTITY:
                    text = _string(value)
                    if text:
                        yield name, text


def scan(tests: pathlib.Path) -> dict[tuple[str, str], list[tuple[str, str, bool]]]:
    uses: dict[tuple[str, str], list[tuple[str, str, bool]]] = defaultdict(list)
    for path in sorted(tests.rglob("test_*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not fn.name.startswith("test_"):
                continue
            commits = _commits(fn)
            for column, value in _pairs(fn):
                uses[(column, value)].append((str(path), fn.name, commits))
    return uses


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tests", default="tests", type=pathlib.Path)
    args = parser.parse_args()
    uses = scan(args.tests)
    collisions = []
    for (column, value), sites in sorted(uses.items()):
        tests = sorted(set(sites))
        if len({(path, name) for path, name, _ in tests}) < 2:
            continue
        if not any(commits for _, _, commits in tests):
            continue
        collisions.append((column, value, tests))

    print(f"isolation: {len(uses)} identifier literal(s) seen, {len(collisions)} collision(s)")
    for column, value, tests in collisions:
        print(f"\n  {column} = {value!r} is shared by {len(tests)} tests, at least one commits:")
        for path, name, commits in tests:
            print(f"    {'COMMITS' if commits else 'no-commit'}  {path}::{name}")
    if collisions:
        print(
            "\n  A literal whose row is committed has to be unique per run; a literal whose value\n"
            "  the assertion is about stays a literal, in a transaction that never commits."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
