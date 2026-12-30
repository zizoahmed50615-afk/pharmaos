"""
Three ways a gate run can end without saying so, and the work each sentence has to do.

Run 52659367553 measured all 228 chunks - 219 green, 9 red - and then refused to print a closing
line because a pre-check failed. The recorder found nothing, and the step named "Carry the completed
verdict back, red or green" reported SUCCESS over a run with nine red chunks: nothing reached the
record, and the landing sha kept a green step and no verdict. The same morning the CI judge fetched
api-gate-record once before its wait loop, so it never saw the claim written during the wait, and it
printed "the certificate is red" - a cause it had not read (run 52659367483, job 162963534940).

THESE TESTS EXECUTE THE STEPS. An earlier version of this file read the three files as text and
asserted substrings - "exit 1" appears in the block, the fetch appears inside the loop - which is a
test that goes green on a tree where the step still exits 0, as long as the word "exit 1" sits
somewhere in that block. What is asserted here instead is the exit status and the output of the real
step, run against a stub recorder, a real git repository, and a real record ref.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
IMAGE = REPO / ".github" / "workflows" / "gate-image.yml"
CI = REPO / ".github" / "workflows" / "ci.yml"
GATE = REPO / "apps" / "api" / "scripts" / "gate-api.sh"


def _run_block(workflow: Path, step_name: str) -> str:
    """One step's `run:` script, dedented: the thing that actually runs, not a quote from it."""
    lines = workflow.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == f"- name: {step_name}")
    run_at = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    indent = len(lines[run_at]) - len(lines[run_at].lstrip())
    body: list[str] = []
    for line in lines[run_at + 1 :]:
        if line.strip() and (len(line) - len(line.lstrip())) <= indent:
            break
        body.append(line[indent + 2 :] if line.strip() else "")
    assert body, f"{step_name} has an empty run block"
    return "\n".join(body) + "\n"


def _python_shim(directory: Path) -> None:
    """The steps call `python`; a test machine may only have `python3`."""
    shim = directory / "python"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)


