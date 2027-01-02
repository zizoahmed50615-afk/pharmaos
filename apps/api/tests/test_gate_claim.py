"""
The claim the API gate writes before it measures, and the three answers a reader can give.

WHY THIS FILE EXISTS. Measured 28 Dec 2026 on 05b8bfac: the register read the API gate's record ref
at 18:42-18:53 and found no certificate for that sha; the gate's own run finished at 18:50 and wrote
gate-verdicts/05b8bfac....green.txt afterwards. The row was red about a tree that was fine, and it
could not tell that red from the red of a gate nobody started - one is a race with a 34-minute
sibling run, the other is a gate that never ran.

The claim is the missing half: the gate writes gate-claims/<sha>.claim.txt when it STARTS, naming
its run and its own ceiling, and the reader answers

certificate present                  -> green      (unchanged) claim present, inside its ceiling
-> pending    (NOT MEASURED, naming the run) claim present, past its ceiling      -> red
(claimed and never produced) neither                              -> red        (unchanged)

The last arm is what stops a dead run from leaving a row that says "in flight" for ever, which is
worse than a red because it looks like work.

Every refusal here is paired with the arm that proves the same code accepts the good input, because
a check that refuses everything and a check that accepts everything both pass a one-armed test.

"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gate_last_green import CLAIM_DIR, RECORD_REF, _claim_expiry, _claim_for  # noqa: E402
from write_gate_claim import claim_text, parse_claim  # noqa: E402

SHA = "05b8bfac726cf285d40b1ac41e9f75c8edbc69f8"


def test_a_claim_round_trips_through_the_parser_the_reader_uses() -> None:
    text = claim_text(SHA, "52355780099", 90)
    parsed = parse_claim(text)
    assert parsed["sha"] == SHA
    assert parsed["run_id"] == "52355780099"
    assert parsed["ceiling_minutes"] == "90"
    written = parsed["written_at"]
    expires = parsed["expires_at"]
    assert written < expires
    assert _claim_expiry(parsed) is not None


@pytest.mark.parametrize("bad", ["05b8bfac", "", "z" * 40, SHA.upper()])
def test_a_claim_refuses_anything_that_is_not_a_commit_sha(bad: str) -> None:
    with pytest.raises(SystemExit):
        claim_text(bad, "1", 90)
    # the positive control, in the same test: the same call with a real sha does not refuse
    assert parse_claim(claim_text(SHA, "1", 90))["sha"] == SHA


def test_a_claim_refuses_a_run_it_cannot_name() -> None:
    for blank in ("", "   "):
        with pytest.raises(SystemExit):
            claim_text(SHA, blank, 90)
    assert parse_claim(claim_text(SHA, "1", 90))["run_id"] == "1"


@pytest.mark.parametrize("ceiling", [0, -1])
def test_a_claim_refuses_a_ceiling_that_would_never_expire(ceiling: int) -> None:
    with pytest.raises(SystemExit):
        claim_text(SHA, "1", ceiling)
    assert parse_claim(claim_text(SHA, "1", 90))["ceiling_minutes"] == "90"


def test_the_parser_refuses_a_partial_claim() -> None:
    complete = claim_text(SHA, "1", 90)
    for field in (
        "sha",
        "run_id",
        "written_at",
        "expires_at",
        "tip_at_claim",
        "tip_checked_at",
    ):
        stripped = "\n".join(
            line for line in complete.splitlines() if not line.startswith(f"{field}:")
        )
        with pytest.raises(ValueError):
            parse_claim(stripped)
    assert parse_claim(complete)["sha"] == SHA


def _git(cwd: Path, *args: str) -> str:
    # A CHILD WITH NO DEADLINE IS A SILENCE. This helper was the first violation of a rule the
    # repository already had: tests/test_no_unbounded_subprocess.py scans every subprocess call
    # under tests/ and refuses a new one without a timeout (recorded at 0). It caught its own
    # author's helper on 29 Dec 2026, in the API gate, chunk 120. A git call on a tmp_path
    # repository finishes in milliseconds, so this deadline can only fire on a hang.
    return subprocess.run(
        ["git", "-c", "user.email=claim@test", "-c", "user.name=claim", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()


def test_the_reader_reads_the_claim_from_the_ref_and_only_for_its_own_sha(tmp_path: Path) -> None:
    """
    The positive control and the negative in one test: the claim is read for the sha it names, and a
    different sha on the same ref reads as unclaimed rather than borrowing its neighbour's answer.

    """
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "code.py").write_text("x = 1\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    base = _git(tmp_path, "rev-parse", "HEAD")

    (tmp_path / CLAIM_DIR).mkdir()
    (tmp_path / CLAIM_DIR / f"{SHA}.claim.txt").write_text(
        claim_text(SHA, "52355780099", 90), encoding="utf-8"
    )
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "the claim")
    _git(tmp_path, "branch", RECORD_REF, "HEAD")
    _git(tmp_path, "reset", "-q", "--hard", base)

    claim = _claim_for(tmp_path, SHA)
    assert claim is not None
    assert claim["run_id"] == "52355780099"
    assert _claim_for(tmp_path, "0" * 40) is None


def test_the_claim_ceiling_is_the_ceiling_the_job_declares() -> None:
    """
    A claim outliving the job it names is a row that says "in flight" after the runner is gone, so
    the number in the claim and the job's own timeout-minutes have to be the same number. This is
    the test that fails when one of them moves.
    """
    text = (REPO / ".github" / "workflows" / "gate-image.yml").read_text(encoding="utf-8")
    job = text.split("gate-in-image:", 1)[1]
    declared = re.search(r"timeout-minutes:\s*(\d+)", job)
    claimed = re.search(r"--ceiling-minutes\s+(\d+)", job)
    assert declared is not None, "gate-in-image declares no timeout-minutes"
    assert claimed is not None, "the claim step passes no --ceiling-minutes"
    assert claimed.group(1) == declared.group(1), (
        f"the claim's ceiling is {claimed.group(1)} minutes and the job's timeout is "
        f"{declared.group(1)}: a claim that outlives its own run reads as in flight for ever"
    )


# ---- THE TIP STAMP: three states, and each one has its own arm ----
#
# WHY. A claim written by a job that starts five minutes after the relevance job can describe a
# tree the tip has already left. Measured 30 Dec 2026 on run 52761534162: relevance passed
# 13:40:39, the gate job started 13:45:31, the tip moved 13:43:02. The claim then read as
# in-flight evidence about the tip.

OTHER = "0" * 39 + "1"


def test_a_claim_that_names_its_own_sha_as_the_tip_round_trips() -> None:
    text = claim_text(SHA, "1", 90, tip=SHA, tip_checked_at="2026-12-30T13:45:31Z")
    parsed = parse_claim(text)
    assert parsed["tip_at_claim"] == SHA
    assert parsed["tip_checked_at"] == "2026-12-30T13:45:31Z"


def test_a_claim_refuses_a_tip_that_contradicts_its_sha() -> None:
    """THE ARM THE REFUSAL EXISTS FOR. A claim on a superseded tree is not evidence about the
    tip, so the writer will not produce one - the gate job fails fast before it gets here - and
    the positive control in the same test proves the same call accepts a claim whose stamp agrees.
    """
    with pytest.raises(SystemExit):
        claim_text(SHA, "1", 90, tip=OTHER, tip_checked_at="2026-12-30T13:45:31Z")
    assert parse_claim(claim_text(SHA, "1", 90, tip=SHA, tip_checked_at="t"))["tip_at_claim"] == SHA


def test_a_claim_that_could_not_read_the_tip_says_so_and_is_still_a_claim() -> None:
    """The third state: a rate limit or a network blip must not stop the gate measuring. The claim
    then says `unchecked`, which is a fact a reader can act on, rather than a silent guess."""
    parsed = parse_claim(claim_text(SHA, "1", 90))
    assert parsed["tip_at_claim"] == "unchecked"
    assert parsed["tip_checked_at"] == "-"
    assert parsed["sha"] == SHA


def test_a_claim_naming_a_tip_without_a_clock_is_refused() -> None:
    with pytest.raises(SystemExit):
        claim_text(SHA, "1", 90, tip=SHA, tip_checked_at="")
    assert parse_claim(claim_text(SHA, "1", 90, tip=SHA, tip_checked_at="t"))["tip_at_claim"] == SHA
