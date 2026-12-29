"""Which coding schema an ETA receipt line names: the pure decision, no database.

ETA's receipt schema (documents/receipt-v1-2/) says itemType "must be GS1 or EGS for this version"
and that itemCode is mandatory. itemType is the CODING SCHEMA, not the symbology the scanner read:
an EAN-13 barcode encodes a GTIN-13, and a GTIN is a GS1 identifier.

Getting this wrong is not cosmetic. The builder used to refuse a line whose catalogue entry said
EAN13, and that refusal escaped into the sale transaction: a scanned sale could not be completed.
The database half of the regression is proved in tests/test_ereceipt_m10.py, where a real sale is
made; these are the decisions underneath it.
"""

from __future__ import annotations

import uuid

from pharmaos_api.services.compliance import eta_adapter


def test_an_ean13_barcode_is_a_gs1_identifier_not_a_symbology():
    assert eta_adapter.eta_item_type("EAN13", "6221234567890") == "GS1"
    assert eta_adapter.eta_item_type("ean-13", "6221234567890") == "GS1"
    assert eta_adapter.eta_item_type("GS1_DATAMATRIX", "0106221234567890") == "GS1"
    assert eta_adapter.eta_item_type("UPC", "012345678905") == "GS1"
    assert eta_adapter.eta_item_type("GS1", "6221234567890") == "GS1"


def test_a_bare_gtin_with_no_recorded_symbology_is_still_gs1():
    assert eta_adapter.eta_item_type(None, "6221234567890") == "GS1"
    assert eta_adapter.eta_item_type("", "06221234567890") == "GS1"


def test_the_pharmacys_own_code_is_named_egs_never_gs1():
    """An internal reference is not a GS1 code, and claiming it were would be a false statement in
    a tax document. EGS is ETA's own code system for goods with no GS1 code, and ETA's code
    validator answers whether a code is registered - an answer a pharmacist can act on."""
    assert eta_adapter.eta_item_type("INTERNAL", str(uuid.uuid4())) == "EGS"
    assert eta_adapter.eta_item_type("EGS", "10007020") == "EGS"
    assert eta_adapter.eta_item_type("SOMETHING_NEW", "abc-123") == "EGS"
    # A recorded symbology still wins: the digits are a GTIN even when the code is short.
    assert eta_adapter.eta_item_type("EAN13", "10007020") == "GS1"


def test_the_result_is_always_one_of_the_two_values_eta_accepts():
    for code_type in (None, "", "EAN13", "ean8", "UPC-E", "ITF-14", "EGS", "INTERNAL", "???", 12):
        for code in (None, "", "12345678", "6221234567890", "06221234567890", "abc"):
            assert eta_adapter.eta_item_type(code_type, code) in eta_adapter.ITEM_TYPES


def _payload(line: dict[str, object]) -> dict[str, object]:
    return {
        "schema_version": 2,
        "document_type": "receipt",
        "invoice_number": "INV-1",
        "issued_at": "2026-12-17T10:00:00+02:00",
        "currency_code": "EGP",
        "seller": {
            "rin": "674859545",
            "companyTradeName": "Pharmacy",
            "branchCode": "0",
            "deviceSerialNumber": "HWID-1",
            "activityCode": "4772",
            "branchAddress": {
                "country": "EG",
                "governate": "Sharqia",
                "regionCity": "Zagazig",
                "street": "El Geish",
                "buildingNumber": "12",
            },
        },
        "totals": {"net": "100.00", "tax": "0.00", "discount": "0.00", "total": "100.00"},
        "lines": [
            {
                "item_code": "6221234567890",
                "code_type": "EAN13",
                "description": "Panadol 500mg",
                "unit": "box",
                "unit_level": 1,
                "quantity": "2.00",
                "unit_price": "50.00",
                "tax_rate": "0.00",
                "tax_amount": "0.00",
                "line_total": "100.00",
                **line,
            }
        ],
    }


def test_a_line_with_an_ean13_code_builds_a_document():
    document, reason = eta_adapter.build_or_reason(_payload({}), uuid="", previous_uuid="")
    assert reason is None
    assert document is not None
    line = document["itemData"][0]
    assert line["itemType"] == "GS1"
    assert line["itemCode"] == "6221234567890"


def test_no_line_ever_makes_the_builder_refuse():
    """Whatever the catalogue says, the builder returns a document or a reason, never a raise."""
    for line in (
        {"code_type": "INTERNAL", "item_code": str(uuid.uuid4())},
        {"code_type": "", "item_code": "10007020"},
        {"code_type": "SOMETHING_NEW", "item_code": "abc"},
        {"code_type": "EAN13", "item_code": None, "internal_code": "SKU-9"},
        {"code_type": "EAN13", "item_code": None, "internal_code": None},
    ):
        document, reason = eta_adapter.build_or_reason(_payload(line), uuid="", previous_uuid="")
        assert document is not None, (line, reason)
        assert document["itemData"][0]["itemType"] in eta_adapter.ITEM_TYPES
        assert document["itemData"][0]["itemCode"] not in ("", "None")


def test_a_document_that_cannot_be_built_comes_back_as_a_reason():
    payload = _payload({})
    payload["seller"]["branchCode"] = None  # nothing filled the seller block in
    document, reason = eta_adapter.build_or_reason(payload, uuid="", previous_uuid="")
    assert document is None
    assert reason is not None and "branchCode" in reason


def test_a_line_whose_money_does_not_add_up_comes_back_as_a_reason():
    payload = _payload({"line_total": "999.00"})
    document, reason = eta_adapter.build_or_reason(payload, uuid="", previous_uuid="")
    assert document is None
    assert reason is not None and "does not add up" in reason


class _Exploding(dict):
    """A payload whose accessor raises: a builder BUG, not a document problem."""

    def get(self, key, default=None):
        raise RuntimeError("the payload accessor exploded")


def test_a_builder_bug_comes_back_as_a_reason_too():
    """The last-resort except is the difference between a bug and a lost sale, so it is tested.

    Nothing here is a document problem: the object itself refuses to be read. Without the bare
    except in build_or_reason this RuntimeError would travel up through the sale transaction.
    """
    document, reason = eta_adapter.build_or_reason(_Exploding(), uuid="", previous_uuid="")
    assert document is None
    assert reason is not None
    assert "could not be built" in reason
    assert "RuntimeError" in reason


def test_build_or_reason_never_raises_for_anything_it_is_given():
    """The property that matters: whatever arrives, this returns a tuple."""
    for payload in (
        {},
        {"lines": "not a list"},
        {"lines": []},
        {"lines": [{}]},
        {"lines": [{"quantity": "abc"}]},
        _Exploding(),
        None,
    ):
        document, reason = eta_adapter.build_or_reason(payload, uuid="", previous_uuid="")
        assert document is None or isinstance(document, dict)
        assert (document is None) != (reason is None)
