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
import hashlib
import json
import pathlib
import re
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


#: The three shapes that cost three API-gate cycles on 31 Dec 2026, in one file. Each is a test
#: touching state it does not own, and each was invisible to the identifier scan above because it is
#: not about a literal - it is about a statement's reach.
#:
#:   1. a schema change with no teardown - `ALTER TABLE ... ADD COLUMN` in a fixture that does not
#:      yield, so the columns are still there for the next suite in the chunk;
#:   2. a DELETE or UPDATE whose WHERE clause describes rows rather than ids this test seeded;
#:   3. a COUNT over a whole shared table, which answers a question about somebody else's rows.
#:
#: THE RULE IS THE ONE THE OWNER SET: anything that recurs gets a guard rather than another careful
#: review. Findings that exist today are recorded in a baseline that may only fall, so this
#: check can land without a mass rewrite and still refuse the fourth version of the mistake.
REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
SHARED_STATE_BASELINE = REPO_ROOT / ("tools/design-rules/test-shared-state.baseline.json")

_DDL = re.compile(r"\bALTER\s+TABLE\s+(\w+)\s+(ADD\s+COLUMN|DROP\s+COLUMN|ALTER\s+COLUMN)", re.I)
_DELETE = re.compile(r"^\s*DELETE\s+FROM\s+(\w+)", re.I)
_UPDATE = re.compile(r"^\s*UPDATE\s+(\w+)", re.I)
_COUNT = re.compile(r"^\s*SELECT\s+COUNT\s*\(\s*\*\s*\)\s+FROM\s+(\w+)", re.I)
#: A WHERE that is scoped to bound values: `:id`, `= ANY(:ids)`, `IN (:a, :b)`. A WHERE made of
#: literals or of a predicate over a column is a WHERE about a row, not about this test's rows.
_SCOPED = re.compile(r"(=\s*ANY\s*\(\s*:\w+|=\s*:\w+|IN\s*\(\s*:\w+)", re.I)


def _repo_relative(path: str) -> str:
    """The path as the repository sees it, not as this invocation spelled it.

    The same file arrives as `apps/api/tests/x.py` when CI runs
    `--tests apps/api/tests` from the repository root and as `tests/x.py` when a developer runs
    `--tests tests` from `apps/api`. A key built from the argument makes those two runs disagree
    about every entry: measured 31 Dec 2026 on bb78e5b, the CI sweep read all 153 baseline entries
    as gone and the same 153 statements as new, and exited 1. Keys are therefore stored relative to
    the repository root, so how the checker is invoked cannot change what it recognises.
    """
    candidate = pathlib.Path(path)
    if not candidate.is_absolute():
        candidate = pathlib.Path.cwd() / candidate
    try:
        return candidate.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path


def _key(path: str, fn: str, shape: str, statement: str) -> str:
    """One entry per statement, not per function: two DELETEs in one test are two findings."""
    digest = hashlib.sha256(" ".join(statement.split()).encode("utf-8")).hexdigest()[:12]
    return f"{_repo_relative(path)}::{fn}::{shape}::{digest}"


def _yields(fn: ast.AST) -> bool:
    return any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in ast.walk(fn))


def scan_shared_state(tests: pathlib.Path) -> tuple[list[tuple[str, str, str, str]], int]:
    """(findings, files read). A finding is (path, function, shape, statement)."""
    findings: list[tuple[str, str, str, str]] = []
    files = 0
    for path in sorted(tests.rglob("test_*.py")):
        files += 1
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            # the identifier scan above reports unparsable files; this one does not double it
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            is_test = fn.name.startswith("test_")
            yields = _yields(fn)
            for node in ast.walk(fn):
                statement = _string(node)
                if not statement:
                    continue
                if _DDL.search(statement):
                    # A fixture that yields can undo its own DDL; a test function cannot, and
                    # neither can a fixture that ends where it returns.
                    if is_test or not yields:
                        findings.append(
                            (str(path), fn.name, "schema-change-without-teardown", statement)
                        )
                    continue
                for pattern, shape in (
                    (_DELETE, "delete-not-scoped-to-ids"),
                    (_UPDATE, "update-not-scoped-to-ids"),
                ):
                    if pattern.match(statement) and not _SCOPED.search(statement):
                        findings.append((str(path), fn.name, shape, statement))
                        break
                else:
                    if _COUNT.match(statement) and " WHERE " not in statement.upper():
                        findings.append((str(path), fn.name, "count-over-a-whole-table", statement))
    return findings, files


