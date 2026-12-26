"""TWO QUESTIONS ABOUT THE API GATE'S LAST VERDICT, AND THEY ARE NOT THE SAME QUESTION.

The gate writes the commit of its last full green run into gate-api-last-green.txt. On 25 Dec 2026
that record named a commit from two days earlier while two real defects sat in the tree, and the
register counted the gate as running.

  verdict(repo)    THE STRICT CLAIM, for the register: is the certified sha HEAD? The certificate is
                   produced by a run that happens AFTER the commit exists, so this is false by
                   construction at land time on every commit. That is why it is the register's
                   question and not a test's: a tree whose last completed verdict is on another
                   commit is not a gated tree, and the register is where that is asserted.

  freshness(repo)  THE INVARIANT, for the suite: does a completed verdict exist within the last 24
                   hours, naming a commit that is an ANCESTOR of HEAD? This can pass on an ordinary
                   commit and it fails for the failure that actually happened - the gate not running
                   for a day. It can never be satisfied by skipping.

Stdlib only, no database: the register has neither a cluster nor the API's dependencies, and a
verdict that cannot be read must not be mistaken for a passing one.

    python3 apps/api/scripts/gate_last_green.py            # strict, exit 0 green / 1 red
    python3 apps/api/scripts/gate_last_green.py --freshness # invariant, exit 0 fresh / 1 stale
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")
RECORD_REL = "apps/api/scripts/gate-api-last-green.txt"
FRESH_HOURS = 24


def _git(repo: Path, *args: str) -> str | None:
    git = shutil.which("git")
    if git is None:
        return None
    result = subprocess.run(  # noqa: S603 - resolved path, fixed arguments
        [git, "-C", str(repo), *args], capture_output=True, text=True, check=False, timeout=30
    )
    return result.stdout.strip() if result.returncode == 0 else None


def _git_ok(repo: Path, args: list[str]) -> bool:
    git = shutil.which("git")
    if git is None:
        return False
    result = subprocess.run(  # noqa: S603 - resolved path, fixed arguments
        [git, "-C", str(repo), *args], capture_output=True, text=True, check=False, timeout=30
    )
    return result.returncode == 0


def recorded(repo: Path) -> str:
    """The certified commit: the FIRST line of the record, and nothing below it.

    The notes under the first line are not part of the sha. The test used to read the whole file,
    the record gained notes under its sha, and the test went red on a tree whose record named
    exactly the commit under test. Two readers of one file must agree on its shape.
    """
    path = repo / RECORD_REL
    if not path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[0].strip() if lines else ""


def when(repo: Path, sha: str) -> str:
    return _git(repo, "log", "-1", "--format=%cI", sha) or "a commit not in this history"


def recorded_at(repo: Path) -> dt.datetime | None:
    """When the certificate was WRITTEN: the last commit that touched the record file.

    The certified commit's own date is when the code was written, which can be days before the gate
    ran on it. The record file's commit is the run's own timestamp, and it is what freshness means.
    """
    stamp = _git(repo, "log", "-1", "--format=%cI", "--", RECORD_REL)
    if not stamp:
        return None
    try:
        return dt.datetime.fromisoformat(stamp)
    except ValueError:
        return None


def is_ancestor(repo: Path, sha: str) -> bool:
    return _git_ok(repo, ["merge-base", "--is-ancestor", sha, "HEAD"])


def record_commit_for(repo: Path, head: str, certified: str) -> bool:
    """Is HEAD the commit that CARRIES the certificate for `certified`?

    Writing the record changes the tree, so the commit that carries it can never be the commit the
    record names. The shape is narrow on purpose: HEAD's parent must be the certified sha, and
    HEAD's whole diff against it must be the record file.
    """
    parent = _git(repo, "rev-parse", f"{head}^")
    if parent != certified:
        return False
    changed = _git(repo, "diff", "--name-only", f"{certified}..{head}")
    if changed is None:
        return False
    return [line.strip() for line in changed.splitlines() if line.strip()] == [RECORD_REL]


def verdict(repo: Path) -> tuple[str, str]:
    """THE REGISTER'S QUESTION. ('green' | 'red' | 'carried', sentence)."""
    certified = recorded(repo)
    if not certified:
        return (
            "red",
            f"{RECORD_REL} is missing or empty: no full green gate run has ever been recorded, so "
            "nothing here has been proved by the gate.",
        )
    head = _git(repo, "rev-parse", "HEAD")
    if not head:
        return "red", "cannot establish which commit this is: no git, or no checkout."
    if not SHA.match(certified):
        return (
            "red",
            f"the record's first line is not a 40-character lowercase sha: {certified[:80]!r}.",
        )
    if not is_ancestor(repo, certified):
        return (
            "red",
            f"the record names {certified[:12]}, which is not a commit in this repository's "
            "history: the record was copied from another tree.",
        )
    if head.startswith(certified) or certified.startswith(head):
        return (
            "green",
            f"the record names this commit ({certified[:12]}), certified {when(repo, certified)}",
        )
    if record_commit_for(repo, head, certified):
        return (
            "carried",
            f"this commit ({head[:12]}) carries nothing but the last-green record for "
            f"{certified[:12]}: the certificate belongs to its parent.",
        )
    return (
        "red",
        f"this tree is not gated: the API gate's last completed verdict is on {certified[:12]}, "
        f"certified {when(repo, certified)}, and HEAD is {head[:12]}. A run on this commit has "
        "not completed yet.",
    )


def freshness(repo: Path, *, now: dt.datetime | None = None) -> tuple[bool, str]:
    """THE SUITE'S QUESTION: a completed verdict within 24 hours, on an ancestor of HEAD."""
    certified = recorded(repo)
    if not certified:
        return False, f"{RECORD_REL} is missing: no full green gate run has ever been recorded."
    head = _git(repo, "rev-parse", "HEAD")
    if not head:
        return False, "cannot establish which commit this is: no git, or no checkout."
    if not SHA.match(certified):
        return False, f"the record's first line is not a 40-character lowercase sha: {certified!r}."
    if not is_ancestor(repo, certified):
        return False, (
            f"the record names {certified[:12]}, which is not an ancestor of HEAD: the "
            "certificate is about a commit this history does not contain."
        )
    stamped = recorded_at(repo)
    if stamped is None:
        return False, f"cannot date {RECORD_REL}: it has no commit in this history."
    # dt.timezone.utc EXISTS ONLY FROM PYTHON 3.11, and this file is stdlib-only on purpose so it can run anywhere
    # the register runs. On an older interpreter the freshness arm crashed with AttributeError instead of
    # answering - measured on the lane box, whose python3 is older than the runner's 3.12. timezone.utc is
    # the same value and it has been there since 3.2.
    current = now or dt.datetime.now(dt.timezone.utc)
    age = current - stamped.astimezone(dt.timezone.utc)
    hours = age.total_seconds() / 3600
    if hours > FRESH_HOURS:
        return False, (
            f"the API gate has not produced a completed verdict in {hours:.1f} hours: the last one "
            f"was recorded {stamped.isoformat()} for {certified[:12]}. A gate nobody ran is not a "
            "passing gate."
        )
    return True, (
        f"the last completed verdict was recorded {hours:.1f} hours ago for {certified[:12]}, "
        "which is an ancestor of HEAD"
    )


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[3]
    if "--freshness" in sys.argv:
        ok, sentence = freshness(root)
    else:
        state, sentence = verdict(root)
        ok = state in ("green", "carried")
        sentence = f"{state.upper()}  {sentence}"
    print(sentence)
    sys.exit(0 if ok else 1)
