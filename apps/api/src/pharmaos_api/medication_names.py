"""The one definition of a medication's duplicate-name key.

Every path that creates or renames a medication — the catalog import, the CLI
seed, the manual create and the PATCH rename — writes ``medications.name_key``
through :func:`medication_name_key`, and the migration that backfills the column
uses the same normalisation. Keeping one definition is what makes the partial
unique index guard exactly what the application checks.

The rule has two parts.

1. WHITESPACE. Every run of whitespace collapses to one space and the ends are
   stripped. Until migration 20261217000100 the key was strip-then-casefold with
   internal whitespace left alone, so "Panadol 500" and "Panadol  500" were two
   different keys. The catalog import's in-file dedupe cache
   (the import's own normaliser, since deleted) already collapsed them into one, so the two
   halves of the system disagreed about whether they were one medicine, and the
   unique index could not stop the second row because the key it saw was
   different. A pharmacy then ends up with its stock split across two catalogue
   entries and the POS shows the same medicine twice with half the stock in each.

2. CASE, INSIDE A DECLARED ALPHABET. Case folding applies only to characters in
   ``KEY_ALPHABET_RANGES`` - Latin basic, the Latin-1 supplement letters, ASCII
   digits, the Arabic block, and the punctuation listed in
   ``KEY_ALPHABET_PUNCTUATION``. Inside it the fold is ``str.casefold()``;
   outside it every character passes through byte-identical on both sides.

Why an alphabet rather than all of Unicode: the SQL twin (``medication_name_key_sql``,
migration 20261217000100) has to reproduce whatever this function does, and
Unicode's full case folding needs a 1,490-entry table that drifts with the
server's Unicode version. The previous attempt at a partial table was measured at
412 divergences over the codepoint space - every one of them a pair the unique
index would accept while the importer called it one medicine, which is the defect
this module exists to prevent. A declared alphabet that is exactly identical on
both sides is worth more than Greek and Cherokee coverage that is not.

The cost, stated rather than left to be discovered: two names differing only by a
case OUTSIDE the alphabet are two identities. Greek "Α" and "α" key differently,
and so do Cherokee "Ꭰ" and "ꭰ". For an Egyptian pharmacy catalogue, which is
Latin and Arabic, that is the right trade. If a catalogue ever needs another
script, extend the alphabet in both places; the sweep in
``tests/test_medication_name_key_collapse.py`` runs every codepoint through both
implementations and compares them, so an extension that is not made in both
places fails a test instead of splitting a medicine in two.

What the rule deliberately does NOT touch, written down here so it cannot drift:

* ARABIC TATWEEL (U+0640) is kept. It is a letter-shaped filler, not whitespace,
  and deleting it would merge two names a file spells differently and a
  pharmacist can see are spelled differently.
* HARAKAT (U+064B-U+0652 and U+0670) are kept. They are combining marks, not
  whitespace, so "كُونكُور" and "كونكور" are two keys. Folding them would merge a
  vocalised name with its plain spelling and change which medicine an import
  links to.
* ARABIC-INDIC DIGITS (U+0660-U+0669) and the extended block (U+06F0-U+06F9) are
  kept as they are: no transliteration to ASCII. The digits carry no case, and
  rewriting "٥" to "5" would collide a product that prints its strength in
  Arabic-Indic digits with a different one that prints it in ASCII.
* ZERO-WIDTH characters (U+200B ZWSP, U+FEFF BOM, U+200E/U+200F marks) are kept
  for the same reason: they are invisible, so a key that silently deleted them
  would merge two names nobody can tell apart on screen.
"""

from __future__ import annotations