def scan(
    tests: pathlib.Path,
) -> tuple[dict[tuple[str, str], list[tuple[str, str, bool]]], int, list[str]]:
    """(the literals seen, how many test files were read, the files that could not be read).

    The counts come back with the literals because a scan that read nothing is not a scan that
    found nothing: see the guard in main().
    """
    uses: dict[tuple[str, str], list[tuple[str, str, bool]]] = defaultdict(list)
    files = 0
    unparsed: list[str] = []
    for path in sorted(tests.rglob("test_*.py")):
        files += 1
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            # A FILE THIS PARSER CANNOT READ IS NOT A FILE WITH NO COLLISIONS. Skipping it silently
            # was the same class as the population defect: the check reported "0 collision(s)" about
            # a suite it had partly not read.
            unparsed.append(f"{path}: cannot parse: {exc}")
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not fn.name.startswith("test_"):
                continue
            commits = _commits(fn)
            for column, value in _pairs(fn):
                uses[(column, value)].append((str(path), fn.name, commits))
    return uses, files, unparsed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tests", default="tests", type=pathlib.Path)
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help=(
            "record today's shared-state findings as the baseline. Run once, deliberately, with "
            "the reason in the commit: the baseline may only fall, so writing it again to hide a "
            "new finding is the defect this exists to refuse."
        ),
    )
    args = parser.parse_args()
    # A DIRECTORY THAT IS NOT THERE IS NOT A CLEAN DIRECTORY. Run from the repository root with its
    # default `--tests tests`, this check walked nothing, printed "0 identifier literal(s) seen, 0
    # collision(s)" and exited 0 - a green verdict about a suite it never opened. Measured
    # 30 Dec 2026 on 121be66e. Exit 2 is this repository's "could not measure" code, and it is not
    # a pass.
    if not args.tests.is_dir():
        # THE PATH AS IT WAS GIVEN AND THE PATH IT RESOLVED TO, because "tests is not a directory"
        # says nothing about which directory was asked for. Exit 2 is this repository's "could not
        # measure" code, and it is a red, not a pass - measured 31 Dec 2026 from the repository
        # root, from /tmp and against a path that does not exist: 2 in each case.
        print(
            f"isolation: nothing measured - {args.tests} "
            f"(resolved {args.tests.resolve()}) is not a directory"
        )
        return 2
    uses, files, unparsed = scan(args.tests)
    for line in unparsed:
        print(line)
    if unparsed:
        print(f"isolation: cannot tell - {len(unparsed)} test file(s) did not parse")
        return 2
    if files == 0:
        print(f"isolation: nothing measured - no test_*.py under {args.tests}")
        return 2
    if not uses:
        # ZERO IDENTIFIERS ACROSS A REAL SUITE MEANS THE PARSER SAW NOTHING, not that the suite is
        # isolated. The columns this check pairs are the ones a database can refuse a second
        # time, and an API suite that creates no customer, invoice, barcode or phone is not the
        # suite this is.
        print(
            f"isolation: nothing measured - {files} test file(s) read and no identifier "
            "literal seen; "
            "the scan cannot tell an isolated suite from a parser that matched nothing"
        )
        return 2
    collisions = []
    for (column, value), sites in sorted(uses.items()):
        tests = sorted(set(sites))
        if len({(path, name) for path, name, _ in tests}) < 2:
            continue
        if not any(commits for _, _, commits in tests):
            continue
        collisions.append((column, value, tests))

    print(
        f"isolation: {len(uses)} identifier literal(s) seen in {files} test file(s), "
        f"{len(collisions)} collision(s)"
    )
    for column, value, tests in collisions:
        print(f"\n  {column} = {value!r} is shared by {len(tests)} tests, at least one commits:")
        for path, name, commits in tests:
            print(f"    {'COMMITS' if commits else 'no-commit'}  {path}::{name}")
    if collisions:
        print(
            "   A literal whose row is committed has to be unique per run; a literal whose value   "
            "the assertion is about stays a literal, in a transaction that never commits."
        )
        return 1

    findings, files_scanned = scan_shared_state(args.tests)
    if files_scanned == 0:
        # The identifier pass read files and this one read none: the two passes disagree about what
        # the suite is, and a shared-state verdict over nothing is the shape this file exists to
        # refuse. Measured on 563 files in this tree on 31 Dec 2026, so zero is never the truth
        # here.
        print(
            "isolation: nothing measured - the shared-state pass read no test file under "
            f"{args.tests}"
        )
        return 2
    if args.write_baseline:
        recorded = {
            _key(path, fn, shape, statement): statement for path, fn, shape, statement in findings
        }
        SHARED_STATE_BASELINE.parent.mkdir(parents=True, exist_ok=True)
        SHARED_STATE_BASELINE.write_text(
            json.dumps(
                {
                    "note": (
                        "The test statements that touch shared state today, recorded on 31 Dec 2026"
                        " so the guard could land without a mass rewrite. Each entry is a statement"
                        " a test makes about rows it does not own: a schema change with no "
                        "teardown, a DELETE or UPDATE whose WHERE describes rows rather than ids, "
                        "or a COUNT over a whole table. THIS FILE MAY ONLY SHRINK. Fix an entry and"
                        " remove it; never add one."
                    ),
                    "findings": dict(sorted(recorded.items())),
                },
                indent=1,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"shared state: baseline written with {len(recorded)} finding(s)")
        return 0

    baseline: dict[str, str] = {}
    if SHARED_STATE_BASELINE.exists():
        baseline = json.loads(SHARED_STATE_BASELINE.read_text(encoding="utf-8")).get("findings", {})
    new = [f for f in findings if _key(f[0], f[1], f[2], f[3]) not in baseline]
    live = {_key(p_, f_, s_, st) for p_, f_, s_, st in findings}
    fixed = [key for key in baseline if key not in live]
    # COUNTED BY ENTRY, NOT BY AST NODE: the same statement written twice in one function is one
    # finding, and a summary that said 167 over a baseline of 153 would read as fourteen losses.
    distinct = len({_key(p_, f_, s_, st) for p_, f_, s_, st in findings})
    print(
        f"shared state: {distinct} statement(s) touching shared state in {files_scanned} test "
        f"file(s); {len(new)} not in the baseline, {len(fixed)} baseline entry(s) now gone"
    )
    for path, fn, shape, statement in new:
        print(f"\n  {shape}: {path}::{fn}")
        print(f"    {statement.splitlines()[0][:160]}")
    if fixed:
        print(
            "\n  these baseline entries no longer appear - remove them so the baseline keeps "
            "falling:"
        )
        for key in fixed:
            print(f"    {key}")
    if new:
        print(
            "\n"
            "  A test may not touch rows it does not own: give the DDL a yielding fixture that "
            "drops\n"
            "  what it added, scope the DELETE or UPDATE to ids the test seeded, and count inside"
            " that\n"
            "  scope. A shared database makes every one of these somebody else's failure "
            "tomorrow."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
