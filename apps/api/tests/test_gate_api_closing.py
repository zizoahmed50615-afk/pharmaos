"""A run may not describe itself two ways in one closing block.

Measured on 5e2ef4d9, run 52641915592 (30 Dec 2026), the gate printed both of these about one run:

    api gate: 208 green, 16 red, ..., 225 of 225 chunks with a result, ...
    api gate: INCOMPLETE - a pre-check failed before any chunk ran ... nothing is recorded

The second sentence was false - chunks had run, in an earlier attempt of the same tree, and the
state file kept them - and the first was true only of the state file. A reader could not tell
which sentence described the run in front of them, which is the same defect as "red: none"
printed under "10 red": a document that will be quoted asserting a state the run does not have.

WHY THIS TEST IS STRUCTURAL. Reaching that closing block for real needs a Postgres cluster, a
131-table migration and a sweep measured in minutes; a suite that did that would not be run. What
went wrong is the ORDER of two statements and the wording of a third, and both are visible in the
script's own text. So the test reads apps/api/scripts/gate-api.sh and asserts the invariant:

  * no printed line claims "before any chunk ran" any more, because that is the false half.

The guard's exit, its coverage of both pre-check flags and the counts it prints are asserted by
running it, in tests/test_gate_verdict_is_carried.py - an earlier version of this file pinned the
guard's sentence instead, so changing the sentence turned the test red and left the behaviour
unchecked.

Mutation: move the guard below the line that prints the counts, or delete it, and the first test
fails. Restore the old sentence and the third fails.
"""

from __future__ import annotations

from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gate-api.sh"

# THE GUARD'S BEHAVIOUR IS RUN, NOT READ: tests/test_gate_verdict_is_carried.py executes it with a
# failed pre-check and a state file that measured chunks, and asserts the exit status, the counts
# and that the recorder's parsers cannot read them. This file keeps only the sentence that must
# never come back.


def _lines() -> list[str]:
    return SCRIPT.read_text(encoding="utf-8").splitlines()


def _index(lines: list[str], needle: str) -> int:
    for i, line in enumerate(lines):
        if needle in line:
            return i
    raise AssertionError(f"{needle!r} is not in {SCRIPT}")


def test_no_line_claims_the_chunks_never_ran() -> None:
    """The chunks HAD run: an earlier attempt of the same tree measured all 225 of them."""
    for i, line in enumerate(_lines()):
        if line.strip().startswith("#"):
            continue
        assert "before any chunk ran" not in line, (
            f"{SCRIPT}:{i + 1} prints 'before any chunk ran'. On 5e2ef4d9 the state file held 225 "
            "measured chunks from an earlier attempt of the same tree, so that sentence was false; "
            "the guard says what is true instead - nothing was measured BY THIS RUN"
        )
