"""
Three ways a gate run can end without saying so, and the text that has to forbid each.

Run 52659367553 measured all 228 chunks - 219 green, 9 red - and then refused to print a closing
line because a pre-check failed. The recorder found nothing, and the step named "Carry the
completed verdict back, red or green" reported SUCCESS over a run with nine red chunks: nothing
reached the record, and the landing sha kept a green step and no verdict. The same morning the CI
judge fetched api-gate-record once before its wait loop, so it never saw the claim written during
the wait, and it printed "the certificate is red" - a cause it had not read (run 52659367483, job
162963534940).

The three sentences these tests hold down are the ones that failed: a step that cannot report
success without a verdict, a judge that re-reads the record on every iteration, and a refused
pre-check that still says what the state file holds without letting the recorder read it as this
run's verdict.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
IMAGE = REPO / ".github" / "workflows" / "gate-image.yml"
CI = REPO / ".github" / "workflows" / "ci.yml"
GATE = REPO / "apps" / "api" / "scripts" / "gate-api.sh"


def _segment(text: str, start: str, end: str) -> str:
    assert start in text, f"the text no longer contains {start!r}"
    after = text.split(start, 1)[1]
    assert end in after, f"the text after {start!r} has no {end!r}"
    return after.split(end, 1)[0]


def test_a_recorder_that_produced_nothing_fails_the_step_that_carries_it_back():
    """
    The non-zero path used to print "nothing carried back" and exit 0. A sweep that measured and
    then could not say so is a failure of the gate, and a green step over it is the false success
    this lane exists to stop.
    """
    block = _segment(IMAGE.read_text(), 'if [ "$verdict_status" != "0" ]; then', "\n          fi\n")
    assert "exit 0" not in block, (
        "the carry-back step still exits 0 when the recorder produced no verdict: a run that "
        "measured nothing, or measured and refused to say so, would be carried back as success"
    )
    assert "exit 1" in block, "the carry-back step must fail when there is no verdict to carry"
    assert "::error" in block, "a failed carry-back has to say why in the run's annotations"


def test_the_judge_re_reads_the_record_on_every_iteration():
    """
    A claim is written by the work the judge waits for. A ref read once, before the loop, is the
    ref as it was before that work - and the reader answers "no certificate and no claim" about it.
    """
    text = CI.read_text()
    loop = _segment(text, "          while :; do\n", "python3 apps/api/scripts/gate_last_green.py")
    assert 'git fetch --no-tags origin "+refs/heads/${RECORD_REF}' in loop, (
        "the wait loop does not re-fetch the record ref before reading it, so a claim written "
        "during the wait is invisible to the judge"
    )
    assert "Refusing to judge a stale record" in loop, (
        "a failed re-fetch must stop the judge rather than leave it reading the copy from before "
        "the wait"
    )


def test_a_red_with_no_certificate_is_not_announced_as_a_red_certificate():
    """
    The reader prefixes every sentence with its state, so "RED, and the ref holds no certificate
    for this sha" arrives looking exactly like "RED, a certificate exists and the tree is not
    green". The first is a wait; only the second ends the wait as a result.
    """
    text = CI.read_text()
    not_triggered = text.find('*"holds no certificate for"*')
    red = text.find("              RED*)")
    assert not_triggered != -1, (
        "the judge has no arm for a red that names no certificate: it will call an unmeasured "
        "tree a red certificate, which is the false cause it printed on 30 Dec 2026"
    )
    assert red != -1 and not_triggered < red, (
        "the 'no certificate' arm must come before the RED arm, or RED swallows it"
    )


def test_a_refused_pre_check_says_what_the_state_file_holds_and_the_recorder_cannot_read_it():
    """
    The first guard printed its sentence and nothing else, which hid a complete sweep: no counts,
    no red list, no closing line. The numbers come back attributed, and the attribution is what
    keeps the recorder from writing them as this attempt's verdict.
    """
    text = GATE.read_text()
    guard = _segment(text, "NOTHING WAS MEASURED BY THIS RUN", "exit 1")
    assert "api gate: state file: " in guard, (
        "a refused pre-check hides what the state file measured; the log has to say what it holds "
        "and whose measurement it is"
    )
    assert "sed '$d' | tail -n +2" in guard, "the red chunk names are not printed at all"
    # The recorder anchors its parsers at line start on the exact closing shapes. A prefixed counts
    # line and an indented red list must match neither, or a refused run gets recorded as a verdict.
    summary = re.compile(
        r"^api gate: (\d+) green, (\d+) red, .* (\d+) of (\d+) chunks with a result"
    )
    reds = re.compile(r"^api gate: (\d+) chunks are red: (.+)$")
    lines = (
        "api gate: state file: 219 green, 9 red, 1 slow, 228 of 228 chunks with a result",
        "  api gate: 9 chunks are red: 42 branch_isolation",
    )
    for line in lines:
        assert not summary.match(line) and not reds.match(line), (
            f"the attributed line {line!r} is still parseable as this run's verdict"
        )


def test_a_declared_boundary_is_also_in_the_ratchet():
    """
    DECLARED_BOUNDARIES is half a record and the ratchet JSON is the other half, and on 30 Dec 2026
    only the first was written: the boundary entry said what the walk could not read, the ratchet
    did not name the route, and chunk 174 stayed red on a tree that already carried the fix -
    ".../statement ... is not in the ratchet: name it there with the reason". A boundary that exists
    in one of the two places is a boundary the gate cannot see.
    """
    import json

    from pharmaos_api.response_key_audit import DECLARED_BOUNDARIES

    ratchet = json.loads(
        (REPO / "apps" / "api" / "tests" / "response_model_key_ratchet.json").read_text(
            encoding="utf-8"
        )
    )
    named = {entry["route"] for entry in ratchet.get("unreadable", [])}
    missing = sorted(set(DECLARED_BOUNDARIES) - named)
    assert not missing, (
        f"{missing} carry a declared boundary in response_key_audit.py and no entry in "
        "response_model_key_ratchet.json: the route answers a verdict the ratchet does not accept, "
        "so the check fails on a tree that already carries the boundary"
    )
