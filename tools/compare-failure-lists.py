"""Compare two pytest runs of the same tree and fail on a difference nobody declared.

WHY THIS EXISTS. On 22 Dec two runs of one commit reported different failures, and the cause was the
host clock: the CI runner is UTC, the pharmacy is Africa/Cairo, and between 22:00 and 24:00 UTC a test
that computes a date with `date.today()` is a day out while the product's `pharmacy_today()` is not.
Run 1 crossed that boundary mid-run, run 2 did not. Nothing in the suite could see it, because seeing
it means comparing two runs, and the suite only ever ran once.

So the suite runs twice: once as it is, and once with PHARMAOS_FAKE_HOST_DAY_BEHIND=1, which puts the
host a whole day behind the pharmacy. The two failure lists must be identical, except for tests that
declare themselves zone-dependent - and a declaration is a marker in the test, not a comment:

    @pytest.mark.zone_dependent("the case is about DST in the host zone")

A test carrying that marker may differ and is printed as DECLARED rather than failing. Anything else
that differs fails, with the ids, because an unexplained difference between two runs of one tree is a
test whose result depends on the machine rather than on the code.

USAGE
    python tools/compare-failure-lists.py baseline.txt faked.txt [--marker-file declared.txt]
Exit codes: 0 the lists agree (or differ only where declared), 1 they differ, 2 a list could not be read.
"""

from __future__ import annotations

import argparse
import pathlib
import sys


def read_ids(path: pathlib.Path) -> set[str]:
    """Test ids, one per line, blank lines and '#' comments ignored."""
    if not path.is_file():
        print(f"REFUSING a verdict: {path} does not exist", file=sys.stderr)
        raise SystemExit(2)
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline")
    parser.add_argument("faked")
    parser.add_argument("--marker-file", default=None)
    args = parser.parse_args()

    baseline = read_ids(pathlib.Path(args.baseline))
    faked = read_ids(pathlib.Path(args.faked))
    declared = read_ids(pathlib.Path(args.marker_file)) if args.marker_file else set()

    only_baseline = sorted(baseline - faked)
    only_faked = sorted(faked - baseline)
    unexplained = [i for i in only_baseline + only_faked if i not in declared]
    explained = [i for i in only_baseline + only_faked if i in declared]

    for test_id in explained:
        print(f"DECLARED  {test_id}  (zone-dependent, may differ between the two runs)")
    for test_id in unexplained:
        where = "fails only in the baseline run" if test_id in only_baseline else "fails only in the faked run"
        print(f"DIFFERS   {test_id}  {where}")

    print(
        f"\nbaseline {len(baseline)} failed | faked {len(faked)} failed | "
        f"declared {len(explained)} | unexplained {len(unexplained)}"
    )
    if unexplained:
        print(
            "FAIL  a test's result depends on the host clock: it fails in one of the two runs and "
            "not the other, and it does not declare itself zone-dependent.",
            file=sys.stderr,
        )
        return 1
    print("PASS  the two runs agree, or differ only where a test declared that it may")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
