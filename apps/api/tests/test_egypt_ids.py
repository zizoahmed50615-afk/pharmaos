"""The customer identifiers: what the counter can type, and what it cannot.

These are the checks that run before a national ID is encrypted and stored. A
wrong ID that gets stored fails at the insurance desk weeks later; a valid ID that
is refused stops a real customer being registered, which is worse - so the rules
here are the ones that can be read off the number itself and nothing more.
"""

import pytest

from pharmaos_api.egypt_ids import national_id_problem, normalise_phone, phone_problem


def test_a_well_formed_national_id_passes() -> None:
    # Born 1990-01-01, century digit 2, fourteen digits.
    assert national_id_problem("29001011234567") is None
    # Born 2005-03-26, century digit 3.
    assert national_id_problem("30503261234567") is None


def test_a_national_id_of_the_wrong_length_is_refused() -> None:
    assert national_id_problem("2900101123456") == "national_id_must_be_14_digits"
    assert national_id_problem("290010112345678") == "national_id_must_be_14_digits"


def test_a_national_id_with_letters_is_refused() -> None:
    assert national_id_problem("2900101123456A") == "national_id_must_be_14_digits"


def test_an_impossible_birth_date_is_refused() -> None:
    # Month 13, and 30 February - both are typos a human makes.
    assert national_id_problem("29013011234567") == "national_id_birth_date"
    assert national_id_problem("29023011234567") == "national_id_birth_date"


def test_a_century_digit_outside_the_format_is_refused() -> None:
    assert national_id_problem("19001011234567") == "national_id_century_digit"


def test_no_national_id_is_not_an_error() -> None:
    # A child, a visitor, a walk-in customer. The field is optional.
    assert national_id_problem(None) is None
    assert national_id_problem("") is None
    assert national_id_problem("   ") is None


@pytest.mark.parametrize(
    "raw",
    ["01012345678", "0101 234 5678", "0101-234-5678", "+201012345678", "(02) 2345 6789"],
)
def test_phone_numbers_people_actually_type_are_accepted(raw: str) -> None:
    assert phone_problem(raw) is None


def test_letters_in_a_phone_are_refused() -> None:
    assert phone_problem("call his brother") == "phone_must_be_digits"
    assert phone_problem("0101234567x") == "phone_must_be_digits"


def test_a_phone_that_could_not_be_dialled_is_refused() -> None:
    assert phone_problem("12345") == "phone_wrong_length"


def test_no_phone_is_not_an_error() -> None:
    assert phone_problem(None) is None
    assert phone_problem("") is None


def test_the_stored_phone_loses_the_punctuation_and_keeps_the_plus() -> None:
    assert normalise_phone(" 0101 234 5678 ") == "01012345678"
    assert normalise_phone("+20 (101) 234-5678") == "+201012345678"
    assert normalise_phone("   ") is None
