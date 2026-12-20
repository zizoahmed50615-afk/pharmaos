"""Every rehearsal step must say how it ended.

Run 49308075900: step 5's sale succeeded - "two units at 25.00 total 50.00 (got
50)" - and then the run died with "Rehearsal step completed out of order". The
collecting mode's bookkeeping refused the next step because step 4 had never been
marked: rebuilding the step sections had dropped the one Pass-Step that closed it.

A step with no completion marker is a step the summary cannot count, and the
failure surfaces one step later as an ordering error that names nothing. This test
is the cheap structural check that would have caught it before a fifty-minute run.
"""

from pathlib import Path

REHEARSAL = Path(__file__).resolve().parents[3] / "installer" / "launch-rehearsal.ps1"
COMPLETION_MARKERS = ("Pass-Step", "Mark-Unproven", "Skip-Step")


def _sections() -> dict[int, str]:
    text = REHEARSAL.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    starts: list[tuple[int, int]] = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("Step ") and '"' in stripped:
            head = stripped.split()[1]
            if head.isdigit():
                starts.append((int(head), index))
    sections: dict[int, str] = {}
    for position, (number, start) in enumerate(starts):
        end = starts[position + 1][1] if position + 1 < len(starts) else len(lines)
        sections[number] = "\n".join(lines[start:end])
    return sections


def test_the_rehearsal_declares_its_steps_in_order() -> None:
    assert sorted(_sections()) == list(range(11)), sorted(_sections())


def test_every_step_says_how_it_ended() -> None:
    offenders = [
        number
        for number, body in _sections().items()
        if not any(marker in body for marker in COMPLETION_MARKERS)
    ]
    assert not offenders, (
        "these rehearsal steps have no Pass-Step, Mark-Unproven or Skip-Step before "
        f"the next step starts, so the summary cannot count them: {offenders}"
    )
