"""What the printed receipt does with the e-receipt reference: three states, no exceptions.

The customer is standing at the counter with the medicine in their hand by the time this runs, so a
missing tax reference must never stop the printer. A MALFORMED one is different: it means
something wrote a bad reference, the paper must not carry it, and the failure should be loud.

These are the pure decisions - the selector and the sentence - so they need no database.
"""

from __future__ import annotations

import pytest

from pharmaos_api.errors import ApiError
from pharmaos_api.services import receipt_service

UUID = "a" * 64
PAYLOAD = {
    "issued_at": "2026-12-17T10:00:00+02:00",
    "seller": {"tax_registration_no": "674859545"},
    "totals": {"total": "100.00"},
}


def _state(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "status": "pending",
        "eta_uuid": UUID,
        "qr_data": None,
        "payload": PAYLOAD,
    }
    base.update(overrides)
    return base


def test_a_branch_not_on_eta_prints_an_ordinary_receipt():
    assert receipt_service.select_receipt_qr(eta_enrolled=False, state=None) == (None, None, None)
    assert receipt_service._ereceipt_note(None) is None


def test_no_reference_prints_the_band_and_does_not_raise():
    """The row could not be built: no uuid, and the sale has already happened."""
    qr, eta_uuid, state = receipt_service.select_receipt_qr(
        eta_enrolled=True, state=_state(eta_uuid=None)
    )
    assert (qr, eta_uuid) == (None, None)
    # Not "missing": the branch is enrolled and its tax number is on file, so the sentence that
    # names the number would be false. Two causes, two sentences (8d1447a).
    assert state == receipt_service.ERECEIPT_STATE_NO_REFERENCE
    assert receipt_service._ereceipt_note(state) == receipt_service.ERECEIPT_NOTE_NO_REFERENCE


def test_an_enrolled_branch_with_no_queue_row_prints_the_band_too():
    """An older sale, or one that never reached the outbox: missing, not a reason to refuse."""
    qr, eta_uuid, state = receipt_service.select_receipt_qr(eta_enrolled=True, state=None)
    assert (qr, eta_uuid) == (None, None)
    assert state == receipt_service.ERECEIPT_STATE_NO_REFERENCE


def test_a_pending_receipt_prints_its_qr_and_says_it_is_not_sent_yet():
    """Pending is not missing: the uuid is deterministic, so the QR goes live when it is submitted.

    The note is what tells the cashier to reprint afterwards, so it must survive beside the QR.
    """
    qr, eta_uuid, state = receipt_service.select_receipt_qr(eta_enrolled=True, state=_state())
    assert eta_uuid == UUID
    assert state == "pending"
    assert qr is not None and UUID in qr and qr.endswith("#Total:100.00,IssuerRIN:674859545")
    assert receipt_service._ereceipt_note(state) == receipt_service.ERECEIPT_NOTE_NOT_SENT


def test_an_accepted_or_validated_receipt_says_nothing_extra():
    for status in ("accepted", "validated"):
        qr, eta_uuid, state = receipt_service.select_receipt_qr(
            eta_enrolled=True, state=_state(status=status)
        )
        assert qr is not None and eta_uuid == UUID
        assert receipt_service._ereceipt_note(state) is None


def test_a_reference_without_its_qr_ingredients_prints_the_reference_and_says_so():
    """The uuid exists but the branch data cannot build the QR: print, do not refuse."""
    qr, eta_uuid, state = receipt_service.select_receipt_qr(
        eta_enrolled=True, state=_state(payload={"totals": {"total": "100.00"}})
    )
    assert qr is None
    assert eta_uuid == UUID
    assert state == receipt_service.ERECEIPT_STATE_QR_UNAVAILABLE
    assert receipt_service._ereceipt_note(state) == receipt_service.ERECEIPT_NOTE_NO_QR


@pytest.mark.parametrize(
    "bad_uuid",
    ("abc", "z" * 64, UUID[:-1], UUID + "a", " " + UUID),
)
def test_a_malformed_reference_is_loud(bad_uuid: str) -> None:
    """Present but wrong is corrupt data: the paper must not carry it, and silence would hide it."""
    with pytest.raises(ApiError):
        receipt_service.select_receipt_qr(eta_enrolled=True, state=_state(eta_uuid=bad_uuid))


def test_the_note_never_claims_a_sent_receipt_is_unsent():
    """A validated receipt used to print "not sent yet", which is the opposite of the truth."""
    for status in ("accepted", "validated"):
        assert receipt_service._ereceipt_note(status) is None
    for status in ("pending", "failed", "unconfirmed", "rejected"):
        assert receipt_service._ereceipt_note(status) == receipt_service.ERECEIPT_NOTE_NOT_SENT


def test_a_branch_with_the_qr_switched_off_keeps_the_reference_and_says_what_to_do():
    """Patch 18: the print path used to refuse here. The reference the authority issued is still
    true, so the paper keeps it; only the QR goes, because it is switched off, and the sentence
    names the setting rather than leaving the customer holding a receipt with no explanation."""
    qr, eta_uuid, state = receipt_service.select_receipt_qr(
        eta_enrolled=True,
        state=_state(status="accepted"),
        branch_state=receipt_service.ERECEIPT_STATE_QR_OFF,
    )
    assert qr is None
    assert eta_uuid == UUID
    assert state == receipt_service.ERECEIPT_STATE_QR_OFF
    assert receipt_service._ereceipt_note(state) == receipt_service.ERECEIPT_NOTE_QR_OFF


def test_a_branch_whose_tax_profile_is_not_eta_says_so_on_the_paper():
    qr, eta_uuid, state = receipt_service.select_receipt_qr(
        eta_enrolled=True,
        state=_state(status="pending"),
        branch_state=receipt_service.ERECEIPT_STATE_PROFILE,
    )
    assert qr is None
    assert eta_uuid == UUID
    assert state == receipt_service.ERECEIPT_STATE_PROFILE
    assert receipt_service._ereceipt_note(state) == receipt_service.ERECEIPT_NOTE_PROFILE


def test_every_branch_state_has_a_sentence_and_none_of_them_is_silent():
    """The rule behind patch 18: a receipt that prints and says nothing is worse than a refusal,
    because nobody finds out. Every state the branch checks can produce must have a note."""
    for state in (
        receipt_service.ERECEIPT_STATE_QR_OFF,
        receipt_service.ERECEIPT_STATE_PROFILE,
        receipt_service.ERECEIPT_STATE_MISSING,
        receipt_service.ERECEIPT_STATE_QR_UNAVAILABLE,
    ):
        note = receipt_service._ereceipt_note(state)
        assert note, f"{state} prints nothing, which is the silent failure patch 18 forbids"
