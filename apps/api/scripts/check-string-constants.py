#!/usr/bin/env python3
"""Fail when a change alters a string constant's value instead of its layout.

Why this exists: a formatting pass is allowed to reflow comments, rewrap docstrings
and wrap code. It is not allowed to touch a string's content - a SQL literal, a
message, a template. On 2027-01-01 a reflow did: it wrapped lines that were inside
a SQL literal in inventory_service.py, the wrapped continuation lost its `--`
comment prefix, and the query went to Postgres with a bare `to` line in it. Every
gate on main was green on that commit. ruff parses, mypy types, the tests that
happened to run did not execute that query, and nothing compares what a string
SAYS to what it said before.

That is the gap this closes, and it is not detectable any other way: the code still
parses, the file is still formatted, and the string is still a string.

WHAT IT COMPARES, against a base ref:
  - every string constant that is not a docstring: the VALUE must be identical.
    Value, not words, so a split that loses a space or a `--` prefix is a failure.
  - every docstring: the WORD SEQUENCE must be identical, because rewrapping a
    docstring is allowed and reordering or dropping a word is not.

Deliberate changes (a quoted annotation becoming a real name, a message that was
genuinely reworded) go in ACCEPTED with the reason, keyed by file and by a hash of
the base value - so the entry dies when the string it excused does.

Usage: check-string-constants.py [--base REF] [--self-test]
Exit 0 clean, 1 on a changed string, 78 when it cannot measure (no git, no base).
78 is this repository's abstention code - the same one check:api-types uses when mypy is
absent - so a caller that treats an abstention as a pass is the defect the register counts.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

# (file, sha256 of the base value's first 12 hex) -> why the change is deliberate.
ACCEPTED: dict[tuple[str, str], str] = {
    # THE BACKUP RECORD SAYS SOMETHING WORSE THAN THE TRUTH (2 Jan 2027, three instances, found
    # by V4-1-BKP-016). Both docstrings described a contract that was wrong: the model said
    # `secondary_verified` was false when there is no second destination while the service sends
    # None, which serialised as a 500 over a backup that had succeeded; and the failure recorder
    # did not say it could name the primary a job had already written. Each entry dies with the
    # base words it excused.
    (
        "apps/api/src/pharmaos_api/routers/backup.py",
        "015157cd0a62",
    ): "the model now states null = no second destination, false = configured and did not verify",
    (
        "apps/api/src/pharmaos_api/services/backup_service.py",
        "fbda74b3bad2",
    ): "the failure recorder now says it names the primary the job already wrote",
    # THE SWEEP'S OWN DOCSTRING, REWORDED BECAUSE THE ENDPOINT'S ANSWER CHANGED (2 Jan
    # 2027). The route used to run the sweep inside the request and return the swept count;
    # it now starts a run and answers with its id, because the sweep commits per chunk and a
    # request owns one transaction - the two cannot both be true, and db.py's own guard
    # refuses the attempt. A docstring that still described the old answer would be the one
    # string in this file that lied about the endpoint.
    (
        "apps/api/src/pharmaos_api/routers/inventory.py",
        "f80668231cfd",
    ): "the expiry-sweep docstring now describes the run id it returns instead of the swept count",
    # UP037: a quoted annotation becomes the real name. Same type, no value at runtime.
    ("apps/api/scripts/gate_last_green.py", "92ef8f992c2c"): "quoted annotation unquoted",
    (
        "apps/api/src/pharmaos_api/services/compliance/eta_http_adapter.py",
        "f7277f100462",
    ): "quoted annotation unquoted",
    (
        "apps/api/src/pharmaos_api/services/compliance/eta_http_adapter.py",
        "12ea9cb52109",
    ): "quoted annotation unquoted",
    # UP031: the %s template became an f-string. The text it produces is identical; the
    # test that reads the row back is what proves it.
    (
        "apps/api/tests/test_audit_log_http.py",
        "bfd6dcfb3088",
    ): "percent template became an f-string",
    # The batch-code query's own comment, rewrapped because its base lines were over 100
    # columns and a noqa cannot live inside a SQL string. The query's tokens are unchanged.
    (
        "apps/api/src/pharmaos_api/services/inventory_service.py",
        "2a1fc81ff5b5",
    ): "a SQL comment inside the query rewrapped, tokens unchanged",
    # RISK ROW 4: test_the_iam_sections_are_declared_absent_rather_than_faked was deleted, and
    # these eight literals went with it. The test skipped itself whenever data["iam"] was
    # non-empty, which it has been since the repository's first commit aa34d5e, so the condition
    # it guarded cannot occur in this tree. A deletion is a deliberate change like any other, and
    # it is declared here for the same reason: the entry dies with the base value it excuses, so
    # it cannot outlive its own justification.
    (
        "apps/api/tests/test_staff_summary.py",
        "a4279eae47aa",
    ): 'deleted IAM-absence test: data["iam"] is never empty since aa34d5e',
    (
        "apps/api/tests/test_staff_summary.py",
        "8a5edab28263",
    ): 'deleted IAM-absence test: data["iam"] is never empty since aa34d5e',
    (
        "apps/api/tests/test_staff_summary.py",
        "3a6eb0790f39",
    ): 'deleted IAM-absence test: data["iam"] is never empty since aa34d5e',
    (
        "apps/api/tests/test_staff_summary.py",
        "d457e3a99392",
    ): 'deleted IAM-absence test: data["iam"] is never empty since aa34d5e',
    (
        "apps/api/tests/test_staff_summary.py",
        "4fe3cdd404ea",
    ): 'deleted IAM-absence test: data["iam"] is never empty since aa34d5e',
    (
        "apps/api/tests/test_staff_summary.py",
        "288965a1f2c8",
    ): 'deleted IAM-absence test: data["iam"] is never empty since aa34d5e',
    (
        "apps/api/tests/test_staff_summary.py",
        "f16cbc5c74f9",
    ): 'deleted IAM-absence test: data["iam"] is never empty since aa34d5e',
    (
        "apps/api/tests/test_staff_summary.py",
        "1d0eb64726b1",
    ): 'deleted IAM-absence test: data["iam"] is never empty since aa34d5e',
    # ... and the deleted test's own docstring. Until now a docstring had NO route: the loop below
    # refused a dropped word sequence unconditionally, so no test could ever be deleted. The entry
    # is the same shape as the string ones - file, hash of the base words, reason - so it dies when
    # that docstring stops being the base. ONE DELETION, ONE DECLARATION: a second test that wants
    # this route is a conversation, not a precedent.
    (
        "apps/api/tests/test_staff_summary.py",
        "e6b9ab6fe3da",
    ): "docstring of the deleted IAM-absence test: same condition, same date",
    # THE FIX LANDED AND THE MARKER WENT WITH IT. This sweep's second product defect - the
    # owner's backup button answering 500 - is closed by BackupCreatedData.secondary_verified
    # being `bool | None`, and a strict xfail that outlives its defect fails the suite. The api
    # gate said so in its own words on run 53320278179: "SWITCHED-OFF
    # tests/test_scenario_role_route_sweep.py::test_the_owner_can_create_a_backup_without_a_500:
    # passed with the marker ignored". The marker's own reason asked to be removed when that
    # happened, so its reason string and the module docstring that described it as open both go.
    (
        "apps/api/tests/test_scenario_role_route_sweep.py",
        "b7d659070aab",
    ): (
        "the removed strict-xfail reason: its own instruction was to remove the marker when "
        "the field got a default, and the field got one in this PR"
    ),
    (
        "apps/api/tests/test_scenario_role_route_sweep.py",
        "0192159068ef",
    ): (
        "the module docstring that called defect 2 open: it is closed by the same change, and "
        "a docstring that says a fixed defect is open is the defect"
    ),
}


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def _split(source: str) -> tuple[dict[str, int], dict[str, int]]:
    """Non-docstring string values (with counts) and docstring word sequences."""
    tree = ast.parse(source)
    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body:
            first = body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                doc_ids.add(id(first.value))
    plain: dict[str, int] = {}
    docs: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in doc_ids:
                key = " ".join(node.value.split())
                docs[key] = docs.get(key, 0) + 1
            else:
                plain[node.value] = plain.get(node.value, 0) + 1
    return plain, docs


def _compare(base_source: str, head_source: str, path: str) -> list[str]:
    base_plain, base_docs = _split(base_source)
    head_plain, head_docs = _split(head_source)
    problems: list[str] = []
    for value, count in base_plain.items():
        if head_plain.get(value, 0) < count:
            if (path, _hash(value)) in ACCEPTED:
                continue
            first = value.strip().splitlines()[0][:100] if value.strip() else "<blank>"
            problems.append(f"{path}: a string changed value: {first!r}")
    for text, count in base_docs.items():
        if head_docs.get(text, 0) < count:
            # THE DECLARATION NAMES THE BASE WORDS, so it excuses a change to those words and
            # reaches no further: any other docstring still fails. Same bound as the string
            # entries above, where a declared base value is the whole scope of the declaration.
            if (path, _hash(text)) in ACCEPTED:
                continue
            problems.append(f"{path}: a docstring's words changed: {text[:90]!r}")
    return problems


def _git(*args: str) -> str:
    result = subprocess.run(  # noqa: S603 - fixed tool name, internal constant arguments
        ["git", *args],  # noqa: S607 - the fixed tool name "git" comes from PATH on purpose
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(
            f"check-string-constants: NOT RUN - git {' '.join(args)} failed: "
            f"{result.stderr.strip()}",
            file=sys.stderr,
        )
        raise SystemExit(78)
    return result.stdout


def _git_quiet(*args: str) -> str | None:
    """The same call as _git, for a PROBE: a probe that fails is a base that does not apply, not a
    guard that could not run, so it must not print the abstention sentence."""
    result = subprocess.run(  # noqa: S603 - fixed tool name, internal constant arguments
        ["git", *args],  # noqa: S607 - the fixed tool name "git" comes from PATH on purpose
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    return result.stdout if result.returncode == 0 else None


def _candidate_shas() -> list[str]:
    """Every ref that could name the base: the branch names, the last fetch's tip, and - when the
    checkout is a merge - its first parent."""
    shas: list[str] = []
    for name in ("origin/main", "main", "FETCH_HEAD"):
        try:
            shas.append(_git("rev-parse", "--verify", name).strip())
        except SystemExit:
            continue
    # A pull_request run checks out GitHub's merge ref, and THAT commit's first parent is the base
    # branch tip as GitHub had it. In a clone whose origin/main was left behind, that parent is the
    # freshest base available - and a base older than the merge point is not a smaller comparison,
    # it is a wrong one: it counts the base branch's own history as this branch's changes.
    parents = _git("rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
    if len(parents) >= 2:
        shas.append(parents[0])
    return shas


def _event_base_sha() -> str | None:
    """The base commit GitHub recorded for this pull request, when the runner exposes it.

    A PR run gets GITHUB_EVENT_PATH pointing at the event payload, and pull_request.base.sha is the
    commit this PR targets. It is the one base that cannot be stale in the clone, because it does
    not come from the clone.
    """
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return None
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    base = (payload.get("pull_request") or {}).get("base") or {}
    sha = base.get("sha")
    return sha if isinstance(sha, str) and sha.strip() else None


def _event_push_base() -> str | None:
    """The commit a push REPLACED, from the payload GitHub sends with it.

    A push to main has no pull_request.base.sha, and the clone's refs are not a substitute for one.
    On ci run 53235724636 (the push of 6045770 to main) this guard took the newest candidate ref by
    commit date and merge-based it, which landed on 9fba6da - 916 commits behind main - and then
    reported three days of main's own history as the pushed commit's changes: 233 strings. The
    payload's `before` is main's previous tip, it travels with the event, and it cannot be stale in
    the clone. A push that creates a branch sends all zeroes, which is not a base.
    """
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return None
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if payload.get("pull_request"):
        return None
    before = payload.get("before")
    if isinstance(before, str) and before.strip() and before.strip("0"):
        return before.strip()
    return None


def _base_ref(explicit: str | None) -> str:
    if explicit:
        return explicit
    # A PUSH HAS ITS OWN BASE, AND IT IS NOT THE PULL REQUEST ONE. Checked before the candidate
    # refs, because those are exactly what resolved wrongly on a push: newest-by-date can pick a ref
    # that is not an ancestor of HEAD, and merge-base then answers with an ancestor far behind it.
    push_sha = _event_push_base()
    if push_sha:
        merged = _git_quiet("merge-base", "HEAD", push_sha)
        if merged:
            return merged.strip()
    event_sha = _event_base_sha()
    if event_sha:
        merged = _git_quiet("merge-base", "HEAD", event_sha)
        if merged:
            return merged.strip()
    # A LOCAL origin/main IS NOT CURRENT, and this repository's pushes go by URL, so the ref is
    # only as fresh as the last fetch. Same rule as tools/preflight/check-touched.sh: try a quiet
    # fetch first and carry on if it fails (no network, no remote).
    #
    # BOTH SNAPSHOTS COUNT. A fetch can make a ref OLDER here - this clone's origin is a local
    # path, and fetching from it reset FETCH_HEAD to a commit behind the one already on disk. So the
    # candidates are collected before and after the fetch and the newest wins, rather than trusting
    # that a fetch only ever moves a ref forward.
    before = _candidate_shas()
    subprocess.run(  # noqa: S603 - fixed tool name, internal constant arguments
        [  # noqa: S607 - git from PATH on purpose
            "git",
            "fetch",
            "--no-tags",
            "--quiet",
            "origin",
            "+refs/heads/main:refs/remotes/origin/main",
        ],
        cwd=REPO,
        capture_output=True,
        check=False,
    )
    after = _candidate_shas()
    newest: tuple[str, int] | None = None
    for sha in dict.fromkeys(before + after):
        stamp = int(_git("show", "-s", "--format=%ct", sha).strip() or 0)
        if newest is None or stamp > newest[1]:
            newest = (sha, stamp)
    if newest is not None:
        try:
            return _git("merge-base", "HEAD", newest[0]).strip()
        except SystemExit:
            pass
    try:
        return _git("rev-parse", "HEAD^").strip()
    except SystemExit:
        print(
            "check-string-constants: NOT RUN - no base ref (no origin/main, no main, no parent); "
            "pass --base",
            file=sys.stderr,
        )
        raise SystemExit(78) from None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return _self_test()
    base = _base_ref(args.base)
    files = [
        path
        for path in _git("diff", "--name-only", base, "--", "*.py").split()
        if (REPO / path).exists()
    ]
    problems: list[str] = []
    for path in files:
        before = _git("show", f"{base}:{path}") if _tracked_at(base, path) else ""
        if not before:
            continue
        try:
            problems.extend(_compare(before, (REPO / path).read_text(encoding="utf-8"), path))
        except SyntaxError as exc:
            problems.append(f"{path}: cannot be parsed, so it cannot be cleared: {exc}")
    if problems:
        print(f"FAIL: {len(problems)} string(s) changed value against {base[:12]}")
        for line in problems:
            print(f"  {line}")
        return 1
    print(f"OK: {len(files)} changed python file(s) against {base[:12]}, no string changed value")
    return 0


def _tracked_at(base: str, path: str) -> bool:
    result = subprocess.run(  # noqa: S603 - fixed tool name, one internal constant argument
        ["git", "cat-file", "-e", f"{base}:{path}"],  # noqa: S607 - git from PATH on purpose
        cwd=REPO,
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


def _self_test() -> int:
    """Both directions: a reflowed docstring passes, a reflowed SQL string fails."""
    base = '''"""Summary.

