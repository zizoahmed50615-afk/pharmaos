"""A device that cannot read its own hardware identity gets its own code.

The failure this covers is not a wrong licence file. The collector could not
establish the hardware identity at all (no PowerShell, or every attempt came
back incomplete), so the device cannot say which licence it holds. Reporting
E-LIC-004 would accuse the customer of using someone else's licence; the till
has to be able to say "we could not check", in Arabic, with the remedy.
"""

from __future__ import annotations

import re
from pathlib import Path

from pharmaos_api.errors import _FALLBACK_MESSAGES, ErrorCode
from pharmaos_api.licensing import runtime
from pharmaos_api.licensing.hwid import HwidCollectionError

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_ERRORS = REPO_ROOT / "packages" / "shared" / "src" / "errors.ts"
I18N = REPO_ROOT / "apps" / "web" / "src" / "lib" / "i18n.ts"


def test_the_code_is_registered_and_distinct() -> None:
    assert ErrorCode.LICENSE_HWID_UNAVAILABLE == "E-LIC-011"
    assert ErrorCode.LICENSE_HWID_UNAVAILABLE != ErrorCode.LICENSE_DEVICE_MISMATCH
    assert ErrorCode.LICENSE_HWID_UNAVAILABLE in _FALLBACK_MESSAGES


def test_the_fallback_names_the_cause_and_the_remedy() -> None:
    message = _FALLBACK_MESSAGES[ErrorCode.LICENSE_HWID_UNAVAILABLE]
    assert "PowerShell" in message, "the cause"
    assert "cannot be checked" in message, "what the pharmacist loses"
    assert "Contact support" in message, "the remedy"


def test_the_typescript_mirror_has_the_code() -> None:
    mirror = SHARED_ERRORS.read_text(encoding="utf-8")
    assert "LICENSE_HWID_UNAVAILABLE: 'E-LIC-011'" in mirror


def test_both_dictionaries_have_a_sentence_for_it() -> None:
    """Without an entry, t('errors.E-LIC-011') renders the raw key at the till."""

    dictionary = I18N.read_text(encoding="utf-8")
    entries = re.findall(r"'errors\.E-LIC-011':\s*\n?\s*'([^']+)'", dictionary)

    assert len(entries) == 2, "expected one Arabic and one English sentence"
    arabic, english = entries
    assert "باورشل" in arabic
    assert "تواصل مع الدعم" in arabic
    assert "PowerShell" in english
    assert "Contact support" in english
    for sentence in entries:
        assert "\u2014" not in sentence and "\u2013" not in sentence


def test_the_boot_diagnostic_is_its_own_value() -> None:
    """The status surface tells the shell which recovery path to show; a
    collector failure is not a licence evaluation failure."""

    assert runtime.DIAGNOSTIC_HWID_UNAVAILABLE == "hwid_unavailable"
    assert runtime.DIAGNOSTIC_HWID_UNAVAILABLE != runtime.DIAGNOSTIC_LICENSE_EVALUATION
    assert runtime.DIAGNOSTIC_HWID_UNAVAILABLE != runtime.DIAGNOSTIC_DEVICE_KEYSTORE


def test_the_exception_keeps_internal_detail_out_of_the_customer_message() -> None:
    """The message the pharmacist reads comes from the error code. The
    exception's own text is for logs and tests only."""

    error = HwidCollectionError(HwidCollectionError.INCOMPLETE_SOURCES, ("processor",))
    assert "processor" in str(error)
    assert _FALLBACK_MESSAGES[ErrorCode.LICENSE_HWID_UNAVAILABLE] != str(error)
