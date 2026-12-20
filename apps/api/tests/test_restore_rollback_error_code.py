"""A rolled-back restore gets its own code, so the till can say it in Arabic.

The API returns a stable code and the UI translates it (CLAUDE.md). A custom
English message would be the only thing a pharmacist sees at the moment his
restore did not happen, which is the wrong language and the wrong voice for the
one sentence he has to act on.
"""

from __future__ import annotations

import re
from pathlib import Path

from pharmaos_api.errors import _FALLBACK_MESSAGES, ErrorCode

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_ERRORS = REPO_ROOT / "packages" / "shared" / "src" / "errors.ts"
I18N = REPO_ROOT / "apps" / "web" / "src" / "lib" / "i18n.ts"


def test_the_code_is_registered_and_distinct() -> None:
    assert ErrorCode.BACKUP_RESTORE_ROLLED_BACK == "E-BKP-007"
    assert ErrorCode.BACKUP_RESTORE_ROLLED_BACK != ErrorCode.BACKUP_RESTORE_FAILED
    assert ErrorCode.BACKUP_RESTORE_ROLLED_BACK in _FALLBACK_MESSAGES


def test_the_typescript_mirror_has_the_code() -> None:
    """errors.py is a mirror of packages/shared/errors.ts; a code in one only is a
    code the desktop shell cannot name."""

    mirror = SHARED_ERRORS.read_text(encoding="utf-8")

    assert "BACKUP_RESTORE_ROLLED_BACK: 'E-BKP-007'" in mirror


def test_both_dictionaries_have_a_sentence_for_it() -> None:
    """Without an entry, t('errors.E-BKP-007') renders the raw key at the till."""

    dictionary = I18N.read_text(encoding="utf-8")
    entries = re.findall(r"'errors\.E-BKP-007':\s*\n?\s*'([^']+)'", dictionary)

    assert len(entries) == 2, "expected one Arabic and one English sentence"
    arabic, english = entries
    # The Arabic is written for the reader, not transliterated from the English.
    assert "لم تكتمل الاستعادة" in arabic
    assert "إعادة المحاولة آمنة" in arabic
    assert "Retrying is safe" in english
    for sentence in entries:
        assert "\u2014" not in sentence and "\u2013" not in sentence
