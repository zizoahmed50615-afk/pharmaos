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

import json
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
            ["git", *args], cwd=repo, check=True, capture_output=True, text=True, timeout=60
        ).stdout

    git("init", "-q")
    git("config", "user.email", "t@example.test")
    git("config", "user.name", "t")
    (repo / "README").write_text("record\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "record")
    for name in ("gate_last_green.py", "write_gate_claim.py"):
        shutil.copy(REPO / "apps" / "api" / "scripts" / name, repo / "apps" / "api" / "scripts")
    # EVERY HELPER THE BLOCK SHELLS OUT TO TRAVELS WITH IT. The block runs in THIS repository,
    # not in REPO, so anything it invokes by a relative path has to be here, or it fails for a
    # reason that has nothing to do with the behaviour under test. Measured 2 Jan 2027 on
    # c941033: the judge block was changed to classify through tools/ci/classify-verdict-line.sh,
    # this fixture still carried only the two python scripts, and three tests in this file went
    # red on main while the classifier itself was correct - "the judge neither waited nor
    # reported the wait: its output was RED ...". A named list goes stale the moment the block
    # gains a helper; copying the directory does not.
    shutil.copytree(REPO / "tools" / "ci", repo / "tools" / "ci")
    git("add", "-A")
    git("commit", "-qm", "the reader")
    git("update-ref", "refs/heads/api-gate-record", "HEAD")
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-q", str(origin)], check=True, timeout=60)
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
    assert (
        "deadline=$(( $(date +%s) + 3300 ))" in block
    ), "the step's deadline line moved: this test shortens it, and it must not stop doing so"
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
    assert (
        "the wait ran out" in out or "no certificate yet" in out
    ), f"the judge neither waited nor reported the wait: its output was {out}"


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
    # BOTH PRE-CHECKS, because a guard that covers one of them leaves the other printing a verdict
    # over a refused run.
    outs = []
    for failing in ("LINT_DEFS_OK", "HARNESS_CONTRACT_OK"):
        flags = {"LINT_DEFS_OK": "1", "HARNESS_CONTRACT_OK": "1", failing: "0"}
        proc = subprocess.run(
            ["bash", str(script)],
            cwd=tmp_path,
            env={**os.environ, **flags},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert (
            proc.returncode != 0
        ), f"a refused pre-check ({failing}) did not fail the gate: {proc.stdout}{proc.stderr}"
        outs.append(proc.stdout + proc.stderr)
    out = outs[0]
    # NOTHING BELOW ASSERTS A SENTENCE. The first version of this test pinned the guard's own
    # wording ("NOTHING IS RECORDED BY THIS RUN") and its absence-check on another phrase, so
    # improving either sentence turned the gate red with the behaviour unchanged - the same trap
    # that made test_gate_api_closing red. What is asserted is what the guard does: it fails, the
    # numbers the sweep measured are still in the log, the red chunks are still named together, and
    # the recorder's line-anchored parsers cannot read any of it as this attempt's verdict.
    assert "219 green, 9 red" in out, (
        "the counts the state file holds are not in the log, so the log hides what was measured: "
        f"{out}"
    )
    red_ids = ["42", "52", "99", "100", "101", "125", "135", "159", "174"]
    named = [line for line in out.splitlines() if all(red in line for red in red_ids)]
    assert named, (
        "the red chunk numbers are not printed together on any line: a reader of this log cannot "
        f"tell which chunks failed. Output was: {out}"
    )
    # The recorder anchors its parsers at line start on the exact closing shapes: an attributed
    # counts line and an indented red list must match neither, or a refused run is recorded.
    summary_re = re.compile(
        r"^api gate: (\d+) green, (\d+) red, .* (\d+) of (\d+) chunks with a result"
    )
    reds_re = re.compile(r"^api gate: (\d+) chunks? (?:is|are) red: (.+)$")
    for line in out.splitlines():
        assert not summary_re.match(line) and not reds_re.match(
            line
        ), f"the line {line!r} is still parseable as this run's verdict"


def _judge_block(grace: int, wait: int) -> str:
    """The judge's script with its two timing knobs set, so a wait test does not wait."""
    block = _run_block(CI, "Wait for the gate's own run on this commit, then judge it")
    assert (
        "appear_grace=900" in block and "wait_seconds=60" in block
    ), "the judge's timing knobs moved: the tests below set them, and they must not stop doing so"
    return (
        block.replace("appear_grace=900", f"appear_grace={grace}")
        .replace("wait_seconds=60", f"wait_seconds={wait}")
        .replace("deadline=$(( $(date +%s) + 3300 ))", "deadline=$(( $(date +%s) - 1 ))")
    )


def _gh_shim(directory: Path, answers: list[str]) -> Path:
    """A `gh` that answers the in-flight question from a list, then repeats the last answer."""
    counter = directory / "gh-calls"
    shim = directory / "gh"
    shim.write_text(
        "#!/bin/sh\n"
        f'n=$(cat "{counter}" 2>/dev/null || echo 0)\n'
        "n=$((n+1))\n"
        f'echo "$n" > "{counter}"\n'
        'case "$n" in '
        + " ".join(f"{i + 1}) echo {a} ;;" for i, a in enumerate(answers))
        + f" *) echo {answers[-1]} ;; esac\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return shim


def _run_judge(tmp_path: Path, repo: Path, head: str, block: str, bindir: Path) -> str:
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "JUDGED_SHA": head,
        "RECORD_REF": "api-gate-record",
        "GH_TOKEN": "test",
        "GITHUB_REPOSITORY": "owner/repo",
    }
    proc = subprocess.run(
        ["bash", "-c", block], cwd=repo, env=env, capture_output=True, text=True, timeout=300
    )
    return proc.stdout + proc.stderr


def test_the_judge_waits_for_a_run_to_appear_when_none_exists_yet(tmp_path: Path) -> None:
    """The race the re-fetch does not close: the push lands, the run object does not exist yet.

    CI 52668534152 asked at 03:08 and was told 0; run 52668953561 was created at 03:11:57. The judge
    must wait for the queue rather than call the tree unmeasured inside that window.
    """
    repo, head = _record_repo(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _gh_shim(bindir, ["0", "1"])
    out = _run_judge(tmp_path, repo, head, _judge_block(grace=900, wait=0), bindir)
    assert (
        "waits for one to appear" in out
    ), f"the judge did not wait for a run to appear: its output was {out}"
    assert "nothing is measuring it" not in out, (
        "the judge called the tree unmeasured inside the window where the run does not exist: "
        f"{out}"
    )
    assert "the wait ran out" in out, f"the wait did not end on the deadline: {out}"


def test_the_judge_names_both_checks_before_it_says_nothing_is_measuring(tmp_path: Path) -> None:
    """After the grace, the sentence says which two facts it checked - not one question, two."""
    repo, head = _record_repo(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _gh_shim(bindir, ["0"])
    block = _judge_block(grace=0, wait=0).replace(
        "deadline=$(( $(date +%s) - 1 ))", "deadline=$(( $(date +%s) + 3300 ))"
    )
    out = _run_judge(tmp_path, repo, head, block, bindir)
    assert "nothing is measuring it" in out, f"the judge never reached its verdict: {out}"
    assert (
        "two checks" in out and "gate-image.yml has no run of this sha" in out
    ), f"the sentence does not say which two facts were checked: {out}"


def _red_printer() -> str:
    """The gate's own red-name printer, as the shell it is."""
    lines = GATE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("print_red_names() {"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
    return "\n".join(lines[start : end + 1])


def _one_red_state(tmp_path: Path) -> Path:
    state = {
        "total": 2,
        "chunks": {
            "1": {"status": "green", "files": "tests/test_a.py"},
            "52": {"status": "red", "files": "tests/test_b.py"},
        },
    }
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def _printed_red_names(tmp_path: Path, state: Path) -> str:
    script = tmp_path / "print.sh"
    script.write_text(
        f'PY="{sys.executable}"\nRESUME_FILE="{state}"\n{_red_printer()}\nprint_red_names\n',
        encoding="utf-8",
    )
    proc = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _run_recorder(tmp_path: Path, log_text: str) -> tuple[int, str]:
    log = tmp_path / "gate-log.txt"
    log.write_text(log_text, encoding="utf-8")
    record = tmp_path / "record.txt"
    head = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()
    # THE RECORDER RUNS AS ITSELF, through a one-line runner: it uses datetime.UTC, which exists
    # from 3.11, and the API's own interpreter is 3.12 - this only keeps the test runnable on an
    # older interpreter a tooling environment may have, without touching the recorder.
    runner = tmp_path / "run_recorder.py"
    runner.write_text(
        "import datetime, runpy, sys\n"
        "if not hasattr(datetime, 'UTC'):\n"
        "    datetime.UTC = datetime.timezone.utc\n"
        "sys.argv = ['record_gate_verdict.py'] + sys.argv[1:]\n"
        f"runpy.run_path({str(REPO / 'apps' / 'api' / 'scripts' / 'record_gate_verdict.py')!r},"
        " run_name='__main__')\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(runner),
            "--verdict",
            "--log",
            str(log),
            "--sha",
            head,
            "--record",
            str(record),
            "--repo",
            str(REPO),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    written = record.read_text(encoding="utf-8") if record.is_file() else ""
    return proc.returncode, written + proc.stdout + proc.stderr


# THE SUMMARY CARRIES THE SKIP TAIL, BECAUSE THE RECORDER NOW REQUIRES IT. A red verdict never sees
# a COMPLETE line, so its skip count comes from this line's own tail - and record_gate_verdict.py
# refuses a summary that does not say, rather than writing a "skipped: 0" it did not measure. This
# fixture said nothing about skips, so the recorder refused it and this test reported the refusal as
# a defect in the recorder. A fixture that cannot satisfy the current contract is testing a recorder
# that no longer exists.
SUMMARY_LINE = (
    "api gate: 1 green, 1 red, 0 retryable, 0 excluded, 0 measured outside the sweep, "
    "2 of 2 chunks with a result, 0 chunk(s) needed more than one attempt, 2 attempts total, "
    "344 passed, 2 skipped, 0 xfailed"
)


def test_the_recorder_reads_the_red_names_a_one_red_sweep_prints(tmp_path: Path) -> None:
    """The gate's printer and the recorder, end to end, on the sweep that could not be recorded.

    Run 52676959541 completed with ONE red chunk and step 9 failed with "the log named none",
    because the only red list it printed was indented by two spaces and the recorder anchors at
    line start. This runs the printer the gate uses and then the recorder that reads it, so the
    property asserted is "the recorder can parse it", not "the names appear somewhere".
    """
    state = _one_red_state(tmp_path)
    names = _printed_red_names(tmp_path, state)
    # THE PRINTER'S SENTENCE IS NOT THE CONTRACT, AND THIS TEST USED TO THINK IT WAS. The line
    # gained a "(no FAILED line)" suffix on 30 Dec 2026, and this assertion broke while the printer
    # and the recorder still agreed with each other - a red reported on a tree where the pair works,
    # which is the worst of the three states a guard can be in. What is asserted now is the property
    # the pair exists for: whatever the printer emits, the recorder reads it and names the same red
    # chunks. Improve the wording again and this test does not move.
    assert names.strip().startswith(
        "api gate: 1 chunk is red: 52"
    ), f"the printer's line no longer names the red chunk: {names!r}"
    code, out = _run_recorder(tmp_path, SUMMARY_LINE + "\n" + names)
    assert code == 0, f"the recorder refused a one-red sweep's own log: {out}"
    assert (
        "verdict: red" in out and "red: 52" in out
    ), f"the recorded verdict does not name the red chunk: {out}"


def test_a_complete_red_sweep_whose_summary_carries_a_prefix_is_still_a_verdict(
    tmp_path: Path,
) -> None:
    """Run 52709068560's own closing line, which the recorder refused, and its own red list.

    The sweep measured all 231 chunks - 226 green, 5 red, 14 skipped - and printed its summary as
    "api gate: state file: 226 green, 5 red, ...". The recorder's SUMMARY anchored the counts right
    after "api gate: ", so a complete measured sweep looked like no sweep at all: "refusing: the
    gate's output has no completed sweep ... so there is no verdict to record", and NOTHING was
    carried back for 6a6b2b75872216a64adcf722a4f05d8fe25e0e58. Every red sweep was unrecordable that
    way, and only the green ones could ever produce a certificate. Both lines below are verbatim
    from that run's log, which is the point: this is the exact input that was thrown away.
    """
    line = (
        "api gate: state file: 226 green, 5 red, 0 retryable, 0 excluded, 0 measured outside the "
        "sweep, 231 of 231 chunks with a result, 5 chunk(s) needed more than one attempt, 236 "
        "attempts total: chunk(s) 62, 75, 102, 103, 177 - a retry is a repair, not a proof, "
        "3797 passed, 14 skipped, 0 xfailed"
    )
    reds = (
        "api gate: 5 chunks are red: 62 (FAILED tests/test_customers_m5.py::"
        "test_pii_encrypted_at_rest_and_roundtrip), 75 (FAILED "
        "tests/test_duplicate_definitions_check.py::"
        "test_a_file_that_does_not_parse_is_two_and_not_a_duplicate), 102 (FAILED "
        "tests/test_gate_verdict_is_carried.py::test_the_recorder_reads_the_red_names_a_one_red_sweep_"
        "prints), 103 (FAILED tests/test_harness_contract.py::test_the_exported_contract_is_not_"
        "stale), 177 (FAILED tests/test_response_model_covers_service_keys.py::"
        "test_every_response_model_declares_the_keys_its_service_returns)"
    )
    code, out = _run_recorder(tmp_path, line + "\n" + reds)
    assert code == 0, f"the recorder refused a complete measured red sweep: {out}"
    assert "verdict: red" in out, out
    for chunk in ("62", "75", "102", "103", "177"):
        assert f"red: {chunk}" in out or f", {chunk}" in out or f"{chunk} " in out, out
    assert "skipped: 14" in out, f"the skip count did not survive the prefix: {out}"


def test_a_green_sweep_still_produces_a_certificate(tmp_path: Path) -> None:
    """The other direction: relaxing the anchor must not make a green sweep recordable as red.

    The prefix tolerance added above widens what the recorder accepts, and a widened parser is the
    way a green sweep becomes a red one or a red one becomes a certificate. So the same recorder is
    run here on a sweep with nothing red in it, and what is asserted is the colour it writes.
    """
    line = (
        "api gate: 231 green, 0 red, 0 retryable, 0 excluded, 0 measured outside the sweep, "
        "231 of 231 chunks with a result, 0 chunk(s) needed more than one attempt, 231 attempts "
        "total, 3797 passed, 14 skipped, 0 xfailed"
    )
    complete = "api gate: COMPLETE - 231 of 231 chunks pass, 14 skipped"
    code, out = _run_recorder(tmp_path, line + "\n" + complete)
    assert code == 0, f"a green sweep was refused: {out}"
    assert "verdict: green" in out, f"a green sweep was recorded as something else: {out}"
    assert "red: none" in out, out


def test_an_indented_red_list_is_what_made_the_recorder_refuse(tmp_path: Path) -> None:
    """The negative: the shape the gate used to print, and the refusal it caused."""
    state = _one_red_state(tmp_path)
    names = _printed_red_names(tmp_path, state)
    code, out = _run_recorder(tmp_path, SUMMARY_LINE + "\n  " + names)
    assert code == 2, (
        "an indented red list was accepted, so this test no longer proves what broke "
        f"52676959541: {out}"
    )
    assert "names none of them" in out, out
