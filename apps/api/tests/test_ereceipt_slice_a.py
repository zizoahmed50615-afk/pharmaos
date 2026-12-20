"""Slice A of the legal-receipt wave: the pure decisions.

No database here. These are the choices that decide what leaves the counter:
which item code a line names, which QR the printed receipt carries, and what the
paper says while the authority has not answered yet. A wrong answer prints the
wrong thing on a receipt a customer keeps, so they are tested directly.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from pharmaos_api.printing import escpos
from pharmaos_api.services import receipt_service
from pharmaos_api.services.compliance import ereceipt_service

CREATED_AT = dt.datetime(2026, 12, 10, 10, 30, tzinfo=dt.UTC)


# --- the payload ------------------------------------------------------------


def test_the_payload_shape_is_versioned() -> None:
    assert ereceipt_service.PAYLOAD_SCHEMA_VERSION == 2
    assert ereceipt_service.DOCUMENT_TYPES == ("receipt", "credit_note")


def test_the_item_code_prefers_the_gtin() -> None:
    code = ereceipt_service._item_code(
        gtin="06220123456789",
        barcodes=[("6221234567890", "EAN13")],
        medication_id=uuid.uuid4(),
    )
    assert code == ("06220123456789", "GS1")


def test_the_item_code_falls_back_to_the_pack_barcode() -> None:
    assert ereceipt_service._item_code(
        gtin=None, barcodes=[("6221234567890", "EAN13")], medication_id=uuid.uuid4()
    ) == ("6221234567890", "EAN13")
    assert ereceipt_service._item_code(
        gtin=None, barcodes=[("0106221234567890", "GS1_DATAMATRIX")], medication_id=uuid.uuid4()
    ) == ("0106221234567890", "GS1")


def test_the_item_code_labels_an_internal_id_as_internal() -> None:
    """No GTIN and no barcode: the line says INTERNAL, so a reviewer can see
    which lines still need an EGS code instead of mistaking an id for one."""
    medication_id = uuid.uuid4()
    code, code_type = ereceipt_service._item_code(
        gtin=None, barcodes=[], medication_id=medication_id
    )
    assert code == str(medication_id)
    assert code_type == ereceipt_service.CODE_INTERNAL


def test_line_amounts_stay_strings() -> None:
    line = ereceipt_service._line(
        item_code=("6221234567890", "EAN13"),
        description="صنف",
        unit="علبة",
        unit_level=1,
        quantity=Decimal("2.000"),
        unit_price=Decimal("57.00"),
        tax_rate=Decimal("14.00"),
        tax_amount=Decimal("14.00"),
        line_total=Decimal("114.00"),
    )
    assert line["item_code"] == "6221234567890"
    assert line["code_type"] == "EAN13"
    assert line["unit"] == "علبة"
    assert line["quantity"] == "2.000"
    assert line["line_total"] == "114.00"
    # Money is text: a float here would round a receipt.
    assert isinstance(line["line_total"], str)


# --- what the printed receipt carries ---------------------------------------


def _state(**overrides: object) -> dict[str, object]:
    state: dict[str, object] = {
        "status": "accepted",
        "eta_uuid": "a" * 64,
        "qr_data": "unused adapter QR; receipt printing uses the stored issue payload",
        "payload": {
            "issued_at": CREATED_AT.isoformat(),
            "seller": {"tax_registration_no": "123456789"},
            "totals": {"total": "114.00"},
        },
        "accepted": True,
        "submission_attempts": 1,
    }
    state.update(overrides)
    return state


def test_an_enrolled_receipt_uses_the_eta_faq_qr_format() -> None:
    qr, eta_uuid, state = receipt_service.select_receipt_qr(
        eta_enrolled=True,
        state=_state(),
    )
    assert qr == (
        f"http://invoicing.eta.gov.eg/receipts/search/{'a' * 64}/share/2026-12-10T10:30Z"
        "#Total:114.00,IssuerRIN:123456789"
    )
    assert eta_uuid == "a" * 64
    assert state == "accepted"


def test_pending_enrolled_receipt_uses_its_issued_uuid_qr() -> None:
    qr, eta_uuid, state = receipt_service.select_receipt_qr(
        eta_enrolled=True,
        state=_state(status="pending", accepted=False, qr_data=None),
    )
    assert qr is not None and "/share/2026-12-10T10:30Z#Total:114.00,IssuerRIN:123456789" in qr
    assert eta_uuid == "a" * 64
    assert state == "pending"


def test_non_enrolled_branch_has_no_qr_even_when_checkbox_is_on() -> None:
    # A synthetic display preference cannot produce an ETA UUID or substitute a local QR.
    qr, eta_uuid, state = receipt_service.select_receipt_qr(
        eta_enrolled=False,
        state=None,
    )
    assert (qr, eta_uuid, state) == (None, None, None)


def test_enrolled_receipt_without_persisted_eta_reference_prints_the_band() -> None:
    """No reference is a MISSING state, not a reason to refuse to print.

    This used to assert a refusal (E-ETA-002). The intent behind it still holds and is asserted
    below: a receipt with no tax reference must never look compliant - no QR, no UUID, and a
    sentence saying so. What changed is the mechanism. By the time a receipt is printed the cashier
    has taken the money and handed over the medicine, so refusing to print punishes the customer
    for a gap in the branch's data; the band tells the truth instead. A MALFORMED reference is
    still loud, and that is asserted beside this test.
    """
    qr, eta_uuid, state = receipt_service.select_receipt_qr(eta_enrolled=True, state=None)
    assert (qr, eta_uuid) == (None, None)
    assert state == receipt_service.ERECEIPT_STATE_NO_REFERENCE
    assert receipt_service._ereceipt_note(state) == receipt_service.ERECEIPT_NOTE_NO_REFERENCE


def test_a_malformed_eta_reference_is_still_refused_loudly() -> None:
    """Present but wrong is corrupt data: the paper must not carry it."""
    from pharmaos_api.errors import ApiError

    with pytest.raises(ApiError) as exc:
        receipt_service.select_receipt_qr(
            eta_enrolled=True, state={"status": "pending", "eta_uuid": "not-a-uuid"}
        )
    assert exc.value.code == "E-ETA-002"


# --- the bytes that reach the printer ---------------------------------------


def _receipt(**overrides: object) -> escpos.ReceiptData:
    base: dict[str, object] = {
        "pharmacy_name": "صيدلية",
        "branch_name": "فرع",
        "invoice_number": "INV-1",
        "created_at_display": "2026-12-10 10:30",
        "lines": [],
        "subtotal": Decimal("100.00"),
        "discount": Decimal("0.00"),
        "total": Decimal("114.00"),
        "currency_symbol": "ج.م",
        "thank_you_message": "شكرًا",
    }
    base.update(overrides)
    return escpos.ReceiptData(**base)  # type: ignore[arg-type]


def test_the_printed_receipt_carries_the_uuid_when_accepted() -> None:
    uuid = "a" * 64
    rendered = escpos.render_receipt(_receipt(eta_uuid=uuid), open_drawer=False)
    printed = "\n".join(line.text for line in rendered.lines)
    assert uuid[:32] in printed
    assert uuid[32:] in printed
    assert "الرقم الضريبي للإيصال" in printed


def test_the_printed_receipt_says_it_was_not_sent_yet() -> None:
    rendered = escpos.render_receipt(
        _receipt(ereceipt_note="الإيصال الإلكتروني لم يُرسل بعد"), open_drawer=False
    )
    printed = "\n".join(line.text for line in rendered.lines)
    assert "لم يُرسل بعد" in printed
    # No UUID label on a receipt that has no UUID.
    assert "الرقم الضريبي للإيصال" not in printed


def test_a_plain_receipt_gains_no_eta_lines() -> None:
    rendered = escpos.render_receipt(_receipt(), open_drawer=False)
    assert all("الرقم الضريبي للإيصال" not in line.text for line in rendered.lines)
