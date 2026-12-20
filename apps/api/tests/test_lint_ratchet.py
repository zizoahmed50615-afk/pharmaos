"""The lint ratchet: a known red is a number, not a shrug.

`ruff check apps/api/src` is not clean on this branch and was not clean before the work
that added this file: 76 findings, most of them E501 in files nobody was touching. A check
that is red on its own baseline cannot report a new red - the next person sees a wall of
findings, concludes "it is always like this", and stops reading. That is exactly the
condition that lets a real defect hide.

So the baseline is written down per file and the test fails in two directions:
  * a file carrying MORE findings than its baseline fails, which is a new red;
  * a file that is not in the baseline and carries any finding fails, which is a new file
    arriving with debt;
and the ratchet can only shrink: a file whose count fell below its baseline fails until the
baseline is lowered, so the number always means what it says.

The baseline is 76 rather than zero. Green here means "no worse than the debt we already
had", not "clean", and the file says so where a reader will see it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
BASELINE = Path(__file__).with_name("lint_baseline.json")


def _ruff_findings() -> Counter[str]:
    ruff = shutil.which("ruff")
    if ruff is None:
        pytest.skip("ruff is not installed in this environment; the gate runs it")
    result = subprocess.run(
        [ruff, "check", "src", "--output-format", "concise"],
        cwd=API_ROOT,
        capture_output=True,
        text=True,
    )
    counts: Counter[str] = Counter()
    for line in result.stdout.splitlines():
        # "src/pharmaos_api/services/x.py:12:101: E501 Line too long"
        if ":" not in line:
            continue
        path = line.split(":", 1)[0]
        if path.endswith(".py"):
            counts[path] += 1
    return counts


def test_no_file_carries_more_lint_findings_than_its_baseline() -> None:
    baseline = json.loads(BASELINE.read_text())
    allowed = baseline["files"]
    findings = _ruff_findings()

    worse = {
        path: (count, allowed.get(path, 0))
        for path, count in findings.items()
        if count > allowed.get(path, 0)
    }
    assert not worse, (
        "These files carry more ruff findings than the recorded baseline (file: now > was). "
        "A new finding is a new red, even on a branch that already has debt:\n  "
        + "\n  ".join(f"{path}: {now} > {was}" for path, (now, was) in sorted(worse.items()))
    )


def test_the_ratchet_only_falls() -> None:
    """A baseline above the real count hides the next defect behind slack nobody chose."""
    baseline = json.loads(BASELINE.read_text())
    findings = _ruff_findings()
    slack = {
        path: (allowed, findings.get(path, 0))
        for path, allowed in baseline["files"].items()
        if findings.get(path, 0) < allowed
    }
    assert not slack, (
        "These files have fewer findings than their baseline; lower it in the same commit, "
        "because the number is supposed to mean what it says:\n  "
        + "\n  ".join(f"{path}: {was} > {now}" for path, (was, now) in sorted(slack.items()))
    )


def test_the_total_matches_the_recorded_baseline() -> None:
    baseline = json.loads(BASELINE.read_text())
    assert baseline["baseline"] == sum(baseline["files"].values()), (
        "the recorded total and the per-file numbers disagree; the total is what a reader "
        "checks first, so it has to be the sum of the parts"
    )