A long sentence that a formatter may rewrap without changing a word of it.
"""
SQL = """
    SELECT a, b
    -- a comment line inside the query
    FROM t
"""
'''
    reflowed_doc = '''"""Summary.

A long sentence that a formatter may rewrap without changing a
word of it.
"""
SQL = """
    SELECT a, b
    -- a comment line inside the query
    FROM t
"""
'''
    broken_sql = '''"""Summary.

A long sentence that a formatter may rewrap without changing a word of it.
"""
SQL = """
    SELECT a, b
    -- a comment line inside the query
    FROM
    t
"""
'''
    with_doc = '''def f() -> int:
    """A docstring whose words are about to vanish."""
    return 1
'''
    without_doc = """def f() -> int:
    return 1
"""
    two_docs = '''def f() -> int:
    """A docstring whose words are about to vanish."""
    return 1


def g() -> int:
    """A different docstring, undeclared."""
    return 2
'''
    one_doc_gone = '''def f() -> int:
    """A docstring whose words are about to vanish."""
    return 1


def g() -> int:
    return 2
'''
    arms = [
        ("a reflowed docstring is not a change", not _compare(base, reflowed_doc, "x.py")),
        ("a reflowed SQL string is a change", bool(_compare(base, broken_sql, "x.py"))),
        ("a dropped docstring is a change", bool(_compare(with_doc, without_doc, "x.py"))),
    ]
    # BOTH DIRECTIONS OF THE DECLARATION: declaring the dropped docstring must silence it, and the
    # declaration must reach no further than the words it names. The entry is keyed to the base
    # text, so it cannot excuse a DIFFERENT docstring - the same bound the string entries have:
    # what is declared is one base value, not a file and not a rule.
    declared = ("x.py", _hash("A docstring whose words are about to vanish."))
    ACCEPTED[declared] = "self-test"
    try:
        arms.append(
            (
                "a declared dropped docstring is not a change",
                not _compare(with_doc, without_doc, "x.py"),
            )
        )
        arms.append(
            (
                "a declaration for one docstring does not cover another",
                bool(_compare(two_docs, one_doc_gone, "x.py")),
            )
        )
    finally:
        del ACCEPTED[declared]
    failures = [name for name, ok in arms if not ok]
    if failures:
        print("SELF-TEST FAILED: " + "; ".join(failures))
        return 1
    print(f"self-test OK - {len(arms)} arms, both directions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
