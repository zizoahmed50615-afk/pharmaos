"""The lint ratchet: ONE baseline, and it is the gate's.

`tools/lint-rules/check_ruff.py --ratchet tools/lint-rules/ruff.ratchet.json` is the check
CI runs, against the project's own command (`ruff check src tests ../../tools/catalog-egypt`,
cwd apps/api). This file used to carry a second baseline of its own -
`tests/lint_baseline.json`, 49 findings against `ruff check src` alone, while its own
docstring said 76 - so the pytest suite and the gate could disagree about the same tree and
one of them was always stale. That is a guard carrying its own copy of the truth: the
number in the copy stops meaning anything the moment the real command changes, and it
reported 232 findings against a ratchet of 49 on a tree the gate called green at 517.

So this file no longer keeps a number. It runs the gate's own script against the gate's own
ratchet file and reports what that says, plus the properties the file has to keep for the
number to mean something: the total is the sum of the per-file counts, the commit it was
taken on is a commit this repository knows, and no second baseline exists to drift from it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GATE = REPO / "tools" / "lint-rules" / "check_ruff.py"
RATCHET = REPO / "tools" / "lint-rules" / "ruff.ratchet.json"
#: The copy this file used to carry. Named so its return is a failure, not a surprise.
RETIRED_BASELINE = Path(__file__).with_name("lint_baseline.json")


def _ratchet() -> dict[str, object]:
    return json.loads(RATCHET.read_text(encoding="utf-8"))


def test_the_gate_passes_on_this_tree() -> None:
    """The verdict is the gate's, not this file's: one command, one number.

    No skip when ruff is missing. A check that cannot run is not a green check, and a skip
    line saying why is not read by anybody at 3am: check_ruff.py refuses a verdict (exit 2)
    and this fails on it. A machine that cannot run the gate is named in the gate register
    as not running it, which is the honest half of the same rule.
    """
    result = subprocess.run(  # noqa: S603 - resolved interpreter, fixed arguments
        [sys.executable, str(GATE), "--ratchet", str(RATCHET)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, (
        "the lint gate is red on this tree:\n" + (result.stdout + result.stderr)[-4000:]
    )
    assert "PASS" in result.stdout, result.stdout


def test_the_ratchet_has_one_total() -> None:
    """Two numbers for one backlog is how the copy got stale in the first place."""
    recorded = _ratchet()
    files = recorded["files"]
    meta = recorded["_meta"]
    assert isinstance(files, dict) and isinstance(meta, dict)
    assert meta["total"] == sum(files.values()), (
        f"the recorded total ({meta['total']}) and the per-file counts "
        f"({sum(files.values())}) disagree; the total is what a reader checks first"
    )


def test_the_ratchet_names_a_commit_this_repository_knows() -> None:
    """A number taken on another tree is another tree's number: the ratchet this replaced
    was taken at a6dfec7b9, which is not an object in this repository, and the tree already
    carried 568 against it."""
    meta = _ratchet()["_meta"]
    assert isinstance(meta, dict)
    commit = str(meta["commit"])
    # REACHABLE FROM HEAD, NOT MERELY PRESENT. The object store keeps a commit after a rebase
    # rewrites it, so `rev-parse` answered yes on the machine that took the ratchet and the gate -
    # which builds a fresh clone - answered "not a commit in this repository" twice tonight
    # (measured 28 Dec 2026: chunk 108 on 0cd6bbac, after the ratchet was taken and then rebased).
    # An ancestor check asks the question the gate asks: does the tree under test contain it?
    resolved = subprocess.run(  # noqa: S603 - resolved git, fixed arguments
        ["git", "-C", str(REPO), "merge-base", "--is-ancestor", commit, "HEAD"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert resolved.returncode == 0, (
        f"the ratchet was taken at {commit}, which is not an ancestor of HEAD: the number belongs "
        "to another tree, or a rebase moved the commit it named. Re-take it with --write-ratchet."
    )


def test_no_second_baseline_exists() -> None:
    """The retired copy is deleted, and a new one would be a new home for the same truth."""
    assert not RETIRED_BASELINE.exists(), (
        f"{RETIRED_BASELINE.name} is back: the lint baseline lives in "
        "tools/lint-rules/ruff.ratchet.json, the file the gate reads. One baseline."
    )
