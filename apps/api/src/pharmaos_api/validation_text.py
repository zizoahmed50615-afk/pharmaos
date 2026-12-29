"""Text that ends up on a receipt must be printable.

The printer boundary strips control characters (``printing/sanitize.py``), so a
name carrying ``ESC @`` can no longer turn into a command. This module is the
other half of that decision: the API refuses such text when it is stored, so the
owner sees a normal validation error at the moment they type it, instead of a
silently altered name on the paper.

What is refused: every C0 control and DEL, which is exactly the set the printer
would interpret. Tab and newline are allowed where the field legitimately holds
several lines (an address, a thank-you note); everywhere else they are refused
too, because a line break in a single-line field is a second kind of surprise.

What is not refused: Arabic, accents, emoji, currency symbols, C1 controls
(0x80-0x9F). None of those can spell an ESC/POS command.
"""

from __future__ import annotations

from pydantic_core import PydanticCustomError

#: The pydantic error type this module raises, so the API can answer with its own
#: stable code instead of a generic "value_error".
UNPRINTABLE_TEXT = "unprintable_text"
TAX_REGISTRATION_FORMAT = "tax_registration_format"
#: A code the authority's own list does not contain (ETA activity codes are four digits).
CODE_LIST_FORMAT = "code_list_format"
#: A location code that is not the shape the authority's identifier has (a GLN is 13 digits).
GLN_FORMAT = "gln_format"

#: GS1 GLN, which is what EPTTS calls the location code: EDREX:GL.CIP/PPMA.001 §2 defines it as the
#: identifier of one geographical site, and EDREX.NP.CIP.006 §5.5 registers a branch with "its name,
#: location code (GLN), and address". Every GLN in EDREX:NP.CIP.004 Appendix A is 13 digits.
GLN_LENGTH = 13


_TAX_REGISTRATION_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize_digits(value: str) -> str:
    """Arabic-Indic and Persian digits to ASCII, so a code typed on an Arabic keyboard validates.

    The keyboard is the reason: a manager typing ٤٧٧٢ has entered the activity code, and refusing
    it for its glyphs would send them looking for a problem in the value itself.
    """
    return value.translate(_TAX_REGISTRATION_DIGITS)


def normalize_tax_registration_no(value: str | None) -> str | None:
    """Normalize a valid Arabic-Indic or ASCII nine-digit seller RIN.

    Blank is kept as ``None`` for ordinary, non-enrolled receipts. Enrollment
    code must separately require a non-None result.
    """
    if value is None or not value.strip():
        return None
    digits = normalize_digits(value)
    if len(digits) != 9 or not digits.isascii() or not digits.isdigit():
        return None
    return digits


def normalize_gln(value: str | None) -> str | None:
    """Normalize a 13-digit GLN, or None when the value is not one.

    Arabic-Indic and Persian digits are translated for the same reason the tax number gets it: a
    code typed on an Arabic keyboard is the code, and refusing it for its glyphs sends the manager
    looking for a problem in the value itself.

    THE GS1 CHECK DIGIT IS DELIBERATELY NOT VERIFIED. EDA's own worked example in EDREX:NP.CIP.004
    Appendix A — the GLN 6285555000009, and the GTIN 06285555100010 printed beside it — fails the
    mod-10 digit, so a check here would refuse the authority's own sample file and, more to the
    point, could refuse a real code issued to a real site. Length and digits are what this refuses;
    a transposed pair of digits is caught by neither, and that is a gap this product cannot close
    from inside.
    """
    if value is None or not value.strip():
        return None
    digits = normalize_digits(value.strip())
    if len(digits) != GLN_LENGTH or not digits.isascii() or not digits.isdigit():
        return None
    return digits


#: C0 controls that are layout rather than commands.
_LAYOUT = frozenset({"\t", "\n"})


def unprintable_characters(value: str, *, allow_newlines: bool = False) -> list[int]:
    """Codepoints the printer would read as a command (empty when the text is fine)."""
    allowed = _LAYOUT if allow_newlines else frozenset()
    return [
        ord(char)
        for char in value
        if char not in allowed and (ord(char) < 0x20 or ord(char) == 0x7F)
    ]


def printable_text(value: str | None, *, allow_newlines: bool = False) -> str | None:
    """Validate one printed field; raise the pydantic error when it is not printable.

    Deliberately returns the value untouched: this refuses text, it never edits
    or blanks it. The message names the rule, never the offending characters, so
    a bad paste is not echoed back into a response body.
    """
    if value is None:
        return value
    found = unprintable_characters(value, allow_newlines=allow_newlines)
    if found:
        raise PydanticCustomError(
            UNPRINTABLE_TEXT,
            "This field contains control characters that cannot be printed"
            + ("" if allow_newlines else " (line breaks are not allowed here)")
            + ".",
            {"count": len(found)},
        )
    return value
