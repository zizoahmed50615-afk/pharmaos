"""A receipt the authority REFUSED at submission can be corrected and sent again from the product.

Two different repairs, and confusing them is how a receipt gets sent twice or never:

  * the authority marked the document Invalid  -> it holds the document and judged it wrong, so a
    new document is appended that names it (reissue: test_ereceipt_m10,
    test_ereceipt_reissue_recorded);
  * the authority REFUSED the document at submission -> it holds nothing that refers to it. What
    has to change is the document itself, and the queued payload is frozen at the sale, so the
    repair rebuilds it from the invoice and sends it in the refused document's chain position.

Until this existed the second one had no route in the product at all: the screen told a pharmacist
that a receipt was refused and offered them nothing.

Every test below reads the row afterwards rather than a status code. The refusal itself is
produced by the real `drain` -> `process_one` path over a stub adapter: the stub is what the
authority would say; the state transition, the chain position, the payload and the audit are the
product's.
"""

from __future__ import annotations

import pathlib
import sys
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, EReceiptQueue, User
from pharmaos_api.routers.compliance import EreceiptRepairData
from pharmaos_api.services.compliance import ereceipt_service, eta_adapter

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

# THE SHAPE IS READ FROM THE MODEL THAT DECLARES IT, not copied by hand. This set was a hand-written
# copy of the repair response and it went stale the day the row gained `last_error_code` and
# `last_error_params` (the reason as a code plus its facts, so the screen renders its own sentence):
# the API gate's chunk 77 was red on 0d89103c with exactly those two keys as the difference, and the
# endpoint was right. A copy of a shape is a second place to forget.
REPAIR_RESPONSE_KEYS = set(EreceiptRepairData.model_fields)


class _Refusing:
    """The authority's answer for a document it reads and refuses."""

    is_simulator = False

    def sign(self, payload: object) -> str:
        return "signed"

    def submit(self, *, signed_payload: str, payload: object) -> object:
        raise eta_adapter.EtaRejectedError(
            "the authority refused the document: itemCode is not registered"
        )


async def _refused_sale(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
    *,
    price: str = "114.00",
) -> tuple[EReceiptQueue, uuid.UUID]:
    """A sale whose e-receipt the authority refused, produced by the real drain."""
    med_id, bc = await _make_med(db_session, price=price)
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="1")
    monkeypatch.setattr(eta_adapter, "get_adapter", lambda: _Refusing())
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    row = await _queue_row(db_session, invoice.id)
    assert row is not None
    await db_session.refresh(row)
    assert row.status == "rejected", row.last_error
    assert "itemCode is not registered" in (row.last_error or "")
    # One document on its own device. The suite shares a device id, so leaving this row on it would
    # make every repair here depend on which other tests had already taken a chain position - and
    # the rule being tested IS the chain position. The chain rules have their own test below.
    row.device_id = f"TEST-{uuid.uuid4()}"
    row.device_sequence = 1
    row.previous_uuid = ""
    await db_session.commit()
    return row, uuid.UUID(med_id)


