"""A green gate verdict reaches the register, and nothing else can be recorded as one.

The write-back is a small script with the decision in it rather than a shell block in a workflow,
because the decision is what has to be proved: only a full green sweep certifies, only a checkout
that IS the tested commit may write the record, and a record that already names the commit is left
alone. A workflow step cannot be run on this machine; this can.

Mutation: drop the COMPLETE check and the first test below writes a record from a log that says
INCOMPLETE; drop the HEAD check and the second certifies a commit the tree is not on.
"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import gate_last_green  # noqa: E402 - the reader the register runs
import record_gate_verdict as rgv  # noqa: E402 - the script is the subject, not a package module

RECORD_REL = "apps/api/scripts/gate-api-last-green.txt"

GREEN_LOG = """api gate: cluster in /tmp/x on port 55455
api gate: collection complete - 502 test files in the tree, 502 in the plan
api gate: chunk 1 (tests/test_catalog_io.py) was measured OUTSIDE the sweep - 45 of 45 passed \
in 106s; why: the gate pays a cold setup per invocation
api gate: chunk 214 green
api gate: COMPLETE - 214 of 214 chunks pass, 0 skipped
"""

PARTIAL_LOG = """api gate: chunk 7 red
api gate: INCOMPLETE - re-run the same command to continue from here
"""


def _repo(tmp_path: Path) -> tuple[Path, str]:
    """A real checkout, because the script asks git which commit this is."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, timeout=60)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "t@t"], check=True, timeout=60
    )
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "t"], check=True, timeout=60)
    (tmp_path / "a.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True, timeout=60)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "base"], check=True, timeout=60)
    sha = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()
    return tmp_path, sha


def _log(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "gate.log"
    path.write_text(text, encoding="utf-8")
    return path


def _run(tmp_path: Path, sha: str, log: Path, *extra: str) -> int:
    record = tmp_path / RECORD_REL
    return rgv.main(
        [
            "--log",
            str(log),
            "--sha",
            sha,
            "--record",
            str(record),
            "--repo",
            str(tmp_path),
            *extra,
        ]
    )


def test_a_full_green_sweep_is_recorded_and_the_register_reads_it(tmp_path: Path) -> None:
    repo, sha = _repo(tmp_path)
    assert _run(repo, sha, _log(tmp_path, GREEN_LOG)) == 0

    record = repo / RECORD_REL
    lines = record.read_text(encoding="utf-8").splitlines()
    assert lines[0] == sha, "the first line is the commit and nothing else"
    assert "COMPLETE - 214 of 214 chunks pass" in record.read_text(encoding="utf-8")
    assert (
        "measured OUTSIDE the sweep" in record.read_text(encoding="utf-8")
    ), "the exclusions travel with the number, or a reader over-reads it"

    # THE READER THAT MATTERS. Not a string comparison in this test: the register's own reader.
    #
    # AND IT READS THE REF, because that is the only place the reader looks now. The gate writes one
    # record per measured sha to gate-verdicts/<sha>.green.txt on api-gate-record, keyed by sha;
    # the in-tree copy this script writes is what the ref's commit carries, not a second authority.
    verdicts = repo / "gate-verdicts"
    verdicts.mkdir()
    (verdicts / f"{sha}.green.txt").write_text(record.read_text(encoding="utf-8"), encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "-q", "-b", "api-gate-record"], check=True, timeout=60
    )
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, timeout=60)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-qm", "the gate's record for its own sha"],
        check=True,
        timeout=60,
    )
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-"], check=True, timeout=60)
    verdict, sentence = gate_last_green.verdict(repo)
    assert verdict == "green", sentence
    assert "api-gate-record" in sentence, sentence


def test_a_run_that_did_not_say_complete_is_refused(tmp_path: Path) -> None:
    # EXIT 4, NOT 1, SINCE 30 DEC 2026. A log whose last verdict-shaped line is INCOMPLETE used to
    # be refused only because no COMPLETE line was found; the reason now has its own exit code,
    # because the defect it separates from "no completed sweep" is a log that HAS a completed sweep
    # and then says nothing was recorded (run 52838765473 on be6910fb, below).
    repo, sha = _repo(tmp_path)
    assert _run(repo, sha, _log(tmp_path, PARTIAL_LOG)) == 4
    assert not (repo / RECORD_REL).exists(), "a partial run leaves no certificate behind"


_SUMMARY = (
    "api gate: state file: 234 green, 0 red, 0 chunk(s) needed more than one attempt, "
    "234 of 234 chunks with a result, 3979 passed, 15 skipped, 1 xfailed"
)

