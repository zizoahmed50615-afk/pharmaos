"""The ingredient resolver must refuse a near-miss rather than resolve it.

A wrong ingredient on a prescription screen is a dispensing error, not a data
blemish, so similarity may never be the only reason a token resolves. These tests
pin the refusals, so that widening the ladder fails here first.

Two defects were found while writing them:
  * the containment rung was fed a stem with its qualifier stripped, so "snake
    oil" became "snake" and contained-matched "snake antivenin";
  * the head-noun guard was applied to single-word names, where the "head noun"
    is the whole word, so single-word spelling repair never fired at all.
The first is fixed here. The second is under measurement, because enabling it
also lets "bearberry extract" reach "barberry extract" and "nicotinic acid"
reach "nicotinuric acid", and a repair that cannot tell those apart is worse
than no repair. Until that is settled, misspellings belong in the written
SYNONYMS table, which is what the last test asserts.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import ClassVar

import pytest

IDENTITY_PATH = Path(__file__).resolve().parents[1] / "identity.py"


def _load_identity():
    if not IDENTITY_PATH.exists():  # pragma: no cover
        pytest.skip("identity.py is not present in this tree")
    spec = importlib.util.spec_from_file_location("catalog_identity", IDENTITY_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def identity():
    return _load_identity()


def _matcher(identity, tmp_path, names):
    """A matcher over a hand-written vocabulary, loaded through the real entry point."""
    payload = {
        "minConceptGroup": {
            "minConcept": [
                {"rxcui": f"rx{i}", "name": name} for i, name in enumerate(names)
            ]
        }
    }
    path = tmp_path / "rx_in.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return identity.Matcher(identity.load_index(str(path)))


def test_near_miss_pair_is_refused(identity, tmp_path):
    """dapoxetine must not resolve to paroxetine or duloxetine."""
    matcher = _matcher(
        identity, tmp_path, ["paroxetine", "duloxetine", "cyanocobalamin"]
    )
    result = matcher.match("dapoxetine")
    assert result is None, f"dapoxetine resolved to {result!r}; these are different drugs"


def test_middle_difference_is_refused(identity, tmp_path):
    """prednisolone and prednisone are different drugs that share a prefix."""
    matcher = _matcher(identity, tmp_path, ["prednisone"])
    assert matcher.match("prednisolone") is None


def test_first_letter_difference_is_refused(identity, tmp_path):
    """oxycodone and hydrocodone are different drugs."""
    matcher = _matcher(identity, tmp_path, ["hydrocodone"])
    assert matcher.match("oxycodone") is None


def test_digit_change_is_a_different_substance(identity, tmp_path):
    """vitamin b1 is not vitamin b12."""
    matcher = _matcher(identity, tmp_path, ["vitamin b12"])
    assert matcher.match("vitamin b1") is None


def test_head_noun_must_agree(identity, tmp_path):
    """A shared first word is not a match: snake oil is not an antivenin."""
    matcher = _matcher(identity, tmp_path, ["snake antivenin"])
    assert matcher.match("snake oil") is None


def test_exact_lookup_still_works(identity, tmp_path):
    matcher = _matcher(identity, tmp_path, ["paracetamol"])
    assert matcher.match("paracetamol")[3] == "exact"


def test_written_synonym_still_resolves(identity, tmp_path):
    """A hand-written synonym is the sanctioned route for an irregular spelling."""
    matcher = _matcher(identity, tmp_path, ["thiamine"])
    result = matcher.match("b1")
    assert result is not None, "the SYNONYMS table must keep working"
    assert result[3] == "synonym"
    assert result[1].lower() == "thiamine"


def test_qualifier_tail_containment_is_allowed(identity, tmp_path):
    """A candidate that is the query plus qualifier words is a real match."""
    matcher = _matcher(identity, tmp_path, ["anise seed extract"])
    result = matcher.match("anise seed")
    assert result is not None
    assert result[3] == "contained"
    assert result[1].lower() == "anise seed extract"


class TestHazardousPairsStayRefused:
    """The regression group: substances a relaxed similarity rule would conflate.

    Each pair below was resolved by the old resolver and is a different substance
    or preparation. If someone relaxes the matching ladder, these tests name
    exactly what they are about to make one ingredient.
    """

    HAZARDS: ClassVar[list[tuple[str, str, str]]] = [
        ("aqua", "aqua regia", "water against a corrosive"),
        ("ivy leaves", "poison ivy extract", "ivy against poison ivy"),
        ("ivy leaf extract", "poison ivy extract", "ivy against poison ivy"),
        ("nicotinic acid", "nicotinuric acid", "two different acids"),
        ("bearberry extract", "barberry extract", "two different plants"),
        ("carbamide", "carbamide peroxide", "urea against a peroxide"),
        ("thioctic acid", "thioctic acid amide", "an acid against its amide"),
        ("thyme extract", "wild thyme extract", "two different species"),
        ("jojoba oil", "hydrogenated jojoba oil", "an oil against a processed oil"),
        ("bromelain", "stem bromelain", "fruit and stem bromelain"),
    ]

    def test_a_spelling_variant_resolves_only_from_the_approved_table(self, identity, tmp_path):
        """cyanocobalamine used to sit in HAZARDS, which asserted match() refuses it.

        It resolves now, and by the approved table rather than by a rule: orthography
        cannot tell silicon from silicone, so no rung may resolve a spelling variant.
        Removing the entry is what proves where the resolution came from.
        """
        matcher = _matcher(identity, tmp_path, ["cyanocobalamin"])
        result = matcher.match("cyanocobalamine")
        assert result is not None, "the approved entry did not resolve"
        assert result[1].lower() == "cyanocobalamin"
        assert result[3] == "synonym", f"resolved by {result[3]}, not by the approved table"
        entry = identity.SYNONYMS.pop("cyanocobalamine")
        try:
            assert matcher.match("cyanocobalamine") is None, (
                "something other than the approved table resolved the spelling variant"
            )
        finally:
            identity.SYNONYMS["cyanocobalamine"] = entry

    @pytest.mark.parametrize(("token", "candidate", "why"), HAZARDS)
    def test_refused(self, identity, tmp_path, token, candidate, why):
        matcher = _matcher(identity, tmp_path, [candidate])
        assert matcher.match(token) is None, (
            f"{token!r} resolved to {candidate!r} by similarity alone; {why}"
        )
