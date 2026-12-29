"""Where an Arabic name comes from, and the case that is not a name at all.

The pharmacy's workbook carries trade_name_ar on every row, but 1,667 of its
rows repeat the Latin name there. Storing those as an Arabic name would put
Latin text under an Arabic heading, which is a claim the file never made.
"""

import pytest

from pharmaos_api.services.pilot_import import arabic_name, count_arabic


def test_a_real_arabic_name_is_taken_with_its_basis() -> None:
    name, basis = arabic_name("ADWIFLAM 75 MG 6 AMP", "ادويفلام 75 مجم 6 امبول")
    assert name == "ادويفلام 75 مجم 6 امبول"
    assert basis == "pharmacy_file"


def test_a_latin_name_repeated_in_the_arabic_column_is_absent() -> None:
    name, basis = arabic_name("BONITA HAIR BRUSH", "BONITA HAIR BRUSH")
    assert name is None
    assert basis == "absent"


def test_a_latin_name_repeated_in_lower_case_is_absent_too() -> None:
    name, basis = arabic_name("Bonita Hair Brush", "bonita hair brush")
    assert name is None
    assert basis == "absent"


def test_a_blank_arabic_column_is_absent() -> None:
    assert arabic_name("PANADOL", "") == (None, "absent")
    assert arabic_name("PANADOL", None) == (None, "absent")


def test_a_test_row_of_three_letters_is_not_a_name() -> None:
    name, basis = arabic_name("SS", "سسس")
    assert name is None
    assert basis == "absent"


def test_the_count_is_arabic_letters_only() -> None:
    assert count_arabic("ادويفلام 75 مجم") == 11
    assert count_arabic("BONITA") == 0


@pytest.mark.parametrize(
    ("latin", "alt"),
    [("X", "س"), ("X", "  "), ("X", "abc")],
)
def test_never_invents_a_name(latin: str, alt: str) -> None:
    name, _ = arabic_name(latin, alt)
    assert name is None