MEASURED_THEN_REFUSED_LOG = (
    _SUMMARY
    + "\n"
    + "api gate: this worktree is not the commit the record would name. "
    + "Not in HEAD: ?? .record-sha-at-checkout\n"
    + "api gate: INCOMPLETE - a certificate is a claim about a commit, and this tree carries "
    + "changes that commit does not have; nothing is recorded\n"
)

RESUMED_LOG = MEASURED_THEN_REFUSED_LOG + _SUMMARY + "\n"

# THE be6910fb SHAPE, WHICH MEASURED_THEN_REFUSED_LOG DOES NOT CARRY: the sweep CLOSED with its
# COMPLETE line and then refused its own tree. That constant starts at the summary and carries no
# COMPLETE line, so the recorder that looked only for COMPLETE refused it for the older reason and
# the false green was never exercised - the test failed, but as "assert 1 == 4", which names
# neither the defect nor the fix.
_CLOSED_THEN_REFUSED_LOG = (
    "api gate: COMPLETE - 234 of 234 chunks pass, 15 skipped\n"
    "api gate: this worktree is not the commit the record would name. "
    "Not in HEAD: ?? .record-sha-at-checkout\n"
    "api gate: INCOMPLETE - a certificate is a claim about a commit, and this tree carries "
    "changes that commit does not have; nothing is recorded\n"
)


def test_a_sweep_that_measured_and_then_refused_its_own_tree_is_not_a_verdict(
    tmp_path: Path,
) -> None:
    """THE FALSE GREEN, measured 30 Dec 2026 on run 52838765473 (be6910fb).

    The sweep printed "234 green, 0 red, ... 234 of 234 chunks with a result" and then, at
    certification, "this worktree is not the commit the record would name" and "INCOMPLETE ...
    nothing is recorded", exit 1. Step 8 skipped, step 9 published anyway: complete_line() walks
    the log for the last COMPLETE-shaped line and never looked for INCOMPLETE, so the record came
    to hold "verdict: green" for a run whose own last word was that nothing was recorded.
    """
    repo, sha = _repo(tmp_path)
    log = _log(tmp_path, MEASURED_THEN_REFUSED_LOG)
    assert _run(repo, sha, log) == 4
    assert not (repo / RECORD_REL).exists(), "a run that refused its tree must certify nothing"


def test_a_sweep_that_closed_complete_and_then_refused_its_tree_is_not_a_verdict(
    tmp_path: Path,
) -> None:
    """The be6910fb shape, which MEASURED_THEN_REFUSED_LOG does not carry: COMPLETE, then a refusal.

    That log has no COMPLETE line, so the recorder that looked only for COMPLETE refused it for the
    older reason and the false green was never exercised. Here both lines are present - what run
    52838765473 printed - and the reverted recorder writes a certificate from it (exit 0).
    """
    repo, sha = _repo(tmp_path)
    log = _log(tmp_path, _CLOSED_THEN_REFUSED_LOG)
    assert _run(repo, sha, log) == 4
    assert not (repo / RECORD_REL).exists(), "a run that refused its tree must certify nothing"


def test_the_verdict_is_refused_for_a_run_that_refused_its_tree(tmp_path: Path) -> None:
    repo, sha = _repo(tmp_path)
    log = _log(tmp_path, MEASURED_THEN_REFUSED_LOG)
    verdict = tmp_path / "verdict.txt"
    status = _run_verdict(repo, sha, log, verdict)
    assert status == 4
    assert not verdict.exists(), "the record must not say green about a run that said nothing"


def test_a_resumed_sweep_that_finished_is_still_a_verdict(tmp_path: Path) -> None:
    """The refusal is about the LAST word, not about INCOMPLETE having been printed at all."""
    repo, sha = _repo(tmp_path)
    log = _log(tmp_path, RESUMED_LOG)
    assert _run_verdict(repo, sha, log, tmp_path / "verdict.txt") == 0


def test_a_complete_line_that_does_not_cover_the_plan_is_refused(tmp_path: Path) -> None:
    repo, sha = _repo(tmp_path)
    log = _log(tmp_path, "api gate: COMPLETE - 3 of 214 chunks pass, 0 skipped\n")
    assert _run(repo, sha, log) == 1
    assert not (repo / RECORD_REL).exists()


def test_a_checkout_that_is_not_the_tested_commit_is_refused(tmp_path: Path) -> None:
    repo, sha = _repo(tmp_path)
    other = "0" * 40
    assert _run(repo, other, _log(tmp_path, GREEN_LOG)) == 1
    assert not (repo / RECORD_REL).exists()
    # And the real sha still works, so the refusal is the mismatch and not the log.
    assert _run(repo, sha, _log(tmp_path, GREEN_LOG)) == 0


