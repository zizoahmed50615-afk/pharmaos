"""A receipt that failed for its seller block must heal once the seller block is filled in.

The pathological half of this pair already has a home: test_ereceipt_m10.py's
test_a_sale_completes_even_when_the_document_cannot_be_built makes a sale in a branch whose ETA
registration data was never filled in and asserts the row is failed, names branchCode, and takes no
chain position. This file proves the other half, which is the part that is easy to lose: the row is
not parked. Once the branch fills its data in, the next drain builds the document from the sale
that is already stored, takes a chain position at that moment, and submits.

That only works because the drain re-reads the seller block from settings instead of rebuilding
from the payload frozen at the sale: that payload carries the empty block, so rebuilding from it
would reproduce the very failure the fix is meant to clear.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import sys
import uuid
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    EReceiptQueue,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Settings,
    User,
)
from pharmaos_api.services import inventory_service, receipt_service, sales_service
from pharmaos_api.services.compliance import ereceipt_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today

SELLER_BLOCK = {
    "eta_branch_code": "0",
    "eta_activity_code": "4772",
    "eta_address_country": "EG",
    "eta_address_governate": "الشرقية",
    "eta_address_region_city": "الزقازيق",
    "eta_address_street": "شارع الجيش",
    "eta_address_building_number": "12",
}


# The actor/branch fixtures live beside the M10 tests that first needed them, and the branch
# fixture there provisions the device credentials and the seller block through the product's own
# paths. Sharing them keeps one definition of "a provisioned branch" rather than a second copy
# that can drift.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_ereceipt_m10 import actor, branch, eta_device  # noqa: E402,F401  (pytest fixtures)


async def _make_med(db_session: AsyncSession) -> tuple[str, str]:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"E {uuid.uuid4().hex[:6]}", trade_name_ar="صنف", is_medicine=False)
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal("50.00"),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    bc = f"626{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=bc))
    await db_session.commit()
    return str(med.id), bc


async def _sell(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    uuid.UUID
):  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10), branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    med_id, bc = await _make_med(db_session)
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal("10"),
        purchase_price=Decimal("1.00"),
    )
    # A sale belongs to an open drawer (12d6a0d): without one the sale is refused with E-CSH-005
    # and every test in this file fails for a reason that has nothing to do with the seller block.
    # Opened here, in the helper that rings the sale, because these tests reach the sale through
    # this function rather than through a fixture they could hang it on.
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal("1"), barcode=bc)],
        cashier=actor,
    )
    return invoice.id


async def _receipt_row(db_session: AsyncSession, invoice_id: uuid.UUID) -> EReceiptQueue:
    row = (
        await db_session.execute(
            select(EReceiptQueue).where(
                EReceiptQueue.invoice_id == invoice_id,
                EReceiptQueue.document_type == "receipt",
            )
        )
    ).scalar_one_or_none()
    assert row is not None
    return row


async def _chain_before(db_session: AsyncSession, row: EReceiptQueue) -> tuple[int, str]:
    """The chain position and uuid this device used immediately before `row`, or (0, "") for none.

    The chain is per INSTALLATION, not per test: `installation_device_id()` is this machine, so a
    database that has submitted any receipt at all already has positions in use. Asserting a
    literal 1 therefore only held on a virgin database - the second test in this file failed on the
    first, which had already taken position 1. What the tests are actually about is that a position
    is taken when the document exists and that it names the document before it, so that is what
    they assert: position n follows n-1, and previous_uuid is that document's uuid.
    """
    previous = (
        await db_session.execute(
            select(EReceiptQueue)
            .where(
                EReceiptQueue.device_id == row.device_id,
                EReceiptQueue.device_sequence.isnot(None),
                EReceiptQueue.device_sequence < row.device_sequence,
            )
            .order_by(EReceiptQueue.device_sequence.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if previous is None:
        return 0, ""
    return int(previous.device_sequence or 0), str(previous.eta_uuid or "")


async def _enrol_but_leave_the_seller_block_empty(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    None
):  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    """Enrolled and saleable, with the ETA registration data not filled in yet.

    The tax registration number and the QR stay valid on purpose: those are checked when the sale
    is made, and a missing one refuses the sale. The seller block is checked when the document is
    built, which is the case this file is about.
    """
    row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == branch.id))
    ).scalar_one_or_none()
    if row is None:
        row = Settings(branch_id=branch.id, pharmacy_name="صيدلية النور")
        db_session.add(row)
    row.pharmacy_name = "صيدلية النور"
    row.tax_registration_no = "674859545"
    row.eta_enrolled = True
    row.show_qr_code = True
    for field in SELLER_BLOCK:
        setattr(row, field, None)
    await db_session.commit()


async def _fill_the_seller_block(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    None
):  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == branch.id))
    ).scalar_one()
    for field, value in SELLER_BLOCK.items():
        setattr(row, field, value)
    await db_session.commit()


async def test_the_row_heals_once_the_seller_block_is_filled_in(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    await _enrol_but_leave_the_seller_block_empty(db_session, branch)
    invoice_id = await _sell(db_session, actor, branch)
    failed = await _receipt_row(db_session, invoice_id)
    assert failed.status == "failed", failed.last_error
    assert failed.eta_uuid is None and failed.device_sequence is None

    await _fill_the_seller_block(db_session, branch)
    result = await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    assert result["accepted"] >= 1, result

    healed = await _receipt_row(db_session, invoice_id)
    assert healed.status == "accepted"
    assert healed.last_error is None
    assert healed.eta_uuid and len(healed.eta_uuid) == 64
    # The position is taken when the document exists, and it follows the one before it.
    position, before_uuid = await _chain_before(db_session, healed)
    assert healed.device_sequence == position + 1
    assert healed.previous_uuid == before_uuid
    # The document that went out carries the block that was filled in, not the empty one frozen
    # at the sale. That is the whole point of re-reading it in the drain.
    document = json.loads(healed.document_json)
    assert document["seller"]["branchCode"] == "0"
    assert document["seller"]["activityCode"] == "4772"
    assert document["seller"]["branchAddress"]["buildingNumber"] == "12"


async def test_an_enrolled_branch_with_an_empty_seller_block_can_still_sell_and_print(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """THE RULE, whole: a tax-document problem never costs a sale and never costs a print.

    An enrolled branch whose seller block is not filled in yet is the normal state of the first
    week of an install, and it is the state this test puts the branch in on purpose. The sale must
    complete, the receipt must print, and the queued document must carry the reason the authority
    did not get it - by name, so it is a checklist item rather than a mystery.

    This test fails if the sale path or the print path starts refusing again. Blocking was
    considered and rejected: the patient at the counter is standing there without their medicine,
    and the receipt that reaches ETA a day late is a compliance problem the pharmacy can be told
    about. The information belongs on the compliance screen, not at the till.
    """
    await _enrol_but_leave_the_seller_block_empty(db_session, branch)

    invoice_id = await _sell(db_session, actor, branch)
    printed = await receipt_service.load_invoice_receipt(db_session, invoice_id)

    # The paper: a real receipt, no invented QR, and the sentence that says the electronic copy is
    # incomplete rather than a plausible-looking square that scans to nothing.
    assert printed.lines, "the receipt printed with no lines - the print did not actually happen"
    assert printed.qr_content is None
    assert printed.eta_uuid is None
    assert printed.ereceipt_state == receipt_service.ERECEIPT_STATE_NO_REFERENCE
    assert (
        receipt_service._ereceipt_note(printed.ereceipt_state)
        == receipt_service.ERECEIPT_NOTE_NO_REFERENCE
    )

    # The row: failed, with the field that has to be filled in named, and no chain position taken
    # so a document that could not be built cannot break the chain for the receipts after it.
    row = await _receipt_row(db_session, invoice_id)
    assert row.status == "failed", row.last_error
    assert row.last_error and "branchCode" in row.last_error
    assert row.eta_uuid is None
    assert row.device_sequence is None


def test_neither_the_sale_nor_the_print_consults_the_enrolment_gate() -> None:
    """The rule at the call sites, not just at one state of one branch.

    The test above proves the sale and the print stand when the seller block is empty. This one
    proves neither path reaches the enrolment gate at all, whatever the branch looks like - which
    is what stops the raise coming back for a different reason (half a credential, a missing
    device serial) and the empty-block test still passing.

    It reads the two functions as source rather than running them, so it needs no database and it
    fails at the first re-add instead of at the first pharmacy that cannot sell.
    """
    import ast
    import inspect
    import textwrap

    from pharmaos_api.services import receipt_service, sales_service

    for module, function in (
        (sales_service, "create_sale"),
        (receipt_service, "load_invoice_receipt"),
    ):
        tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(module, function))))
        calls = [
            ast.unparse(node.func)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and "require_eta_submission_available" in ast.unparse(node.func)
        ]
        assert not calls, (
            f"{module.__name__}.{function} consults the enrolment gate again ({calls[0]}). "
            "A tax-document problem must not cost a sale or a print: the reason belongs on the "
            "queue row, which enqueue_for_invoice writes, not in a refusal at the counter."
        )


async def test_a_row_the_gate_refused_before_its_payload_existed_still_heals(
    db_session: AsyncSession,
    actor: User,  # noqa: F811 - parameter shadows the pytest fixture actor (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from test_ereceipt_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Patch 21, the exact red: a row with no payload, no document, no device and no place.

    The enrollment gate runs at enqueue BEFORE the payload is built, so a branch whose seller block
    is empty gets a row that carries the reason and nothing else. The drain rebuilt the payload from
    the invoice and stopped there: no chain position was taken, so the guard refused the row with a
    sentence promising it would be retried, and every retry refused it again for the same reason. A
    pharmacy could fill its seller block in and the row would never leave.

    The row now takes its device and its place at the moment the drain can build the document, which
    is the same rule the other rebuild path already followed.
    """
    await _enrol_but_leave_the_seller_block_empty(db_session, branch)
    invoice_id = await _sell(db_session, actor, branch)

    failed = await _receipt_row(db_session, invoice_id)
    assert failed.status == "failed", failed.last_error
    assert failed.payload is None, "the gate refused before a payload existed"
    assert failed.device_id is None
    assert failed.device_sequence is None
    assert failed.last_error and "cannot issue" in failed.last_error

    await _fill_the_seller_block(db_session, branch)
    result = await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    assert result["accepted"] >= 1, result

    healed = await _receipt_row(db_session, invoice_id)
    assert healed.status == "accepted", healed.last_error
    assert healed.device_id == ereceipt_service.installation_device_id()
    position, before_uuid = await _chain_before(db_session, healed)
    assert healed.device_sequence == position + 1
    assert healed.previous_uuid == before_uuid
