"""The ETA seller block: read from the branch's settings, refused by name when incomplete.

No database and no network: `seller_from_settings` takes any object with the settings attributes,
and `build_receipt` is pure. What is asserted here is that a missing value is NAMED rather than
defaulted, because a guessed branch code or a guessed address is a document the authority rejects
after the sale has already been printed.
"""

from __future__ import annotations

import pytest

from pharmaos_api.services.compliance import eta_adapter as port


class SettingsRow:
    """The settings columns the seller block reads, all filled in."""

    pharmacy_name = "صيدلية النور"
    tax_registration_no = "674859545"
    country_code = "EG"
    eta_branch_code = "0"
    eta_activity_code = "4772"
    eta_address_country = None  # falls back to country_code
    eta_address_governate = "الشرقية"
    eta_address_region_city = "الزقازيق"
    eta_address_street = "شارع الجيش"
    eta_address_building_number = "12"


PAYLOAD = {
    "schema_version": 2,
    "document_type": "receipt",
    "invoice_number": "INV-1",
    "issued_at": "2026-12-17T10:00:00+02:00",
    "currency_code": "EGP",
    "totals": {"net": "100.00", "tax": "0.00", "discount": "0.00", "total": "100.00"},
    "lines": [
        {
            "item_code": "06221001000017",
            "code_type": "GS1",
            "description": "Panadol 500mg",
            "unit": "box",
            "unit_level": 1,
            "quantity": "2.00",
            "unit_price": "50.00",
            "tax_rate": "0.00",
            "tax_amount": "0.00",
            "line_total": "100.00",
        }
    ],
}


def _payload(seller: dict[str, object]) -> dict[str, object]:
    return dict(PAYLOAD, seller=seller)


def test_a_complete_block_builds_a_receipt():
    seller = port.seller_from_settings(SettingsRow(), device_serial="HWID-1")
    assert port.seller_block_missing(SettingsRow(), device_serial="HWID-1") == []
    document = port.build_receipt(_payload(seller), uuid="u" * 64, previous_uuid="")
    assert document["seller"]["branchCode"] == "0"
    assert document["seller"]["activityCode"] == "4772"
    assert document["seller"]["branchAddress"]["buildingNumber"] == "12"
    # ETA wants the country as an ISO code; the product's own country is the honest fallback.
    assert document["seller"]["branchAddress"]["country"] == "EG"


def test_an_empty_block_names_every_missing_field():
    class Empty:
        pharmacy_name = None
        tax_registration_no = None
        country_code = "EG"
        eta_branch_code = None
        eta_activity_code = None
        eta_address_country = None
        eta_address_governate = None
        eta_address_region_city = None
        eta_address_street = None
        eta_address_building_number = None

    missing = port.seller_block_missing(Empty(), device_serial=None)
    joined = " ".join(missing)
    for expected in (
        "tax_registration_no (seller.rin)",
        "pharmacy_name (seller.companyTradeName)",
        "eta_branch_code (seller.branchCode)",
        "eta_activity_code (seller.activityCode)",
        "eta_address_governate (seller.branchAddress.governate)",
        "eta_address_region_city (seller.branchAddress.regionCity)",
        "eta_address_street (seller.branchAddress.street)",
        "eta_address_building_number (seller.branchAddress.buildingNumber)",
        "device serial",
    ):
        assert expected in joined
    # The country is not listed: country_code already answers it.
    assert "seller.branchAddress.country" not in joined


def test_building_a_receipt_without_a_branch_code_refuses_by_name():
    seller = port.seller_from_settings(SettingsRow(), device_serial="HWID-1")
    seller["branchCode"] = None
    with pytest.raises(port.EtaAdapterError) as caught:
        port.build_receipt(_payload(seller), uuid="u" * 64, previous_uuid="")
    message = str(caught.value)
    assert "branchCode" in message
    assert "registration data" in message


def test_no_settings_row_at_all_is_refused_not_guessed():
    """A branch with no settings row gets a named refusal, not a receipt with blanks."""
    seller = port.seller_from_settings(None, device_serial="HWID-1")
    assert seller["deviceSerialNumber"] == "HWID-1"
    assert seller["rin"] is None
    assert seller["branchCode"] is None
    assert seller["branchAddress"]["street"] is None
    with pytest.raises(port.EtaAdapterError):
        port.build_receipt(_payload(seller), uuid="u" * 64, previous_uuid="")
