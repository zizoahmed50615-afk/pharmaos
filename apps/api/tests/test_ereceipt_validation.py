"""Accepted is not valid: the verdict comes from the authority, and a held return waits for it.

A submission answers 202 - accepted for processing - and validation continues afterwards. Until
this existed, `accepted` was treated as the good terminal state, so a receipt could be printed as
compliant and be marked Invalid an hour later with nothing in the system ever finding out. The
tests below are the three things that must hold:

  * `validated_at` is only ever set from a Get Receipt Details answer;
  * an Invalid verdict is kept with its reasons rather than collapsing into a status word;
  * a return held at issuance is promoted by a real validation, and the chain stays contiguous
    across it - the return names the receipt it follows, at the next position on the device.
"""

from __future__ import annotations

import pathlib
import sys
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, EReceiptQueue, User
from pharmaos_api.services import return_service
from pharmaos_api.services.compliance import ereceipt_service, eta_adapter, eta_canonical

# The actor/branch fixtures live beside the M10 tests that first needed them; importing them keeps
# one definition of "a cashier in a branch" rather than a second copy here.
# pytest inserts this directory on sys.path for the tests it imports, but not early enough for a
# module-level import, so the fixtures are reached the way the sibling tests do it.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_ereceipt_m10 import actor, branch, eta_device  # noqa: E402,F401  (pytest fixtures)


async def _receipt_row(session: AsyncSession, invoice_id: uuid.UUID) -> EReceiptQueue:
    row = (
        await session.execute(
            select(EReceiptQueue).where(
                EReceiptQueue.invoice_id == invoice_id,
                EReceiptQueue.document_type == "receipt",
                EReceiptQueue.reference_old_uuid.is_(None),
            )
        )
    ).scalar_one()
    return row


async def test_acceptance_alone_never_sets_validated_at(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The drain submits and records acceptance. It does not get to decide validity."""
    from test_ereceipt_m10 import _make_med, _receive, _sell

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")

    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    row = await _receipt_row(db_session, invoice.id)
    await db_session.refresh(row)
    assert row.status == "accepted"
    assert row.validated_at is None, "acceptance is not validity"


async def test_a_valid_verdict_validates_the_receipt(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    from test_ereceipt_m10 import _make_med, _receive, _sell

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)

    counts = await ereceipt_service.poll_validation(db_session, branch_id=branch.id, actor=actor)
    assert counts["validated"] == 1
    row = await _receipt_row(db_session, invoice.id)
    await db_session.refresh(row)
    assert row.status == "validated" and row.validated_at is not None
    state = await ereceipt_service.receipt_state(db_session, invoice.id)
    assert state is not None and state["validated"] is True


async def test_an_invalid_verdict_keeps_the_reasons(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10), branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    from test_ereceipt_m10 import _make_med, _receive, _sell

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)

    class _Invalid:
        is_simulator = False

        def fetch_receipt(self, *, eta_uuid: str) -> eta_adapter.EtaReceiptVerdict:
            return eta_adapter.EtaReceiptVerdict(
                status="Invalid", reasons=("line 1: itemCode is not registered",)
            )

    monkeypatch.setattr(eta_adapter, "get_adapter", lambda: _Invalid())
    counts = await ereceipt_service.poll_validation(db_session, branch_id=branch.id, actor=actor)
    assert counts["invalid"] == 1

    row = await _receipt_row(db_session, invoice.id)
    await db_session.refresh(row)
    assert row.status == "invalid"
    assert row.validated_at is None
    assert "itemCode is not registered" in str(row.invalid_reasons)
    assert "itemCode is not registered" in (row.last_error or "")
    state = await ereceipt_service.receipt_state(db_session, invoice.id)
    assert state is not None and state["validated"] is False


async def test_a_held_return_is_promoted_by_a_real_validation_and_the_chain_stays_contiguous(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The whole point, end to end: sale, acceptance, a return taken while it is unjudged, the
    authority's verdict arriving, the return promoted, and the chain still a chain."""
    from test_ereceipt_m10 import _first_item, _make_med, _receive, _sell

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="3")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    receipt = await _receipt_row(db_session, invoice.id)
    await db_session.refresh(receipt)
    assert receipt.status == "accepted"

    # The customer comes back before the authority has judged the sale.
    item = await _first_item(db_session, invoice.id)
    note = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id,
                quantity=Decimal("1"),
                condition="sound",
            )
        ],
    )
    note_row = (
        await db_session.execute(select(EReceiptQueue).where(EReceiptQueue.return_id == note.id))
    ).scalar_one()
    assert note_row.status == "held"
    assert note_row.original_eta_uuid is None
    assert note_row.device_sequence == receipt.device_sequence + 1
    assert note_row.previous_uuid == receipt.eta_uuid

    # The authority judges the sale receipt.
    await ereceipt_service.poll_validation(db_session, branch_id=branch.id, actor=actor)
    await db_session.refresh(receipt)
    assert receipt.status == "validated"

    # The held note now submits, carrying the reference and its own uuid.
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    await db_session.refresh(note_row)
    assert note_row.status == "accepted"
    assert note_row.original_eta_uuid == receipt.eta_uuid
    assert note_row.eta_uuid and note_row.eta_uuid != receipt.eta_uuid

    # Contiguous: the note sits at the receipt's next position and names it as its predecessor.
    assert note_row.device_sequence == receipt.device_sequence + 1
    assert note_row.previous_uuid == receipt.eta_uuid
    await ereceipt_service.assert_chain_link(db_session, note_row)


