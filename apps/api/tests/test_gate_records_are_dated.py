"""A record without the commit it was measured at is not a record, and no gate may read one.

Measured 30 Dec 2026: tools/design-rules/check-dynamic-keys.mjs wrote
`measured_at: process.env.GATE_SHA ?? 'unrecorded'`, and nothing in the repository ever set GATE_SHA - so
every record that gate has written says "unrecorded", and its read path then called that "an unknown sha"
and compared against it anyway. tools/design-rules/check-state-pages.mjs wrote a real sha but its read
path accepted a file whose measured_at was missing. Both are a green row off a number nobody can attribute
to a tree, which is the "red: none" defect wearing a different coat.

Four gates in the same tree already refuse this: check-target-size.mjs:1460, sweep-nested-reads.mjs:142,
check-title-facts.mjs:140, check-three-states.mjs:325. The two stragglers now refuse too, on both sides:
the write falls back to the commit git can name (or exits 78 when git cannot name one), and the read
refuses a record that carries no date (exit 2).

WHY THIS TEST IS STRUCTURAL. Running either gate for real needs the whole repository around it - they
resolve the tree from their own path and scan it - so a test that ran them would have to mutate the checked
in ratchet files or copy the tree. The invariant is textual: no gate may invent a date, every gate that
reads a dated record must refuse an undated one, and the set of gates that do this may not shrink. The
behaviour was proved by hand on 30 Dec 2026 and the proof is in the commit message: an undated
dynamic-keys record exits 2 with "the record carries no measured_at (it says \"unrecorded\")", an undated
state-pages ratchet exits 2, and both run clean on their real, dated records.

Mutation: restore `?? 'unrecorded'` and the first test fails; delete either refusal and the second or third
fails; delete one of the four older refusals and the last fails.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DYNAMIC_KEYS = REPO / "tools" / "design-rules" / "check-dynamic-keys.mjs"
STATE_PAGES = REPO / "tools" / "design-rules" / "check-state-pages.mjs"

# The four that already refused before this change, and the file each lives in. The set may only grow.
ALREADY_DATED = [
    (REPO / "apps" / "web" / "harness" / "check-target-size.mjs", "measured_at_commit"),
    (REPO / "apps" / "web" / "harness" / "sweep-nested-reads.mjs", "measured_at_commit"),
    (REPO / "apps" / "web" / "scripts" / "check-title-facts.mjs", "measured_at_commit"),
    (REPO / "apps" / "web" / "scripts" / "check-three-states.mjs", "measured_at_commit"),
]


def test_no_gate_invents_a_date() -> None:
    """'unrecorded' was written by the only gate that could not name a commit, and nothing ever set it."""
    code = "\n".join(
        line
        for line in DYNAMIC_KEYS.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("//")
    )
    assert "?? 'unrecorded'" not in code, (
        "check-dynamic-keys.mjs can still WRITE the word 'unrecorded' as if it were a date. A record "
        "without a commit is a number without provenance, and a green row off it cannot be attributed. "
        "(The literal still appears in the read-side refusal, which must recognise the old records.)"
    )
    assert (
        "GATE_SHA ?? gitSha()" in code
    ), "the write side must fall back to the commit git can name, not to a placeholder"


def test_dynamic_keys_refuses_an_undated_record() -> None:
    text = DYNAMIC_KEYS.read_text(encoding="utf-8")
    assert (
        "the record carries no measured_at" in text
    ), "check-dynamic-keys.mjs does not refuse an undated record on the read side"
    at = text.index("the record carries no measured_at")
    window = text[at : at + 900]
    assert "process.exit(2)" in window, "the refusal must stop the run, not annotate it"


def test_state_pages_refuses_an_undated_ratchet() -> None:
    text = STATE_PAGES.read_text(encoding="utf-8")
    assert (
        "carries no measured_at" in text
    ), "check-state-pages.mjs accepts a ratchet with no measured_at and compares against it"
    at = text.index("carries no measured_at")
    window = text[at : at + 900]
    assert "process.exit(2)" in window, "the refusal must stop the run, not annotate it"


def test_the_gates_that_already_refused_still_do() -> None:
    """The set of gates that refuse an undated baseline may grow, never shrink."""
    pattern = re.compile(r"!\s*[A-Za-z_$][\w$]*\." + ALREADY_DATED[0][1] + r"\b")
    missing = [
        str(path.relative_to(REPO))
        for path, field in ALREADY_DATED
        if not pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert (
        not missing
    ), f"these gates no longer refuse a baseline with no {ALREADY_DATED[0][1]}: {missing}"
