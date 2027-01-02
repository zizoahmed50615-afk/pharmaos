"""TWO QUESTIONS ABOUT THE API GATE'S LAST VERDICT, AND THEY ARE NOT THE SAME QUESTION.

The gate writes the commit of its last completed verdict into gate-api-last-green.txt, and a
verdict is called a FULL GREEN only when its certificate records zero skipped tests. On 25 Dec 2026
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

    python3 apps/api/scripts/gate_last_green.py            # strict, exit 0 green / 1 red / 78 in
    flight
    python3 apps/api/scripts/gate_last_green.py --freshness # invariant, exit 0 fresh / 1 stale
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

# The claim's writer and its reader share one parser: two parsers would drift, and a claim the
# reader
# cannot parse reads as no claim at all - the failure this whole change exists to end.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from write_gate_claim import (
    parse_claim,
)  # noqa: E402 - a sibling script, not an installed package

SHA = re.compile(r"^[0-9a-f]{40}$")
RECORD_REL = "apps/api/scripts/gate-api-last-green.txt"
# THE SECOND RECORD, AND WHY THE SUITE NEEDS IT. The green record needs a full green
# sweep, and one of the chunks that can be red is the freshness test itself - so a tree with any red
# chunk could never refresh the record that would let that test pass. Measured 27 Dec 2026 on
# 2f3e1adf: 211 green, 3 red (77, 95, 119), and 95 is this test. The verdict record carries the
# answer to the question this suite actually asks - did the gate COMPLETE on an ancestor within a
# day, and what did it say - while the green record keeps the register's stricter claim.
VERDICT_REL = "apps/api/scripts/gate-api-last-verdict.txt"
FRESH_HOURS = 24
# THE RECORD DOES NOT LIVE ON THE BRANCH ANY MORE, BECAUSE THE BRANCH MOVES UNDER IT. Measured
# 27 Dec 2026 on run 52166030054: the gate completed, named its tree, and the carry-back step died
# on
# `git push origin HEAD:${GITHUB_REF_NAME}` because a push had landed while it was measuring - so a
# completed verdict could not be recorded at all, and the register would have read that as no
# verdict.
# The gate now also writes one record per measured commit on a ref it owns, keyed by the sha the run
# measured, and these readers consult it. A verdict names a commit; it does not need to be attached
# to
# a moving branch to be readable.
# THE REF IS A PARAMETER SO A PROOF CAN USE A THROWAWAY ONE. The fixture that proves the reader must
# not
# write to the ref every other reader reads: on 31 Dec 2026 a proof wrote a fabricated verdict to
# refs/heads/api-gate-record while a design run was reading it, and nothing corrupted only because
# that
# run died in its relevance job. PHARMAOS_RECORD_REF lets the proof point at its own ref instead.
RECORD_REF = os.environ.get("PHARMAOS_RECORD_REF", "api-gate-record")
RECORD_DIR = "gate-verdicts"

# THE RECORD PATHS A COMMIT MAY CARRY, AND NOTHING ELSE - FROZEN 28 DEC 2026. This list can now only
# describe HISTORY: since the writer moved to the ref, no bot commits a record to a branch, so
# nothing new
# can appear here. A path added to this list means a writer started committing to the branch again,
# which is
# the defect the ref exists to end - and this arm goes away with the last record commit in the
# history.
RECORD_PATHS = (
    RECORD_REL,
    VERDICT_REL,
    "apps/web/harness/contrast-stability.json",
)


def _is_record_path(path: str) -> bool:
    """A path that is a verdict and not a source file: a record, or one of the ref's own files."""
    return path in RECORD_PATHS or path.startswith(f"{RECORD_DIR}/")


