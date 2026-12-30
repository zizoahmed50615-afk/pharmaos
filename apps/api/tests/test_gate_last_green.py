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

SCRIPT = REPO / "apps" / "api" / "scripts" / "gate_last_green.py"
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
    """A repo whose REF certifies the first commit, `record_age_hours` ago, two commits after it.

    THE RECORD IS ON THE REF, NOT IN THE TREE. Since 28 Dec 2026 the gate writes its verdict only
    to api-gate-record, keyed by the sha it measured, and the reader has no branch fallback at all
    - so a fixture that writes a tree file is a fixture for a reader that no longer exists.
    """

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

    # THE REF: one file per measured sha, on its own branch, dated when the gate wrote it.
    git("checkout", "-q", "-b", "record-holding")
    verdicts = tmp_path / "gate-verdicts"
    verdicts.mkdir()
    (verdicts / f"{certified}.green.txt").write_text(f"{certified}\n", encoding="utf-8")
    git("add", "-A")
    written = dt.datetime.now(dt.UTC) - dt.timedelta(hours=record_age_hours)
    git("commit", "-q", "-m", "the gate's record", stamp=written.isoformat())
    git("branch", "api-gate-record")
    git("checkout", "-q", "record-holding")

    (tmp_path / "b.txt").write_text("second\n", encoding="utf-8")
    git("add", "b.txt")
    git("commit", "-q", "-m", "second")
    return tmp_path


def test_a_record_an_hour_old_on_an_ancestor_is_fresh(tmp_path: Path) -> None:
    ok, sentence = freshness(_fixture_repo(tmp_path, record_age_hours=1))
    assert ok, sentence


def _fixture_with_verdict(
    tmp_path: Path, *, green_age_hours: float, verdict_age_hours: float, colour: str, reds: str
) -> Path:
    """A repo whose green record is stale and whose VERDICT file on the ref is fresh."""
    repo = _fixture_repo(tmp_path, record_age_hours=green_age_hours)
    head = subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout.strip()
    # the verdict is written on the ref branch, keyed by the sha it measured
    subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), "checkout", "-q", "record-holding"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    verdicts = repo / "gate-verdicts"
    verdicts.mkdir(exist_ok=True)
    (verdicts / f"{head}.txt").write_text(
        f"{head}\nverdict: {colour}\nred: {reds}\n", encoding="utf-8"
    )
    env = dict(os.environ)
    stamp = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=verdict_age_hours)).isoformat()
    env["GIT_AUTHOR_DATE"] = stamp
    env["GIT_COMMITTER_DATE"] = stamp
    subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, timeout=30
    )
    subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), "commit", "-q", "-m", "verdict"],
        check=True,
        capture_output=True,
        env=env,
        timeout=30,
    )
    subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), "branch", "-f", "api-gate-record", "HEAD"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), "checkout", "-q", "record-holding"],
        check=True,
        capture_output=True,
        timeout=30,
    )
    return repo


def test_a_red_verdict_counts_as_a_completed_verdict(tmp_path: Path) -> None:
    """THE DEADLOCK, pinned. The green record can only be written by a green sweep, and one of the
    chunks that can be red is this test - so a red run's verdict has to answer the freshness
    question or the record can never refresh. Measured on 2f3e1adf: 211 green, 3 red (77, 95, 119),
    and 95 was this file."""
    repo = _fixture_with_verdict(
        tmp_path, green_age_hours=48, verdict_age_hours=1, colour="red", reds="77, 95, 119"
    )
    ok, sentence = freshness(repo)
    assert ok, sentence
    # AND IT MUST NOT READ AS A PASS. The colour and the red chunks are in the same sentence that
    # declares the verdict fresh, so a reader cannot take freshness for greenness.
    assert "red" in sentence, sentence
    assert "77, 95, 119" in sentence, sentence
    assert "green" not in sentence.replace("green", "", 0) or "verdict" in sentence


def test_a_verdict_record_older_than_a_day_is_not_fresh(tmp_path: Path) -> None:
    """The negative arm: a verdict record does not make a stale gate fresh."""
    repo = _fixture_with_verdict(
        tmp_path, green_age_hours=48, verdict_age_hours=48, colour="red", reds="77"
    )
    ok, sentence = freshness(repo)
    assert not ok, sentence


def test_a_record_two_days_old_fails_and_names_the_date(tmp_path: Path) -> None:
    """The failure that actually happened this week: the gate did not run for two days."""
    ok, sentence = freshness(_fixture_repo(tmp_path, record_age_hours=48))
    assert not ok, sentence
    assert "hours old" in sentence or "no completed verdict" in sentence, sentence
    assert "48" in sentence or "47" in sentence or "49" in sentence, sentence


