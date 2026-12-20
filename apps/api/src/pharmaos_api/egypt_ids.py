"""The two identifiers a customer record carries, and what makes them usable.

A customer's phone number and national ID are the fields the counter types in a
hurry, and until now both accepted anything: `max_length=32` and no format check.
A national ID typed one digit short is stored, encrypted, and then fails at the
insurance desk weeks later, with nothing in the record saying it was wrong. The
fix belongs at the boundary, where the person who typed it can still fix it.

WHAT IS CHECKED, AND WHAT IS DELIBERATELY NOT:

* national ID - exactly 14 digits, the first digit says which century the person
  was born in (2 = 1900s, 3 = 2000s), and the date embedded in digits 2-7 has to
  be a real calendar date. Those three are facts about the format that can be
  read off the number itself.
* the fourteenth digit is a check digit, and it is NOT verified here. Getting
  that algorithm wrong would reject valid IDs at the counter, and a wrong
  rejection is worse than a missing check: it stops a real customer being
  registered. It is left out on purpose rather than approximated.

* phone - digits, with an optional leading "+", after spaces, dashes and
  parentheses are stripped. Eight to fifteen digits. Egypt's mobile numbers are
  eleven digits starting 01, but a pharmacy also records landlines, a second
  number, and the numbers of customers who live abroad, so the rule is "a number
  that could be dialled", not "an Egyptian mobile". Letters are refused, because
  a field that accepts "call his brother" is a field nobody can use.

Both are optional: a child, a foreign visitor and a walk-in customer may have no
national ID, and a record without one is not an error.
"""

import datetime as dt
import re

__all__ = ["national_id_problem", "normalise_phone", "phone_problem"]

_NATIONAL_ID = re.compile(r"^\d{14}$")
_PHONE_DISALLOWED = re.compile(r"[^\d+]")
_PHONE_SHAPE = re.compile(r"^\+?\d{8,15}$")


def _clean_phone(raw: str) -> str:
    """Strip the punctuation people type between digits, keep a leading +."""
    text = raw.strip()
    text = re.sub(r"[\s\-()\u00a0\u2011\u2013\u2014]", "", text)
    return text


def phone_problem(raw: str | None) -> str | None:
    """None when the number is usable, else a short reason for the person typing."""
    if raw is None or raw.strip() == "":
        return None
    cleaned = _clean_phone(raw)
    if _PHONE_DISALLOWED.search(cleaned):
        return "phone_must_be_digits"
    if not _PHONE_SHAPE.match(cleaned):
        return "phone_wrong_length"
    return None


def normalise_phone(raw: str | None) -> str | None:
    """The number as stored: punctuation gone, empty is None rather than ""."""
    if raw is None or raw.strip() == "":
        return None
    return _clean_phone(raw)


def national_id_problem(raw: str | None) -> str | None:
    """None when the ID is plausible, else a short reason.

    Plausible means: fourteen digits, a century digit this format uses, and a
    real birth date inside it. The check digit is not verified - see the module
    docstring for why that is a decision rather than an omission.
    """
    if raw is None or raw.strip() == "":
        return None
    text = raw.strip()
    if not _NATIONAL_ID.match(text):
        return "national_id_must_be_14_digits"
    if text[0] not in {"2", "3"}:
        return "national_id_century_digit"
    try:
        dt.date(int(text[1:3]) + (1900 if text[0] == "2" else 2000), int(text[3:5]), int(text[5:7]))
    except ValueError:
        return "national_id_birth_date"
    return None
