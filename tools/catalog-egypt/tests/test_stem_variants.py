"""Spelling variants may be approved only when the stem is provably the same name.

The catalogue carries Egyptian trade spellings that differ from the international
name by one letter: terazocin for terazosin, biperidene for biperiden, digoxine
for digoxin, pramipexol for pramipexole. Refusing all of them leaves real drugs
with no ingredient, and approving them by similarity is how "dapoxetine" becomes
"duloxetine".

The rule this file pins: a variant may be written into the table only when its
first six characters are identical to the target's, its length differs by at most
two, and its numbers are the same. A shared five-character prefix is not enough
(dapoxetine against duloxetine), a different number is never the same substance
(benzophenone-3 against benzophenone-2), and an element is not its ion or its
polymer (fluorine against fluoride, silicon against silicone).

The tests check the shipped table as well as the matcher, so a line added without
meeting the rule fails here before it can reach a patient-facing screen.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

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


def test_egyptian_spellings_resolve_to_their_drug(identity, tmp_path):
    """The written variants still resolve after the ladder stopped repairing."""
    matcher = _matcher(
        identity,
        tmp_path,
        ["terazosin", "biperiden", "digoxin", "pramipexole", "dexpanthenol"],
    )
    for spelling, expected in [
        ("terazocin", "terazosin"),
        ("biperidene", "biperiden"),
        ("digoxine", "digoxin"),
        ("pramipexol", "pramipexole"),
    ]:
        result = matcher.match(spelling)
        assert result is not None, f"{spelling} lost its ingredient"
        assert result[1].lower() == expected, f"{spelling} resolved to {result!r}"


def test_six_character_stem_is_required(identity, tmp_path):
    """dapoxetine must not reach duloxetine through the variant table."""
    matcher = _matcher(identity, tmp_path, ["duloxetine"])
    assert matcher.match("dapoxetine") is None


def test_different_number_is_refused(identity, tmp_path):
    """benzophenone-3 and benzophenone-2 are different ultraviolet filters."""
    matcher = _matcher(identity, tmp_path, ["benzophenone-2"])
    assert matcher.match("benzophenone-3") is None


def test_element_against_compound_is_refused(identity, tmp_path):
    """fluorine is not fluoride, silicon is not silicone."""
    matcher = _matcher(identity, tmp_path, ["fluorine", "silicon"])
    assert matcher.match("fluoride") is None
    assert matcher.match("silicone") is None


def test_shipped_table_obeys_its_own_rule(identity):
    """Every approved variant shares its target's first six characters and numbers."""
    table = identity.APPROVED_STEM_VARIANTS
    assert table, "the variant table is empty; the approvals were lost"
    for variant, target in table.items():
        assert variant[:6] == target[:6], (
            f"{variant} -> {target} shares fewer than six leading characters"
        )
        assert abs(len(variant) - len(target)) <= 2, (
            f"{variant} -> {target} differs by more than two characters"
        )
        assert set(re.findall(r"\d+", variant)) == set(re.findall(r"\d+", target)), (
            f"{variant} -> {target} does not carry the same numbers"
        )


def test_variant_table_does_not_shadow_a_real_name(identity):
    """A variant must not claim a token that is already an ingredient in its own right."""
    for variant in identity.APPROVED_STEM_VARIANTS:
        assert variant not in identity.SYNONYMS or (
            identity.SYNONYMS[variant] == identity.APPROVED_STEM_VARIANTS[variant]
        ), f"{variant} is both a variant and a synonym of something else"
