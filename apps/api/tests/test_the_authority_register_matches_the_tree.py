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

WHAT IT CHECKS, in both directions and in three parts:
  a. every tracked markdown whose header claims authority is named in the live list;
  b. every name in the live list still claims authority in its header;
  c. every name listed only under withdrawn-or-qualified has stopped claiming;
  d. the count word equals the number of documents the paragraph accounts for.

WHAT IT DOES NOT DECIDE. Whether a claim is qualified is a reading of prose; the register
says which names are live and which are withdrawn, and this holds the population, the two
lists and the count, because those are the things that go stale silently.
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
    out = subprocess.run(  # noqa: S603 - fixed argv, no shell, the repository's own git
        ["git", "-C", str(REPO), "ls-files", "*.md"],
        capture_output=True,
        text=True,
        check=False,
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


def register() -> tuple[str, list[str], list[str]]:
    """(the count word, the live names, the withdrawn-or-qualified names) from finding 2."""
    text = (REPO / REGISTER).read_text(encoding="utf-8")
    match = re.search(r"^\d+\.\s+\*\*(\w+) documents claim to be the authority", text, re.MULTILINE)
    assert (
        match is not None
    ), "SCOPE.md finding 2 no longer states a count of documents claiming authority"
    start = match.start()
    end = text.find("\n3. **", start)
    paragraph = text[start:end]

    split = re.search(r"Withdrawn or qualified:", paragraph)
    assert split is not None, (
        "SCOPE.md finding 2 no longer separates live claims from withdrawn ones, so this "
        "test cannot tell which direction a name belongs to. Restore the two lists or "
        "change this test with the paragraph."
    )
    live_part, withdrawn_part = paragraph[: split.start()], paragraph[split.end() :]

    def names(part: str) -> list[str]:
        return sorted({n for n in _MD_PATH.findall(part) if n != str(REGISTER)})

    return match.group(1), names(live_part), names(withdrawn_part)


def test_every_document_whose_header_claims_authority_is_named_live():
    live = claimants()
    _word, live_names, _withdrawn = register()
    unnamed = sorted(name for name in live if name not in live_names)
    assert not unnamed, (
        "a document claims authority in its header and docs/SCOPE.md finding 2 does not "
        f"name it as a live claim: {unnamed}. Name it there, and say whether the claim is "
        "in force or has been qualified."
    )


def test_every_name_the_register_calls_live_still_claims_authority():
    live = claimants()
    _word, live_names, _withdrawn = register()
    silent = sorted(name for name in live_names if name not in live)
    assert not silent, (
        "docs/SCOPE.md finding 2 names these as live claims and their headers no longer "
        f"claim authority: {silent}. Move each one to the withdrawn list, or restore the "
        "claim."
    )


def test_every_name_the_register_calls_withdrawn_has_stopped_claiming():
    """A name the register lists ONLY under withdrawn-or-qualified has stopped claiming.

    CLAUDE.md appears in both lists on purpose: its claim is qualified two lines below
    itself, not withdrawn, so it is still a live claim and this arm must not read
    "qualified" as "gone".
    """
    live = claimants()
    _word, live_names, withdrawn = register()
    still = sorted(name for name in withdrawn if name in live and name not in live_names)
    assert not still, (
        "docs/SCOPE.md finding 2 calls these withdrawn or qualified and their headers "
        f"still claim authority: {still}. Either the withdrawal did not happen or the "
        "register is out of date."
    )


def test_the_count_word_matches_the_number_of_documents_the_register_accounts_for():
    """The count is the register's own arithmetic: every document it names, live or gone.

    The first version compared the word to the number of claimants in the tree, which is a
    different quantity: "Four documents claim to be the authority" counts the three live
    claims and the one it records as withdrawn. Comparing it to the live set made the
    paragraph's own accounting unreadable, and comparing it to nothing at all is how a
    stale count survives.
    """
    word, live_names, withdrawn_names = register()
    accounted = sorted(set(live_names) | set(withdrawn_names))
    assert word.lower() in WORDS, f"the register states a count this test cannot read: {word!r}"
    assert WORDS[word.lower()] == len(accounted), (
        f"docs/SCOPE.md says {word} documents claim authority and names {len(accounted)}: "
        f"{accounted}"
    )
