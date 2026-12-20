"""One medication name key, proved by running the same corpus through both.

The defect this pins: the Python key was ``trade_name.strip().casefold()``, which
keeps internal whitespace, while the catalog import's in-file dedupe cache
(the import's own normaliser, since deleted) collapsed it. So "CONCOR NEAR abc123" and
"concor  near  abc123" were one medicine to the import and two to the unique
index, and a pharmacy could end up with its stock split across two catalogue
entries.

Nothing here compares the two implementations by reading them. The parity tests
run one input through the Python key and through ``medication_name_key_sql`` on a
real PostgreSQL and compare the strings byte for byte; the sweep does it for every
codepoint. The SQL function is GENERATED from the Python declaration, and one
test regenerates it and asserts the committed migration still matches.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.medication_names import (
    STRIPPED_WHITESPACE,
    in_key_alphabet,
    medication_name_key,
)
from pharmaos_api.services import pilot_import

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATION = (
    REPO_ROOT
    / "supabase"
    / "migrations"
    / "20261217000175_medication_name_key_collapses_whitespace.sql"
)

#: Inputs chosen so that a failure names the character class that broke.
CORPUS = [
    "",
    "   ",
    "concor near abc123",
    "  concor  near  abc123  ",
    "CONCOR NEAR abc123",
    "concor\tnear\tabc123",
    "concor\nnear",
    "concor\rnear",
    "concor\x0bnear",
    "concor\x0cnear",
    " \t concor \n\n near \r abc123 \t ",
    "concor\u00a0near",
    "\u00a0concor near\u00a0",
    "concor\u202fnear",
    "concor\u2002near",
    "concor\u3000near",
    "concor\u1680near",
    "concor\x85near",
    "concor\x1cnear",
    "concor\u2028near",
    "كونكور  5  مجم",
    "كوــنكور 5",
    "كُونكُور 5",
    "كونكور ٥ مجم",
    "كونكور ٥  مجم",
    "Straße 500",
    "STRASSE 500",
    "ÀÉÎÕÜ 500",
    "ﬁlm 500",
    "ΣΟΦΙΑΣ",
    "ΑΣ 5",
    "Ꭰ 5",
    "İSTANBUL 500",
    "ＡＣＮＥ 100",
    "con\u00adcor",
]


async def _sql_key(session: AsyncSession, value: str) -> str:
    return (
        await session.execute(text("SELECT medication_name_key_sql(:v)"), {"v": value})
    ).scalar_one()


def test_the_key_collapses_internal_whitespace() -> None:
    """The exact pair from the bug report: one medicine, one key."""
    assert medication_name_key("CONCOR NEAR abc123") == "concor near abc123"
    assert medication_name_key("  concor  near  abc123  ") == "concor near abc123"
    assert medication_name_key("concor\tnear\tabc123") == "concor near abc123"


def test_two_spellings_of_one_medicine_are_one_identity_in_an_import() -> None:
    """The import boundary, where the two rules used to disagree.

    Deliberately not a comparison of two normalisers: that became vacuous the
    moment the import stopped having its own rule. It runs the path a pharmacy's
    workbook actually takes - the classifier's in-file dedupe cache and its name
    index - and asserts that two spellings of one medicine become one identity
    there, the same identity the unique index enforces in the database.
    """
    base = {
        "gtin": "12345678",
        "quantity": "10",
        "purchase_price": "50",
        "expiry_date": dt.datetime(2028, 12, 31),
        "batch_number": "B1",
    }
    rows = [
        dict(base, trade_name_en="CONCOR 5 MG"),
        dict(base, trade_name_en="concor   5   mg"),
    ]
    outcomes, totals = pilot_import.classify_rows(
        [(i + 2, dict(row)) for i, row in enumerate(rows)],
        pilot_import.PHARMAOS_WORKBOOK_V1,
    )

    assert outcomes[0].kind == pilot_import.CREATE
    assert outcomes[1].kind == pilot_import.REJECT
    assert outcomes[1].reason == "duplicate_batch"
    assert totals.created == 1

    catalogue = {medication_name_key("CONCOR 5 MG"): "egmed_000001"}
    for spelling in ("CONCOR 5 MG", "concor   5   mg", "  CONCOR 5 MG  "):
        linked, _ = pilot_import.classify_rows(
            [(2, dict(base, trade_name_en=spelling, batch_number="B9"))],
            pilot_import.PHARMAOS_WORKBOOK_V1,
            by_name=catalogue,
        )
        assert linked[0].kind == pilot_import.LINK
        assert linked[0].reason == "matched_name"
        assert linked[0].medication_id == "egmed_000001"


@pytest.mark.parametrize("value", CORPUS)
async def test_the_sql_key_matches_the_python_key(db_session: AsyncSession, value: str) -> None:
    assert await _sql_key(db_session, value) == medication_name_key(value)


def test_the_strip_set_is_exactly_pythons_isspace() -> None:
    """The constant is the whole set, in both directions."""
    isspace = {chr(cp) for cp in range(0x110000) if chr(cp).isspace()}
    assert set(STRIPPED_WHITESPACE) == isspace
    assert len(STRIPPED_WHITESPACE) == len(set(STRIPPED_WHITESPACE)) == len(isspace)


def test_split_splits_on_exactly_the_strip_set() -> None:
    """Why " ".join(value.split()) is the collapse: split's set is strip's set.

    A character ``split()`` treats as whitespace but ``strip()`` does not would
    make the key collapse a character it leaves in place, so this is asserted over
    every codepoint rather than assumed.
    """
    for cp in range(0x110000):
        char = chr(cp)
        splits = ("a" + char + "b").split() == ["a", "b"]
        assert splits == (char in STRIPPED_WHITESPACE), f"U+{cp:04X} disagrees"


def test_the_alphabet_is_the_declared_one() -> None:
    """ASCII, Latin-1 and Arabic - and nothing that was never measured."""
    assert all(in_key_alphabet(c) for c in "AaZz09ÀÉßÞ")
    assert all(in_key_alphabet(c) for c in "كونكور")
    for char in ("Α", "α", "Ꭰ", "Б", "İ"):
        assert not in_key_alphabet(char), f"{char} must be outside the alphabet"


async def test_the_two_implementations_agree_on_every_codepoint(db_session: AsyncSession) -> None:
    """The sweep, with no assumption about why they might differ.

    An earlier version of this test decided in advance which divergences were
    allowed - case-only ones - and so could not see a positional mapping at all:
    Greek capital sigma lowercases to final sigma at a word end while casefold
    always gives sigma. This version assumes nothing: every codepoint goes through
    both implementations in a bracketing context and the strings must be equal.
    Surrogates are skipped because PostgreSQL cannot store them in UTF-8.
    """
    divergences: list[tuple[int, str, str]] = []
    for low, high in ((1, 0xD7FF), (0xE000, 0x10FFFF)):
        rows = (
            await db_session.execute(
                text(
                    "SELECT cp, medication_name_key_sql("
                    "chr(cp) || 'A' || chr(cp) || 'B' || chr(cp))"
                    " FROM (SELECT generate_series(:lo, :hi) AS cp) AS g"
                ).bindparams(lo=low, hi=high)
            )
        ).all()
        for cp, sql_key in rows:
            sample = chr(cp) + "A" + chr(cp) + "B" + chr(cp)
            if sql_key != medication_name_key(sample):
                divergences.append((cp, medication_name_key(sample), sql_key))
    assert divergences == [], f"{len(divergences)} disagree, first: {divergences[:5]}"


def test_the_committed_sql_is_what_the_generator_produces() -> None:
    """The SQL twin is generated, so it cannot drift from the Python declaration.

    A hand-spelled fold list is always one character short somewhere. This makes
    the shortfall impossible by construction: edit the alphabet on the Python
    side, regenerate, and the committed migration must match byte for byte.
    """
    from tools.generate_medication_name_key_sql import BEGIN, END, render

    body = MIGRATION.read_text(encoding="utf-8")
    assert BEGIN in body and END in body, "the GENERATED markers are missing"
    start = body.index(BEGIN)
    end = body.index(END) + len(END)
    assert body[start:end] == render(), (
        "the committed SQL twin differs from the generator output: run "
        "`python tools/generate_medication_name_key_sql.py` from apps/api"
    )


async def test_case_outside_the_alphabet_passes_through(db_session: AsyncSession) -> None:
    """The declared alphabet is a decision, pinned by name.

    Two names differing only by a case outside the alphabet are two identities.
    That is the trade this key makes, and this is where it is recorded: if someone
    widens the alphabet, this fails and they have to say so on purpose.
    """
    for upper, lower in [("Α", "α"), ("Ꭰ", "ꭰ"), ("Б", "б")]:
        sample = f"Panadol {upper}"
        assert await _sql_key(db_session, sample) == medication_name_key(sample)
        assert medication_name_key(sample) != medication_name_key(f"Panadol {lower}")


async def test_case_inside_the_alphabet_folds_on_both_sides(db_session: AsyncSession) -> None:
    """Every fold the alphabet declares is applied identically on both sides."""
    for sample in ("Panadol ÀÉÎÕÜ", "panadol àéîõü", "Straße 500", "STRASSE 500"):
        assert await _sql_key(db_session, sample) == medication_name_key(sample)
    assert medication_name_key("Straße 500") == medication_name_key("STRASSE 500")


async def test_arabic_tatweel_harakat_and_digits_are_kept(db_session: AsyncSession) -> None:
    """The rule's stated position on Arabic characters, asserted rather than written."""
    tatweel = "كوــنكور 5"
    plain = "كونكور 5"
    vocalised = "كُونكُور 5"
    arabic_digits = "كونكور ٥ مجم"
    ascii_digits = "كونكور 5 مجم"

    for value in (tatweel, plain, vocalised, arabic_digits):
        assert medication_name_key(value) == await _sql_key(db_session, value)

    # Tatweel is kept: it is a filler, not whitespace.
    assert "\u0640" in medication_name_key(tatweel)
    assert medication_name_key(tatweel) != medication_name_key(plain)
    # Harakat are kept: this sample carries a DAMMA (U+064F), and a vocalised name
    # is a different key from its plain spelling.
    assert "\u064f" in vocalised
    assert "\u064f" in medication_name_key(vocalised)
    assert medication_name_key(vocalised) != medication_name_key(plain)
    # Arabic-Indic digits are kept: no transliteration to ASCII.
    assert "٥" in medication_name_key(arabic_digits)
    assert medication_name_key(arabic_digits) != medication_name_key(ascii_digits)


