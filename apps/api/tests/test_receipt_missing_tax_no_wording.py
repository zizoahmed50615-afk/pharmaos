"""The paper and the screen say the same sentence, and a test keeps them saying it.

escpos.py prints the band that says a branch has no tax registration number as a LITERAL.
The screen reads receipt.tax_no_missing from the dictionary. Two sources, one sentence: they
agree today because whoever wrote the second one copied the first, and nothing would notice
the day someone rewords the Arabic on the screen. On paper that sentence is a compliance
statement handed to a customer, so drift is not a copy-editing problem.

This test fails when the two stop matching, which is the only thing that keeps them together
without moving the sentence into the API payload.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

API = Path(__file__).resolve().parents[1]
I18N = API.parent / "web" / "src" / "lib" / "i18n.ts"
ESC_POS = API / "src" / "pharmaos_api" / "printing" / "escpos.py"


def _dictionary_arabic(key: str) -> str:
    """The Arabic value for a key, read from the dictionary the screens use."""
    text = I18N.read_text(encoding="utf-8")
    match = re.search(rf"'{re.escape(key)}':\s*'([^']*)'", text)
    assert match, f"{key} is not in the Arabic dictionary any more"
    return match.group(1)


def _paper_band() -> str:
    """The literal the printer puts between the rules when the number is missing."""
    text = ESC_POS.read_text(encoding="utf-8")
    # The band is the line() call directly after the else: of the tax-number branch.
    match = re.search(
        r"if receipt\.tax_registration_no:.*?else:\s*\n\s*line\(\"-\" \* _LINE_WIDTH\)\s*\n\s*line\(\"([^\"]+)\"\)",
        text,
        re.S,
    )
    assert match, "the paper no longer prints a band for a missing tax number"
    return match.group(1)


def test_the_paper_band_says_what_the_screen_says() -> None:
    assert _paper_band() == _dictionary_arabic("receipt.tax_no_missing"), (
        "the printer's literal and receipt.tax_no_missing have drifted apart: the customer's "
        "paper and the screen now say different things about a missing tax registration number"
    )
