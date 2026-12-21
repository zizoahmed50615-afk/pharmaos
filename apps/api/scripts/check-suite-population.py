#!/usr/bin/env python3
"""Fail when the manifest's files and the tree's test files are not the same set.

Why this exists: `tests/suite-manifest.json` is the membership of the suite runner
(`scripts/run-suite-manifest.sh`) and the index every measurement is recorded
against (`scripts/measure-suite.py`). Nothing compared it to the tree, so it
drifted - 57 test files on disk were not in it - and every aggregate produced
through the harness was an aggregate over the manifest's population. A suite that
stops running is silent by construction: nothing is red, because the thing that
would go red is the file that is no longer run.

This job asserts the population and NOTHING ELSE. It does not run pytest, it does
not need a database, and it does not check a count, a threshold or a badge - a
gate that also checks something else can pass for the wrong reason.

Exit 0 when the two sets are identical; exit 1 with both lists otherwise.

THE POPULATION, stated so it can be checked rather than agreed with: every file
matching `test_*.py` anywhere under `tests/`, walked recursively. Two reasons, both
measured. The manifest itself is built recursively - its entries carry
`licensing/...` paths - so a top-level population would report 31 real files as "in
the manifest, not on disk", and the way that gets silenced is somebody widening a
glob. And the harness runs whatever the manifest names, wherever it lives, so the
population the gate guards is the one the harness can actually run.

At f2dc1fc5 and at 3e4d99d that population is 370 files against a manifest of 307.
The counts are printed on every run - disk, listed, missing, stale - so a reader
never has to trust a verdict without its denominators.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent / "tests"
MANIFEST = TESTS / "suite-manifest.json"


def manifest_files() -> set[str]:
    """Every test file the manifest names, as a path relative to tests/."""
    raw = json.loads(MANIFEST.read_text("utf-8"))
    # THE FILE LIST, READ AS A FILE LIST. This used to walk every string in the
    # document, so any metadata a writer put at the top level - `packed_by:
    # measured-time`, the measurements path - was counted as a test file. The
    # manifest says which key is the population; this reads that key and nothing else,
    # and falls back to the old walk only for a document that predates it.
    if isinstance(raw, dict) and isinstance(raw.get("files"), list):
        return {str(name).split("::")[0] for name in raw["files"]}
    found: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, str):
            found.add(node.split("::")[0])
        elif isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(raw)
    return found


def tree_files() -> set[str]:
    """Every test file on disk, as a path relative to tests/."""
    return {str(p.relative_to(TESTS)) for p in TESTS.rglob("test_*.py")}


def main() -> int:
    if not MANIFEST.exists():
        print(f"FAIL: no manifest at {MANIFEST}", file=sys.stderr)
        return 1
    listed = manifest_files()
    on_disk = tree_files()
    missing = sorted(on_disk - listed)
    stale = sorted(listed - on_disk)
    if not missing and not stale:
        print(f"OK: the manifest and the tree name the same {len(on_disk)} test files")
        return 0
    print(
        f"FAIL: {len(on_disk)} test files on disk, {len(listed)} in the manifest.",
        file=sys.stderr,
    )
    for name in missing:
        print(f"  on disk, not in the manifest: {name}", file=sys.stderr)
    for name in stale:
        print(f"  in the manifest, not on disk: {name}", file=sys.stderr)
    print(
        "Regenerate with `scripts/run-suite-manifest.sh --write` in measurement mode, "
        "never from a file count.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
