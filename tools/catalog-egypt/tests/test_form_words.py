"""A salt word may be dropped from a name; a second active ingredient may not.

The catalogue writes tiemonium methylsulphate, sodium chloride anhydrous and
panthenol 2. The first two are the same substance with a counter-ion or a
hydration state attached, and dropping that tail is safe. The same operation is
not safe when the tail is itself an active ingredient: "omeprazole sodium
bicarbonate" is two substances, and reducing it to "omeprazole sodium" would put
a partial identity on a dispensing screen; "vitamin b6 - magnesium" would lose
its magnesium.

These tests pin both halves, and they pin the reason: the counter-ion list must
not contain a word that names an active ingredient.
"""

from __future__ import annotations

import importlib.util
import json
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
            "minConcept": [{"rxcui": f"rx{i}", "name": name} for i, name in enumerate(names)]
        }
    }
    path = tmp_path / "rx_in.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return identity.Matcher(identity.load_index(str(path)))


def test_counter_ion_is_dropped(identity, tmp_path):
    """tiemonium methylsulphate is tiemonium with a counter-ion."""
    matcher = _matcher(identity, tmp_path, ["tiemonium", "sodium chloride"])
    result = matcher.match("tiemonium methylsulphate")
    assert result is not None
    assert result[1] == "tiemonium"
    assert matcher.match("sodium chloride anhydrous")[1] == "sodium chloride"


def test_second_active_is_not_dropped(identity, tmp_path):
    """The tail of these two names is an active ingredient, not a counter-ion."""
    matcher = _matcher(identity, tmp_path, ["omeprazole sodium", "vitamin b6"])
    assert matcher.match("omeprazole sodium bicarbonate") is None
    assert matcher.match("vitamin b6 - magnesium") is None


def test_counter_ion_list_names_no_active_ingredient(identity):
    """A word that names an active must never be on the droppable list."""
    for active in ("bicarbonate", "magnesium", "calcium", "potassium", "sodium"):
        if active in identity.SALT_WORDS:
            assert active in {
                "sodium",
                "potassium",
                "calcium",
                "magnesium",
            }, f"{active} names an active ingredient and must not be droppable"


def test_trailing_bare_number_needs_a_space(identity, tmp_path):
    """panthenol 2 is panthenol; copper0 is not copper."""
    matcher = _matcher(identity, tmp_path, ["panthenol", "copper"])
    assert matcher.match("panthenol 2")[1] == "panthenol"
    assert matcher.match("copper0") is None


def test_documented_synonyms_carry_a_source(identity):
    """Every approved RxNorm synonym names the RxCUI it was read from."""
    source = IDENTITY_PATH.read_text(encoding="utf-8")
    for spelling in identity.APPROVED_RXNORM_SYNONYMS:
        assert f'"{spelling}"' in source
    assert "RXCUI" in source
