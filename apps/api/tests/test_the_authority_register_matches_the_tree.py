"""
DOC-006: the register that says who claims authority must match the tree that claims it.

`docs/SCOPE.md` finding 2 is the list of documents that claim to be the authority on what to
follow. On 1 January 2027 it said "three documents" and named three, while the tree held four:
`docs/ERP-MASTER-ROADMAP-v4-ar.md` had landed after the sentence was written, and two of the
three it named had since been withdrawn or qualified. A conflict register that is not maintained
reads as a closed list, which is worse than no list at all - so this test is what keeps it live.

Two failures, in both directions: a document whose header claims authority and that the register
does not name, and a count in the register's own words that disagrees with the number of
claimants in the tree. A register that says "four" over a list of three is a failure rather than
a typo.

THE POPULATION IS THE HEADER, and that is stated rather than implied: a claim in the first
thirty lines is a claim a reader meets before they meet anything else. A claim buried in a body
is not counted, and if that turns out to matter the answer is to widen this constant, not to
argue with the test.

WHAT THIS TEST DOES NOT DECIDE. Whether a claim is qualified, withdrawn or in force is a reading
of prose, and the register says which is which in words. This holds the population and the
count, because those are the two things that go stale silently.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

# The documents that could claim authority: the entry point, the handbook, the decision log, the two
# roadmaps and the two plans that were superseded. `docs/SCOPE.md` is not here because it is the
# register itself - it quotes the claims in order to name them, and counting its own quotations
# would make the number it states unreadable. The population is written out rather than globbed, so
# adding a document here is the deliberate act of deciding it is in scope.
CANDIDATES = [
    "README.md",
    "CLAUDE.md",
    "DECISIONS.md",
    "CONTRACT.md",
    "AGENTS.md",
    "docs/ERP-MASTER-ROADMAP-v3-ar.md",
    "docs/ERP-MASTER-ROADMAP-v4-ar.md",
    "docs/erp-plan-v5.md",
    "docs/erp-launch-plan-ar-v4.md",
]

# A claim of authority, in the words the documents use: the two Arabic phrases the roadmaps use for
# "the first executive reference on any conflict", and the English ones the entry point uses.
CLAIM = re.compile(
    r"(المرجع التنفيذي الأول|المرجع الأساسي|is the authority|governs|wins over"
    r"|first executive reference)",
)
HEADER_LINES = 30
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def claimants() -> set[str]:
    """Every document in the population whose header claims authority."""
    found: set[str] = set()
    for name in CANDIDATES:
        path = REPO / name
        if not path.is_file():
            continue
        header = "\n".join(path.read_text(encoding="utf-8").splitlines()[:HEADER_LINES])
        if CLAIM.search(header):
            found.add(name)
    return found


def register() -> tuple[str, str]:
    """(the count word the register states, the text of finding 2)."""
    text = (REPO / "docs" / "SCOPE.md").read_text(encoding="utf-8")
    match = re.search(r"^\d+\.\s+\*\*(\w+) documents claim to be the authority", text, re.MULTILINE)
    assert (
        match is not None
    ), "SCOPE.md finding 2 no longer states a count of documents claiming authority"
    start = match.start()
    end = text.find("\n3. **", start)
    return match.group(1), text[start:end]


def test_the_register_names_every_document_whose_header_claims_authority():
    live = claimants()
    _word, paragraph = register()
    unnamed = sorted(name for name in live if name not in paragraph)
    assert not unnamed, (
        "a document claims authority in its header and docs/SCOPE.md finding 2 does not name it: "
        f"{unnamed}. Name it there, and say whether the claim is in force or has been qualified."
    )


def test_the_count_word_matches_the_number_of_claimants_in_the_tree():
    word, _paragraph = register()
    live = claimants()
    assert word.lower() in WORDS, f"the register states a count this test cannot read: {word!r}"
    assert WORDS[word.lower()] == len(live), (
        f"docs/SCOPE.md says {word} documents claim authority; the tree has {len(live)}: "
        f"{sorted(live)}"
    )
