"""The ingredient resolver must refuse a near-miss rather than resolve it.

A wrong ingredient on a prescription screen is a dispensing error, not a data
blemish, so spelling repair is allowed only when its guards hold. These tests pin
the refusals that matter, plus the two acceptances that must keep working, so a
future widening of the ladder fails here first.

Two defects were found while writing them, both fixed in the resolver:
  * the head-noun guard was applied to single-word names, where the "head noun" is
    the whole word, so every single-word spelling variant was refused
    (cyanocobalamine could never reach cyanocobalamin);
  * the containment rung was fed a stem with its qualifier stripped, so "snake
    oil" became "snake" and contained-matched "snake antivenin".
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

IDENTITY_PATH = Path(__file__).resolve().parents[3] / "tools" / "catalog-egypt" / "identity.py"


def _load_identity():
    if not IDENTITY_PATH.exists():  # pragma: no cover - tools/ is not in every image
        pytest.skip("tools/catalog-egypt/identity.py is not present in this tree")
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
            "minConcept": [{"rxcui": f"rx{i}", "name": name} for i, name in enumerate(names)]
        }
    }
    path = tmp_path / "rx_in.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return identity.Matcher(identity.load_index(str(path)))


def test_near_miss_pair_is_refused(identity, tmp_path):
    """dapoxetine must not resolve to paroxetine or duloxetine."""
    matcher = _matcher(identity, tmp_path, ["paroxetine", "duloxetine", "cyanocobalamin"])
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


def test_spelling_variant_of_the_same_substance_resolves_from_the_approved_table(
    identity, tmp_path
):
    """The refusals must not have been bought by disabling repair entirely.

    The repair is a row in the approved table, approved on the market data that carries
    the spelling (egmed_016986 in catalog/egyptian-medications.jsonl), and not a rung:
    a deterministic suffix rule would resolve silicon to silicone, which is a different
    substance. This test used to assert only that the match happened; it now asserts
    which mechanism produced it, by removing the row and requiring the refusal back.
    """
    matcher = _matcher(identity, tmp_path, ["cyanocobalamin", "paroxetine"])
    result = matcher.match("cyanocobalamine")
    assert result is not None, "cyanocobalamine must reach cyanocobalamin"
    assert result[1].lower() == "cyanocobalamin"
    assert result[3] == "synonym", f"resolved by {result[3]}, not by the approved table"
    entry = identity.SYNONYMS.pop("cyanocobalamine")
    try:
        assert (
            matcher.match("cyanocobalamine") is None
        ), "something other than the approved table resolved the spelling variant"
    finally:
        identity.SYNONYMS["cyanocobalamine"] = entry


def test_exact_and_qualifier_stripped_lookups_still_work(identity, tmp_path):
    """Stripping a qualifier must keep serving exact lookups, just not containment."""
    matcher = _matcher(identity, tmp_path, ["paracetamol", "thyme"])
    assert matcher.match("paracetamol")[3] == "exact"
    assert matcher.match("thyme fluid extract")[1].lower() == "thyme"
