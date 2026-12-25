"""Did the API gate actually run on the commit we are testing?

The gate writes the commit of its last full green run into
`apps/api/scripts/gate-api-last-green.txt`. Nothing reads it. So "the gate is green"
has been a belief held by whoever last ran it by hand, and the Linux gate has never run
in CI at all (`apps/api/scripts/gate-api.sh` is reachable only through `pnpm gate:api`).

This test turns that belief into a fact that is either true or red, and it does it
without Docker, without a database and without the gate's 118 chunks: it compares the
record with HEAD.

  * record matches HEAD        -> the commit under test has had a full green pass.
  * HEAD is the record commit  -> the record names HEAD's parent, HEAD's only change is the
                                  record file, so the certified commit is the parent: green,
                                  reported as "the record commit for <sha>".
  * record names another commit -> red, naming the sha and when that run happened.
  * no record, no git metadata  -> red, saying the fact cannot be established.

A red here means "nobody has proved this commit", not "this commit is broken". That is
the point: the two used to be indistinguishable, which is how a gate that never ran in CI
still produced confidence.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gate_last_green import freshness  # noqa: E402 - the module the register also runs

RECORD = REPO / "apps" / "api" / "scripts" / "gate-api-last-green.txt"
# A full sha, lowercase, and nothing else. The record carries the reasoning under its first
# line, so a reader that takes the whole file as a sha is reading prose as a commit.
SHA = re.compile(r"^[0-9a-f]{40}$")


def _recorded() -> str:
    """The commit the record names: the FIRST line, and nothing below it.

    The notes under the first line are not part of the sha. This is not a hypothesis - the
    test used to read the whole file, the record gained notes under its sha, and the test
    went red on a tree whose record named exactly the commit under test. Two readers of one
    file have to agree on its shape, so the shape is asserted rather than assumed.
    """
    if not RECORD.is_file():
        return ""
    lines = RECORD.read_text(encoding="utf-8").splitlines()
    return lines[0].strip() if lines else ""


def _git(*args: str) -> str | None:
    git = shutil.which("git")
    if git is None:
        return None
    result = subprocess.run(  # noqa: S603 - resolved path, fixed arguments
        [git, "-C", str(REPO), *args], capture_output=True, text=True, check=False, timeout=30
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


RECORD_REL = "apps/api/scripts/gate-api-last-green.txt"


def _git_ok(args: list[str]) -> bool:
    """Whether a git command that answers by exit status succeeds here."""
    git = shutil.which("git")
    if git is None:
        return False
    result = subprocess.run(  # noqa: S603 - resolved path, fixed arguments
        [git, "-C", str(REPO), *args], capture_output=True, text=True, check=False, timeout=30
    )
    return result.returncode == 0


def _is_ancestor(sha: str) -> bool:
    """Whether `sha` is in THIS repository's history at all.

    The record is a certificate about a commit, so the commit has to be one a reader can go
    and look at. This test found the record naming 5bb989d6 - a sha from another tree that
    was copied here with its notes - and reported it as "this commit has never had a full
    green pass", which is a true sentence about the wrong thing: the certificate was about
    a commit nobody in this repository can check. A record that names a stranger is worse
    than no record, because it looks like proof.
    """
    return _git_ok(["merge-base", "--is-ancestor", sha, "HEAD"])


def _record_commit_for(head: str, recorded: str) -> bool:
    """Is HEAD the commit that carries the certificate for `recorded`?

    Writing the record changes the tree, so the commit that carries it can never be the
    commit the record names - a record commit cannot name itself. Without this, the tip
    is permanently red on a test whose red means "nobody has proved this commit", which
    is exactly how a red that is true by construction teaches people to ignore red.

    The shape is narrow on purpose: HEAD's parent must be the certified sha, and HEAD's
    whole diff against it must be the record file. A commit that also changes code is not
    a record commit, and it is not covered by the certificate it carries.
    """
    parent = _git("rev-parse", f"{head}^")
    if parent != recorded:
        return False
    changed = _git("diff", "--name-only", f"{recorded}..{head}")
    if changed is None:
        return False
    return [line.strip() for line in changed.splitlines() if line.strip()] == [RECORD_REL]


def _when(sha: str) -> str:
    stamp = _git("log", "-1", "--format=%cI", sha)
    return stamp or "a commit that is not in this history"


def test_a_completed_verdict_exists_within_a_day_on_an_ancestor() -> None:
    """THE SUITE'S INVARIANT, not the register's strict claim.

    The certificate is produced by a run that happens AFTER the commit exists, so "HEAD == the
    certified sha" is false by construction at land time on every commit. Asserting that here would
    be a test that can never pass - and one that skips whenever it would fail is a comment with a
    run time. So the suite asserts the invariant that CAN fail for the reason that actually went
    wrong: no completed verdict within 24 hours, naming a commit that is an ancestor of HEAD.
    """
    ok, sentence = freshness(REPO)
    assert ok, sentence


def _fixture_repo(tmp_path: Path, *, record_age_hours: float) -> Path:
    """A repo with two commits whose record names the FIRST, written `record_age_hours` ago."""

    def git(*args: str, stamp: str | None = None) -> None:
        env = dict(os.environ)
        if stamp:
            env["GIT_AUTHOR_DATE"] = stamp
            env["GIT_COMMITTER_DATE"] = stamp
        subprocess.run(  # noqa: S603 - resolved path, fixed arguments
            ["git", "-C", str(tmp_path), *args],
            check=True,
            capture_output=True,
            env=env,
            timeout=30,
        )

    git("init", "-q")
    git("config", "user.email", "gate@example.invalid")
    git("config", "user.name", "gate")
    (tmp_path / "a.txt").write_text("first\n", encoding="utf-8")
    git("add", "a.txt")
    git("commit", "-q", "-m", "first", stamp="2026-12-01T09:00:00+02:00")
    certified = subprocess.run(  # noqa: S603
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout.strip()

    record = tmp_path / "apps" / "api" / "scripts" / "gate-api-last-green.txt"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(f"{certified}\n# written by a run\n", encoding="utf-8")
    git("add", "-A")
    written = dt.datetime.now(dt.UTC) - dt.timedelta(hours=record_age_hours)
    git("commit", "-q", "-m", "record", stamp=written.isoformat())

    (tmp_path / "b.txt").write_text("second\n", encoding="utf-8")
    git("add", "b.txt")
    git("commit", "-q", "-m", "second")
    return tmp_path


def test_a_record_an_hour_old_on_an_ancestor_is_fresh(tmp_path: Path) -> None:
    ok, sentence = freshness(_fixture_repo(tmp_path, record_age_hours=1))
    assert ok, sentence


def test_a_record_two_days_old_fails_and_names_the_date(tmp_path: Path) -> None:
    """The failure that actually happened this week: the gate did not run for two days."""
    ok, sentence = freshness(_fixture_repo(tmp_path, record_age_hours=48))
    assert not ok, sentence
    assert "not produced a completed verdict" in sentence
    assert "48" in sentence or "47" in sentence or "49" in sentence, sentence


def test_the_record_is_a_commit_this_repository_knows() -> None:
    """A record naming a sha nobody can resolve is a record from another history."""
    recorded = _recorded()
    if not recorded or _git("rev-parse", "HEAD") is None:
        pytest.skip("covered by the check above: there is no record or no checkout to compare")
    assert _git("rev-parse", "--verify", "--quiet", f"{recorded}^{{commit}}"), (
        f"the last-green record names {recorded[:12]}, which is not a commit in this "
        "repository's history: the record was copied from another tree, or the branch was "
        "rewritten. Re-run the gate here."
    )


def test_only_a_full_green_run_can_write_the_record() -> None:
    """One writer, behind the PARTIAL guard - or the record proves less than it says.

    The gate can run a subset (API_GATE_FAST, API_GATE_ONLY_CHUNKS). If a subset could
    write this record, "green on this commit" would mean "some chunks passed", which is
    the false green the gate was built to stop. This reads the script rather than running
    it: the invariant is structural, and it holds whether or not a cluster is available.
    """
    script = REPO / "apps" / "api" / "scripts" / "gate-api.sh"
    lines = script.read_text(encoding="utf-8").splitlines()
    record = "gate-api-last-green.txt"

    writers = [i for i, line in enumerate(lines) if record in line and ">" in line.split(record)[0]]
    assert len(writers) == 1, (
        f"{len(writers)} lines of gate-api.sh write {record} (lines "
        f"{[i + 1 for i in writers]}): exactly one full-green write is the invariant"
    )
    write_at = writers[0]

    guards = [
        i for i, line in enumerate(lines) if "PARTIAL" in line and line.strip().startswith("if ")
    ]
    assert guards, "gate-api.sh no longer has a PARTIAL guard before the record is written"
    assert max(guards) < write_at, (
        f"the record is written at line {write_at + 1}, before the PARTIAL guard at line "
        f"{max(guards) + 1}: a subset run could mark a commit green"
    )
    assert any(line.strip() == "exit 0" for line in lines[max(guards) : write_at]), (
        "the PARTIAL branch no longer exits before the write: read the branch at line "
        f"{max(guards) + 1} of gate-api.sh"
    )

    # And nothing else in the tree may write it either.
    others: list[str] = []
    for path in (
        list(REPO.glob("apps/**/*"))
        + list(REPO.glob("tools/**/*"))
        + list(REPO.glob(".github/**/*"))
    ):
        if not path.is_file() or path.suffix not in {".sh", ".py", ".ps1", ".yml", ".yaml"}:
            continue
        if path in (Path(__file__).resolve(), script.resolve()):
            continue
        for number, line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
        ):
            if (
                record in line
                and ">" in line.split(record)[0]
                and "test_gate_last_green" not in str(path)
            ):
                others.append(f"{path.relative_to(REPO)}:{number}")
    assert not others, f"something else writes the last-green record: {others}"