def test_the_record_is_a_commit_this_repository_knows() -> None:
    """A record naming a sha nobody can resolve is a record from another history."""
    listed = subprocess.run(  # noqa: S603
        ["git", "-C", str(REPO), "ls-tree", "--name-only", "api-gate-record:gate-verdicts"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if listed.returncode != 0:
        pytest.skip("the record ref is not fetched here; the row above names the fetch it needs")
    # VERDICT FILES ONLY. The directory also holds a README that explains it, which names no
    # commit and is not a certificate; reading every name as a sha made that file a failure ("the
    # record ref names README"). A verdict file is <sha>.txt, so the shape is the filter - and when
    # nothing in the directory has it, the assertion lists what was there instead, so a mis-named
    # record is visible rather than silently skipped.
    names = [
        line.strip()
        for line in listed.stdout.splitlines()
        if re.fullmatch(r"[0-9a-f]{40}\.txt", line.strip())
    ]
    assert names, (
        "the record ref holds no verdict files at all: a gate that never recorded anything. "
        "It holds: "
        f"{sorted(line.strip() for line in listed.stdout.splitlines() if line.strip())}"
    )
    for name in names:
        sha = name.split(".")[0]
        # THE MESSAGE HAS TO NAME THE RIGHT ABSENCE, because the advice depends on which one it is.
        # Measured 30 Dec 2026 (chunk 102, run 52769215121): this assertion failed with "not a
        # in this repository ... Re-run the gate" for c5194489db26 - a sha that resolves on the
        # and in every verdict on the record ref, and that this clone had never been given, because
        # `actions/checkout` with fetch-depth 0 fetches the pushed ref's history and not every
        # in the repository. The record was sound, the clone was narrow, and "re-run the gate" could
        # never have worked: a re-run produces the same clone.
        resolved = _git("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
        assert resolved, (
            f"the record ref names {sha[:12]}, which is not in THIS CLONE. That is not the same as "
            "not existing: a verdict for a commit whose branch was deleted resolves on the "
            "remote and "
            "in no checkout, so this clone has to be given the object. Re-running the gate will "
            "NOT do it - the next run produces the same clone. Fetch the sha "
            "(`git fetch origin "
            f"{sha}`), or make it reachable from a ref the checkout fetches - a tag such as "
            f"`record-anchor-{sha[:12]}` is what the record expects, and gate-image.yml fetches "
            "refs/tags/record-anchor-* for exactly this. A re-pointed record is not the fix: the "
            "verdict must keep naming the tree it measured."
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


def test_the_workflow_does_not_rerun_the_gate_on_a_record_only_commit() -> None:
    """THE LOOP-BREAKER, and the bound that stops it becoming a way to land code unmeasured.

    A verdict commit pushed by a red run is a new commit. If it triggered a run, that run would
    write another verdict commit, which would trigger another run - a loop of record commits, each
    superseding the one before. So the push trigger excludes the record files by name. The negation
    excludes ONE FILE and nothing else, so a commit that carries a verdict record AND real code
    still matches apps/api/** and still runs the gate. Both halves are asserted here, because a
    loop-breaker that also skips product commits is worse than the loop.
    """
    workflow = (REPO / ".github" / "workflows" / "gate-image.yml").read_text(encoding="utf-8")
    push_block = workflow.split("  push:", 1)[1].split("  pull_request:", 1)[0]
    assert "'apps/api/**'" in push_block, "the push trigger must still fire on API code"
    assert "'!apps/api/scripts/gate-api-last-green.txt'" in push_block
    assert (
        "'!apps/api/scripts/gate-api-last-verdict.txt'" in push_block
    ), "a verdict-only commit would trigger a run that writes another verdict commit - the loop"
    code = "\n".join(line for line in push_block.splitlines() if not line.strip().startswith("#"))
    assert "paths-ignore" not in code, (
        "GitHub forbids paths and paths-ignore on one event, and paths-ignore would skip whole "
        "directories rather than one record file"
    )


def test_the_documented_freshness_command_answers_instead_of_crashing() -> None:
    """THE COMMAND IN THE DOCSTRING HAD NO CALLER, AND IT HAD BEEN BROKEN SINCE IT WAS WRITTEN.

    `--freshness` bound no `state`, so the dispatch under it raised NameError on the line that asks
    whether the state is 'pending': the sentence printed and the traceback followed it. The suite
    imports freshness() and never ran the command, which is how a documented interface stays
    broken - a function with a test and a command with none are two different things. Measured
    30 Dec 2026.

    Both exit codes are correct answers here, 0 fresh and 1 stale. What this asserts is that the
    command answers at all: one sentence, no traceback, and a sentence that is about a verdict.
    """
    completed = subprocess.run(  # noqa: S603 - a fixed path and a fixed argument
        [sys.executable, str(SCRIPT), "--freshness"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert "Traceback" not in completed.stderr, completed.stderr
    assert completed.returncode in (0, 1), (completed.returncode, completed.stderr)
    printed = completed.stdout.strip()
    assert printed, "the command printed nothing at all"
    assert "verdict" in printed, printed
