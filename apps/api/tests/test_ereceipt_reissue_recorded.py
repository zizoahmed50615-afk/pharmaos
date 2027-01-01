"""The Invalid verdict, read from the authority's answer, taken all the way to the new document.

Why this file exists. The re-issue path was proved two ways that never met:

  * `test_eta_recorded_verdict.py` reads a recorded Get Receipt Details answer through the REAL
    adapter's parser - and stops there, with a verdict object in its hand;
  * `test_ereceipt_m10.py` drives the re-issue route - over a row whose `invalid` status was
    assigned by the test itself.

Between them sat the whole path a pharmacist actually depends on: the answer arrives, the row is
marked Invalid with the authority's own reasons, and the screen's action turns that row into a new
document. A stub that hands back a verdict cannot prove that path, because the code that reads the
answer never runs; a hand-set status cannot prove it either, because nothing read an answer at all.

So this file replays the recorded bytes through `HttpEtaAdapter`, lets `poll_validation` decide the
row's state from them, and then re-issues it through the HTTP route - and every assertion is a
read of the row afterwards, not a status code.

WHAT THE RECORD IS, AND IS NOT. `fixtures/eta/get-receipt-details-invalid.json` says
`"source": "documented-shape"`. It was written from ETA's published Get Receipt Details
documentation, not captured from PreProd, because PreProd needs the pharmacy's own POS credentials
and they do not exist yet (docs/backlog.md, "Record one real Invalid verdict and replay it"). There
is no captured Invalid response anywhere in this repository: `tests/fixtures/eta/` holds this one
file, and `load_recording` refuses a file that does not say what it is. So this proves the SHAPE the
parser reads and the path the product takes; it does not prove the authority's answer. The day a
capture exists, it replaces the fixture and this file becomes proof without a line changing.
"""

from __future__ import annotations

import json
import pathlib
import sys
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, EReceiptQueue, User
from pharmaos_api.services.compliance import (
    ereceipt_service,
    eta_adapter,
    eta_canonical,
    eta_http_adapter,
    eta_recording,
)

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_ereceipt_m10 import (  # noqa: E402,F401
    _login,
    _make_med,
    _queue_row,
    _receive,
    _seed_user,
    _sell,
    actor,
    branch,
    eta_device,  # (pytest fixtures: imported so getfixturevalue resolves them)
)

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "eta"
RECORDING = FIXTURES / "get-receipt-details-invalid.json"

#: The keys a re-issue answers with: the new queue row's own fields, then the two facts the screen
#: says out loud. Pinned as a set so a schema change cannot quietly change the wire.
REISSUE_RESPONSE_KEYS = {
    "id",
    "invoice_id",
    "invoice_number",
    "document_type",
    "return_id",
    "original_eta_uuid",
    "payload_version",
    "status",
    "eta_uuid",
    "qr_data",
    "submission_attempts",
    "last_error",
    # The reason as the screen renders it: a code and its facts beside the English sentence
    # (2026-12-27). An exact-set pin is right here - a field that appears in this response without
    # being declared is a contract change nobody reviewed.
    "last_error_code",
    "last_error_params",
    "submitted_at",
    "validated_at",
    "invalid_reasons",
    "next_attempt_at",
    "created_at",
    "replaces_uuid",
    "old_row_kept",
}


def _recorded_document_uuid() -> str:
    """The uuid the recorded answer is about, read out of the recording rather than typed here.

    The replay answers an exact URL, so the row has to be the document the recording is about.
    Reading the uuid out of the file keeps the test honest about which record it used.
    """
    recording = eta_recording.load_recording(RECORDING)
    for exchange in recording["exchanges"]:
        if exchange["method"] == "GET":
            body = json.loads(exchange["response_body"])
            return str(body["receipt"]["uuid"])
    raise AssertionError("the recording carries no Get Receipt Details answer")


def _replay_adapter() -> eta_http_adapter.HttpEtaAdapter:
    """The REAL adapter, answering from the recorded bytes through its transport seam."""
    recording = eta_recording.load_recording(RECORDING)
    creds = eta_http_adapter.EtaCredentials(
        identity_url="https://id.preprod.eta.gov.eg",
        api_url="https://api.invoicing.eta.gov.eg",
        portal_url="https://invoicing.eta.gov.eg",
        client_id=f"test-client-{uuid.uuid4().hex[:8]}",
        client_secret="test-secret",
        pos_serial="TEST-SERIAL",
        pos_os_version="1.0",
        pos_model_framework="test",
        pre_shared_key="test-key",
    )
    return eta_http_adapter.HttpEtaAdapter(
        creds, transport=eta_recording.replay_transport(recording)
    )


