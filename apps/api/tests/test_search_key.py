"""The folding rule, asserted in both directions.

A folding function tested only on the pairs that must match is half tested: it
would pass just as well if it folded everything to one character. So every rule
has its negative, and the token map is asserted injective.
"""

import pytest

from pharmaos_api.services.arabic_search import _ASCII_TOKENS as _TOKENS
from pharmaos_api.services.arabic_search import ascii_key as fold


def test_hamza_forms_fold_to_alef():
    assert fold("أحمد") == fold("احمد") == fold("إحمد") == fold("آحمد") == fold("ٱحمد")


def test_alef_maqsura_folds_to_ya():
    assert fold("مصطفى") == fold("مصطفي")


def test_ta_marbuta_folds_to_ha():
    assert fold("حبة") == fold("حبه")


def test_hamza_on_waw_and_ya_fold():
    assert fold("مؤمن") == fold("مومن")
    assert fold("مئة") == fold("ميه")


def test_tatweel_and_harakat_are_deleted():
    assert fold("بـانادول") == fold("بانادول")
    assert fold("بَانَادُول") == fold("بانادول")
    assert fold("بّانادول") == fold("بانادول")


def test_digits_become_ascii():
    assert fold("٥٠٠") == "500"
    assert fold("۵۰۰") == "500"
    assert fold("بانادول ٥٠٠ مجم") == fold("بانادول 500 مجم")


def test_latin_is_lowercased_and_kept():
    assert fold("PANADOL 500MG") == "panadol 500mg"


def test_whitespace_collapses_and_trims():
    assert fold("  بانادول   500  ") == fold("بانادول 500")


def test_a_misspelling_keeps_most_of_its_key():
    # The property the search depends on: one wrong letter, most trigrams shared.
    from difflib import SequenceMatcher

    correct, typo = fold("بانادول"), fold("بنادول")
    assert correct != typo
    assert SequenceMatcher(None, correct, typo).ratio() > 0.7


def test_the_key_is_ascii_for_arabic_input():
    assert fold("باراسيتامول 500 مجم A-3").isascii()


@pytest.mark.parametrize(
    "left,right",
    [
        ("ط", "ت"),
        ("ض", "د"),
        ("ص", "س"),
        ("ح", "ه"),
        ("ق", "ك"),
        ("ث", "ت"),
        ("ذ", "د"),
        ("ظ", "ض"),
        ("ع", "ء"),
    ],
)
def test_different_letters_do_not_fold(left, right):
    assert fold(left) != fold(
        right
    ), f"{left} and {right} are different letters and must not share a key"


def test_no_two_letters_share_a_token():
    tokens = list(_TOKENS.values())
    assert len(tokens) == len(set(tokens)), "the token map must be injective"


def test_the_token_code_is_prefix_free():
    # Injectivity of the map does not make the FUNCTION injective: with "a" for ا
    # and "aa" for ع, fold("ع") and fold("اا") were both "aa". A prefix is what
    # breaks concatenation, so no token may be a prefix of another.
    tokens = list(_TOKENS.values())
    for a in tokens:
        for b in tokens:
            if a != b:
                assert not b.startswith(a), f"token {a!r} is a prefix of {b!r}"


def test_the_function_is_injective_on_the_pair_that_used_to_collide():
    assert fold("ع") != fold("اا")
    assert fold("اا") != fold("عع")
    assert fold("ع") != fold("ا")


def test_two_different_names_never_share_a_key():
    names = [
        "بانادول",
        "بنادول",
        "باراسيتامول",
        "أوجمنتين",
        "اوجمنتين",
        "كونكور",
        "طبيب",
        "تبيب",
        "ضرس",
        "درس",
        "حبة",
        "حبه",
        "ع",
        "اا",
        "PANADOL 500MG",
        "panadol 500mg",
    ]
    keys = [fold(name) for name in names]
    # The pairs that are the same after folding are expected to share a key; every
    # other pair must not. Asserted pairwise so a failure names the two names.
    same = {
        frozenset(("أوجمنتين", "اوجمنتين")),
        frozenset(("حبة", "حبه")),
        frozenset(("PANADOL 500MG", "panadol 500mg")),
    }
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            share = keys[i] == keys[names.index(right)]
            if frozenset((left, right)) in same:
                assert share, f"{left} and {right} are the same after folding and must share a key"
            else:
                assert (
                    not share
                ), f"{left} and {right} are different and must not share a key: {keys[i]!r}"


def test_letters_in_a_word_stay_distinct():
    # Same shape, different second letter: the keys must differ.
    assert fold("طبيب") != fold("تبيب")
    assert fold("ضرس") != fold("درس")