async def test_an_invalid_receipt_is_reissued_with_a_new_uuid_and_the_old_one_named(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10), branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The repair: a new document, a new chain position, the rejected uuid named, and the chain
    still contiguous afterwards. The old row keeps its evidence."""
    from test_ereceipt_m10 import _make_med, _receive, _sell

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    original = await _receipt_row(db_session, invoice.id)
    await db_session.refresh(original)
    original_uuid = original.eta_uuid

    class _Invalid:
        is_simulator = False

        def fetch_receipt(self, *, eta_uuid: str) -> eta_adapter.EtaReceiptVerdict:
            return eta_adapter.EtaReceiptVerdict(status="Invalid", reasons=("bad item code",))

    monkeypatch.setattr(eta_adapter, "get_adapter", lambda: _Invalid())
    await ereceipt_service.poll_validation(db_session, branch_id=branch.id, actor=actor)
    await db_session.refresh(original)
    assert original.status == "invalid"

    reissued = await ereceipt_service.reissue(db_session, row=original, actor=actor)
    assert reissued.eta_uuid and reissued.eta_uuid != original_uuid
    assert reissued.reference_old_uuid == original_uuid
    assert reissued.device_sequence == original.device_sequence + 1
    assert reissued.previous_uuid == original_uuid
    document = eta_canonical.load_json(reissued.document_json)
    assert document["header"]["referenceOldUUID"] == original_uuid
    await ereceipt_service.assert_chain_link(db_session, reissued)

    # The rejected document is untouched: it is the evidence of what the authority refused.
    await db_session.refresh(original)
    assert original.status == "invalid" and original.eta_uuid == original_uuid


async def test_only_an_invalid_receipt_is_reissued(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    from test_ereceipt_m10 import _make_med, _receive, _sell

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="1")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    row = await _receipt_row(db_session, invoice.id)
    await db_session.refresh(row)
    assert row.status == "accepted"
    with pytest.raises(eta_adapter.EtaAdapterError) as excinfo:
        await ereceipt_service.reissue(db_session, row=row, actor=actor)
    assert "only an Invalid receipt is re-issued" in str(excinfo.value)


async def test_an_unreachable_authority_leaves_the_receipt_accepted_with_the_reason(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10), branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """No credentials means no verdict. The row must not be marked valid, and one row the
    authority cannot be asked about must not stop the pass for the others."""
    from test_ereceipt_m10 import _make_med, _receive, _sell

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="1")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)

    class _Unreachable:
        is_simulator = False

        def fetch_receipt(self, *, eta_uuid: str) -> eta_adapter.EtaReceiptVerdict:
            raise eta_adapter.EtaAdapterError("ETA credentials are not configured — pending.")

    monkeypatch.setattr(eta_adapter, "get_adapter", lambda: _Unreachable())
    counts = await ereceipt_service.poll_validation(db_session, branch_id=branch.id, actor=actor)
    assert counts["unavailable"] >= 1
    assert counts["validated"] == 0

    row = await _receipt_row(db_session, invoice.id)
    await db_session.refresh(row)
    assert row.status == "accepted" and row.validated_at is None
    assert "could not ask the authority" in (row.last_error or "")
    # AND IT IS A CODE, so the Arabic screen renders its own sentence instead of this one.
    assert row.last_error_code == "verdict_unavailable"
    assert row.last_error_params == {"detail": "ETA credentials are not configured — pending."}
