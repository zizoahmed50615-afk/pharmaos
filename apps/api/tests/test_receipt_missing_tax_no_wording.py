"""The customer's paper carries the seller's tax number, and says nothing when there is none.

Egyptian VAT rules require a receipt to carry the seller's tax registration number
when the seller has one. So the rule is two-sided, and both sides are asserted here:

* a branch WITH a number: the paper prints it - this half is legally required, and a
  change that dropped it would be a compliance defect, not a copy edit;
* a branch WITHOUT one: the paper says nothing at all about it. A receipt announcing
  that the pharmacy is not registered is the pharmacy's problem printed on the
  customer's document, and the screen (not the paper) is where the pharmacist is told.

The printer draws Arabic as glyph bitmaps, so the assertions are on the source of the
paper path - the one place that decides what goes down the wire - rather than on the
rendered bytes. That is the same level the previous version of this test worked at; what
changed is that it now holds both halves instead of matching one band's wording.
"""

from __future__ import annotations

import re
from pathlib import Path

API = Path(__file__).resolve().parents[1]
ESC_POS = API / "src" / "pharmaos_api" / "printing" / "escpos.py"
I18N = API.parent / "web" / "src" / "lib" / "i18n.ts"


def _paper_source() -> str:
    return ESC_POS.read_text(encoding="utf-8")


def _dictionary_arabic(key: str) -> str:
    text = I18N.read_text(encoding="utf-8")
    match = re.search(rf"'{re.escape(key)}':\s*'([^']*)'", text)
    assert match, f"{key} is not in the Arabic dictionary any more"
    return match.group(1)


def test_a_branch_with_a_tax_number_prints_it_on_the_customer_receipt() -> None:
    text = _paper_source()
    assert re.search(
        r"if receipt\.tax_registration_no:\s*\n\s*line\(f\"رقم التسجيل الضريبي: "
        r"\{receipt\.tax_registration_no\}\"\)",
        text,
    ), (
        "the paper no longer prints the seller's tax registration number: VAT rules require "
        "it on the receipt of a registered branch"
    )


def test_a_branch_without_one_says_nothing_about_it_on_the_paper() -> None:
    text = _paper_source()
    # 1. No else-branch directly under the tax-number condition: the absence must not
    #    print a band. Looked at in the three lines that follow the printed number,
    #    because a DOTALL search over the file would match any later `else:` anywhere.
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if "if receipt.tax_registration_no:" in line)
    tail = [line.strip() for line in lines[start + 1 : start + 4]]
    assert not any(line.startswith("else:") for line in tail), (
        "the paper prints a substitute line when the branch has no tax registration number: "
        f"{tail}"
    )
    # 2. The screen's sentence for the missing number must not appear on the paper path,
    #    not as a literal and not through the dictionary.
    missing_sentence = _dictionary_arabic("receipt.tax_no_missing")
    assert missing_sentence not in text, (
        "the paper prints the screen's 'no tax registration number' sentence: that is the "
        "pharmacy's problem on the customer's document"
    )
    assert "tax_no_missing" not in text, "the paper path reads receipt.tax_no_missing"