def test_the_same_commit_is_not_recorded_twice(tmp_path: Path) -> None:
    repo, sha = _repo(tmp_path)
    log = _log(tmp_path, GREEN_LOG)
    assert _run(repo, sha, log) == 0
    before = (repo / RECORD_REL).read_text(encoding="utf-8")
    assert _run(repo, sha, log) == 0
    assert (repo / RECORD_REL).read_text(encoding="utf-8") == before


def test_check_writes_nothing(tmp_path: Path) -> None:
    repo, sha = _repo(tmp_path)
    assert _run(repo, sha, _log(tmp_path, GREEN_LOG), "--check") == 0
    assert not (repo / RECORD_REL).exists()


def test_the_closing_line_is_read_from_the_end_of_the_log() -> None:
    # A resumed sweep prints more than one verdict-shaped line; the last one is the run's.
    log = (
        "api gate: COMPLETE - 100 of 100 chunks pass, 0 skipped\n"
        "...\n"
        "api gate: COMPLETE - 214 of 214 chunks pass, 0 skipped\n"
    )
    assert rgv.complete_line(log) == ("api gate: COMPLETE - 214 of 214 chunks pass, 0 skipped")
    assert rgv.complete_line(PARTIAL_LOG) is None


def test_a_sha_that_is_not_a_sha_is_refused(tmp_path: Path) -> None:
    repo, _ = _repo(tmp_path)
    assert _run(repo, "HEAD", _log(tmp_path, GREEN_LOG)) == 1


