"""The verdict parser, driven by a recorded HTTP exchange instead of a hand-built object.

The Invalid path has been proved by a stub that returns an `EtaReceiptVerdict` directly, which
means `_verdict_from_details` - the function that reads the authority's JSON - has never been
exercised by the Invalid path at all. A stub that builds the answer cannot test the code that
reads the answer.

These tests run the REAL adapter's fetch_receipt over recorded bytes, through the transport seam
the adapter already has. The fixture is labelled `documented-shape`, not `captured`, on purpose:
it proves the parser and the replay machinery, and it says in the file itself that it is not the
authority's answer. The day a capture exists, the same test reads it and becomes proof - and
`load_recording` refuses a file that does not say which it is, so an unlabelled file cannot slip
into the suite and be quoted as real.
"""

from __future__ import annotations

import pathlib
import uuid

import pytest

from pharmaos_api.services.compliance import eta_http_adapter, eta_recording

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "eta"


def _adapter(name: str) -> tuple[eta_http_adapter.HttpEtaAdapter, dict[str, object]]:
    recording = eta_recording.load_recording(FIXTURES / name)
    creds = eta_http_adapter.EtaCredentials(
        identity_url="https://id.preprod.eta.gov.eg",
        api_url="https://api.invoicing.eta.gov.eg",
        portal_url="https://invoicing.eta.gov.eg",
        # A unique client id per test: the adapter caches access tokens per client, so a shared
        # id would let the second test skip the token exchange and desynchronise the replay.
        client_id=f"test-client-{uuid.uuid4().hex[:8]}",
        client_secret="test-secret",
        pos_serial="TEST-SERIAL",
        pos_os_version="1.0",
        pos_model_framework="test",
        pre_shared_key="test-key",
    )
    return (
        eta_http_adapter.HttpEtaAdapter(creds, transport=eta_recording.replay_transport(recording)),
        recording,
    )


def test_an_invalid_verdict_is_read_from_the_recorded_answer_not_from_a_stub() -> None:
    """The whole point: the reasons come out of the authority's JSON, through the real parser."""
    adapter, recording = _adapter("get-receipt-details-invalid.json")
    verdict = adapter.fetch_receipt(
        eta_uuid="6f1c2a9e4b7d43a1b2c3d4e5f60718293a4b5c6d7e8f9012a3b4c5d6e7f80912"
    )
    assert verdict.status == "Invalid"
    reasons = " ".join(verdict.reasons)
    assert "itemCode is not registered" in reasons, reasons
    assert "registered item codes" in reasons, reasons
    # And the file says what it is, so nobody quotes this as the authority's own answer.
    assert recording["source"] == "documented-shape"
    assert "not captured" in str(recording["note"])


def test_a_recording_that_does_not_say_what_it_is_cannot_be_loaded(tmp_path) -> None:
    """The guard that keeps an unlabelled file out: provenance is not optional."""
    path = tmp_path / "unlabelled.json"
    path.write_text('{"exchanges": []}', encoding="utf-8")
    with pytest.raises(ValueError):
        eta_recording.load_recording(path)


def test_a_replay_that_runs_out_or_answers_the_wrong_endpoint_fails_loudly() -> None:
    """A replay that silently answers nothing would pass a test about nothing."""
    adapter, _ = _adapter("get-receipt-details-invalid.json")
    adapter.fetch_receipt(
        eta_uuid="6f1c2a9e4b7d43a1b2c3d4e5f60718293a4b5c6d7e8f9012a3b4c5d6e7f80912"
    )
    with pytest.raises(AssertionError):
        adapter.fetch_receipt(
            eta_uuid="6f1c2a9e4b7d43a1b2c3d4e5f60718293a4b5c6d7e8f9012a3b4c5d6e7f80912"
        )


def test_the_recorder_never_stores_a_credential(tmp_path) -> None:
    """A token in a stored file is a credential in a repository."""
    seen: list[tuple[str, str, dict[str, str], bytes | None]] = []

    def inner(method: str, url: str, headers: dict[str, str], body: bytes | None):
        seen.append((method, url, headers, body))
        return 200, {"Content-Type": "application/json"}, "{}"

    recorder = eta_recording.Recorder(inner)
    recorder("GET", "https://api.invoicing.eta.gov.eg/x", {"Authorization": "Bearer secret"}, None)
    path = recorder.dump(tmp_path / "r.json", source="captured", note="test")
    text = path.read_text(encoding="utf-8")
    assert "Bearer secret" not in text
    assert "<redacted>" in text
    assert '"Authorization"' in text, "the header name is part of the exchange and stays"
    # The inner transport still got the real value: redaction is about what is stored.
    assert seen[0][2]["Authorization"] == "Bearer secret"