def test_the_carry_back_step_fails_when_the_recorder_produces_no_verdict(tmp_path: Path) -> None:
    """The step's own exit status, with a recorder that writes nothing.

    This is the defect of 30 Dec 2026 exactly: the recorder produced nothing, and the step printed
    "nothing carried back" and exited 0, so a run with nine red chunks was carried back as success.
    """
    block = _run_block(IMAGE, "Carry the completed verdict back, red or green")
    (tmp_path / "apps" / "api" / "scripts").mkdir(parents=True)
    (tmp_path / "apps" / "api" / "scripts" / "record_gate_verdict.py").write_text(
        "import sys\n\nsys.exit(1)\n", encoding="utf-8"
    )
    refusal = "api gate: NOTHING IS RECORDED BY THIS RUN - a pre-check failed"
    (tmp_path / "gate-log.txt").write_text(
        "FAIL apps/web/harness/api-contract.json does not match the declared response shapes\n"
        f"{refusal}\n",
        encoding="utf-8",
    )
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _python_shim(bindir)
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "GITHUB_WORKSPACE": str(tmp_path),
        "GITHUB_SHA": "0" * 40,
    }
    proc = subprocess.run(
        ["bash", "-c", block],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, (
        "the carry-back step exited 0 with no verdict in the log: a sweep that measured and "
        f"refused to say so would be carried back as success. Output was: {out}"
    )
    assert "no verdict was produced" in out, out
    assert "api-contract.json does not match" in out, (
        "the step failed without naming the pre-check that refused: the annotation is where a "
        f"reader looks first. Output was: {out}"
    )


def _record_repo(tmp_path: Path) -> tuple[Path, str]:
    """A repository with the record ref and NO certificate for the sha that will be judged.

    The ref is left OUT of the local clone on purpose: the only way the step can read it is its own
    re-fetch inside the loop, which is the behaviour under test.
    """
    repo = tmp_path / "repo"
    (repo / "apps" / "api" / "scripts").mkdir(parents=True)

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=repo, check=True, capture_output=True, text=True
        ).stdout

    git("init", "-q")
    git("config", "user.email", "t@example.test")
    git("config", "user.name", "t")
    (repo / "README").write_text("record\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "record")
    for name in ("gate_last_green.py", "write_gate_claim.py"):
        shutil.copy(REPO / "apps" / "api" / "scripts" / name, repo / "apps" / "api" / "scripts")
    git("add", "-A")
    git("commit", "-qm", "the reader")
    git("update-ref", "refs/heads/api-gate-record", "HEAD")
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-q", str(origin)], check=True)
    git("remote", "add", "origin", str(origin))
    git("push", "-q", "origin", "refs/heads/api-gate-record:refs/heads/api-gate-record")
    git("update-ref", "-d", "refs/heads/api-gate-record")
    return repo, git("rev-parse", "HEAD").strip()


def test_the_judge_waits_instead_of_naming_a_red_it_has_not_read(tmp_path: Path) -> None:
    """The judge's own output, against a record that holds no certificate for the judged sha.

    The reader answers "RED ... holds no certificate for this sha", which used to reach the job's
    RED arm and print "the certificate is red". With a sweep in flight it has to wait instead. The
    deadline is moved into the past so the wait ends in the same second rather than in an hour; the
    branch under test is unchanged.
    """
    repo, head = _record_repo(tmp_path)
    block = _run_block(CI, "Wait for the gate's own run on this commit, then judge it")
    assert "deadline=$(( $(date +%s) + 3300 ))" in block, (
        "the step's deadline line moved: this test shortens it, and it must not stop doing so"
    )
    block = block.replace("deadline=$(( $(date +%s) + 3300 ))", "deadline=$(( $(date +%s) - 1 ))")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    # One sweep of the judged sha is in flight, which is the state a wait is for.
    gh = bindir / "gh"
    gh.write_text("#!/bin/sh\necho 1\n", encoding="utf-8")
    gh.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "JUDGED_SHA": head,
        "RECORD_REF": "api-gate-record",
        "GH_TOKEN": "test",
        "GITHUB_REPOSITORY": "owner/repo",
    }
    proc = subprocess.run(
        ["bash", "-c", block],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    out = proc.stdout + proc.stderr
    assert "the record is unreadable" not in out, (
        "the step never re-fetched the ref, so it read a clone that does not have it: this is the "
        f"stale-record read the loop's fetch exists to end. Output was: {out}"
    )
    assert "the certificate is red" not in out, (
        "the judge announced a red certificate for a sha that has none: the false cause it printed "
        f"on 30 Dec 2026, 31 minutes before the sweep it waited for finished. Output: {out}"
    )
    assert "the wait ran out" in out or "no certificate yet" in out, (
        f"the judge neither waited nor reported the wait: its output was {out}"
    )


def test_a_refused_pre_check_says_what_was_measured_and_the_recorder_cannot_read_it(
    tmp_path: Path,
) -> None:
    """The guard's own output, run as the shell it is, with a state file that measured everything.

    The first version printed one sentence and nothing else, which hid a complete sweep: no counts,
    no red list, no closing line. The sentence now says what the failure took away - the chunks'
    standing as a verdict - and not that the loop did not run, which was false on the run it was
    written for.
    """
    lines = GATE.read_text(encoding="utf-8").splitlines()
    # THE GUARD THAT PRINTS THE STATE FILE, not the first block that tests the same variable: the
    # script has more than one pre-check guard, and the one this test is about is the one whose body
    # prints the counts. Anchoring on the variable alone selected the duplicate-check guard and the
    # test failed on the wrong sentence.
    sentence = next(i for i, line in enumerate(lines) if "NOTHING IS RECORDED BY THIS RUN" in line)
    start = max(
        i for i in range(sentence) if lines[i].startswith('if [ "${LINT_DEFS_OK:-1}" != 1 ]')
    )
    end = next(i for i in range(start + 1, len(lines)) if lines[i].strip() == "fi")
    guard = "\n".join(lines[start : end + 1])
    summary = (
        "219 green, 9 red, 0 retryable, 0 excluded, 0 measured outside the sweep, "
        "228 of 228 chunks with a result, 0 chunk(s) needed more than one attempt, 228 attempts"
        " total"
        "\napi gate: 9 chunks are red: 42, 52, 99, 100, 101, 125, 135, 159, 174"
        "\napi gate: INCOMPLETE - a pre-check failed"
    )
    # THE SUMMARY GOES THROUGH A FILE, NOT THROUGH repr(): a Python repr keeps the newlines as
    # the two characters backslash-n, the shell then hands the guard one long line, and the test
    # would be asserting about a shape the gate never produces.
    (tmp_path / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    script = tmp_path / "guard.sh"
    script.write_text("SUMMARY=$(cat summary.txt)\n" + guard + "\n", encoding="utf-8")
    proc = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env={**os.environ, "LINT_DEFS_OK": "0", "HARNESS_CONTRACT_OK": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, f"a refused pre-check did not fail the gate: {out}"
    assert "NOTHING IS RECORDED BY THIS RUN" in out, out
    assert "state file: 219 green, 9 red" in out, (
        f"the counts are gone again, so the log hides what the sweep measured: {out}"
    )
    assert "  api gate: 9 chunks are red" in out, f"the red chunk names are not in the log: {out}"
    assert "measured none of it" not in out, (
        "the sentence claims the loop did not run, which was false on the run it was written for "
        f"(52659367553 measured 228 of 228): {out}"
    )
    # The recorder anchors its parsers at line start on the exact closing shapes: an attributed
    # counts line and an indented red list must match neither, or a refused run is recorded.
    summary_re = re.compile(
        r"^api gate: (\d+) green, (\d+) red, .* (\d+) of (\d+) chunks with a result"
    )
    reds_re = re.compile(r"^api gate: (\d+) chunks are red: (.+)$")
    for line in out.splitlines():
        assert not summary_re.match(line) and not reds_re.match(line), (
            f"the line {line!r} is still parseable as this run's verdict"
        )
