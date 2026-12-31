"""The API gate's relevance guard must answer for all three events it can be triggered by.

MEASURED 31 Dec 2026: every pull_request run of gate-image.yml failed its relevance job in
~3 seconds and skipped the gate job. The step built a branch ref out of GITHUB_REF_NAME, which on a
pull_request event is "13/merge", not a branch - so `gh api .../git/ref/heads/13/merge` 404s, `set -eu`
kills the step before `current` is written, and `if: needs.relevance.outputs.current == 'true'` skips
the sweep. Eleven pull_request runs, eleven failures, zero successes (runs 52883532589, 52883840579).

A test of the script rather than of the YAML text: it renders the step's `run:` block and drives it
with a stand-in `gh`, so the three events are actually exercised.
"""

from __future__ import annotations

import os
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

REPO = "zizoahmed50615-afk/pharmaos"
WORKFLOW = Path(os.environ.get("GATE_IMAGE_WORKFLOW", ".github/workflows/gate-image.yml"))

GH_STUB = """#!/usr/bin/env bash
args="$*"
case "$args" in
  *"/pulls/"*)
    if [ -n "${FAKE_PR_HEAD:-}" ]; then printf '%s\\n' "$FAKE_PR_HEAD"; exit 0; fi
    echo "gh: Not Found (HTTP 404)" >&2; exit 1 ;;
  *"/git/ref/heads/"*)
    ref="${args##*/git/ref/heads/}"; ref="${ref%% *}"
    if [ -n "${FAKE_BRANCH:-}" ] && [ "$ref" = "$FAKE_BRANCH" ]; then printf '%s\\n' "$FAKE_TIP"; exit 0; fi
    echo "gh: Not Found (HTTP 404)" >&2; exit 1 ;;
esac
echo "gh: unsupported call: $args" >&2; exit 1
"""


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _relevance_step() -> dict:
    for step in _workflow()["jobs"]["relevance"]["steps"]:
        if "tip" in (step.get("name") or ""):
            return step
    raise AssertionError("the relevance job has no step that compares the sha with the tip")


def _run(tmp_path: Path, env: dict[str, str]) -> tuple[int, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    gh = bindir / "gh"
    gh.write_text(GH_STUB, encoding="utf-8")
    gh.chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_text(
        _relevance_step()["run"].replace("${{ github.repository }}", REPO), encoding="utf-8"
    )
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    full = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}",
            "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    full.update(env)
    done = subprocess.run(["bash", str(script)], env=full, capture_output=True, text=True)
    return done.returncode, output.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "label,env,code,current",
    [
        # push: GITHUB_SHA is the pushed commit, GITHUB_REF_NAME is the branch.
        ("push, sha is the tip",
         {"GITHUB_REF_NAME": "main", "GITHUB_SHA": "aaa", "JUDGED_SHA": "aaa",
          "FAKE_BRANCH": "main", "FAKE_TIP": "aaa"}, 0, "true"),
        ("push, superseded",
         {"GITHUB_REF_NAME": "main", "GITHUB_SHA": "aaa", "JUDGED_SHA": "aaa",
          "FAKE_BRANCH": "main", "FAKE_TIP": "bbb"}, 1, "false"),
        # workflow_dispatch: GITHUB_SHA is the tip of the chosen branch.
        ("dispatch",
         {"GITHUB_REF_NAME": "main", "GITHUB_SHA": "ccc", "JUDGED_SHA": "ccc",
          "FAKE_BRANCH": "main", "FAKE_TIP": "ccc"}, 0, "true"),
        # pull_request: GITHUB_SHA is refs/pull/N/merge and GITHUB_REF_NAME is "N/merge".
        # The commit to judge is the PR head, and the tip to compare it with is the PR's own head.
        ("pull request, head is the tip",
         {"GITHUB_REF_NAME": "13/merge", "GITHUB_SHA": "merge111", "JUDGED_SHA": "head222",
          "PR_NUMBER": "13", "FAKE_BRANCH": "main", "FAKE_TIP": "aaa", "FAKE_PR_HEAD": "head222"},
         0, "true"),
        ("pull request, superseded",
         {"GITHUB_REF_NAME": "13/merge", "GITHUB_SHA": "merge111", "JUDGED_SHA": "head222",
          "PR_NUMBER": "13", "FAKE_BRANCH": "main", "FAKE_TIP": "aaa", "FAKE_PR_HEAD": "other333"},
         1, "false"),
    ],
)
def test_the_relevance_step_answers_for_every_event(tmp_path, label, env, code, current):
    got_code, got_output = _run(tmp_path, env)
    assert got_code == code, f"{label}: expected exit {code}, got {got_code}"
    assert f"current={current}" in got_output, (
        f"{label}: expected current={current} in the step's outputs, got {got_output!r}. "
        "A step that dies before writing `current` leaves the output empty, and "
        "`if: needs.relevance.outputs.current == 'true'` then skips the gate."
    )


def test_the_record_is_keyed_by_the_judged_sha_not_the_merge_commit():
    """On a pull_request event GITHUB_SHA is refs/pull/N/merge: a commit on no branch, which no
    certificate can name (is_ancestor is false for ever). Every step that writes the record keys it
    by sha, so none of them may key it by GITHUB_SHA, and none may be excluded from pull_request."""
    steps = _workflow()["jobs"]["gate-in-image"]["steps"]
    keyed = [s for s in steps if "gate-claims/${" in (s.get("run") or "")
             or "gate-verdicts/${" in (s.get("run") or "")]
    assert keyed, "no step writes the record - this test is looking at the wrong job"
    wrong = [s.get("name") for s in keyed if "${GITHUB_SHA}" in (s.get("run") or "")]
    assert not wrong, f"these steps key the record by GITHUB_SHA: {wrong}"
    excluded = [
        s.get("name")
        for s in keyed
        if "pull_request" in (s.get("if") or "") and "||" not in (s.get("if") or "")
    ]
    assert not excluded, (
        f"these steps are excluded from pull_request outright (a pull_request mention with no `||` "
        f"alternative arm): {excluded}"
    )
