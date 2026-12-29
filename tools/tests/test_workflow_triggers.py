"""No workflow that runs on the maintainer's own machine can be started from a fork.

The repository is public (allow_forking is true), and six of the seven workflows in
.github/workflows run on `self-hosted` Windows - the machine that also holds the build artifacts,
the signing keys and the local PostgreSQL the installer builds against. GitHub runs the BASE
repository's copy of a `pull_request` workflow for a fork's PR, on the base repository's runners.
So a single `pull_request:` line in one of those files is a way for any GitHub account to execute
arbitrary code on that machine: the PR's own `pnpm install`, a test, a postinstall script.

The rule this file enforces: a workflow may be triggered by `pull_request` only if every job in it
runs on a GitHub-hosted runner. `pull_request_target`, `workflow_run` and `issue_comment` are
refused outright on a self-hosted workflow - they run with the base repository's context, which is
exactly the combination that leaks a token or a runner.

A guard nobody has seen fail is not a guard: the plant for this one is a `pull_request:` line added
to suite-windows.yml, which the test names and refuses.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"

# Trigger keys that must never appear on a workflow whose jobs use a self-hosted runner.
FORK_REACHABLE = {"pull_request", "pull_request_target", "workflow_run", "issue_comment"}
# Runners GitHub hosts itself. Anything else is somebody's machine.
GITHUB_HOSTED_PREFIXES = ("ubuntu-", "windows-", "macos-")


def _workflows() -> list[tuple[Path, dict]]:
    return [
        (path, yaml.safe_load(path.read_text(encoding="utf-8")))
        for path in sorted(WORKFLOWS.glob("*.yml"))
    ]


def _triggers(doc: dict) -> set[str]:
    # `on:` parses as the boolean True when it is unquoted, because YAML 1.1 reads `on` as a bool.
    on = doc.get("on", doc.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    if isinstance(on, dict):
        return set(on)
    return set()


def _runs_on(job: dict) -> object:
    return job.get("runs-on")


def _is_self_hosted(runs_on: object) -> bool:
    if isinstance(runs_on, str):
        return not runs_on.startswith(GITHUB_HOSTED_PREFIXES)
    if isinstance(runs_on, list):
        return not any(str(r).startswith(GITHUB_HOSTED_PREFIXES) for r in runs_on)
    # An expression (`${{ fromJSON(vars....) }}`) cannot be resolved statically. Treat it as
    # self-hosted: the variable's default in this repository is self-hosted/Windows, and a guard
    # that assumed "probably GitHub-hosted" would be the thing it is meant to prevent.
    return True


def test_a_self_hosted_workflow_cannot_be_started_by_a_fork() -> None:
    offenders: list[str] = []
    for path, doc in _workflows():
        triggers = _triggers(doc or {})
        reachable = triggers & FORK_REACHABLE
        if not reachable:
            continue
        jobs = (doc or {}).get("jobs") or {}
        self_hosted = [name for name, job in jobs.items() if _is_self_hosted(_runs_on(job or {}))]
        if self_hosted:
            offenders.append(f"{path.name}: triggers {sorted(reachable)} with self-hosted job(s) {self_hosted}")
    assert not offenders, (
        "a fork's pull request would run code on the maintainer's own machine:\n  "
        + "\n  ".join(offenders)
        + "\nRemove the trigger, or move those jobs to a GitHub-hosted runner."
    )


def test_every_workflow_declares_a_trigger_this_file_can_read() -> None:
    """A file whose `on:` block does not parse would be silently exempt from the rule above."""
    unreadable = [path.name for path, doc in _workflows() if not _triggers(doc or {})]
    assert not unreadable, f"these workflows declare no trigger this test can read: {unreadable}"


def test_the_rule_bites_on_a_planted_trigger(tmp_path: Path) -> None:
    """The guard is proved by a file it must refuse, not only by files that happen to pass."""
    planted = tmp_path / "suite-windows.yml"
    planted.write_text(
        "name: planted\non:\n  workflow_dispatch:\n  pull_request:\n"
        "jobs:\n  build:\n    runs-on: [self-hosted, Windows, X64]\n    steps:\n      - run: echo hi\n",
        encoding="utf-8",
    )
    doc = yaml.safe_load(planted.read_text(encoding="utf-8"))
    triggers = _triggers(doc)
    assert "pull_request" in triggers
    jobs = doc["jobs"]
    assert [_is_self_hosted(_runs_on(j)) for j in jobs.values()] == [True]