def test_the_record_lands_on_the_gates_own_ref_when_the_branch_moved(tmp_path: Path) -> None:
    """A VERDICT NAMES A COMMIT; IT DOES NOT NEED A QUIET BRANCH TO BE READABLE.

    Measured 27 Dec 2026 on run 52166030054: the gate completed, named its tree, and the carry-back
    step died on `git push origin HEAD:${GITHUB_REF_NAME}` because a push had landed while it was
    measuring. A completed verdict that cannot be recorded reads, to the register, exactly like no
    verdict at all - the same closed loop the red-record step was written to break, arriving by a
    different road.

    This rehearsal is the failure, reproduced: a gate that measured M, a branch that moved to M+1
    underneath it, and a record that still has to be written for M and found by the reader.
    """

    def git(cwd: Path, *args: str) -> str:
        out = subprocess.run(  # noqa: S603 - resolved git, fixed arguments
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        return out.stdout.strip()

    def commit(repo: Path, message: str) -> str:
        (repo / "f.txt").write_text(message + "\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", message)
        return git(repo, "rev-parse", "HEAD")

    remote = tmp_path / "remote.git"
    remote.mkdir()
    git(remote, "init", "-q", "--bare")
    # A bare repo's HEAD names the branch a clone checks out; without this the clones below land on
    # `master` and the rehearsal's `push origin main` is about a ref that does not exist.
    git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
    seed = tmp_path / "seed"
    seed.mkdir()
    git(seed, "init", "-q")
    git(seed, "config", "user.email", "t@t")
    git(seed, "config", "user.name", "t")
    git(seed, "checkout", "-q", "-b", "main")
    commit(seed, "base")
    git(seed, "remote", "add", "origin", str(remote))
    git(seed, "push", "-q", "origin", "main")

    # THE GATE'S CHECKOUT measures M.
    gate = tmp_path / "gate"
    git(tmp_path, "clone", "-q", str(remote), str(gate))
    git(gate, "config", "user.email", "gate@t")
    git(gate, "config", "user.name", "gate")
    measured = commit(gate, "measured")
    git(gate, "push", "-q", "origin", "main")

    # MEANWHILE THE BRANCH MOVES: someone else pushes on top of M, so the gate's push to the branch
    # would be refused - exactly what happened tonight.
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(remote), str(other))
    git(other, "config", "user.email", "o@t")
    git(other, "config", "user.name", "o")
    moved = commit(other, "the next push")
    git(other, "push", "-q", "origin", "main")
    assert moved != measured

    # THE CARRY-BACK, as the workflow now does it: one record per measured sha, on the gate's
    # own ref.
    verdict_dir = gate / "gate-verdicts"
    verdict_dir.mkdir()
    record = verdict_dir / f"{measured}.txt"
    record.write_text(
        rgv.record_text(
            measured,
            "api gate: 209 green, 5 red, 0 retryable, 0 excluded, 1 measured outside the sweep, "
            "215 of 215 chunks with a result, 220 attempts total: chunk(s) 21, 77, 79, 107, 119",
            None,
            dt.datetime.now(dt.UTC),
        ),
        encoding="utf-8",
    )
    git(gate, "add", "-A")
    git(gate, "commit", "-qm", f"chore(gates): verdict on {measured[:8]}")
    git(gate, "push", "-q", "--force", "origin", "HEAD:refs/heads/api-gate-record")

    # The branch push is the one that fails, and the rehearsal proves it fails rather than assuming.
    branch_push = subprocess.run(  # noqa: S603 - resolved git, fixed arguments
        ["git", "-C", str(gate), "push", "origin", "HEAD:main"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert branch_push.returncode != 0, "the rehearsal did not reproduce the moved branch"

    # THE READER, in a fresh checkout of the branch: the verdict for M is there, keyed by M.
    reader = tmp_path / "reader"
    git(tmp_path, "clone", "-q", str(remote), str(reader))
    git(reader, "fetch", "-q", "origin", "refs/heads/api-gate-record:api-gate-record")
    fresh, sentence = gate_last_green.freshness(reader)
    assert fresh is True, sentence
    assert measured[:12] in sentence, sentence


# THE SWEEP'S CLOSING BLOCK, AS IT IS PRINTED. The retried list is not the red list: it names chunks
# that needed more than one attempt, and a chunk that passed on the second attempt is not red.
RED_SUMMARY = (
    "api gate: 209 green, 10 red, 0 retryable, 0 excluded, 1 measured outside the sweep, "
    "220 of 220 chunks with a result, 11 chunk(s) needed more than one attempt, "
    "231 attempts total: "
    "chunk(s) 41, 56, 79, 95, 99, 101, 122, 126, 154, 169, 183 - a retry is a repair, not a proof, "
    "344 passed, 2 skipped, 0 xfailed\n"
)
RED_NAMES = "api gate: 10 chunks are red: 41, 56, 79, 95, 99, 101, 122, 126, 154, 169, 183\n"


def _run_verdict(repo: Path, sha: str, log: Path, record: Path) -> int:
    return rgv.main(
        [
            "--verdict",
            "--log",
            str(log),
            "--sha",
            sha,
            "--record",
            str(record),
            "--repo",
            str(repo),
        ]
    )


def test_a_red_verdict_that_cannot_name_its_reds_is_refused(tmp_path: Path) -> None:
    """THE FOURTH STATE, WHICH MUST NOT EXIST.

    Both verdict records this repository has produced say "verdict: red" on line 2 and "red: none"
    on line 3 - d4f08aa4 and 9fba6da, ten red chunks each - because the recorder parsed a red list
    the gate never printed and wrote "none" for the absence. Three states are green, red and not
    measured with a reason; "red: none" printed under "10 red" is a fourth, and a document that will
    be quoted is worse than no document. So a red verdict whose log names no red chunks is refused,
    and nothing is written.
    """
    repo, sha = _repo(tmp_path)
    record = repo / "apps/api/scripts/gate-api-last-verdict.txt"
    assert _run_verdict(repo, sha, _log(tmp_path, RED_SUMMARY), record) == 2
    assert not record.exists(), "a refused verdict must leave no record behind"


def test_a_red_verdict_names_its_reds_when_the_sweep_printed_them(tmp_path: Path) -> None:
    """The other arm: the names the gate prints reach the record, in the order it printed them."""
    repo, sha = _repo(tmp_path)
    record = repo / "apps/api/scripts/gate-api-last-verdict.txt"
    assert _run_verdict(repo, sha, _log(tmp_path, RED_SUMMARY + RED_NAMES), record) == 0
    lines = record.read_text(encoding="utf-8").splitlines()
    assert lines[0] == sha
    assert lines[1] == "verdict: red"
    assert lines[2] == "red: 41, 56, 79, 95, 99, 101, 122, 126, 154, 169, 183"


def test_the_record_names_the_tests_that_did_not_run(tmp_path: Path) -> None:
    """A certificate that says "15 skipped" and cannot say which answers a narrower question.

    The names existed only in the run log and in the resume state - one behind a 403 and one behind
    a 401 - so a reader with the repository could see that fifteen tests did not run and not what
    they were. The gate now prints them; this asserts the record carries them, reasons included.
    """
    repo, sha = _repo(tmp_path)
    record = repo / RECORD_REL
    gate_lines = (
        "api gate: SKIPPED, NOT MEASURED: 2 test(s) in chunk(s) 2, 71 - a chunk that skipped is a "
        "chunk that measured less than its count says\n"
        "api gate: THE TESTS THAT DID NOT RUN: tests/catalog/test_integration_pipeline.py:1: needs "
        "PHARMAOS_TEST_DSN; tests/test_ddi_service.py:223: the DDI dataset is not in this tree\n"
        "api gate: COMPLETE - 214 of 214 chunks pass, 2 skipped\n"
    )
    assert _run(tmp_path, sha, _log(tmp_path, GREEN_LOG + gate_lines)) == 0
    text = record.read_text(encoding="utf-8")
    assert "# The tests that did not run, named by the gate itself:" in text
    assert "#   tests/catalog/test_integration_pipeline.py:1: needs PHARMAOS_TEST_DSN" in text
    assert "#   tests/test_ddi_service.py:223: the DDI dataset is not in this tree" in text


# THE LOG AS IT ARRIVES, WHICH IS NOT AS IT WAS WRITTEN. A pytest FAILED line reaches the job log
# indented under its chunk ("    17:FAILED tests/..."), and the gate's own per-chunk line carries a
# prefix ("FAIL  api gate: chunk 24 -> FAILED tests/..."). The only unindented, unprefixed copy of
# the name is on the red line the gate prints from its final state.
RED_LOG_WITH_INDENTED_FAILURES = (
    RED_SUMMARY
    + "    17:FAILED tests/test_money.py::test_the_ledger_agrees\n"
    + "FAIL  api gate: chunk 41 -> FAILED tests/test_money.py::test_the_ledger_agrees (attempt 1)\n"
    + "api gate: 1 chunk is red: 41 (FAILED tests/test_money.py::test_the_ledger_agrees)\n"
)
RED_LOG_WITH_AN_UNNAMED_CHUNK = RED_SUMMARY + "api gate: 1 chunk is red: 52 (no FAILED line)\n"


def test_the_red_tests_come_from_the_red_line_not_from_a_second_reading_of_the_log() -> None:
    """THE DEFECT, 30 DEC 2026: two lines of one record disagreed.

    d28e7dab's verdict read "red: 24 (FAILED tests/...::test_a_cashier_cannot_sign...)" on line 3
    and "red tests: none named in the log" on line 4. The cause was a second parser over the same
    log, anchored at line start, which the indented and prefixed copies never match - so the line
    that was supposed to name the tests reported an absence its own neighbour contradicted. There is
    one source now: the red line the recorder already parsed. This asserts the name survives a log
    whose FAILED lines are indented and prefixed, and that the id does not keep the closing paren
    the gate wraps it in.
    """
    verdict = rgv.verdict_line(RED_LOG_WITH_INDENTED_FAILURES)
    assert verdict is not None
    failed = verdict[6]
    assert failed == ["tests/test_money.py::test_the_ledger_agrees"], failed
    assert verdict[7] == [], "a chunk that named its test is not an unnamed chunk"


def test_a_chunk_that_named_no_test_is_named_as_the_chunk_without_one() -> None:
    """A killed chunk is red with no test id, and that is a fact about the chunk, not the sweep."""
    verdict = rgv.verdict_line(RED_LOG_WITH_AN_UNNAMED_CHUNK)
    assert verdict is not None
    assert verdict[6] == []
    assert verdict[7] == ["52"], verdict[7]


def test_the_record_cannot_say_none_while_its_red_line_names_a_test(tmp_path: Path) -> None:
    """The two lines are compared here, because comparing them is what the defect needed."""
    repo, sha = _repo(tmp_path)
    record = repo / "apps/api/scripts/gate-api-last-verdict.txt"
    assert _run_verdict(repo, sha, _log(tmp_path, RED_LOG_WITH_INDENTED_FAILURES), record) == 0
    lines = record.read_text(encoding="utf-8").splitlines()
    assert "FAILED tests/test_money.py::test_the_ledger_agrees" in lines[2]
    assert lines[3] == "red tests: tests/test_money.py::test_the_ledger_agrees", lines[3]


def test_a_red_chunk_with_no_test_id_says_so_about_that_chunk(tmp_path: Path) -> None:
    repo, sha = _repo(tmp_path)
    record = repo / "apps/api/scripts/gate-api-last-verdict.txt"
    assert _run_verdict(repo, sha, _log(tmp_path, RED_LOG_WITH_AN_UNNAMED_CHUNK), record) == 0
    lines = record.read_text(encoding="utf-8").splitlines()
    assert lines[2] == "red: 52 (no FAILED line)"
    assert lines[3] == (
        "red tests: none named; chunk(s) 52 reported no FAILED line, so the chunk is red "
        "without a test id"
    ), lines[3]
