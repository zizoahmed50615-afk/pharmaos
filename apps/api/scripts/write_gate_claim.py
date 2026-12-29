"""
CLAIM THE CERTIFICATE BEFORE MEASURING, SO "IN FLIGHT" AND "NEVER RAN" ARE NOT THE SAME ANSWER.

Measured 28 Dec 2026 on 05b8bfac: the register read the API gate's record at 18:42-18:53 and found
no certificate for the sha; the gate's own run finished at 18:50 and wrote
gate-verdicts/05b8bfac....green.txt to the ref afterwards. The row was red, and the tree was fine.
The row could not tell that red from the red of a gate nobody started, and those are different
facts: one is a race with a 34-minute sibling run, the other is a gate that never ran.

The distinction needs no token and no API call, because the record ref can carry both halves:

gate-claims/<sha>.claim.txt     written when the run STARTS, naming the run and its own ceiling
gate-verdicts/<sha>.green.txt   written when a full green sweep COMPLETES

A reader that finds the second is green. A reader that finds the first and not the second is NOT
MEASURED, naming the run. A reader that finds neither is red. And a claim that is older than the
ceiling it declares, with no certificate beside it, is red again - a run that died must not leave a
row saying "in flight" for ever, because that is worse than a red: it is a red that looks like work.

The claim carries its own expiry because the writer is the only party that knows its job's timeout
(gate-image.yml's gate-in-image job). A reader that computed the ceiling itself would be guessing at
a number that lives in the workflow.

python3 apps/api/scripts/write_gate_claim.py --sha <40 hex> --run-id <id> --ceiling-minutes 90 \
--out gate-claims/<sha>.claim.txt

"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")
CLAIM_DIR = "gate-claims"


def claim_text(
    sha: str, run_id: str, ceiling_minutes: int, *, now: dt.datetime | None = None
) -> str:
    """
    The claim's bytes. Refuses anything that would make the claim unreadable or unbounded.
    """
    if not SHA.match(sha):
        raise SystemExit(f"refusing to write a claim: {sha!r} is not a 40-character commit sha")
    if not run_id.strip():
        raise SystemExit(
            "refusing to write a claim with no run id: a claim that cannot name its run "
            "cannot tell a reader which run to look at"
        )
    if ceiling_minutes <= 0:
        raise SystemExit(
            f"refusing to write a claim with ceiling {ceiling_minutes}: a claim with no "
            "ceiling would read as in-flight for ever"
        )
    written = now or dt.datetime.now(dt.UTC)
    expires = written + dt.timedelta(minutes=ceiling_minutes)
    return (
        f"sha: {sha}\n"
        f"run_id: {run_id.strip()}\n"
        f"written_at: {written.replace(microsecond=0).isoformat()}\n"
        f"expires_at: {expires.replace(microsecond=0).isoformat()}\n"
        f"ceiling_minutes: {ceiling_minutes}\n"
    )


def parse_claim(text: str) -> dict[str, str]:
    """
    Read a claim back. Every field is required: a partial claim is not a claim.
    """
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    missing = [k for k in ("sha", "run_id", "written_at", "expires_at") if not fields.get(k)]
    if missing:
        raise ValueError(f"claim is missing {', '.join(missing)}")
    return fields


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--ceiling-minutes", required=True, type=int)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    text = claim_text(args.sha, args.run_id, args.ceiling_minutes)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(
        f"claimed {args.sha[:12]} for run {args.run_id}: {out} expires at "
        f"{parse_claim(text)['expires_at']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