async def test_a_refused_receipt_is_not_sent_again_until_the_document_changes(
    client: object,
    db_session: AsyncSession,
    # The fixtures live beside the M10 tests that first needed them; imported here so pytest
    # resolves them by name, which is why the parameter shadowing is silenced.
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard that makes the button honest: same document, same refusal, refused here."""
    row, _ = await _refused_sale(db_session, actor, branch, monkeypatch)
    refused_uuid = row.eta_uuid

    csrf = await _login(client, await _seed_user(db_session, "branch_manager", branch.id))  # type: ignore[arg-type]
    response = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/compliance/ereceipts/{row.id}/repair",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "trying again without fixing anything"},
    )
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "E-ETA-003"
    assert "nothing in this document has changed" in error["message"], error["message"]

    # Nothing was written: the row is still refused, with its uuid and its reason.
    await db_session.refresh(row)
    assert row.status == "rejected"
    assert row.eta_uuid == refused_uuid
    assert "itemCode is not registered" in (row.last_error or "")


async def test_a_corrected_receipt_is_sent_again_in_its_own_chain_position(
    client: object,
    db_session: AsyncSession,
    # The fixtures live beside the M10 tests that first needed them; imported here so pytest
    # resolves them by name, which is why the parameter shadowing is silenced.
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Correct the item code, then the same action sends a corrected document - read back."""
    row, med_id = await _refused_sale(db_session, actor, branch, monkeypatch)
    refused_uuid = row.eta_uuid
    refused_sequence = row.device_sequence
    previous_uuid = row.previous_uuid
    refused_payload = dict(row.payload or {})
    assert refused_payload, "a refused receipt with no payload cannot be compared"

    # What the refusal named, corrected where it lives: the catalog's item code.
    await db_session.execute(
        text("UPDATE medications SET gtin = :g WHERE id = :m").bindparams(
            g="62212345678901", m=med_id
        )
    )
    await db_session.commit()

    manager = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, manager)  # type: ignore[arg-type]
    response = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/compliance/ereceipts/{row.id}/repair",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "the item code was registered and corrected"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == REPAIR_RESPONSE_KEYS, sorted(set(data) ^ REPAIR_RESPONSE_KEYS)
    # The two keys whose absence from the old hand-written set was the red, named here so a model
    # that loses them is caught by this file and not only by the screen that renders the reason.
    assert {"last_error_code", "last_error_params"} <= REPAIR_RESPONSE_KEYS  # noqa: S101
    assert data["id"] == str(row.id), "the corrected document is the same queue row"
    assert data["status"] == "pending"
    assert data["supersedes_uuid"] == refused_uuid
    assert data["requeued_in_place"] is True
    assert data["eta_uuid"] and data["eta_uuid"] != refused_uuid

    # The row, read fresh: corrected payload, new uuid, same chain position, nothing left over
    # from the refused attempt.
    await db_session.refresh(row)
    assert row.status == "pending"
    assert row.eta_uuid == data["eta_uuid"]
    assert row.device_sequence == refused_sequence
    assert row.previous_uuid == previous_uuid
    assert row.submission_attempts == 0
    assert row.last_error is None and row.signed_payload is None and row.qr_data is None
    assert row.reference_old_uuid is None
    assert row.payload is not None
    assert row.payload["lines"][0]["item_code"] == "62212345678901"
    assert row.payload != refused_payload
    document = eta_canonical_load(row)
    # The stored document keeps the uuid empty on purpose: the uuid is the hash of this text, and
    # the sender fills it in at submission (process_one does the same for a re-issue).
    assert document["header"]["uuid"] == ""
    assert eta_canonical_receipt_uuid(document) == row.eta_uuid
    assert document["header"]["previousUUID"] == (previous_uuid or "")
    assert "referenceOldUUID" not in document["header"], (
        "the authority has no record of the refused document; naming it would claim a "
        "relationship it does not have"
    )
    await ereceipt_service.assert_chain_link(db_session, row)

    # The refusal is not lost with the row's last_error: it is in the audit chain, and the repair
    # entry carries the reason the person gave.
    audit = (
        (
            await db_session.execute(
                text(
                    "SELECT action, actor_username, metadata FROM audit_logs "
                    "WHERE entity_id = :e ORDER BY created_at DESC LIMIT 1"
                ).bindparams(e=row.id)
            )
        )
        .mappings()
        .one()
    )
    assert audit["metadata"]["repaired_from_uuid"] == refused_uuid
    assert audit["metadata"]["eta_uuid"] == row.eta_uuid
    assert audit["metadata"]["reason"] == "the item code was registered and corrected"
    assert "itemCode is not registered" in (audit["metadata"]["refused_error"] or "")
    assert audit["actor_username"] == manager


def eta_canonical_load(row: EReceiptQueue) -> dict:  # type: ignore[type-arg]
    from pharmaos_api.services.compliance import eta_canonical

    return eta_canonical.load_json(row.document_json or "")


def eta_canonical_receipt_uuid(document: dict) -> str:  # type: ignore[type-arg]
    from pharmaos_api.services.compliance import eta_canonical

    return eta_canonical.receipt_uuid(document)