async def test_zero_width_and_format_characters_are_kept(db_session: AsyncSession) -> None:
    """Invisible characters stay in the key, so no two visible names are merged."""
    for char in ("\u200b", "\ufeff", "\u200e", "\u200f"):
        value = "concor" + char + "near"
        assert medication_name_key(value) == await _sql_key(db_session, value)
        assert char in medication_name_key(value), f"U+{ord(char):04X} was removed"


async def test_a_raw_insert_is_keyed_by_the_collapsing_rule(db_session: AsyncSession) -> None:
    """The trigger, not just the application, must write the collapsing key."""
    trade_name = f"  Collapse  Probe {uuid_hex()}  "
    row = (
        await db_session.execute(
            text("INSERT INTO medications (trade_name) VALUES (:n) RETURNING name_key").bindparams(
                n=trade_name
            )
        )
    ).scalar_one()
    assert row == medication_name_key(trade_name)
    assert "  " not in row


async def test_the_index_refuses_two_spellings_that_differ_only_by_internal_space(
    db_session: AsyncSession,
) -> None:
    """The whole point, proved by the database rather than by the function.

    Two rows whose trade names differ only by repeated internal spaces must not be
    able to exist as two live medications. This is the failure that split a
    pharmacy's stock across two catalogue entries.
    """
    token = uuid_hex()
    first = f"CONCOR NEAR {token}"
    second = f"concor  near  {token}"

    await db_session.execute(
        text("INSERT INTO medications (trade_name) VALUES (:n)").bindparams(n=first)
    )
    with pytest.raises(IntegrityError):
        await db_session.execute(
            text("INSERT INTO medications (trade_name) VALUES (:n)").bindparams(n=second)
        )


def uuid_hex() -> str:
    """A short unique token, so a test never collides with seeded catalogue rows."""
    import uuid

    return uuid.uuid4().hex[:10]