def test_the_record_this_file_uses_says_what_it_is() -> None:
    """Provenance, asserted rather than described: the file may not be quoted as a capture."""
    recording = eta_recording.load_recording(RECORDING)
    assert recording["source"] == "documented-shape", (
        "this test's provenance note says there is no captured answer; if that changed, the note "
        "and this assertion change with it"
    )
    assert "not captured" in str(recording["note"])
    captured = [p.name for p in FIXTURES.glob("*.json") if "captured" in p.name]
    assert captured == [], f"a capture appeared in the fixtures: {captured} - use it instead"


async def test_a_recorded_invalid_answer_is_reissued_through_the_route_and_the_row_proves_it(
    client: object,
    db_session: AsyncSession,
    # The fixtures live beside the M10 tests that first needed them; imported here so pytest
    # resolves them by name, which is why the parameter shadowing is silenced.
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Answer -> verdict -> row -> action -> new document, with the row read at every step.

    A 200 with nothing written is the defect this repository has paid for before, so nothing here
    is asserted from a status code: each step is a fresh read of the row.
    """
    recorded_uuid = _recorded_document_uuid()

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)

    row = await _queue_row(db_session, invoice.id)
    assert row is not None
    await db_session.refresh(row)
    assert row.status == "accepted", row.last_error
    # The replay answers one exact URL, so the row is pointed at the document the recording is
    # about. That is the one thing this test sets for itself; everything after it is the product.
    row.eta_uuid = recorded_uuid
    await db_session.commit()

    # 1. THE ANSWER DECIDES THE STATE. The verdict is parsed by the real adapter from the recorded
    #    bytes; poll_validation is what moves the row, and it is the only thing that may.
    monkeypatch.setattr(eta_adapter, "get_adapter", lambda: _replay_adapter())
    counts = await ereceipt_service.poll_validation(db_session, branch_id=branch.id, actor=actor)
    assert counts["invalid"] == 1, counts

    await db_session.refresh(row)
    assert row.status == "invalid"
    reasons = " ".join((row.invalid_reasons or {}).get("reasons", []))  # type: ignore[union-attr]
    assert "itemCode is not registered" in reasons, reasons
    assert "does not match the registered item codes" in reasons, reasons
    assert "the authority marked this receipt Invalid" in (row.last_error or "")
    # The code is what the screen renders, and the authority's reasons travel as the quotation.
    assert row.last_error_code == "authority_marked_invalid"
    assert (row.last_error_params or {}).get("status")
    invalid_row_id = row.id

    # 2. THE SCREEN'S ACTION, over HTTP, as the person who holds the permission.
    manager = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, manager)  # type: ignore[arg-type]
    response = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/compliance/ereceipts/{invalid_row_id}/reissue",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "the item code was corrected in the catalog"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == REISSUE_RESPONSE_KEYS, sorted(set(data) ^ REISSUE_RESPONSE_KEYS)
    assert data["replaces_uuid"] == recorded_uuid
    assert data["old_row_kept"] is True
    assert data["status"] == "pending"

    # 3. THE ROW IS THE PROOF. The new document exists, names the one the authority refused, takes
    #    the next position in the device chain, and carries the rebuilt-from-stored payload.
    new_row = (
        await db_session.execute(
            select(EReceiptQueue).where(EReceiptQueue.id == uuid.UUID(data["id"]))
        )
    ).scalar_one()
    assert new_row.reference_old_uuid == recorded_uuid
    assert new_row.eta_uuid and new_row.eta_uuid != recorded_uuid
    assert new_row.device_sequence == (row.device_sequence or 0) + 1
    assert new_row.previous_uuid == recorded_uuid
    document = eta_canonical.load_json(new_row.document_json or "")
    assert document["header"]["referenceOldUUID"] == recorded_uuid
    assert eta_canonical.receipt_uuid(document) == new_row.eta_uuid
    await ereceipt_service.assert_chain_link(db_session, new_row)

    # 4. THE REFUSED DOCUMENT IS STILL THERE, with the authority's reasons on it.
    await db_session.refresh(row)
    assert row.status == "invalid"
    assert row.eta_uuid == recorded_uuid
    assert (row.invalid_reasons or {}).get("reasons"), "the evidence lost the reasons"

    # 5. THE ATTEMPT IS IN THE AUDIT CHAIN, with the reason in the person's own words.
    audit = (
        (
            await db_session.execute(
                text(
                    "SELECT actor_user_id, actor_username, metadata FROM audit_logs "
                    "WHERE entity_id = :e ORDER BY created_at DESC LIMIT 1"
                ).bindparams(e=new_row.id)
            )
        )
        .mappings()
        .one()
    )
    assert audit["metadata"]["reason"] == "the item code was corrected in the catalog"
    assert audit["metadata"]["reissued_from"] == recorded_uuid
    # The actor is the person who took the action, not the fixture user who rang the sale.
    assert audit["actor_username"] == manager
