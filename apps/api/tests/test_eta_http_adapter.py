"""Unit tests for the real ETA e-receipt adapter. No network, no database.

Every case here is driven by a fake transport, and every expected shape comes from the ETA SDK
pages cited in `eta_http_adapter.py` (02-submit-receipt for the 202 body, 03-get-receipt-details
for the verdict, apigovernance for 429/503 and Retry-After). Nothing talks to the live service.
"""

from __future__ import annotations

import json

import pytest

from pharmaos_api.services.compliance import eta_adapter as port
from pharmaos_api.services.compliance import eta_canonical as canon
from pharmaos_api.services.compliance import eta_http_adapter as http


@pytest.fixture(autouse=True)
def _empty_token_cache():
    """The token cache is process-wide (one hour, refreshed a minute early). Each test starts
    without a token, so a test that expects a token call actually makes one."""
    http._TOKENS._tokens.clear()
    yield
    http._TOKENS._tokens.clear()


class FakeSettings:
    device_timezone = "Africa/Cairo"
    eta_identity_url = "https://id.preprod.eta.gov.eg"
    eta_api_url = "https://api.preprod.invoicing.eta.gov.eg"
    eta_portal_url = "https://preprod.invoicing.eta.gov.eg"
    eta_client_id = "client-id"
    eta_pos_serial = "POS-1"
    eta_pos_os_version = "Windows 11"
    eta_pos_model_framework = "1"
    eta_timeout_seconds = 5
    compliance_simulator_enabled = False


#: Stands in for the OS keystore. The real entries are ETA_CLIENT_SECRET and ETA_PRESHARED_KEY;
#: they are secrets, so they are never settings fields (see config.py's header).
KEYSTORE = {"ETA_CLIENT_SECRET": "client-secret", "ETA_PRESHARED_KEY": "pre-shared-key"}


