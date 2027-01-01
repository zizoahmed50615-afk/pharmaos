"""
The API gate's measured paths, as the reader holds them, are the paths the workflow triggers on.

Measured 28 Dec 2026 on 59d5b97f: the commit changed one file, .github/workflows/design-gates.yml,
and the API gate created no run for it at all - gate-image.yml triggers on supabase/migrations/**,
apps/api/**, Dockerfile.gate and .github/workflows/gate-image.yml, and on nothing else. The
register's row then reported "no certificate ... no claim from a run that is producing one", which
is true and does not say why: the run is not late, it will never exist.

So the row has a fourth answer, and it needs the same list the trigger uses. The list is held in
gate_last_green.py and read from the workflow here, for the reason the target-size state suffixes
are checked against check:bidi's table: a hard-coded copy with no test is how the two separate, and
a row that asks the wrong question is worse than a row that refuses.

"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
WORKFLOW = REPO / ".github" / "workflows" / "gate-image.yml"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gate_last_green import MEASURED_PATHS, RECORD_PATHS, RECORD_REL, VERDICT_REL  # noqa: E402


def workflow_push_paths() -> list[str]:
    """
    The push trigger's paths, from the workflow text: the positives, not the negations.
    """
    text = WORKFLOW.read_text(encoding="utf-8")
    push = text.split("\n  push:", 1)
    assert len(push) == 2, "gate-image.yml has no push trigger"
    block = push[1].split("\n  pull_request:", 1)[0]
    entries = re.findall(r"^\s*-\s*'([^']+)'", block, re.M)
    return [e for e in entries if not e.startswith("!")]


def _normalise(entry: str) -> str:
    """
    A trigger writes a glob and the reader writes a prefix: `apps/api/**` and `apps/api/` name the
    same tree, and the comparison has to be about the tree rather than about the punctuation.
    """
    return entry[:-2] if entry.endswith("/**") else entry


def test_the_reader_holds_exactly_the_paths_the_trigger_measures():
    paths = [_normalise(p) for p in workflow_push_paths()]
    assert paths, "the push trigger lists no paths"
    assert sorted(paths) == sorted(MEASURED_PATHS), (
        "gate-image.yml triggers on "
        f"{sorted(paths)} and gate_last_green.py measures {sorted(MEASURED_PATHS)}: the "
        "row's fourth answer would name the wrong commits as never-triggered"
    )


def test_the_record_paths_are_excluded_from_the_trigger_and_from_the_reader():
    """
    A record commit must not be called 'measured', and the trigger excludes the same two files. If
    either list moves without the other, a record commit starts paying for a run - or the row starts
    claiming one was measured.
    """
    text = WORKFLOW.read_text(encoding="utf-8")
    negations = {e[1:] for e in re.findall(r"^\s*-\s*'(![^']+)'", text, re.M)}
    # SUBSET, NOT EQUALITY: the reader knows a third record - the contrast record - which this
    # workflow's trigger has no business excluding, because the contrast record is not a path the
    # API gate measures. What must hold is that every file the trigger excludes is a file the
    # reader also treats as a record.
    assert negations <= set(RECORD_PATHS), (
        f"the trigger excludes {sorted(negations)} and the reader treats {sorted(RECORD_PATHS)} "
        "as records: a record the trigger excludes but the reader counts as measured would be "
        "named never-triggered"
    )
    api_records = {RECORD_REL, VERDICT_REL}
    assert api_records <= negations, (
        f"the trigger no longer excludes {sorted(api_records - negations)}, so a record commit "
        "pays for a run"
    )
