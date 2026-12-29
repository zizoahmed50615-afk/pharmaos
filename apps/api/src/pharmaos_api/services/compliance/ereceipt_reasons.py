"""Why an e-receipt row needs a human: a code plus its parameters, never a sentence.

THE COLUMN USED TO HOLD A SENTENCE, AND A SENTENCE IS UNTRANSLATABLE BY CONSTRUCTION. Every place
that recorded a failure wrote its own English prose into `ereceipt_queue.last_error`, and the
compliance screen printed it verbatim inside an Arabic page - measured on the 1440 frame of
2026-12-27, where a pharmacist reading Arabic saw "the receipt payload could not be built from the
sale: KeyError: 'seller'". The same defect the error codes were built to end, in the one column a
pharmacist reads when the authority has refused a document.

So the row stores WHAT HAPPENED (a code) and THE FACTS THAT VARY (parameters), and the screen
renders the sentence from its own dictionary in the language it is being read in. `last_error`
is still written, but it is now DERIVED from the code by `english()` rather than authored at each
site: one function, one wording, and no way for a new call site to invent prose.

TWO KINDS OF TEXT ARRIVE IN THOSE PARAMETERS, AND THEY ARE NOT THE SAME THING.

  - `detail` is OUR OWN technical text: an exception's type and message, a validator's complaint.
    It is not a sentence for a pharmacist, it is the raw fact an engineer needs, so the screen
    shows it as a labelled technical detail in the direction it was written (LTR) rather than
    pretending it is Arabic prose.
  - `authority_message` and `reasons` are THE AUTHORITY'S OWN WORDS. They are evidence about a
    government document. They are never translated - a translated quotation is a paraphrase nobody
    can check against what the authority actually sent - so the screen gives them an Arabic lead-in
    and sets the authority's text apart as a quotation. `QUOTED` names those codes, and the web
    test reads this list rather than keeping a copy of it.

A code that is not in `SENTENCES` is a typo, and `say()` raises: a call site that misspells a code
must fail loudly rather than store a row nobody can explain.
"""

from __future__ import annotations

import dataclasses
from typing import Any


@dataclasses.dataclass(frozen=True)
class Reason:
    """A recorded failure: the code, and the facts its sentence interpolates."""

    code: str
    params: dict[str, Any]

    def as_columns(self) -> tuple[str, dict[str, Any], str]:
        """(code, params, the English rendering) - the three columns one write sets."""
        return self.code, self.params, english(self)


# THE CLOSED SET. Each sentence is the English rendering of a code, and the Arabic sentence for the
# same code lives in the web dictionary (apps/web/src/lib/i18n.ts, key `ereceipt.reason.<code>`).
# A test reads the keys of this table from the web side and fails when one has no Arabic sentence,
# so the two populations cannot drift apart the way a hand-written copy would.
SENTENCES: dict[str, str] = {
    # Issuing, before anything leaves the device.
    "branch_cannot_issue": "this branch is enrolled but cannot issue: {detail}",
    "payload_build_failed": "the receipt payload could not be built from the sale: {detail}",
    "no_device": (
        "no installation identity: an e-receipt cannot be issued without the device the chain is "
        "per, and the licence reports no hardware fingerprint. The sale completed and the receipt "
        "printed; this document cannot be submitted until the device is activated."
    ),
    "no_device_credit_note": (
        "no installation identity: a credit note takes a position in the device chain and the "
        "licence reports no hardware fingerprint. The return completed; this note cannot be "
        "submitted until the device is activated."
    ),
    "document_unbuildable": "{detail}",
    "sale_tax_system_unknown": (
        "this return credits a sale whose tax system the device never recorded, and the branch "
        "is on {system} now: no credit note can be filed for it, and the gap is recorded here "
        "rather than left silent"
    ),
    # Draining.
    "no_device_drain": (
        "no installation identity: this receipt has no device to chain it to. The sale completed "
        "and the receipt printed; this document cannot be submitted until the device is activated."
    ),
    "unconfirmed": "{detail}",
    "unconfirmed_exhausted": (
        "{detail} (gave up after {attempts} attempts without a confirmation)"
    ),
    "retryable_exhausted": "{detail} (gave up after {attempts} attempts)",
    "config_fault": (
        "{detail} (next attempt in {delay_seconds}s; fix the credential, then run "
        "`eta-provision` to clear the wait)"
    ),
    "adapter_error": "{detail}",
    "authority_refused": "{authority_message}",
    # Asking the authority for a verdict.
    "verdict_unavailable": "could not ask the authority for a verdict: {detail}",
    "authority_marked_invalid": "the authority marked this receipt {status}",
}

# THE CODES THAT CARRY SOMEBODY ELSE'S WORDS. The screen renders these as an Arabic lead-in
# followed by the authority's text, set apart and left in the language the authority wrote it in.
QUOTED: frozenset[str] = frozenset({"authority_refused", "authority_marked_invalid"})

# The parameter each quoted code carries the quotation in, so the screen does not guess.
QUOTATION_PARAM: dict[str, str] = {
    "authority_refused": "authority_message",
    "authority_marked_invalid": "status",
}


def say(code: str, **params: Any) -> Reason:
    """Record a failure as a code plus its parameters.

    Raises on a code that is not in SENTENCES: a misspelt code would otherwise store a row whose
    reason nothing can render, and the screen would fall back to a blank cell for a document the
    authority refused.
    """
    if code not in SENTENCES:
        raise ValueError(
            f"{code!r} is not an e-receipt reason code; the set is in "
            f"{__name__}.SENTENCES ({len(SENTENCES)} codes)"
        )
    return Reason(code=code, params=dict(params))


def english(reason: Reason) -> str:
    """The English sentence for a reason - what `last_error` holds.

    Deliberately tolerant of a missing parameter: this is the diagnostic column, and a sentence
    with an unsubstituted token still names the code, which is more than an empty string does.
    """
    template = SENTENCES[reason.code]
    try:
        text = template.format(**reason.params)
    except (KeyError, IndexError):
        text = template
    # The authority's verdict reads "the authority marked this receipt Invalid: <its reasons>"; the
    # refusal's template is already the authority's own message, so it is not appended twice.
    if reason.code == "authority_marked_invalid":
        quoted = quotation(reason)
        if quoted:
            text = f"{text}: {quoted}"
    return text


def quotation(reason: Reason) -> str | None:
    """The authority's own words for a quoted reason, or None for one of ours.

    For `authority_marked_invalid` the words are the list of reasons the authority gave; for
    `authority_refused` it is the message the authority answered with.
    """
    if reason.code not in QUOTED:
        return None
    if reason.code == "authority_marked_invalid":
        reasons = reason.params.get("reasons") or []
        return "; ".join(str(r) for r in reasons) if reasons else None
    message = reason.params.get("authority_message")
    return str(message) if message else None
