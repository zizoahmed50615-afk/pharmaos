"""
DOC-006: the register that says who claims authority must match the tree that claims it.

`docs/SCOPE.md` finding 2 is the list of documents that claim to be the authority on what
to follow. Its own sentence promises that this test "reads the tree, counts the documents
whose header claims authority, and fails when this paragraph and the tree disagree - in
either direction". The first version of this file did not do that: it read a hard-coded
list of nine paths, so a fifth document claiming authority was invisible to it, and a name
the register keeps after it has withdrawn was never checked at all. Measured on 1 Jan 2027
against the landed tree at 583b67c, three experiments:

  A1  a new file docs/ERP-MASTER-ROADMAP-v5-ar.md whose header says «ملحق V5 هو المرجع
      التنفيذي الأول عند أي تعارض»: the old test counted four claimants and both tests
      PASSED.
  B   README.md's claiming line replaced with a withdrawal while the register still named
      it: three claimants, word "Three", both tests PASSED - the withdrawal direction was
      not checked.
  C   control, CLAUDE.md's claim removed with the count word left at Four: the count test
      FAILED, which is the only arm that worked.

So the population is now the tree rather than a list, and the count is derived from it.

THE POPULATION IS THE INDEX, NOT THE WORKING TREE. `git ls-files '*.md'` lists what git
tracks, so a markdown file that exists on disk and is untracked is invisible to this test.
In CI that costs nothing - the checkout is the index. In a pre-commit run over a new file
it costs the one thing this test exists for, which is why the file is not meant to be run
there as a gate; if that changes, the population has to become the union of the index and
the staged paths, not `os.walk`.

WHAT IT CHECKS, in both directions and in four parts:
  a. every tracked markdown whose header claims authority is named in the live list;
  b. every name in the live list still claims authority in its header;
  c. every name the register records as withdrawn has stopped claiming;
  d. the sentence's own arithmetic: the total it states is its live count plus the names
     it calls withdrawn, and the live count is the number of names in the live list.

WHAT IT DOES NOT DECIDE. Whether a claim is qualified is a reading of prose; the register
says which names are live, which it records as withdrawn, and how many that is, and this
holds the population, the three lists and the arithmetic, because those are the things
that go stale silently.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
REGISTER = Path("docs/SCOPE.md")

# A claim of authority is a document named as the one that wins, or the Arabic phrases the
# roadmaps use, or this document saying it of itself. The first version of this pattern took
# every "governs", "wins" and "authority" in a header, and a whole-tree scan then found ten
# claimants: a migration comment that "explains which governs", a gate that "wins" over the
# eye, "first hit wins" in a dispatch note, "the judgement that governs all of them" in a
# skill. None of those is a document claiming to be the authority, so the verbs alone are
# not the claim - the subject has to be a document. Measured on this tree the tightened
# pattern yields exactly the three live claimants the register names, and README.md's
# deferral to docs/SCOPE.md is correctly not a claim by README.
CLAIM = re.compile(
    r"(المرجع التنفيذي الأول|المرجع الأساسي)"
    r"|`[^`]+\.md`\s+wins\b"
    r"|`[^`]+\.md`\s+is the authority\b"
    r"|(this document|this file)\s+(wins\b|governs\b|is the authority)",
    re.IGNORECASE,
)
HEADER_LINES = 30
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
_MD_PATH = re.compile(r"`([A-Za-z0-9_./-]+\.md)(?::\d+)?`")


def tracked_markdown() -> list[str]:
    """Every markdown file git tracks, so a new document cannot arrive outside the population."""
    # A DEADLINE, BECAUSE A CHILD WITH NONE IS A SILENCE RATHER THAN A FAILURE. The suite's
    # test_no_unbounded_subprocess refuses a subprocess call here without timeout=, and it was
    # right: this call is the one place the test shells out, and a git that hangs would hang the
    # suite instead of failing it.
    out = subprocess.run(  # noqa: S603 - fixed argv, no shell, the repository's own git
        ["git", "-C", str(REPO), "ls-files", "*.md"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if out.returncode != 0 or not out.stdout.strip():
        raise AssertionError(
            "cannot list the tracked markdown files, so the population is unknown and this "
            f"test would pass by measuring nothing: git exited {out.returncode} and printed "
            f"{out.stderr.strip()[:200]!r}"
        )
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def claimants() -> set[str]:
    """Every tracked markdown whose header claims authority. The register itself is excluded."""
    found: set[str] = set()
    for name in tracked_markdown():
        if name == str(REGISTER):
            continue
        path = REPO / name
        if not path.is_file():
            continue
        try:
            header = "\n".join(path.read_text(encoding="utf-8").splitlines()[:HEADER_LINES])
        except UnicodeDecodeError:
            continue
        if CLAIM.search(header):
            found.add(name)
    return found


def register() -> tuple[str, str, str, list[str], list[str]]:
    """(total word, live word, withdrawn word, live names, withdrawn names) from finding 2.

    The sentence states the accounting rather than a bare number: "Four documents have
    claimed to be the authority: three claim it live, and `README.md` is the one recorded
    below as withdrawn." A bare "Four documents claim to be the authority" read as wrong to
    anyone who counted claimants, because the tree holds three - so the sentence was the
    thing to change, and this test now reads the arithmetic it states.
    """
    text = (REPO / REGISTER).read_text(encoding="utf-8")
    match = re.search(
        r"^\d+\.\s+\*\*(\w+) documents have claimed to be the authority: (\w+) claim it live,"
        r" (\w+) (?:is|are)\s+recorded below as\s+withdrawn \(([^)]+)\)",
        text,
        re.MULTILINE,
    )
    assert match is not None, (
        "SCOPE.md finding 2 no longer states the accounting this test reads: it must say how "
        "many documents have claimed authority, how many claim it live, and which it records "
        "as withdrawn. Restore that shape or change this test with the sentence."
    )
    total_word = match.group(1)
    live_word = match.group(2)
    withdrawn_word = match.group(3)
    withdrawn_part = match.group(4)
    start = match.start()
    end = text.find("\n3. **", start)
    paragraph = text[start:end]

    live_split = re.search(r"Live claims:", paragraph)
    assert live_split is not None, (
        "SCOPE.md finding 2 no longer separates its live claims, so this test cannot tell "
        "which names the sentence's live count is about."
    )
    withdrawn_split = re.search(r"Withdrawn or qualified:", paragraph)
    assert withdrawn_split is not None, (
        "SCOPE.md finding 2 no longer separates its withdrawn claims from its live ones, so this "
        "test cannot tell which names the live list ends at."
    )
    live_part = paragraph[live_split.end() : withdrawn_split.start()]
    live_names = sorted({n for n in _MD_PATH.findall(live_part) if n != str(REGISTER)})
    withdrawn_names = sorted({n for n in _MD_PATH.findall(withdrawn_part) if n != str(REGISTER)})
    return total_word, live_word, withdrawn_word, live_names, withdrawn_names


def test_every_document_whose_header_claims_authority_is_named_live():
    live = claimants()
    _total, _live_word, _withdrawn_word, live_names, _withdrawn = register()
    unnamed = sorted(name for name in live if name not in live_names)
    assert not unnamed, (
        "a document claims authority in its header and docs/SCOPE.md finding 2 does not "
        f"name it as a live claim: {unnamed}. Name it there, and say whether the claim is "
        "in force or has been qualified."
    )


def test_every_name_the_register_calls_live_still_claims_authority():
    live = claimants()
    _total, _live_word, _withdrawn_word, live_names, _withdrawn = register()
    silent = sorted(name for name in live_names if name not in live)
    assert not silent, (
        "docs/SCOPE.md finding 2 names these as live claims and their headers no longer "
        f"claim authority: {silent}. Move each one to the withdrawn list, or restore the "
        "claim."
    )


def test_every_name_the_register_records_as_withdrawn_has_stopped_claiming():
    """A name the sentence records as withdrawn has to have stopped claiming.

    CLAUDE.md is named in the second list as qualified rather than withdrawn, and its claim
    is qualified two lines below itself, so it is still live and this arm must not read
    "qualified" as "gone". That is why the sentence names the withdrawn one explicitly.
    """
    live = claimants()
    _total, _live_word, _withdrawn_word, _live_names, withdrawn = register()
    still = sorted(name for name in withdrawn if name in live)
    assert not still, (
        "docs/SCOPE.md finding 2 records these as withdrawn and their headers still claim "
        f"authority: {still}. Either the withdrawal did not happen or the register is out "
        "of date."
    )


def test_the_sentence_arithmetic_matches_the_lists_and_the_tree():
    """The sentence's own arithmetic, and then the population behind it.

    A reader who counts claimants gets the tree's number; the sentence has to add up to it
    rather than state a bare numeral that disagrees with it.
    """
    total_word, live_word, withdrawn_word, live_names, withdrawn = register()
    for word in (total_word, live_word, withdrawn_word):
        assert word.lower() in WORDS, f"the register states a count this test cannot read: {word!r}"
    total = WORDS[total_word.lower()]
    stated_live = WORDS[live_word.lower()]
    stated_withdrawn = WORDS[withdrawn_word.lower()]
    assert total == stated_live + stated_withdrawn, (
        f"docs/SCOPE.md says {total_word} documents have claimed authority, {live_word} claim it "
        f"live and {withdrawn_word} is withdrawn - that does not add up"
    )
    assert stated_withdrawn == len(withdrawn), (
        f"docs/SCOPE.md says {withdrawn_word} is recorded as withdrawn and names {len(withdrawn)}: "
        f"{withdrawn}"
    )
    assert stated_live == len(live_names), (
        f"docs/SCOPE.md says {live_word} documents claim it live and its live list names "
        f"{len(live_names)}: {live_names}"
    )
    # AND THE POPULATION BEHIND THE LIVE COUNT IS ALREADY PINNED by the two arms above: every
    # claimant is in the live list and every name in the live list claims, which is set equality.
    # The sentence's total is deliberately NOT asserted against the tree's claimant count: it
    # counts the four documents that have claimed, one of which has withdrawn, and a reader who
    # counted only live claimants would find three and be right about a different question.