async def test_the_repair_is_refused_in_words_a_pharmacist_can_act_on(
    client: object,
    db_session: AsyncSession,
    # The fixtures live beside the M10 tests that first needed them; imported here so pytest
    # resolves them by name, which is why the parameter shadowing is silenced.
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A permission that does not hold names the permission and who can give it.

    The generic refusal is "Permission denied.", which is the same sentence for a wrong screen, a
    wrong user and a missing grant - and a cashier reading it has nothing to act on.
    """
    row, _ = await _refused_sale(db_session, actor, branch, monkeypatch)

    cashier_csrf = await _login(client, await _seed_user(db_session, "cashier", branch.id))  # type: ignore[arg-type]
    denied = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/compliance/ereceipts/{row.id}/repair",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"password": "T3st@user!", "reason": "a cashier trying to repair a receipt"},
    )
    assert denied.status_code == 403
    error = denied.json()["error"]
    assert error["code"] == "E-ETA-006", error
    assert "compliance.ereceipt" in error["message"]
    assert "Ask a manager" in error["message"], error["message"]

    # The re-issue route refuses in the same words: one permission, one sentence.
    reissue_denied = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/compliance/ereceipts/{row.id}/reissue",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"password": "T3st@user!", "reason": "a cashier trying to re-issue a receipt"},
    )
    assert reissue_denied.status_code == 403
    assert reissue_denied.json()["error"]["code"] == "E-ETA-006"

    # And nothing was written by either attempt.
    await db_session.refresh(row)
    assert row.status == "rejected"


async def test_the_two_repairs_are_not_interchangeable(
    client: object,
    db_session: AsyncSession,
    # The fixtures live beside the M10 tests that first needed them; imported here so pytest
    # resolves them by name, which is why the parameter shadowing is silenced.
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each route refuses the other's state with the sentence that names the right repair."""
    row, _ = await _refused_sale(db_session, actor, branch, monkeypatch)
    csrf = await _login(client, await _seed_user(db_session, "branch_manager", branch.id))  # type: ignore[arg-type]

    # A refused receipt is not "re-issued": the authority holds nothing to name.
    wrong_route = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/compliance/ereceipts/{row.id}/reissue",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "the wrong repair for this state"},
    )
    assert wrong_route.status_code == 409, wrong_route.text
    assert "only an Invalid receipt is re-issued" in wrong_route.json()["error"]["message"]

    # A receipt the authority accepted is neither repaired nor re-issued.
    accepted_row = EReceiptQueue(
        branch_id=branch.id,
        invoice_id=row.invoice_id,
        document_type="receipt",
        payload_version=ereceipt_service.PAYLOAD_SCHEMA_VERSION,
        status="accepted",
        payload=row.payload,
        eta_uuid="a" * 64,
        device_id=row.device_id,
        device_sequence=(row.device_sequence or 0) + 1,
        previous_uuid=row.eta_uuid,
        created_by=actor.id,
        reference_old_uuid=row.eta_uuid,
    )
    db_session.add(accepted_row)
    await db_session.commit()
    repair_of_accepted = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/compliance/ereceipts/{accepted_row.id}/repair",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "a receipt the authority already took"},
    )
    assert repair_of_accepted.status_code == 409, repair_of_accepted.text
    assert "only a receipt the authority refused at submission" in (
        repair_of_accepted.json()["error"]["message"]
    )


async def test_a_later_receipt_in_the_chain_stops_the_repair_and_says_why(
    client: object,
    db_session: AsyncSession,
    # The fixtures live beside the M10 tests that first needed them; imported here so pytest
    # resolves them by name, which is why the parameter shadowing is silenced.
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The chain is the reason this cannot be done quietly: a later document names this one.

    Once another receipt has taken the next position on the device, its `previousUUID` is this
    row's uuid. Correcting this row here would leave that receipt naming a document the authority
    never saw, so the refusal says so instead of writing it.
    """
    row, _ = await _refused_sale(db_session, actor, branch, monkeypatch)
    refused_uuid = row.eta_uuid

    later = EReceiptQueue(
        branch_id=branch.id,
        invoice_id=row.invoice_id,
        document_type="receipt",
        payload_version=ereceipt_service.PAYLOAD_SCHEMA_VERSION,
        status="pending",
        payload=row.payload,
        eta_uuid="b" * 64,
        device_id=row.device_id,
        device_sequence=(row.device_sequence or 0) + 1,
        previous_uuid=refused_uuid,
        created_by=actor.id,
        reference_old_uuid=refused_uuid,
    )
    db_session.add(later)
    await db_session.commit()

    csrf = await _login(client, await _seed_user(db_session, "branch_manager", branch.id))  # type: ignore[arg-type]
    response = await client.post(  # type: ignore[attr-defined]
        f"/api/v1/compliance/ereceipts/{row.id}/repair",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "repairing a receipt in the middle of a chain"},
    )
    assert response.status_code == 409, response.text
    message = response.json()["error"]["message"]
    assert "a later receipt is already in this device's chain" in message
    assert "dealt with first" in message

    await db_session.refresh(row)
    assert row.status == "rejected" and row.eta_uuid == refused_uuid


async def test_a_refused_credit_note_says_where_it_is_repaired_instead(
    db_session: AsyncSession,
    # The fixtures live beside the M10 tests that first needed them; imported here so pytest
    # resolves them by name, which is why the parameter shadowing is silenced.
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A reversal refers to the receipt it reverses, so it is issued again from the return."""
    row = EReceiptQueue(
        branch_id=branch.id,
        invoice_id=uuid.uuid4(),
        document_type="credit_note",
        payload_version=ereceipt_service.PAYLOAD_SCHEMA_VERSION,
        status="rejected",
        last_error="the authority refused the document",
        created_by=actor.id,
    )
    with pytest.raises(eta_adapter.EtaAdapterError) as excinfo:
        await ereceipt_service.repair_rejected(db_session, row=row, actor=actor)
    assert "refused credit note is not resubmitted from here" in str(excinfo.value)
