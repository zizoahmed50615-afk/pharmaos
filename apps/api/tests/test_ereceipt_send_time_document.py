"""A row that reaches send time without a document must get one before it is signed.

The defect this pins, found on 17 December: a queue row can arrive at the drain with a readable
payload and no document - an older row queued before the document was stored, a sale whose document
could not be built, a credit note built at send time. The drain handed that bare payload to the
adapter. The uuid IS the hash of the document, so with no document there was no uuid the product had
computed, and two things then happened instead:

* the simulator invented one - `str(uuid.uuid5(...))`, 36 characters, SHA-1 - and the drain stored
it, so the queue held a reference the product never computed and a document it could not re-hash.
The drain's own tamper check could not run, because there was nothing to recompute from; * the real
adapter refuses to sign a payload at all ("the outbox must build the document ... before it can be
signed, so nothing was sent"), so that row never filed - while the simulator, which is what every
test and every dev box runs, reported it accepted.

A double that accepts what production refuses will always be green. These tests are written against
the row's own columns, not against the adapter's answer.
"""

from __future__ import annotations

import pathlib
import sys
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, EReceiptQueue, User
from pharmaos_api.services import config_service
from pharmaos_api.services.compliance import ereceipt_service, eta_canonical

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_ereceipt_m10 import (  # noqa: E402, F401 - actor and branch are fixtures pytest resolves by name from the test parameters
    _make_med,
    _receive,
    _sell,
    actor,
    branch,
    eta_device,
)


async def _queue_row(db_session: AsyncSession, invoice_id: uuid.UUID) -> EReceiptQueue:
    return (
        await db_session.execute(
            select(EReceiptQueue).where(EReceiptQueue.invoice_id == invoice_id)
        )
    ).scalar_one()


async def _payload_only_row(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    EReceiptQueue
):  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10), branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    """The row the legacy send-time path leaves: a payload, no document, no uuid, no place.

    Written by clearing the three columns a document-building row fills, which is exactly the state
    a row queued before the document was stored is in - the drain cannot tell the difference, and
    must not.
    """
    med_id, barcode = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, barcode)
    row = await _queue_row(db_session, invoice.id)
    row.document_json = None
    row.eta_uuid = None
    row.device_id = None
    row.previous_uuid = None
    row.device_sequence = None
    await db_session.commit()
    return row


async def test_a_payload_only_row_is_given_a_document_and_a_64_hex_uuid(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The whole point: no document, no uuid - so the drain builds the document first.

    Asserts the two columns that were empty and the arithmetic that ties them: the stored uuid must
    be the hash of the stored document, which is the check the drain itself runs before sending and
    which could never run on a row that had no document.
    """
    row = await _payload_only_row(db_session, actor, branch)
    assert row.eta_uuid is None and row.document_json is None

    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    await db_session.refresh(row)

    assert row.document_json is not None, "the row was signed without a document"
    assert row.eta_uuid is not None, row.last_error
    assert len(row.eta_uuid) == 64, row.eta_uuid
    assert all(char in "0123456789abcdef" for char in row.eta_uuid), row.eta_uuid
    stored = eta_canonical.load_json(row.document_json)
    assert eta_canonical.receipt_uuid(stored) == row.eta_uuid
    # And the document CARRIES that uuid: the authority echoes the header it was given, so a
    # document stored with an empty header.uuid is a document the simulator answers with an
    # invented uuid5 for, and the drain refuses the answer as a different uuid than the one it
    # issued. Asserting the columns alone would miss that, because the columns are already right.
    assert stored["header"]["uuid"] == row.eta_uuid
    assert row.status == "accepted", row.last_error


def test_the_uuid_shape_guard_accepts_only_what_the_product_computes() -> None:
    """The guard that keeps a permissive double from writing an unverifiable reference.

    Tested directly because the path it protects is now unreachable from the drain - a row that
    reaches the send has a document and therefore a uuid the product computed - and a guard whose
    only test is an unreachable path is a guard nobody would notice deleting. Both directions are
    asserted: what ETA accepts, and the two shapes a double actually produced (a uuid5, and a
    SHA-1 hex digest, which is the right length and the wrong algorithm's answer only by luck of
    format - it is here so a future "any hex" shortcut fails).
    """
    good = "4b80bb0b88d9f3b98f89237384bcaa4581847a99af067c2a019132d14c5240c8"
    assert ereceipt_service._is_receipt_uuid(good)

    assert not ereceipt_service._is_receipt_uuid(str(uuid.uuid4()))
    assert not ereceipt_service._is_receipt_uuid(str(uuid.uuid5(uuid.NAMESPACE_URL, "eta:1")))
    assert not ereceipt_service._is_receipt_uuid(good.upper())
    assert not ereceipt_service._is_receipt_uuid(good[:-1])
    assert not ereceipt_service._is_receipt_uuid(None)
    assert not ereceipt_service._is_receipt_uuid("")


async def test_the_qr_preference_does_not_stop_a_document_being_issued(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A print preference is not a compliance gate.

    With the QR switched off the document used to be refused at issue, so nothing was ever filed
    and the paper said "not sent" for a reason that had nothing to do with the authority. The QR is
    rendered from the accepted document at print time, so the document cannot depend on it.
    """
    settings = await config_service.get_settings(db_session, branch.id)
    assert settings is not None
    settings.show_qr_code = False
    await db_session.commit()

    med_id, barcode = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, barcode)
    row = await _queue_row(db_session, invoice.id)

    assert row.status == "pending", row.last_error
    assert row.document_json is not None, "no document was built for a branch with the QR off"
    assert row.eta_uuid is not None and len(row.eta_uuid) == 64, row.eta_uuid

    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    await db_session.refresh(row)
    assert row.status == "accepted", row.last_error
