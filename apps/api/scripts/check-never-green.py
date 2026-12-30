"""Every test that has been red in every sweep it appears in, and has never once passed.

THE DEFECT THIS EXISTS FOR, measured 30 Dec 2026. Chunk 24 had been red on every sweep anyone could
remember, and the tree had stopped reading it. When it was finally read, the failure was
`relation "audit_log" does not exist` at test_a_reversal_is_dated_in_the_open_period.py:348 - and
behind that, the reason nobody had seen it: the test's first failure was a 403 four lines earlier,
so the assertion the test is NAMED for had never evaluated on any sweep, on any tree, ever. A test
that has always been red is not a test that is measuring something and failing; it may be a test
whose assertion has never run, sitting behind a red everybody learned to skip.

So this reads the verdict record that already exists - `gate-verdicts/` on the `api-gate-record`
ref, one file per commit the gate measured - and lists the tests that have never appeared in
anything but a red line. It costs nothing per push because it is computed from verdicts the gate
already wrote; `record_gate_verdict.py` prints it every time it records one.

WHAT IT IS NOT. A candidate is not a verdict. A genuinely broken test is also red in every sweep it
appears in, and that is the ordinary case; the point of the list is that it is short enough to read
and each entry carries the sweep count and the last failing line, so a person can open one and
answer the only question that matters: did the assertion this test is named for ever run?

THE RULES, and why each one is there:

* TWO SWEEPS, NOT ONE. One red sweep says a test failed once, which is what a red test is for. The
  defect is masking, and masking needs a history: the same test red again after somebody has already
  looked past it.
* A LATER GREEN SWEEP CLEARS IT. A full green sweep means every chunk passed, so the test passed or
  skipped in that tree. A skip is counted separately by the certificate's own skip total and is not
  re-counted here. The limit of this rule is honest: a green sweep whose tree did not contain the
  test would clear it wrongly, and the sha is printed with every candidate so a reader can check
  that instead of trusting the arithmetic.
* ORDER COMES FROM THE FILE, NOT THE DIRECTORY. Verdict files are named by sha, which sorts
  alphabetically and means nothing; each one records when it was written, and that is what orders
  them. A record whose timestamps cannot be read is ordered last rather than silently first.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")
VERDICT = re.compile(r"^verdict: (red|green)$", re.MULTILINE)
# A red verdict's failing chunk with the node id the gate named: "red: 24 (FAILED tests/x.py::y)".
RED = re.compile(r"^red: (\d+) \(FAILED (\S+)\)$", re.MULTILINE)
# "Written 2026-12-30T15:59:03.306734+00:00 by the run..." on a completed verdict of any colour,
# "Recorded by the CI run that certified this commit, at 2026-12-30T13:33:10Z." on a certificate.
WRITTEN = re.compile(r"^# Written (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", re.MULTILINE)
RECORDED = re.compile(r"^# Recorded by .* at (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", re.MULTILINE)
PREFIX = "api gate: NEVER GREEN - "


@dataclass
class Verdict:
    """One commit the gate measured, as the record states it."""

    sha: str
    colour: str
    written: str
    reds: list[tuple[str, str]] = field(default_factory=list)  # (chunk, node id)

    def order(self) -> tuple[str, str]:
        """Written time, then sha - a file with no readable time sorts last, never first."""
        return (self.written or "9999", self.sha)


def parse(name: str, body: str) -> Verdict | None:
    """One verdict file, or None when the file is not a verdict this can read."""
    lines = body.splitlines()
    sha = lines[0].strip() if lines else ""
    if not SHA.match(sha):
        return None
    found = VERDICT.search(body)
    colour = found.group(1) if found else ("green" if name.endswith(".green.txt") else "")
    if colour not in {"red", "green"}:
        return None
    written = ""
    for pattern in (WRITTEN, RECORDED):
        hit = pattern.search(body)
        if hit:
            written = hit.group(1)
            break
    return Verdict(
        sha=sha,
        colour=colour,
        written=written,
        reds=[(chunk, node) for chunk, node in RED.findall(body)],
    )


def from_dir(directory: Path) -> list[Verdict] | None:
    """Every readable verdict in a checkout of the record's `gate-verdicts/` directory.

    None when the directory is not there at all. An empty list means the directory was read and held
    no verdict; the difference matters, because "no test has been red" and "I could not look" print
    the same sentence otherwise, and a reader would believe the first one.
    """
    if not directory.is_dir():
        return None
    verdicts = []
    for path in sorted(directory.glob("*.txt")):
        verdict = parse(path.name, path.read_text(encoding="utf-8"))
        if verdict is not None:
            verdicts.append(verdict)
    return verdicts


def from_ref(repo: Path, ref: str) -> list[Verdict] | None:
    """Every readable verdict on the record ref, through git - the source the register reads.

    None when the ref is not in this clone. A clone that has never fetched the record would
    otherwise report every test as clean, which is the worst possible answer to give a reader.
    """
    git = shutil.which("git")
    if git is None:
        return None

    def run(*args: str) -> str:
        result = subprocess.run(  # noqa: S603 - resolved path, fixed arguments
            [git, "-C", str(repo), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        return result.stdout if result.returncode == 0 else ""

    if run("rev-parse", "--verify", "--quiet", ref) == "":
        return None
    listing = run("ls-tree", "--name-only", ref, "gate-verdicts/")
    if listing == "":
        return None
    verdicts = []
    for path in listing.splitlines():
        path = path.strip()
        if not path.endswith(".txt"):
            continue
        verdict = parse(path, run("show", f"{ref}:{path}"))
        if verdict is not None:
            verdicts.append(verdict)
    return verdicts


@dataclass
class Candidate:
    """A test that has never been in anything but a red line."""

    node: str
    sweeps: int
    last: Verdict
    last_chunk: str
    shas: list[str]


def never_green(verdicts: list[Verdict]) -> tuple[list[Candidate], int, int]:
    """The candidates, the number of verdicts read, and how many tests were red at least once."""
    ordered = sorted(verdicts, key=Verdict.order)
    reds: dict[str, list[tuple[Verdict, str]]] = {}
    for verdict in ordered:
        for chunk, node in verdict.reds:
            reds.setdefault(node, []).append((verdict, chunk))
    greens = [v.written for v in ordered if v.colour == "green"]

    candidates = []
    for node, hits in reds.items():
        first = hits[0][0].written
        # A green sweep later than the first red means the suite went fully green with this test in
        # the tree, so it passed or skipped there and the masking story does not hold.
        if any(green > first for green in greens):
            continue
        if len(hits) < 2:
            continue
        last, chunk = hits[-1]
        candidates.append(
            Candidate(
                node=node,
                sweeps=len(hits),
                last=last,
                last_chunk=chunk,
                shas=[v.sha[:8] for v, _ in hits],
            )
        )
    candidates.sort(key=lambda c: (c.sweeps, c.node), reverse=True)
    return candidates, len(ordered), len(reds)


def unreadable(source: str) -> str:
    """What to print when the record could not be read - never the word "none"."""
    return (
        f"{PREFIX}could not read {source}, so no verdict was examined. This says nothing about any "
        "test: fetch the record ref and run this again before believing anything about it.\n"
    )


def render(candidates: list[Candidate], read: int, ever_red: int) -> str:
    """The summary, in the gate's own voice, so it can be grepped out of a log."""
    if not candidates:
        return (
            f"{PREFIX}none. {ever_red} test(s) have been red at least once across the {read} "
            f"verdict(s) on the record, and every one of them has passed a sweep since.\n"
        )
    out = [
        f"{PREFIX}{len(candidates)} test(s) red in every sweep they appear in, never once passed "
        f"({ever_red} test(s) have been red at least once across {read} verdict(s)):"
    ]
    for candidate in candidates:
        out.append(
            f"{PREFIX}  {candidate.node} - {candidate.sweeps} sweep(s) red, "
            f"last {candidate.last.written or 'at an unreadable time'} on "
            f"{candidate.last.sha[:8]}: red: {candidate.last_chunk} (FAILED {candidate.node})"
        )
        out.append(f"{PREFIX}    the sweeps: {', '.join(candidate.shas)}")
    out.append(
        f"{PREFIX}a candidate is not a verdict. A genuinely broken test is also red every time; "
        "the question to answer is whether the assertion the test is named for has ever run. Read "
        "the "
        "last failing line in the run's artifact before deleting a test or trusting one."
    )
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="the repository holding the record ref")
    parser.add_argument("--ref", default="refs/heads/api-gate-record", help="the record ref")
    parser.add_argument(
        "--dir",
        default=None,
        help="read verdict files from this directory instead of the ref (for tests)",
    )
    args = parser.parse_args(argv)

    source = args.dir or f"{args.ref} in {args.repo}"
    verdicts = from_dir(Path(args.dir)) if args.dir else from_ref(Path(args.repo), args.ref)
    if verdicts is None:
        sys.stdout.write(unreadable(source))
        return 0
    candidates, read, ever_red = never_green(verdicts)
    sys.stdout.write(render(candidates, read, ever_red))
    # NEVER A FAILING EXIT. A list of candidates is a question for a person, not a verdict about the
    # tree - failing a sweep because a test has been red for a while would turn this into one more
    # red everybody learns to skip, which is the defect it exists to find.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