PAYLOAD = {
    "schema_version": 2,
    "document_type": "receipt",
    "invoice_number": "INV-1",
    "issued_at": "2026-12-16T18:30:00+02:00",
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

ACCEPTED_BODY = {
    "submissionUUID": "SUB1",
    "acceptedDocuments": [{"receiptNumber": "INV-1", "uuid": "u" * 64}],
    "rejectedDocuments": [],
}


class FakeTransport:
    """Records every call and answers from canned responses."""

    def __init__(self, *, token=200, lookup=(404, {}), submit=(202, ACCEPTED_BODY), raises=None):
        self.token = token
        self.lookup = lookup
        self.submit_response = submit
        self.raises = raises
        self.calls: list[tuple[str, str, dict, bytes | None]] = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if self.raises is not None:
            raise self.raises
        if url.endswith("/connect/token"):
            return self.token, {}, json.dumps({"access_token": "t1", "expires_in": 3600})
        if method == "GET" and "/api/v1/receipts/" in url:
            status, payload = self.lookup
            return status, {}, json.dumps(payload)
        if method == "POST" and url.endswith("/receiptsubmissions"):
            status, payload = self.submit_response
            return status, {}, json.dumps(payload)
        raise AssertionError(f"unexpected request {method} {url}")

    def urls(self):
        return [call[1] for call in self.calls]

    def methods(self):
        return [call[0] for call in self.calls]


def _credentials() -> http.EtaCredentials:
    return http.credentials_from_settings(FakeSettings(), read_secret=KEYSTORE.get)


def _document():
    """A real receipt document from the port, with the uuid the outbox would assign."""
    blank = port.build_receipt(PAYLOAD, uuid="", previous_uuid="")
    assigned = canon.sha256_hex(blank)
    return port.build_receipt(PAYLOAD, uuid=assigned, previous_uuid=""), assigned


def test_sign_wraps_the_document_and_keeps_decimal_text():
    document, assigned = _document()
    body = http.HttpEtaAdapter(_credentials(), transport=FakeTransport()).sign(document)
    assert json.loads(body)["receipts"][0]["header"]["uuid"] == assigned
    # The numbers must stay as written: they are the numbers the uuid was hashed from.
    assert '"unitPrice":50.00' in body


def test_sign_names_a_row_that_has_no_stored_document():
    """The internal payload is an outbox fault, not something to sign or retry."""
    adapter = http.HttpEtaAdapter(_credentials(), transport=FakeTransport())
    with pytest.raises(port.EtaAdapterError) as caught:
        adapter.sign(dict(PAYLOAD))
    message = str(caught.value)
    assert "not an ETA document" in message
    assert "receipt" in message  # it names the payload kind it was handed


def test_submit_accepts_a_202_that_names_the_receipt():
    document, assigned = _document()
    adapter = http.HttpEtaAdapter(_credentials(), transport=FakeTransport())
    result = adapter.submit(signed_payload=adapter.sign(document), payload=document)
    assert result.accepted is True
    assert result.eta_uuid == assigned
    assert result.qr_data.endswith("#Total:100.00,IssuerRIN:674859545")


def test_submit_raises_rejected_when_the_authority_rejects_the_document():
    document, _ = _document()
    rejected = {
        "submissionUUID": "S",
        "acceptedDocuments": [],
        "rejectedDocuments": [
            {
                "receiptNumber": "INV-1",
                "error": {"message": "ItemCode bad", "propertyPath": "itemData[0].itemCode"},
            }
        ],
    }
    adapter = http.HttpEtaAdapter(_credentials(), transport=FakeTransport(submit=(202, rejected)))
    with pytest.raises(port.EtaRejectedError) as caught:
        adapter.submit(signed_payload=adapter.sign(document), payload=document)
    assert "ItemCode bad" in str(caught.value)


def test_submit_raises_retryable_on_throttling():
    document, _ = _document()
    adapter = http.HttpEtaAdapter(
        _credentials(), transport=FakeTransport(submit=(429, {"error": "x"}))
    )
    with pytest.raises(port.EtaRetryableError):
        adapter.submit(signed_payload=adapter.sign(document), payload=document)


def test_submit_treats_422_duplicate_as_already_accepted():
    document, _ = _document()
    adapter = http.HttpEtaAdapter(
        _credentials(), transport=FakeTransport(submit=(422, {"error": "DuplicateSubmission"}))
    )
    assert adapter.submit(signed_payload=adapter.sign(document), payload=document).accepted is True


def test_submit_raises_unknown_outcome_on_5xx():
    document, _ = _document()
    adapter = http.HttpEtaAdapter(
        _credentials(), transport=FakeTransport(submit=(500, {"error": "x"}))
    )
    with pytest.raises(port.EtaUnknownOutcomeError):
        adapter.submit(signed_payload=adapter.sign(document), payload=document)


def test_submit_raises_unknown_outcome_on_timeout():
    document, _ = _document()
    adapter = http.HttpEtaAdapter(
        _credentials(), transport=FakeTransport(raises=TimeoutError("slow"))
    )
    with pytest.raises(port.EtaUnknownOutcomeError):
        adapter.submit(signed_payload=adapter.sign(document), payload=document)


def test_submit_does_not_post_when_the_receipt_already_exists():
    """The retry path: a 200 lookup means it landed, so nothing is sent a second time."""
    document, _ = _document()
    transport = FakeTransport(lookup=(200, {"receipt": {"status": "valid"}}))
    adapter = http.HttpEtaAdapter(_credentials(), transport=transport)
    result = adapter.submit(signed_payload=adapter.sign(document), payload=document)
    assert result.accepted is True
    assert not any(url.endswith("/receiptsubmissions") for url in transport.urls())


def test_a_refused_pos_credential_is_a_configuration_fault():
    """The first call fails at the token, not at the submission, and it says so by name."""
    document, _ = _document()
    adapter = http.HttpEtaAdapter(_credentials(), transport=FakeTransport(token=400))
    with pytest.raises(http.EtaConfigError) as caught:
        adapter.submit(signed_payload=adapter.sign(document), payload=document)
    assert "POS credentials" in str(caught.value)


def test_a_busy_identity_service_is_retryable_not_a_configuration_fault():
    document, _ = _document()
    adapter = http.HttpEtaAdapter(_credentials(), transport=FakeTransport(token=503))
    with pytest.raises(port.EtaRetryableError):
        adapter.submit(signed_payload=adapter.sign(document), payload=document)


def test_verdict_valid_comes_from_the_authority():
    adapter = http.HttpEtaAdapter(
        _credentials(), transport=FakeTransport(lookup=(200, {"receipt": {"status": "valid"}}))
    )
    verdict = adapter.fetch_receipt(eta_uuid="u" * 64)
    assert verdict.status.lower() == "valid"


def test_verdict_invalid_carries_the_authority_reasons():
    body = {
        "receipt": {
            "status": "Invalid",
            "statusReason": "item code not registered",
            "errors": [
                {
                    "message": "ItemCode [W001] does not belong to the seller",
                    "propertyPath": "itemData[0].itemCode",
                }
            ],
        }
    }
    adapter = http.HttpEtaAdapter(_credentials(), transport=FakeTransport(lookup=(200, body)))
    verdict = adapter.fetch_receipt(eta_uuid="u" * 64)
    assert verdict.status.lower() == "invalid"
    assert len(verdict.reasons) >= 2


def test_a_404_is_not_a_verdict():
    """A lookup miss must not mark a receipt invalid: the row stays accepted and retries."""
    adapter = http.HttpEtaAdapter(_credentials(), transport=FakeTransport(lookup=(404, {})))
    with pytest.raises(port.EtaRetryableError):
        adapter.fetch_receipt(eta_uuid="u" * 64)


def test_missing_credentials_are_named_not_invented():
    class Bare(FakeSettings):
        eta_client_id = None

    with pytest.raises(http.EtaConfigError) as caught:
        http.credentials_from_settings(Bare(), read_secret={}.get)
    assert "eta_client_id" in str(caught.value)
    assert "ETA_CLIENT_SECRET" in str(caught.value)
    assert "ETA_PRESHARED_KEY" in str(caught.value)


def test_no_credentials_selects_an_adapter_that_sends_nothing(monkeypatch):
    """Absence of a credential must never select a simulator that accepts receipts."""
    settings = FakeSettings()
    settings.eta_client_id = None
    monkeypatch.setattr(port, "get_settings", lambda: settings)
    adapter = port.get_adapter()
    assert isinstance(adapter, port.UnconfiguredEtaAdapter)
    assert adapter.is_simulator is True  # the production fail-closed gate must refuse it
    with pytest.raises(port.EtaAdapterError):
        adapter.fetch_receipt(eta_uuid="u" * 64)


def test_the_simulator_needs_an_explicit_development_flag(monkeypatch):
    settings = FakeSettings()
    settings.eta_client_id = None
    settings.compliance_simulator_enabled = True
    monkeypatch.setattr(port, "get_settings", lambda: settings)
    assert isinstance(port.get_adapter(), port.LocalSimulatorEtaAdapter)


def test_half_a_credential_never_reaches_the_network(monkeypatch):
    """A client id with no keystore secret is a configuration fault, not a submission."""
    settings = FakeSettings()  # eta_client_id set
    monkeypatch.setattr(port, "get_settings", lambda: settings)
    real = http.credentials_from_settings
    monkeypatch.setattr(
        http,
        "credentials_from_settings",
        lambda settings, **kw: real(settings, read_secret={}.get),
    )
    adapter = port.get_adapter()
    assert isinstance(adapter, port.UnconfiguredEtaAdapter)
    with pytest.raises(port.EtaAdapterError) as caught:
        adapter.sign({"header": {}})
    assert "ETA_CLIENT_SECRET" in str(caught.value)


def test_a_real_credential_selects_the_real_adapter(monkeypatch):
    settings = FakeSettings()
    settings.compliance_simulator_enabled = True  # the credential still wins
    monkeypatch.setattr(port, "get_settings", lambda: settings)
    real = http.credentials_from_settings
    monkeypatch.setattr(
        http,
        "credentials_from_settings",
        lambda settings, **kw: real(FakeSettings(), read_secret=KEYSTORE.get),
    )
    assert isinstance(port.get_adapter(), http.HttpEtaAdapter)
