"""A run may not describe itself two ways in one closing block.

Measured on 5e2ef4d9, run 52641915592 (30 Dec 2026), the gate printed both of these about one run:

    api gate: 208 green, 16 red, ..., 225 of 225 chunks with a result, ...
    api gate: INCOMPLETE - a pre-check failed before any chunk ran (see the FAIL above); nothing is recorded

The second sentence was false - chunks had run, in an earlier attempt of the same tree, and the state file
kept them - and the first was true only of the state file. A reader could not tell which sentence described
the run in front of them, which is the same defect as "red: none" printed under "10 red": a document that
will be quoted asserting a state the run does not have.

WHY THIS TEST IS STRUCTURAL. Reaching that closing block for real needs a Postgres cluster, a 131-table
migration and a sweep measured in minutes; a suite that did that would not be run. What went wrong is the
ORDER of two statements and the wording of a third, and both are visible in the script's own text. So the
test reads apps/api/scripts/gate-api.sh and asserts the invariant that failed:

  * the pre-check guard exits BEFORE anything derived from the state file's counts is printed;
  * the guard covers both pre-check flags (the lint-defs check and the harness contract);
  * no printed line claims "before any chunk ran" any more, because that is the false half.

Mutation: move the guard below `echo "api gate: $(echo "$SUMMARY" | head -1)"`, or delete it, and the first
test fails. Restore the old sentence and the third fails.
"""

from __future__ import annotations

from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gate-api.sh"

GUARD_MARK = "NOTHING WAS MEASURED BY THIS RUN"
COUNTS_ECHO = 'echo "api gate: $(echo "$SUMMARY" | head -1)"'
SUMMARY_TAIL_ECHO = 'echo "$SUMMARY" | sed'


def _lines() -> list[str]:
    return SCRIPT.read_text(encoding="utf-8").splitlines()


def _index(lines: list[str], needle: str) -> int:
    for i, line in enumerate(lines):
        if needle in line:
            return i
    raise AssertionError(f"{needle!r} is not in {SCRIPT}")


def test_the_pre_check_guard_prints_no_counts_and_exits_first() -> None:
    """The counts reach the log only after the guard has had its chance to stop the run."""
    lines = _lines()
    guard = _index(lines, GUARD_MARK)
    first_count = min(_index(lines, COUNTS_ECHO), _index(lines, SUMMARY_TAIL_ECHO))
    assert guard < first_count, (
        f"the pre-check guard is at line {guard + 1} and the chunk counts are printed at line "
        f"{first_count + 1}: a run whose pre-check failed would print both, which is the contradiction "
        "measured on 5e2ef4d9 (run 52641915592)"
    )
    # and the guard must actually stop the run rather than only annotate it
    window = lines[guard : guard + 6]
    assert any(line.strip() == "exit 1" for line in window), (
        "the pre-check guard does not exit: an annotation beside a continued run is a comment with a shell "
        "script around it"
    )


def test_the_guard_covers_both_pre_checks() -> None:
    """A guard that covers one pre-check leaves the other one printing counts over a refused run."""
    lines = _lines()
    guard = lines[_index(lines, GUARD_MARK)]
    # the condition is on the line(s) just above the message; search upward for the `if`
    start = _index(lines, GUARD_MARK)
    condition = ""
    for line in reversed(lines[max(0, start - 6) : start]):
        condition += line
        if line.strip().startswith("if "):
            break
    assert "LINT_DEFS_OK" in condition, condition
    assert "HARNESS_CONTRACT_OK" in condition, condition


def test_no_line_claims_the_chunks_never_ran() -> None:
    """ "before any chunk ran" was false on the run that produced it: the chunks had run, in an earlier attempt."""
    for i, line in enumerate(_lines()):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        assert "before any chunk ran" not in line, (
            f"{SCRIPT}:{i + 1} prints 'before any chunk ran'. On 5e2ef4d9 the state file held 225 measured "
            "chunks from an earlier attempt of the same tree, so that sentence was false; the guard says "
            "what is true instead - nothing was measured BY THIS RUN"
        )