def _git(repo: Path, *args: str) -> str | None:
    git = shutil.which("git")
    if git is None:
        return None
    result = subprocess.run(  # noqa: S603 - resolved path, fixed arguments
        [git, "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def _git_ok(repo: Path, args: list[str]) -> bool:
    git = shutil.which("git")
    if git is None:
        return False
    result = subprocess.run(  # noqa: S603 - resolved path, fixed arguments
        [git, "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    return result.returncode == 0


def when(repo: Path, sha: str) -> str:
    return _git(repo, "log", "-1", "--format=%cI", sha) or "a commit not in this history"


def is_ancestor(repo: Path, sha: str) -> bool:
    return _git_ok(repo, ["merge-base", "--is-ancestor", sha, "HEAD"])


def record_commit_for(repo: Path, head: str, parent: str) -> bool:
    """Is HEAD the commit that CARRIES the certificate for its PARENT, and carries nothing else?

    TRANSITIONAL ARM, and it says so here so it can be deleted rather than carried forever. It
    exists
    because record commits are still in this history: a bot used to commit its verdict onto the
    branch it
    measured, and one of those commits can be the tip. Since 28 Dec 2026 no writer commits a record
    to a
    branch, so this arm should stop being the one that answers - and when it does, delete it and
    RECORD_PATHS with it.

    IT ASKS THE REF, NOT THE BRANCH. The question "is my parent certified?" is one the ref can
    answer
    exactly, and asking the branch copy instead is what made this reader blind: on 8618a94f it
    compared
    HEAD against a certificate two commits stale, never reached the allowlist, and reported "not
    gated"
    about a tree whose parent the ref had certified.
    """
    if not certified_on_the_record_ref(repo, parent):
        return False
    changed = _git(repo, "diff", "--name-only", f"{parent}..{head}") or ""
    paths = [line.strip() for line in changed.splitlines() if line.strip()]
    return bool(paths) and all(_is_record_path(path) for path in paths)


def _ref_names(repo: Path) -> list[str]:
    """Every record the gate wrote on its own ref, as filenames under RECORD_DIR."""
    listing = _git(repo, "ls-tree", "--name-only", f"{RECORD_REF}:{RECORD_DIR}")
    if not listing:
        return []
    return [line.strip() for line in listing.splitlines() if line.strip()]


def _ref_record(repo: Path, name: str) -> str:
    """One record file from the gate's ref, or "" when it is not there."""
    text = _git(repo, "show", f"{RECORD_REF}:{RECORD_DIR}/{name}")
    return text or ""


def _ref_written_at(repo: Path, name: str) -> dt.datetime | None:
    stamp = _git(repo, "log", "-1", "--format=%cI", RECORD_REF, "--", f"{RECORD_DIR}/{name}")
    if not stamp:
        return None
    try:
        return dt.datetime.fromisoformat(stamp)
    except ValueError:
        return None


# WHAT A CERTIFICATE IS, DEFINED ONCE, AND IT IS A NAME AND A BODY.
#
# This used to be a filename test: anything ending .green.txt counted. The record keeps BOTH files
# for a red
# run, and a .green.txt whose body says "verdict: red" - by a bad write, a renamed file, or a hand -
# passed
# every row that reads the ref. The verifier found the hole twice: first in check:api-gate-fresh's
# certificateFor, and then here, in the reader the row actually uses for this path.
#
# The rules are the check's rules, in one place: no "THIS IS NOT A CERTIFICATE", no "verdict: red",
# no
# "red: <something>" (but "red: none" is a green certificate's own line), and an empty or unreadable
# body is
# not a certificate either - a zero-byte file used to crash this reader with
# "TypeError: Cannot read properties of undefined (reading 'trim')", and a refusal that arrives as a
# crash is
# not a refusal.
RED_LINE = re.compile(r"^\s*red:\s*(?!none\b)\S", re.IGNORECASE | re.MULTILINE)
RED_VERDICT = re.compile(r"^\s*verdict:\s*red\b", re.IGNORECASE | re.MULTILINE)


def states_red(text: str | None) -> bool:
    """Does this .txt state a red verdict in its own words, or name red findings?

    THE TRIGGER IS THE BODY'S SENTENCE, NOT THE ABSENCE OF A CERTIFICATE. The recorder writes
    <sha>.txt
    for every completed run and every one of them carries "THIS IS NOT A CERTIFICATE" - sampled on
    425dc1e3, fa447943 and ab73375e, while the .green.txt does not. So "a .txt that is not a green
    certificate" was also true of a .txt whose own line says "verdict: green": measured by the
    verifier
    on be6910fb, where the row printed "its own line says 'verdict: green': a red verdict on this
    sha" -
    a safe conclusion in a sentence that contradicts itself, and a reader would quote it back.
    A .txt that merely is not a certificate is not a red verdict; it falls through to the arms that
    already answer for it (a claim, "no verdict found yet", or no certificate at all).
    """
    if not text or not text.strip():
        return False
    return bool(RED_VERDICT.search(text) or RED_LINE.search(text))


_SKIP_RE = re.compile(r"(\d+)\s+skipped|skipped:\s*(\d+)", re.IGNORECASE)


def certificate_skips(text: str | None) -> int | None:
    """How many tests the certificate says were skipped, or None when it does not say.

    A certificate's own body carries the count in one of two shapes - "api gate: COMPLETE - 237 of
    237 chunks pass, 15 skipped" or a "skipped: 15" line - and both are read here. None means the
    certificate does not say, which is not the same as zero.
    """
    if not text:
        return None
    match = _SKIP_RE.search(text)
    if not match:
        return None
    return int(match.group(1) or match.group(2))


def certification_words(skips: int | None) -> str:
    """The words a green verdict may use about itself, decided by the certificate's own skip count.

    FULL GREEN IS RESERVED FOR A VERDICT WITH NO SKIPS. On 1 Jan 2027 the certificate for 4cb0597f
    read "api gate: COMPLETE - 237 of 237 chunks pass, 15 skipped" and this reader called the record
    a full green pass: a summary wider than the record it summarised, in the reader whose whole job
    is to report what the record says.
    """
    if skips == 0:
        return "full green: its certificate records zero skipped tests"
    if skips:
        return f"COMPLETE with {skips} test(s) skipped, and a skipped test is not a passed test"
    return "COMPLETE; its certificate does not record how many tests were skipped"


def is_green_certificate(text: str | None) -> tuple[bool, str]:
    """Is this body a green certificate? The second element says why not, in words a reader can act
    on."""
    if text is None:
        return False, "the file could not be read"
    body = text.strip()
    if not body:
        return False, "the file is empty, and an empty certificate says nothing"
    low = body.lower()
    if "this is not a certificate" in low:
        return False, "the file says in its own words that it is not a certificate"
    if RED_VERDICT.search(body):
        return False, "the file's own verdict line says red"
    if RED_LINE.search(body):
        return False, "the file names red findings"
    return True, ""


def _ref_green_names(repo: Path) -> list[str]:
    names = []
    for n in _ref_names(repo):
        if not n.endswith(".green.txt"):
            continue
        ok, _why = is_green_certificate(_ref_record(repo, n))
        if ok:
            names.append(n)
    return names


def _ref_verdict_names(repo: Path) -> list[str]:
    return [n for n in _ref_names(repo) if not n.endswith(".green.txt")]


CLAIM_DIR = "gate-claims"


def _claim_expiry(claim: dict[str, str]) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(claim["expires_at"])
    except (KeyError, ValueError):
        return None


def _claim_for(repo: Path, sha: str) -> dict[str, str] | None:
    """The claim a starting run wrote for this sha on the ref, or None when there is none.

    THE CLAIM IS THE OTHER HALF OF THE RECORD, not a second source of truth: it lives on the same
    ref,
    is keyed the same way, and is written by the run that is about to produce the certificate. It
    exists
    because the register reads this ref about eighteen minutes after a push and the gate needs about
    thirty-four, so on every push-triggered run the row asks its question while the answer is being
    written - and "being written" and "never written" used to be the same red.

    No token and no API call: a row that already reads a ref reads one more file from it. That is
    why
    the earlier ten-minute wait on the runs API was removed rather than repaired - the job that
    reads
    this row has no token, so the wait could never tell the two cases apart where it mattered.
    """
    text = _git(repo, "show", f"{RECORD_REF}:{CLAIM_DIR}/{sha}.claim.txt")
    if not text:
        return None
    try:
        return parse_claim(text)
    except ValueError:
        return None


API_SUBTREE = "apps/api"
# WHAT THE API GATE MEASURES, AND THEREFORE WHAT MAKES IT RUN. gate-image.yml triggers on these
# paths (minus
# the two record files) and on nothing else, so a commit that touches none of them will never get a
# run of its
# own - not late, never. Measured 28 Dec 2026 on 59d5b97f: the commit changed only
# .github/workflows/design-gates.yml, no api-gate run was created at all, and the row reported "no
# certificate
# ... no claim from a run that is producing one", which is true and says nothing about why.
#
# THIS COPY IS CHECKED AGAINST THE WORKFLOW by tests/test_api_gate_measured_paths.py, the same way
# the
# target-size state suffixes are checked against check:bidi's table: a hard-coded list with no test
# is how the
# reader and the trigger separate.
MEASURED_PATHS = (
    "supabase/migrations/",
    "apps/api/",
    "Dockerfile.gate",
    ".github/workflows/gate-image.yml",
)


def _measured_tree_ids(repo: Path, sha: str) -> tuple[str, ...] | None:
    """The id of EVERY path the gate measures, at one commit - the four the trigger names, not one
    of them.

    THE CARRY RULE COMPARED ONE TREE AND THE GATE RUNS ON FOUR. It asked whether `apps/api` was
    byte-identical
    and handed the ancestor's certificate over on that answer alone, while gate-image.yml also
    triggers on
    supabase/migrations/**, Dockerfile.gate and its own workflow file - and its header says one of
    the tests
    inside the image walks the migrations. So a commit touching ONLY supabase/migrations inherited a
    certificate for a migrations tree that certificate had never seen, with no diff, no annotation
    and no red.
    Migrations are the thing that can destroy a pharmacy's data; a rule that decides whether anyone
    measured
    them cannot compare a tree they are not in.

    None when a path does not resolve at that commit, which the caller treats as "cannot answer"
    rather than
    as a match - a missing id is not an identical id.
    """
    ids: list[str] = []
    for path in MEASURED_PATHS:
        resolved = _subtree_id(repo, sha, path)
        if resolved is None:
            return None
        ids.append(f"{path}={resolved}")
    return tuple(ids)


def _touches_measured_path(repo: Path, sha: str) -> tuple[bool | None, list[str]]:
    """Does this commit change anything the API gate measures?

    None when the commit cannot be read.
    """
    changed = _git(repo, "diff", "--name-only", f"{sha}^..{sha}")
    if changed is None:
        return None, []
    paths = [line.strip() for line in changed.splitlines() if line.strip()]
    hits = [
        p
        for p in paths
        if p not in RECORD_PATHS
        and any(p == measured or p.startswith(measured) for measured in MEASURED_PATHS)
    ]
    return bool(hits), paths


def _nearest_same_api(repo: Path, head: str, limit: int = 400) -> tuple[str | None, str]:
    """The nearest ancestor whose apps/api tree is byte-identical to HEAD's, and what the record
        says of
    it.

        NOT A CERTIFICATE AND NOT A WIDENING: the commit returned here has the same API code, so its
        record is the
        gate's last word on that code - and the caller says which of the three things it is (a
        certificate, a
        verdict that the code failed, or a run that measured nothing).
    """
    want = _subtree_id(repo, head)
    if want is None:
        return None, "this commit has no apps/api tree to compare"
    listed = _git(repo, "rev-list", f"--max-count={limit}", f"{head}^")
    if listed is None:
        return (
            None,
            "this clone has no history to search for an ancestor with the same apps/api tree",
        )
    # THE NEAREST ANCESTOR WITH THE SAME API CODE *AND A RECORD*, not merely the nearest one with
    # the same
    # code: the parent of an apps/web-only commit has the same apps/api tree and no record of its
    # own, and
    # stopping there would answer "no record at all" while the gate's last word on that exact code
    # is three
    # commits back. The walk keeps going while the tree matches and the record does not.
    same_tree = 0
    greens = {name.removesuffix(".green.txt") for name in _ref_green_names(repo)}
    for sha in (line.strip() for line in listed.splitlines()):
        if not sha:
            continue
        if _subtree_id(repo, sha) != want:
            continue
        same_tree += 1
        if sha in greens:
            return sha, "a CERTIFICATE, so this code has passed the gate"
        verdict_text = _ref_record(repo, f"{sha}.txt")
        if verdict_text:
            first = verdict_text.splitlines()[0][:160]
            return sha, f"a completed verdict that did not certify it ({first})"
    if same_tree:
        return None, (
            f"{same_tree} ancestor(s) within {limit} commits carry the same {API_SUBTREE} tree and none of them "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "has a record on the ref"
        )
    return (
        None,
        f"no ancestor within {limit} commits carries the same {API_SUBTREE} tree",
    )


def _subtree_id(repo: Path, sha: str, path: str = API_SUBTREE) -> str | None:
    """The tree id of one directory at one commit, or None when it does not resolve."""
    return _git(repo, "rev-parse", f"{sha}:{path}")


def certified_ancestor_with_same_api(repo: Path, head: str) -> tuple[str | None, str]:
    """THE NEAREST CERTIFIED ANCESTOR WHOSE apps/api TREE IS BYTE-IDENTICAL TO HEAD'S.

    THE QUESTION THIS ROW IS ASKED IS "IS THE API ON THIS TREE CERTIFIED", not "was a gate
    dispatched for
    this exact sha". A commit that touches only apps/web, docs or tools leaves apps/api identical,
    so the
    ancestor's certificate is a statement about the same code - and comparing the tree says that as
    a
    fact, where the path filter would only have said it by inference.

    Measured 28 Dec 2026: 791ed2eb touched apps/web and tools, the API gate's path filter correctly
    did
    not trigger, and design-gates went red on check:api-gate-fresh for the absence of a certificate
    for a
    sha no gate was ever meant to run on. Dispatching a 35-minute container run to re-certify an
    unchanged
    suite would answer the same question more slowly; widening the path filter would run the API
    gate on
    changes that cannot affect it. The reader was asking the wrong question.

    Returns (ancestor, "") when it finds one, and (None, why not) otherwise. The why is quoted into
    the
    red sentence so a reader can tell "the API changed" from "no ancestor was ever certified".
    """
    head_trees = _measured_tree_ids(repo, head)
    if head_trees is None:
        return None, f"the measured trees could not be resolved at {head[:12]}"
    listing = _git(repo, "rev-list", "--max-count=400", head) or ""
    # THE REF IS LISTED ONCE FOR THE WHOLE WALK, AND IT WAS LISTED ONCE PER ANCESTOR UNTIL 31 DEC
    # 2026.
    # Measured on 29d780c: one _ref_green_names() costs ~315 ms on this repository (one `ls-tree -r`
    # plus a
    # `git show` per .green.txt), certified_on_the_record_ref() calls it every time, and this loop
    # runs to
    # 400 ancestors - about two minutes to answer one question. Both callers bound this process at
    # 60
    # seconds (check-api-gate-fresh.mjs's spawnSync, and the verdict job's poll), so on exactly the
    # tree the
    # row exists to judge - apps/api changed, no certificate yet - the reader was killed and the row
    # printed
    # `FAIL the API gate's verdict could not be read (spawnSync python3 ETIMEDOUT)`: a sentence
    # about the
    # instrument, in the register, about a tree nothing had said anything wrong about. The set is
    # built once
    # here; the answer is the same and the cost is one listing instead of four hundred.
    greens = {name.removesuffix(".green.txt") for name in _ref_green_names(repo)}
    skipped = 0
    for sha in listing.split():
        if sha == head or sha not in greens:
            continue
        if _measured_tree_ids(repo, sha) == head_trees:
            return sha, str(skipped)
        skipped += 1
    return None, (
        f"no certified ancestor within 400 commits carries the same measured trees as {head[:12]}"
        f" ({skipped} certified ancestor(s) have a different one)"
        if skipped
        else f"no ancestor within 400 commits of {head[:12]} is certified on {RECORD_REF} at all"
    )


def certified_on_the_record_ref(repo: Path, sha: str) -> bool:
    """Did the gate certify THIS commit green on its own ref?"""
    if not SHA.match(sha):
        return False
    return f"{sha}.green.txt" in _ref_green_names(repo)


def _newest_ref_verdict(repo: Path, head: str, now: dt.datetime) -> tuple[bool, str] | None:
    """A completed verdict on the gate's own ref for an ancestor of HEAD, within FRESH_HOURS."""
    best: tuple[dt.datetime, str, str] | None = None
    # EVERY RECORD ON THE REF COUNTS, GREEN AND VERDICT ALIKE. This asked only the verdict files, so
    # a
    # fresh green certificate - the strongest thing the gate can say - was invisible to the question
    # "did
    # the gate complete recently", and a tree whose gate had just passed read as stale.
    for name in _ref_names(repo):
        sha = name[: -len(".txt")].removesuffix(".green")
        if not SHA.match(sha) or not is_ancestor(repo, sha):
            continue
        stamped = _ref_written_at(repo, name)
        if stamped is None:
            continue
        if best is None or stamped > best[0]:
            best = (stamped, sha, _ref_record(repo, name))
    if best is None:
        return None
    stamped, sha, body = best
    hours = (now - stamped.astimezone(dt.UTC)).total_seconds() / 3600
    colour = ""
    reds = ""
    for line in body.splitlines()[1:]:
        if line.startswith("verdict:"):
            colour = line.split(":", 1)[1].strip()
        elif line.startswith("red:"):
            reds = line.split(":", 1)[1].strip()
    if hours > FRESH_HOURS:
        return False, (
            f"the API gate's last completed verdict on {RECORD_REF} is {hours:.1f} hours old: "
            f"{sha[:12]} ({colour or 'colour not recorded'}), recorded {stamped.isoformat()}"
            + (f", red chunks {reds}" if reds else "")
            + ". A gate nobody ran is not a passing gate."
        )
    return True, (
        f"a completed verdict exists within {hours:.1f} hours on {RECORD_REF}: {sha[:12]} "
        f"({colour or 'colour not recorded'})" + (f", red chunks {reds}" if reds else "") + "."
    )


def _ref_present(repo: Path) -> bool:
    """Is the record ref in this clone at all? Not fetched is not the same as empty."""
    return _git(repo, "rev-parse", "--verify", f"refs/heads/{RECORD_REF}") is not None


def verdict(
    repo: Path,
    *,
    claim_of: Callable[[Path, str], dict[str, str] | None] = _claim_for,
    head: str | None = None,
) -> tuple[str, str]:
    """THE REGISTER'S QUESTION, ASKED OF THE REF. ('green' | 'carried' | 'red', sentence).

    TWO ARMS, IN THIS ORDER, AND BOTH READ THE REF:
      a. is HEAD itself certified on the ref, by exact sha?
      b. if not, is HEAD's PARENT certified on the ref, and is HEAD's whole diff record paths?
    Nothing here reads the branch copy of the record. That file has not been written since the
    writer moved
    to the ref, so reading it is reading a two-day-old answer to a question about today's tree.

    WHICH COMMIT "HEAD" IS, IS THE CALLER'S TO SAY (head=, or --sha on the command line). Until 31
    Dec 2026
    it was always git HEAD, and on a pull_request checkout HEAD is refs/pull/N/merge - a commit no
    sweep ever
    certifies - so a reader asking about the branch head got an answer about the merge commit. The
    default is
    still HEAD, because that is the right subject on a push and every existing caller keeps its
    meaning.
    """
    if head is None:
        head = _git(repo, "rev-parse", "HEAD")
    if not head:
        return "red", "cannot establish which commit this is: no git, or no checkout."
    if not _ref_present(repo):
        return (
            "red",
            f"the ref {RECORD_REF} is not in this clone, so the gate's certificate cannot be read at all "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "and this tree's gate state is unknown. Fetch it by name: "
            f"git fetch --no-tags origin +refs/heads/{RECORD_REF}:refs/heads/{RECORD_REF}. A reader that "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "answers 'not gated' because it never fetched the record is the same silence as a gate that "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "never ran.",
        )
    if certified_on_the_record_ref(repo, head):
        skips = certificate_skips(_ref_record(repo, f"{head}.green.txt"))
        return (
            "green",
            f"the gate certified this commit ({head[:12]}) on {RECORD_REF}: "
            f"{certification_words(skips)}. "
            "The record is keyed "
            "by the sha it measured rather than attached to the branch. READ FROM THE REF: "
            f"{RECORD_REF}:{RECORD_DIR}/{head}.green.txt. NO RECORD COMMIT IS WRITTEN TO THIS BRANCH - "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "since 28 Dec 2026 the gate writes only to the ref, so a reader who looks in the tree and "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "finds no record file has found that decision rather than a missing verdict.",
        )
    parent = _git(repo, "rev-parse", f"{head}^")
    if parent and record_commit_for(repo, head, parent):
        changed = _git(repo, "diff", "--name-only", f"{parent}..{head}") or ""
        paths = [line.strip() for line in changed.splitlines() if line.strip()]
        return (
            "carried",
            f"TRANSITIONAL ARM: this commit ({head[:12]}) carries nothing but record path(s) and its "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"parent {parent[:12]} is certified on {RECORD_REF}:{RECORD_DIR}/{parent}.green.txt. "
            f"ANCESTOR RULE APPLIED - {len(paths)} path(s) between {parent[:12]} and {head[:12]}, all "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"record paths [{', '.join(paths)}]; anything else in that diff would be RED here. This arm "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "exists because record commits are still in this history, and it goes away when none are.",  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
        )
    # THE API IS THE SAME CODE AS SOMETHING ALREADY CERTIFIED. Asked of the tree, not of the path
    # filter.
    ancestor, why = certified_ancestor_with_same_api(repo, head)
    if ancestor:
        return (
            "carried",
            f"certified at {ancestor[:12]} on {RECORD_REF} ({RECORD_DIR}/{ancestor}.green.txt), and the "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"{API_SUBTREE} tree is UNCHANGED since {ancestor[:12]} - both resolve to "
            f"{_subtree_id(repo, head)[:12]}, compared as trees rather than inferred from which paths a "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"commit touched. This commit ({head[:12]}) therefore carries the same API code the gate "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"measured. NOT A STALE CERTIFICATE: if anything under {API_SUBTREE} had changed, this arm "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "would not answer and the row would be red.",
        )
    # THE DEFAULT IS THE REAL READER. A default of None would have made every caller that did not
    # pass a
    # reader answer the two-state question, and the three-state branch would have been dead code
    # that its
    # own control could not tell from working code - measured here at 21:08 EET, when the arms
    # passed and
    # the row still answered red because verdict() was called without the argument.
    touched, changed = _touches_measured_path(repo, head)
    # A CLAIM OUTRANKS "NOT TRIGGERED", AND IT DID NOT UNTIL 31 DEC 2026. c3a1108 is a commit whose
    # diff
    # touches no measured path - apps/web, packages/ui, tools/design-rules - and it had BOTH a claim
    # on the
    # record ref and a gate run in progress, and this function returned "not triggered" before it
    # ever
    # looked at the claim. So the row read "no verdict found yet" about a tree that was being
    # measured at
    # that moment, and no fix in the caller could change it: the answer was decided here.
    # A RED VERDICT ON THE RECORD IS A STATED RED, AND IT OUTRANKS EVERY UNASKED QUESTION. The
    # record keeps
    # <sha>.txt for a completed run whatever it concluded; this reader rejected a red .txt as a
    # certificate
    # and then answered "no verdict found yet", which every caller reads as silence - so a tokenless
    # run
    # called a red tree "waiting". Measured by the verifier on f3845ae6: the .txt says "verdict:
    # red", its
    # run concluded failure, and the row exited 78. Now the file is read as what it is.
    verdict_name = f"{head}.txt"
    if verdict_name in _ref_names(repo):
        verdict_body = _ref_record(repo, verdict_name)
        if states_red(verdict_body):
            first = next(
                (
                    ln.strip()
                    for ln in verdict_body.splitlines()
                    if ln.strip().lower().startswith("verdict:")
                ),
                "no verdict line",
            )
            return (
                "red",
                f"the record holds {RECORD_DIR}/{verdict_name} for {head[:12]} and its own line says {first!r}: "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"a red verdict on this sha, so this row is RED and not waiting - a stated red outranks any "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"question the runs API could not answer. {why}.",
            )

    early_claim = claim_of(repo, head)
    if early_claim is not None:
        early_expiry = _claim_expiry(early_claim)
        if early_expiry is not None and dt.datetime.now(dt.UTC) < early_expiry:
            return (
                "pending",
                f"A CERTIFICATE IS BEING PRODUCED FOR THIS SHA: run {early_claim['run_id']} claimed "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"{head[:12]} at {early_claim.get('written_at', 'an unrecorded time')} and has not finished, so "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"{RECORD_DIR}/{head}.green.txt is not written yet and this row is NOT MEASURED rather than red "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"- the claim expires at {early_claim['expires_at']}, and a claim that outlives its own ceiling "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"with no certificate beside it is red again. (The commit's own diff touches none of the "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"measured paths, which is why this answer comes from the claim rather than from the diff.)",  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            )
    if touched is False:
        ancestor, said = _nearest_same_api(repo, head)
        if ancestor:
            where = (
                f"the nearest ancestor with the same {API_SUBTREE} tree is {ancestor[:12]}, and the record for "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"it is {said}"
            )
        else:
            where = f"and no ancestor could be named: {said}"
        # "NO RUN WILL EVER EXIST" IS A CLAIM ABOUT GITHUB'S SCHEDULING, AND THIS READER CANNOT MAKE
        # IT.
        # It said exactly that until 30 Dec 2026, and it was false within a minute of being printed:
        # a
        # sweep of bfa27df exists - run 52705239677, created 07:42:40Z - while the reader answered
        # at
        # 07:42:53Z that no run of its own would ever exist. The cause is a real distinction: a
        # sha's own
        # diff is not the push's file list, and GitHub decides on the whole push. So the sentence
        # states
        # what this reader actually looked at, says what is missing, and tells the reader whether to
        # wait
        # or to act - which is the question a red here is asking.
        return (
            "not triggered",
            "NO VERDICT FOUND YET: no certificate on the record ref names this sha, and its own diff "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"changes none of the paths the API gate measures ({', '.join(MEASURED_PATHS)}), so a sweep of "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"its own is not guaranteed. A push can still sweep it, because GitHub decides on the whole push "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"rather than on this commit's diff. {where[0].upper() + where[1:]}. WHAT TO DO: this is red and "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "not a pass - the API code this commit carries has no certificate of its own. If a claim for this "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "sha or an ancestor with the same trees is on the record ref, wait for that run; if there is none, "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "dispatch gate-image.yml for the ref this commit is on, or land a commit that touches a measured "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "path so the gate sweeps it.",
        )
    claim = claim_of(repo, head)
    if claim is not None:
        expires = _claim_expiry(claim)
        now = dt.datetime.now(dt.UTC)
        # A CLAIM CAN OUTLIVE THE TIP, AND THEN IT IS IN FLIGHT ABOUT THE WRONG TREE. Measured 30
        # Dec 2026:
        # run 52761534162's relevance job passed at 13:40:39, its gate job started at 13:45:31, and
        # the tip
        # moved at 13:43:02 - so the ref showed a claim for a sha the release had already left,
        # reading as
        # in-flight evidence about the tip. The writer now stamps the tip it saw, and this reader
        # says what
        # the stamp means. TWO THINGS IT MUST NOT DO: it must not call a claim on a superseded tree
        # in-flight
        # evidence about the tip, and it must not downgrade the sha's own verdict either - a
        # superseded tree
        # can still be certified for itself, and a certificate for it is a verdict for it and
        # nothing about
        # the tip.
        stamp_note = ""
        tip = (claim.get("tip_at_claim") or "").strip()
        if tip and tip != "unchecked" and tip != head:
            stamp_note = (
                f" THE CLAIM'S OWN STAMP SAYS THE TIP WAS {tip[:12]} WHEN IT WAS WRITTEN, not {head[:12]}: "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                "this claim is evidence about a tree the release had already left, so it is NOT in-flight "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                "evidence about the tip. It does not downgrade this sha either - a superseded tree can still "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                "be certified for itself, and the certificate, if it arrives, is a verdict for this sha and "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                "says nothing about the tip."
            )
        if expires is not None and now < expires:
            return (
                "pending",
                f"A CERTIFICATE IS BEING PRODUCED FOR THIS SHA: run {claim['run_id']} claimed "
                f"{head[:12]} at {claim.get('written_at', 'an unrecorded time')} and has not finished, so "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"{RECORD_DIR}/{head}.green.txt is not written yet and this row is NOT MEASURED rather "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"than red - the claim expires at {claim['expires_at']}, and a claim that outlives its "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
                f"own ceiling with no certificate beside it is red again.{stamp_note}",
            )
        return (
            "red",
            f"the ref {RECORD_REF} holds a claim for {head[:12]} by run {claim['run_id']} written at "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"{claim.get('written_at', 'an unrecorded time')}, and NO CERTIFICATE: the claim's own ceiling "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"was {claim.get('ceiling_minutes', 'an unrecorded number of')} minutes and it expired at "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"{claim.get('expires_at', 'an unrecorded time')}. A run that claimed this sha and never "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "produced a verdict is red, not in flight: a claim that stays pending for ever is worse than "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"a red because it looks like work. {why}.{stamp_note}",
        )
    # A FILE THAT IS NAMED LIKE A CERTIFICATE AND IS NOT ONE IS SAID OUT LOUD, not folded into
    # "absent".
    # Otherwise a red verdict filed under .green.txt reads exactly like a tree nobody has measured
    # yet, and
    # the caller cannot apply the rule that a stated red outranks an unasked question.
    filed = f"{head}.green.txt"
    if filed in _ref_names(
        repo
    ):  # present, whatever its body says - _ref_record returns "" for absent
        filed_body = _ref_record(repo, filed)
        _ok, _why = is_green_certificate(filed_body)
        return (
            "red",
            f"the ref {RECORD_REF} holds {RECORD_DIR}/{filed} for {head[:12]} and it is NOT A CERTIFICATE: "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"{_why}. A verdict that names this sha and does not say green is a red about this tree, whatever "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"the file is called; {why}.",
        )
    return (
        "red",
        f"the ref {RECORD_REF} holds no certificate for {head[:12]} ({RECORD_DIR}/{head}.green.txt is "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
        f"not there), no claim from a run that is producing one ({CLAIM_DIR}/{head}.claim.txt is not "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
        f"there either), and none for its parent {parent[:12] if parent else 'unknown'} as a record-only "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
        f"commit; {why}.",
    )


def freshness(repo: Path, *, now: dt.datetime | None = None) -> tuple[bool, str]:
    """THE SUITE'S QUESTION: a completed verdict within 24 hours, on an ancestor of HEAD - ON THE
    REF.

    THE REF IS THE ONLY SOURCE. Until 28 Dec 2026 this function asked the ref and then fell back to
    the
    in-tree record files. A fallback is how a mirror becomes the authority: the in-tree copies
    stopped being
    written the moment the gate moved to the ref, so every fallback answer was an answer about a
    tree from
    two days ago, and a reader could not tell which source had spoken. The branch copies are deleted
    in the
    same commit as this change, and nothing here can read them because nothing here names them.
    """
    head = _git(repo, "rev-parse", "HEAD")
    if not head:
        return False, "cannot establish which commit this is: no git, or no checkout."
    current = now or dt.datetime.now(dt.UTC)
    if not _ref_present(repo):
        return False, (
            f"the ref {RECORD_REF} is not in this clone, so the gate's verdict cannot be read and this "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            f"tree's freshness is unknown. Fetch it by name: git fetch --no-tags origin "
            f"+refs/heads/{RECORD_REF}:refs/heads/{RECORD_REF}. There is no in-tree copy to fall back to: "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "since 28 Dec 2026 the record lives only on the ref."
        )
    from_ref = _newest_ref_verdict(repo, head, current)
    if from_ref is not None:
        return from_ref
    return False, (
        f"no completed verdict on {RECORD_REF} names an ancestor of {head[:12]} within {FRESH_HOURS} "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
        "hours. A gate nobody ran is not a passing gate, and there is no branch copy to fall back to: "  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
        "since 28 Dec 2026 the record lives only on the ref."
    )


def self_test() -> int:
    """THE CONTROL IS PART OF THE INSTRUMENT, NOT A MEASUREMENT IN SOMEONE'S WORKTREE.

    Two things are proved here, every time the gate is asked to prove itself, in a throwaway
    repository:

      the record-only arm   a commit whose whole diff is record paths, on top of a certified parent,
      is
                            carried; the same commit with one source file in it is NOT carried; and
                            a
                            commit whose parent is not certified is NOT carried.
      the two directions    the ref holds the sha -> GREEN, naming the ref and the sha it read. The
      ref
                            holds nothing for this sha while a STALE BRANCH COPY sits in the tree ->
                            RED.
                            That second arm is the one that proves there is no fallback: with the
                            branch
                            copy present and the ref empty, a reader that still consulted the branch
                            would
                            answer green, and the whole change would be decoration.

    Exit 0 only when every arm lands where it should.
    """
    import tempfile

    def git(cwd: str, *args: str) -> str:
        return subprocess.run(  # noqa: S603 - the fixture's own git, fixed arguments
            [  # noqa: S607 - the fixture's own git, found on PATH on purpose
                "git",
                "-c",
                "user.email=self-test@local",
                "-c",
                "user.name=self-test",
                *args,
            ],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        git(tmp, "init", "-q", "-b", "main")
        Path(tmp, "apps", "api", "scripts").mkdir(parents=True)
        # A FILE, not only a directory: git tracks no empty directory, so without this the apps/api
        # tree
        # does not exist at the base commit and the ancestor arm has nothing to compare.
        Path(tmp, "apps", "api", "scripts", "keep.py").write_text("keep = 1\n", encoding="utf-8")
        # EVERY MEASURED PATH MUST EXIST AT THE BASE COMMIT, or the ancestor comparison cannot
        # resolve a
        # tree id and answers "cannot answer" instead of "identical" - which is the right answer for
        # a real
        # tree and a false one for this fixture. MEASURED_PATHS grew from apps/api alone to four
        # entries on
        # 30 Dec 2026 (21a5094) and these two arms went red with it: the fixture built one of the
        # four and
        # the reader correctly refused to compare the other three. The fixture is what was wrong.
        Path(tmp, "Dockerfile.gate").write_text("FROM scratch\n", encoding="utf-8")
        Path(tmp, ".github", "workflows").mkdir(parents=True, exist_ok=True)
        Path(tmp, ".github", "workflows", "gate-image.yml").write_text(
            "name: gate\n", encoding="utf-8"
        )
        Path(tmp, "supabase", "migrations").mkdir(parents=True, exist_ok=True)
        Path(tmp, "supabase", "migrations", "0001_init.sql").write_text(
            "select 1;\n", encoding="utf-8"
        )
        # the record's directory has to exist in the base commit, or `git reset --hard` removes it
        # and every
        # later arm fails on a missing directory rather than on the thing it was built to test.
        Path(tmp, RECORD_REL).write_text("", encoding="utf-8")
        Path(tmp, "code.py").write_text("x = 1\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "base")
        certified = git(tmp, "rev-parse", "HEAD")

        # THE REF, keyed by the sha it measured. Built on a throwaway branch, then named as the ref.
        Path(tmp, RECORD_DIR).mkdir(exist_ok=True)
        Path(tmp, RECORD_DIR, f"{certified}.green.txt").write_text(
            f"{certified}\n", encoding="utf-8"
        )
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "the gate's record for the base commit")
        git(tmp, "branch", RECORD_REF, "HEAD")
        git(tmp, "reset", "-q", "--hard", certified)

        # direction one: the ref holds THIS sha -> green, and it says where it read it.
        state_a, sentence_a = verdict(repo)
        arm_a = state_a == "green" and RECORD_REF in sentence_a and certified[:12] in sentence_a

        # the record-only arm: a child of the certified sha whose whole diff is a record path.
        Path(tmp, RECORD_REL).parent.mkdir(parents=True, exist_ok=True)
        Path(tmp, RECORD_REL).write_text(f"{certified}\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "a record-only child")
        head_record = git(tmp, "rev-parse", "HEAD")
        arm_b = record_commit_for(repo, head_record, certified)
        # and the same shape with one source file in it must NOT be carried.
        git(tmp, "reset", "-q", "--hard", certified)
        Path(tmp, RECORD_REL).write_text(f"{certified}\n", encoding="utf-8")
        Path(tmp, "code.py").write_text("x = 2\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "a record plus a source change")
        arm_c = record_commit_for(repo, git(tmp, "rev-parse", "HEAD"), certified)
        # a commit whose parent is not certified is not carried either.
        git(tmp, "reset", "-q", "--hard", certified)
        git(tmp, "commit", "-q", "--allow-empty", "-m", "an empty commit")
        empty = git(tmp, "rev-parse", "HEAD")
        git(tmp, "commit", "-q", "--allow-empty", "-m", "another")
        arm_d = record_commit_for(repo, git(tmp, "rev-parse", "HEAD"), empty)

        # direction two: the ref holds NOTHING for this sha, and a stale branch copy is sitting in
        # the tree.
        # A reader with any branch fallback left answers green here, which is the failure this arm
        # exists for.
        # THE CHANGE IS UNDER apps/api ON PURPOSE. A change outside it is now carried by the
        # ancestor arm
        # below, so a web-only change here would prove nothing about the branch fallback - it would
        # go green
        # for a different reason. An apps/api change is the one no ancestor certificate can cover.
        git(tmp, "reset", "-q", "--hard", certified)
        Path(tmp, RECORD_REL).write_text(f"{certified}\n", encoding="utf-8")
        Path(tmp, "apps", "api", "scripts", "keep.py").write_text("keep = 3\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(
            tmp,
            "commit",
            "-qm",
            "an apps/api change nobody certified, with the old record in the tree",
        )
        state_e, sentence_e = verdict(repo)
        arm_e = state_e == "red" and RECORD_REF in sentence_e

        # THE ANCESTOR ARM, both directions. A child that leaves apps/api byte-identical is carried,
        # and
        # says so by naming the ancestor and the tree it compared; a child that changes apps/api is
        # not.
        git(tmp, "reset", "-q", "--hard", certified)
        Path(tmp, "web.py").write_text("w = 1\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "a change outside apps/api")
        state_g, sentence_g = verdict(repo)
        arm_g = state_g == "carried" and certified[:12] in sentence_g and "UNCHANGED" in sentence_g

        git(tmp, "reset", "-q", "--hard", certified)
        Path(tmp, "apps", "api", "scripts", "keep.py").write_text("keep = 2\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "a change inside apps/api")
        state_h, sentence_h = verdict(repo)
        arm_h = state_h == "red" and "different one" in sentence_h

        # THE CLAIM ARM, FOUR DIRECTIONS. A claim inside its ceiling is NOT MEASURED and names its
        # run;
        # the same claim past its ceiling is red, because a run that claimed a sha and never
        # produced a
        # verdict is not in flight any more; no claim at all is the red that was there before, and
        # it says
        # both files are absent; and a CERTIFICATE beside a stale claim is green, because the
        # certificate
        # is the answer and the claim is only a promise about one. Without that last arm the claim
        # could
        # outrank the record and turn a certified sha into a pending one, which is the direction
        # that
        # would hide a real verdict.
        git(tmp, "reset", "-q", "--hard", certified)
        Path(tmp, "apps", "api", "scripts", "keep.py").write_text("keep = 4\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "another apps/api change, uncertified")
        claim = {
            "sha": git(tmp, "rev-parse", "HEAD"),
            "run_id": "424242",
            "written_at": "2026-12-28T18:00:00+00:00",
            "expires_at": "2999-01-01T00:00:00+00:00",
            "ceiling_minutes": "90",
        }
        state_p, sentence_p = verdict(repo, claim_of=lambda _r, _s: claim)
        arm_p = state_p == "pending" and "424242" in sentence_p
        stale = dict(claim, expires_at="2026-12-28T00:00:00+00:00")
        state_s, sentence_s = verdict(repo, claim_of=lambda _r, _s: stale)
        arm_s = state_s == "red" and "424242" in sentence_s and "NO CERTIFICATE" in sentence_s
        state_n, sentence_n = verdict(repo, claim_of=lambda _r, _s: None)
        arm_n = state_n == "red" and CLAIM_DIR in sentence_n
        git(tmp, "reset", "-q", "--hard", certified)
        state_cert, _ = verdict(repo, claim_of=lambda _r, _s: stale)
        arm_cert = state_cert == "green"

        # THE NAME IS NOT THE CERTIFICATE, PROVED IN BOTH DIRECTIONS. Three bodies under the name
        # .green.txt: one that says red, one that is empty, and one that is a real certificate. The
        # row must
        # answer red, red and green - and the empty one must answer, not crash.
        green_ok, _ = is_green_certificate(
            "verdict: green\nred: none\napi gate: COMPLETE - 234 of 234 chunks pass"
        )
        red_named_green, why_red_named_green = is_green_certificate("verdict: red\nred: 2\n")
        empty_ok, why_empty = is_green_certificate("")
        notcert_ok, why_notcert = is_green_certificate("THIS IS NOT A CERTIFICATE\n")
        unreadable_ok, why_unreadable = is_green_certificate(None)
        # THE WORD FOLLOWS THE RECORD, BOTH WAYS. The certificate for 4cb0597f says "15 skipped" and
        # this reader called it a full green pass; a verdict with zero skips must still be able
        # to say
        # full green, or the correction would have made the word unusable rather than true.
        with_skips = certificate_skips("api gate: COMPLETE - 237 of 237 chunks pass, 15 skipped")
        zero_skips = certificate_skips("api gate: COMPLETE - 237 of 237 chunks pass, 0 skipped")
        silent = certificate_skips("verdict: green\nred: none\n")
        word_arms = (
            (
                "a certificate with 15 skips is never called a full green",
                "full green" not in certification_words(with_skips),
                True,
            ),
            (
                "the same certificate says COMPLETE and carries the count",
                "COMPLETE with 15 test(s) skipped" in certification_words(with_skips),
                True,
            ),
            (
                "a certificate with zero skips is a full green",
                certification_words(zero_skips).startswith("full green"),
                True,
            ),
            (
                "a certificate that does not say how many were skipped is not a full green",
                "full green" not in certification_words(silent),
                True,
            ),
        )
        body_arms = (
            (
                "a .green.txt whose body says red is not a certificate",
                not red_named_green,
                True,
            ),
            (
                "an empty .green.txt is not a certificate, and it does not crash",
                not empty_ok,
                True,
            ),
            (
                "a .green.txt that says it is not a certificate is not one",
                not notcert_ok,
                True,
            ),
            ("an unreadable body is not a certificate", not unreadable_ok, True),
            ("a real certificate body is one", green_ok, True),
        )

        # THE FOURTH STATE, AND ITS OTHER HALF. A commit that changes nothing the gate measures, on
        # top of an
        # API tree nobody certified, will never get a run of its own: the row must say that rather
        # than "no
        # certificate", which reads as a run that is late. The second arm is the one that proves the
        # state is
        # not swallowing the ordinary red: the same shape WITH an apps/api change is red for the
        # reason it
        # always was.
        git(tmp, "reset", "-q", "--hard", certified)
        Path(tmp, "apps", "api", "scripts", "keep.py").write_text("keep = 5\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "an uncertified apps/api change")
        Path(tmp, "docs.md").write_text("d = 1\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(
            tmp,
            "commit",
            "-qm",
            "a change no measured path matches, on that uncertified tree",
        )
        state_t, sentence_t = verdict(repo, claim_of=lambda _r, _s: None)
        # THE ARM THAT ASSERTED THE DEFECT. Until 30 Dec 2026 this required "will ever exist" in the
        # sentence, so the self-test was guarding the false claim rather than the true one. It now
        # requires the opposite: the reader states what it looked at, says no verdict was found YET,
        # and
        # tells the reader whether to wait or to act - and it must never claim a run will never
        # exist,
        # because it cannot see GitHub's scheduling and was wrong about it within a minute on
        # bfa27df.
        arm_t = (
            state_t == "not triggered"
            and "NO VERDICT FOUND YET" in sentence_t
            and "no certificate on the record ref names this sha" in sentence_t
            and "WHAT TO DO" in sentence_t
            and "will ever exist" not in sentence_t
        )
        # A RED VERDICT ON THE RECORD IS A STATED RED AND NOT SILENCE, and it needs no token: this
        # is the
        # arm that would have caught the hole the verifier found on f3845ae6, where a .txt saying
        # "verdict:
        # red" was rejected as a certificate and the reader then answered "no verdict found yet".
        rec_before = git(tmp, "rev-parse", RECORD_REF).strip()
        head_now = git(tmp, "rev-parse", "HEAD").strip()
        git(tmp, "checkout", "-q", RECORD_REF)
        Path(tmp, RECORD_DIR).mkdir(exist_ok=True)
        Path(tmp, RECORD_DIR, f"{head_now}.txt").write_text(
            f"{head_now}\nverdict: red\nred: 2\n", encoding="utf-8"
        )
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "a red verdict for a commit no measured path matches")
        git(tmp, "checkout", "-q", "-")
        state_rv, sentence_rv = verdict(repo, claim_of=lambda _r, _s: None)
        arm_rv = state_rv == "red" and "verdict: red" in sentence_rv
        git(tmp, "update-ref", RECORD_REF, rec_before)

        # AND THE OTHER DIRECTION OF THE SAME ARM, which is the one the verifier found on be6910fb:
        # a .txt
        # whose own line says "verdict: green", with no .green.txt beside it, is NOT a red verdict -
        # it is
        # a .txt that is not a certificate, and it belongs to the arms that already answer for that.
        # The
        # body below is be6910fb's, verbatim, including the "THIS IS NOT A CERTIFICATE" header that
        # made
        # "not a green certificate" true of it.
        rec_before_gv = git(tmp, "rev-parse", RECORD_REF).strip()
        # THE RECORD COMMIT IS BUILT DETACHED AND THE REF IS MOVED TO IT EXPLICITLY. Committing on
        # the
        # branch left the branch where it was when the previous arm had rewound it, so this arm's
        # file
        # never reached the ref and the arm passed for the wrong reason - a self-test that does not
        # put
        # its own fixture where the reader looks is measuring the fixture's absence.
        git(tmp, "checkout", "-q", "--detach", RECORD_REF)
        Path(tmp, RECORD_DIR, f"{head_now}.txt").write_text(
            f"{head_now}\nverdict: green\nred: none\nred tests: none named in the log\nskipped: 15\n"  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            "# THIS IS NOT A CERTIFICATE. A red verdict is a completed verdict - the gate ran and said\n",  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            encoding="utf-8",
        )
        git(tmp, "add", "-A")
        git(
            tmp,
            "commit",
            "-qm",
            "a green verdict that is not a certificate, for the same commit",
        )
        git(tmp, "update-ref", RECORD_REF, "HEAD")
        git(tmp, "checkout", "-q", "-")
        assert (  # noqa: S101 - this script is its own fixture; a failed arm must stop the run
            f"{head_now}.txt"
            in git(tmp, "ls-tree", "--name-only", f"{RECORD_REF}:{RECORD_DIR}").split()
        ), "the fixture's own .txt did not reach the ref: this arm would pass by measuring nothing"
        state_gv, sentence_gv = verdict(repo, claim_of=lambda _r, _s: None)
        arm_gv = (
            state_gv == "not triggered"
            and "NO VERDICT FOUND YET" in sentence_gv
            and "a red verdict on this sha" not in sentence_gv
        )
        git(tmp, "update-ref", RECORD_REF, rec_before_gv)

        git(tmp, "reset", "-q", "--hard", certified)
        Path(tmp, "apps", "api", "scripts", "keep.py").write_text("keep = 6\n", encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-qm", "the same shape, but the change IS under apps/api")
        state_m, _ = verdict(repo, claim_of=lambda _r, _s: None)
        arm_m = state_m == "red"

        # and with the ref missing entirely: not fetched is not the same as empty, and it must
        # refuse.
        git(tmp, "branch", "-D", RECORD_REF)
        state_f, sentence_f = verdict(repo)
        arm_f = state_f == "red" and "not in this clone" in sentence_f

    arms = [
        ("the ref holds this sha: green, naming the ref and the sha", arm_a, True),
        ("a record-only child of the certified sha: carried", arm_b, True),
        ("the same child with one source file in it: NOT carried", arm_c, False),
        ("a child whose parent is not certified: NOT carried", arm_d, False),
        (
            "the ref empty for this sha with a stale branch copy in the tree: RED",
            arm_e,
            True,
        ),
        ("the ref not fetched at all: RED, and it says so", arm_f, True),
        (
            "a child that leaves apps/api identical: carried, naming the ancestor",
            arm_g,
            True,
        ),
        (
            "a child that changes apps/api: RED, and it says the ancestor differs",
            arm_h,
            True,
        ),
        ("a claim inside its ceiling: PENDING, naming its run", arm_p, True),
        (
            "the same claim past its ceiling: RED, saying it was claimed and never produced",
            arm_s,
            True,
        ),
        ("no claim at all: RED, and it says both files are absent", arm_n, True),
        (
            "a certificate beside a stale claim: GREEN, the certificate wins",
            arm_cert,
            True,
        ),
        (
            "a red verdict on the record for a commit no measured path matches: RED, naming its own line",  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            arm_rv,
            True,
        ),
        (
            "a green .txt that is not a certificate, with no .green.txt: NOT TRIGGERED, not called a red verdict",  # noqa: E501 - string content that must stay character-for-character; wrapping it would change the value
            arm_gv,
            True,
        ),
        *body_arms,
        *word_arms,
        (
            "a commit no measured path matches: NOT TRIGGERED, saying no verdict was FOUND YET",
            arm_t,
            True,
        ),
        (
            "the same shape with an apps/api change: still RED, so the state does not swallow it",
            arm_m,
            True,
        ),
    ]
    bad = 0
    for name, got, want in arms:
        ok = got is want
        bad += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 1 if bad else 0


if __name__ == "__main__":
    # THE ROOT IS A PARAMETER, BECAUSE THE STATES ARE ONLY TESTABLE AGAINST A FIXTURE. Every arm
    # of this reader is decided by files on a record ref, and a test that cannot point the reader
    # at a temporary repository can only test the functions the reader is built from - never the
    # exit code a caller reads.
    # `--root` defaults to this checkout, so every existing caller keeps its meaning.
    if "--root" in sys.argv:
        _i = sys.argv.index("--root")
        root = (
            Path(sys.argv[_i + 1]).resolve()
            if _i + 1 < len(sys.argv)
            else Path(__file__).resolve().parents[3]
        )
    else:
        root = Path(__file__).resolve().parents[3]
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    if "--freshness" in sys.argv:
        ok, sentence = freshness(root)
        # THE FRESHNESS ARM HAS NO STATE, AND SAYING SO IS NOT A DETAIL. `state` was bound only in
        # the
        # else branch below, so the documented command - `python3
        # apps/api/scripts/gate_last_green.py
        # --freshness`, the usage line in this file's own docstring - printed its sentence and then
        # died
        # with NameError: name 'state' is not defined, on the line that asks whether the state is
        # 'pending'. The suite imports freshness() and never ran the command, so nothing caught it:
        # a
        # documented interface with no caller is an interface nobody has tried. Measured 30 Dec
        # 2026.
        state = None
    else:
        # THE SUBJECT CAN BE NAMED, so a caller whose question is about a commit that is not its
        # checkout
        # (check-api-gate-fresh.mjs under JUDGED_SHA, on a pull_request run) asks about that commit
        # instead of
        # about the merge ref. --sha defaults to HEAD, which is what every caller had before 31 Dec
        # 2026.
        subject = None
        if "--sha" in sys.argv:
            i = sys.argv.index("--sha")
            if i + 1 < len(sys.argv):
                subject = sys.argv[i + 1].strip()
            if not subject or not SHA.match(subject):
                print(f"NOT MEASURED  --sha takes a 40-character lowercase commit, not {subject!r}")
                sys.exit(78)
        state, sentence = verdict(root, head=subject)
        ok = state in ("green", "carried")
        # "not triggered" reads as NOT TRIGGERED, and it is not green: the name says which of the
        # four answers
        # this is, the exit code says what it is worth.
        sentence = f"{state.upper()}  {sentence}"
    print(sentence)
    if state == "pending":
        # 78 IS THE REGISTER'S "NOTHING TO MEASURE HERE YET", and it is the only exit code in this
        # script that does not mean "the tree is wrong". The register maps it to NOT MEASURED with
        # this
        # sentence as the reason, which is the fact: a certificate is being produced for this sha.
        sys.exit(78)
    sys.exit(0 if ok else 1)
