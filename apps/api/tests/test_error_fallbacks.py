"""Every refusal carries a sentence on the wire, not "Unexpected error."

The web translates the CODE, so a code with no server-side fallback looks fine on
the Arabic screen and is wrong everywhere else: the mobile client, the
release-prep scripts, an installer log, and any support engineer reading a 409.
The fallback is silent by construction - ApiError only uses it when the caller
passes no message - so nothing fails when one is missing.

This pins the two codes the sale gate added (17 Dec) and, below, the rule that a
NEW code cannot arrive without one. The allowlist is the debt that already
existed when the rule was written; it may only shrink.
"""

import re
from pathlib import Path

import pytest

from pharmaos_api.errors import _FALLBACK_MESSAGES, ApiError, ErrorCode

_GENERIC = "Unexpected error."

# Codes that were missing a fallback when the rule was written. Nine of them;
# four got sentences in 0006b (the ones a person meets: a dead database, the till
# gateway, a discount over the limit, a trade name already taken) and this list
# shrank to five, which is the second test below proving it can only shrink.
_KNOWN_GAPS = {
    # Stocktake and shortage states, reached by an operator working a process
    # rather than by someone at a counter. Decided 17 Dec: they stay on the list
    # until one of them turns out to reach a screen.
    "E-STK-003",
    "E-STK-004",
    "E-STK-005",
    "E-SRT-001",
    "E-SRT-002",
}


def _enum_members() -> list[tuple[str, str]]:
    source = (Path(__file__).parent.parent / "src/pharmaos_api/errors.py").read_text(
        encoding="utf-8"
    )
    block = source[source.index("class ErrorCode") : source.index("_FALLBACK_MESSAGES")]
    return re.findall(r"^\s{4}([A-Z][A-Z0-9_]+)\s*=\s*\"(E-[A-Z]+-\d+)\"", block, re.M)


@pytest.mark.parametrize(
    ("code", "sentence"),
    [
        (
            ErrorCode.SESSION_REQUIRED_FOR_SALE,
            "No shift is open, so the sale cannot be recorded. Open a shift first, then try again.",
        ),
        (
            ErrorCode.SESSION_AMBIGUOUS_FOR_SALE,
            "More than one shift is open in this branch and this sale cannot be placed on a "
            "drawer. Close the extra shifts, or open a shift of your own, then try again.",
        ),
    ],
)
def test_the_sale_gate_refusals_say_why_on_the_wire(code: str, sentence: str) -> None:
    raised = ApiError(code, 409)
    assert raised.message == sentence
    assert raised.message != _GENERIC
    # The sentence is a sentence, not a code and not a diagnostic.
    assert code not in raised.message
    assert raised.message.endswith(".")


@pytest.mark.parametrize(
    ("code", "sentence"),
    [
        (
            ErrorCode.RETURN_TENDER_MISMATCH,
            "This refund leaves in a different way from how the sale was paid. It needs the "
            "branch manager's approval and a reason; write the reason and create it again.",
        ),
        (
            ErrorCode.SUBJECT_NOT_FOUND,
            "There is no record for this person. It may have been deleted, or their identity "
            "erased already.",
        ),
        (
            ErrorCode.SUBJECT_ALREADY_ERASED,
            "This person's identity is already erased, and it cannot be erased a second time.",
        ),
        (
            ErrorCode.CONSENT_ALREADY_RECORDED,
            "A consent for this purpose is already on file. Withdraw it first, then record "
            "the new one.",
        ),
        (
            ErrorCode.CONSENT_NOT_FOUND,
            "There is no consent on file for this purpose to withdraw.",
        ),
        (
            ErrorCode.DEVICE_DISK_UNENCRYPTED,
            "This device's disk is not encrypted, so a sale cannot be recorded on it. Reading, "
            "exporting and backups still work; encrypt the disk, or use the owner's documented "
            "exception for this device.",
        ),
        (
            ErrorCode.ERASURE_NEEDS_CROSS_BRANCH_AUTHORITY,
            "This person is a customer of more than one branch, so erasing them needs the owner's "
            "authority. Ask the owner to perform the erasure.",
        ),
        (
            ErrorCode.NOTICE_VERSION_UNKNOWN,
            "That privacy notice version is not known here. Update the app, then record the "
            "consent again.",
        ),
    ],
)
def test_the_six_codes_a_person_meets_say_why_on_the_wire(code: str, sentence: str) -> None:
    """21 Dec: the refund tender refusal and the five privacy refusals.

    The web had both languages for all six, so the Arabic screen read fine while
    every other client - the mobile build, a release-prep script, an installer log -
    read "Unexpected error." Each sentence says what happened and what to do next,
    and says the same thing as the screen, so the two cannot contradict each other.
    None of the six is allowlisted: a pharmacist can reach every one of them from
    the returns screen or the privacy screen.
    """
    raised = ApiError(code, 409)
    assert raised.message == sentence
    assert raised.message != _GENERIC
    assert code not in raised.message
    assert raised.message.endswith(".")


def test_no_new_code_arrives_without_a_sentence() -> None:
    """The next code someone adds fails here instead of reaching a counter silently."""
    missing = [
        code
        for _name, code in _enum_members()
        if code not in _FALLBACK_MESSAGES and code not in _KNOWN_GAPS
    ]
    assert missing == []


def test_the_known_gaps_are_still_gaps() -> None:
    """A code that gains a fallback must leave the allowlist, or the list rots."""
    now_covered = [code for code in _KNOWN_GAPS if code in _FALLBACK_MESSAGES]
    assert now_covered == []