#: Every character Python's ``str.strip()`` removes, spelled out once. The SQL
#: function ``medication_name_key_sql`` (migration 20261217000100) must strip
#: AND collapse exactly this set; tests/test_medication_name_key_collapse.py
#: compares the two character by character so the SQL side cannot drift back to
#: a space-only set, and also proves that ``str.split()`` - the collapse step -
#: splits on exactly these characters and no others.
STRIPPED_WHITESPACE = (
    "\t\n\v\f\r \x1c\x1d\x1e\x1f\x85\xa0"
    "\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)

#: The alphabet the key folds case for, as inclusive codepoint ranges. Case
#: folding applies ONLY inside it; every character outside passes through
#: byte-identical, in this function and in the SQL twin alike. Latin basic,
#: Latin-1 supplement letters (ß, Æ, Þ, µ among them), ASCII digits, and the
#: whole Arabic block - letters, harakat, tatweel and Arabic-Indic digits, none
#: of which carry case but all of which this key must leave exactly as typed.
KEY_ALPHABET_RANGES = (
    (0x0030, 0x0039),  # 0-9
    (0x0041, 0x005A),  # A-Z
    (0x0061, 0x007A),  # a-z
    (0x00C0, 0x00FF),  # Latin-1 supplement letters
    (0x0600, 0x06FF),  # Arabic block
)

#: The punctuation an Egyptian catalogue's trade names actually carry, declared
#: rather than inferred. None of it has case, so listing it changes no key; it
#: states what the key is allowed to look at.
KEY_ALPHABET_PUNCTUATION = " .,-/+()%':;&_#*!?[]"

# Advisory-lock key for the medication name space. The catalog import and the
# CLI seed both take it, so two writers cannot create the same trade name at once.
CATALOG_NAME_LOCK_KEY = 0x50484152  # "PHAR"


def in_key_alphabet(char: str) -> bool:
    """Whether ``char`` is inside the declared alphabet the key folds case for."""
    if char in KEY_ALPHABET_PUNCTUATION:
        return True
    codepoint = ord(char)
    return any(low <= codepoint <= high for low, high in KEY_ALPHABET_RANGES)


def medication_name_key(trade_name: str) -> str:
    """Return the duplicate-name key for a trade name.

    ``" ".join(value.split())`` is strip-and-collapse in one step: ``str.split()``
    with no argument splits on exactly the characters ``str.strip()`` removes and
    drops the empty pieces, so a padded, tab-separated or double-spaced name keys
    the same as its single-spaced spelling.

    Then casefold, but only inside ``KEY_ALPHABET_RANGES``. A character outside
    the alphabet is left exactly as it was typed, because the SQL twin can only
    reproduce a fold it can spell out, and a key that folds on one side and not
    the other is the defect this module exists to prevent.
    """
    collapsed = " ".join(trade_name.split())
    return "".join(
        char.casefold() if in_key_alphabet(char) else char for char in collapsed
    )


def key_alphabet_case_pairs() -> tuple[str, str, tuple[tuple[str, str], ...]]:
    """The case folds inside the alphabet, as data, so nobody hand-spells them.

    Returns ``(from_chars, to_chars, expanding)``: the single-character folds as
    two equal-length strings for SQL ``translate()``, and the folds that expand to
    several characters as pairs. Migration 20261217000100's function body is
    GENERATED from this function by ``tools/generate_medication_name_key_sql.py``,
    and ``tests/test_medication_name_key_collapse.py`` regenerates it and asserts
    the committed SQL is byte-identical. A hand-written fold list is always one
    character short somewhere - an earlier attempt was caught folding three
    characters on one side that the other passed through - so the list is derived
    from the alphabet rather than typed.
    """
    from_chars: list[str] = []
    to_chars: list[str] = []
    expanding: list[tuple[str, str]] = []
    for low, high in KEY_ALPHABET_RANGES:
        for codepoint in range(low, high + 1):
            char = chr(codepoint)
            folded = char.casefold()
            if folded == char:
                continue
            if len(folded) == 1:
                from_chars.append(char)
                to_chars.append(folded)
            else:
                expanding.append((char, folded))
    return "".join(from_chars), "".join(to_chars), tuple(expanding)
