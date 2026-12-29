"""P2-M10 — ETA e-receipt outbox (adapter + local simulator).

A completed sale in an ETA-e-receipt branch enqueues a 'pending' e-receipt
inside the sale transaction (never blocks on network). The drain worker builds,
signs, and submits it via the local simulator, recording the UUID + QR and
auditing ereceipt.submitted. An offline backlog drains fully with no loss.
No real ETA acceptance is claimed — the adapter is the simulator (pending creds).
"""

import asyncio
import datetime as dt
import json
import os
import re
import secrets
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import zxingcpp  # noqa: F401 - fail collection loudly if the test decoder is missing
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import (
    Branch,
    EReceiptQueue,
    Invoice,
    InvoiceItem,
    Medication,
    MedicationBarcode,
    MedicationPackaging,
    Role,
    Settings,
    User,
)
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import inventory_service, return_service, sales_service
from pharmaos_api.services.compliance import ereceipt_service, eta_adapter
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today
from tests.receipt_png import decode_receipt_png, receipt_png


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so a 403 only ever proved
    that a user with no branch is refused. Each test states the memberships it needs, so the
    permission verdicts and the isolation assertions mean what they say.
    """


_ETA_QR_RE = re.compile(
    r"http://invoicing\.eta\.gov\.eg/receipts/search/"
    r"(?P<uuid>[0-9a-fA-F]{64})/share/\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z"
    r"#Total:(?P<total>\d+(?:\.\d+)?),IssuerRIN:\d{9}"
)


@pytest.fixture
async def actor(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture
def eta_device(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provision the DEVICE half of ETA enrollment the way the product does.

    The enrollment gate asks two questions: does the device hold its credentials, and has the
    branch filled in its seller block? The branch fixture answers the second; this answers the
    first, so the gate runs for real instead of being switched off.

    The two secrets are GENERATED here and written through `keystore.set_secret`, which is the
    same call `eta-provision` makes. There is deliberately no literal secret in this file: a test
    is the first place someone copies a value from, and a real-looking fake is how a fake becomes a
    habit. Nothing asserts the value either - the assertions are on what the gate does with it.

    The transport is the local simulator, because these tests are about the outbox and not about
    the wire; the real adapter would try to reach ETA from a test run. That substitution is named
    here and is the ONLY thing stubbed: the gate itself is not.
    """
    from pharmaos_api.config import get_settings
    from pharmaos_api.security import keystore
    from pharmaos_api.services.compliance import eta_adapter

    written: list[str] = []
    for entry in ("ETA_CLIENT_SECRET", "ETA_PRESHARED_KEY"):
        keystore.set_secret(entry, secrets.token_urlsafe(24))
        written.append(entry)

    # The non-secret half lives in Settings (device .env in production). Patched on the live
    # settings object so the gate reads it without a cache clear, and restored by monkeypatch.
    settings = get_settings()
    for name, value in {
        "eta_identity_url": "https://id.preprod.eta.gov.eg",
        "eta_api_url": "https://api.preprod.invoicing.eta.gov.eg",
        "eta_portal_url": "https://preprod.invoicing.eta.gov.eg",
        "eta_client_id": "test-client-id",
        "eta_pos_serial": "POS-TEST-1",
        "eta_pos_os_version": "Windows 11",
        "eta_pos_model_framework": "1",
    }.items():
        monkeypatch.setattr(settings, name, value, raising=False)

    monkeypatch.setattr(eta_adapter, "get_adapter", lambda: eta_adapter.LocalSimulatorEtaAdapter())
    try:
        yield
    finally:
        for entry in written:
            keystore.delete_secret(entry)


@pytest.fixture(autouse=True)
async def _drawer(db_session: AsyncSession, actor, branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, actor, branch.id)


@pytest.fixture
async def branch(db_session: AsyncSession, eta_device: None) -> AsyncIterator[Branch]:
    """A branch provisioned the way a real pharmacy's is, so the enrollment gate can pass.

    This used to switch the readiness guard off with a monkeypatch and leave the ETA seller block
    empty, which described a state the product no longer allows: the guard now checks the branch's
    own data (a nine-digit tax registration number, QR enabled, and the seller block ETA's receipt
    schema requires). So the fixture fills that data in instead of disabling the check - a fixture
    that switches a gate off stops testing the gate, and this one hid the very field the gate was
    added to catch.
    """
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.flush()
    db_session.add(
        Settings(
            branch_id=b.id,
            pharmacy_name="صيدلية الاختبار",
            tax_registration_no="123456789",  # nine digits, as ETA issues it
            eta_enrolled=True,
            show_qr_code=True,
            # The seller block: the pharmacy's own registration data, one column per ETA field.
            eta_branch_code="0",
            eta_activity_code="4772",
            eta_address_country="EG",
            eta_address_governate="الشرقية",
            eta_address_region_city="الزقازيق",
            eta_address_street="شارع الجيش",
            eta_address_building_number="12",
        )
    )
    await db_session.commit()
    yield b
    # Leave the database as it was found: this branch is ENROLLED, and an enrolled branch is
    # revalidated by every later country-profile change. A test that ends with its QR off or its
    # seller block empty therefore turned test_config's revalidation red from another file, with
    # E-VAL-005 instead of the E-VAL-003 it asserts - the same cross-file pollution that made three
    # of these files pass alone and fail together. The chain rows stay: they are what other tests
    # assert about a receipt's history, and enrollment is what the readiness checks read.
    settings_row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == b.id))
    ).scalar_one_or_none()
    if settings_row is not None:
        settings_row.eta_enrolled = False
        await db_session.commit()


async def _make_med(
    db_session: AsyncSession, *, price: str = "50.00", is_medicine: bool = False
) -> tuple[str, str]:
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('علبة') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(
        trade_name=f"E {uuid.uuid4().hex[:6]}",
        trade_name_ar="صنف",
        is_medicine=is_medicine,
    )
    db_session.add(med)
    await db_session.flush()
    box = MedicationPackaging(
        medication_id=med.id,
        level=1,
        unit_id=unit_id,
        name_ar="علبة",
        selling_price=Decimal(price),
        is_default_sale=True,
    )
    db_session.add(box)
    await db_session.flush()
    bc = f"626{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=box.id, barcode=bc))
    await db_session.commit()
    return str(med.id), bc


async def _receive(db_session, actor, branch, med_id, *, qty="100"):  # type: ignore[no-untyped-def]
    await inventory_service.receive_stock(
        db_session,
        actor=actor,
        branch_id=branch.id,
        medication_id=uuid.UUID(med_id),
        batch_number=f"B-{uuid.uuid4().hex[:6]}",
        expiry_date=pharmacy_today() + dt.timedelta(days=365),
        quantity=Decimal(qty),
        purchase_price=Decimal("1.00"),
    )


async def _sell(db_session, actor, branch, bc, qty="1"):  # type: ignore[no-untyped-def]
    """Ring a sale the way the till does: inside an open drawer.

    Since 12d6a0d a sale requires an open cash session (E-CSH-005), and this helper is where every
    sale in this file - and in the two files that import it - is rung. Opening the session here is
    one change instead of a fixture in each file, and it is the same step the cashier takes.

    It opens one only when the cashier has none open, so a test that already opened its own drawer
    (or that rings two sales) keeps the session it made instead of failing on a second open.
    """
    from pharmaos_api.services import cashier_service
    from tests.drawer_support import open_drawer

    if (
        await cashier_service.get_open_session(db_session, branch_id=branch.id, cashier_id=actor.id)
        is None
    ):
        await open_drawer(db_session, actor, branch.id)
    return await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[SaleLine(quantity=Decimal(qty), barcode=bc)],
        cashier=actor,
    )


async def _queue_row(db_session: AsyncSession, invoice_id: uuid.UUID) -> EReceiptQueue | None:
    return (
        await db_session.execute(
            select(EReceiptQueue).where(EReceiptQueue.invoice_id == invoice_id)
        )
    ).scalar_one_or_none()


async def _receipt_row(db_session: AsyncSession, invoice_id: uuid.UUID) -> EReceiptQueue | None:
    """The sale's own receipt row: a credit note repeats the invoice id, so _queue_row is not it."""
    return (
        await db_session.execute(
            select(EReceiptQueue).where(
                EReceiptQueue.invoice_id == invoice_id,
                EReceiptQueue.document_type == "receipt",
            )
        )
    ).scalar_one_or_none()


async def test_sale_enqueues_pending_ereceipt(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, bc = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc)

    row = await _queue_row(db_session, invoice.id)
    assert row is not None and row.status == "pending"
    # The uuid exists at issue, not at send: ETA requires header.uuid on the way in, and it is
    # a hash of the receipt with its own uuid emptied, so it cannot be computed after the chain
    # has moved on. Nothing has been submitted yet - the attempt counter is still zero.
    assert row.eta_uuid and len(row.eta_uuid) == 64
    assert row.submission_attempts == 0


async def _judge_valid_pre_client(db_session: AsyncSession, invoice_id: uuid.UUID) -> None:
    """STANDS IN FOR THE AUTHORITY, and predates the Get Receipt Details client.

    This writes `validated_at` directly, which nothing in the product may do - the only path that
    sets it is `ereceipt_service.poll_validation`, from a real answer. It exists because these
    tests are about the credit-note path rather than about validation, and it is named so that
    nobody copies it believing it is how a receipt becomes valid. The validation path itself is
    proved in tests/test_ereceipt_validation.py.
    """
    row = (
        await db_session.execute(
            select(EReceiptQueue).where(
                EReceiptQueue.invoice_id == invoice_id,
                EReceiptQueue.document_type == "receipt",
            )
        )
    ).scalar_one()
    row.validated_at = dt.datetime.now(dt.UTC)
    await db_session.commit()


async def test_synthetic_enrolled_receipt_renders_the_eta_payload_qr(
    db_session: AsyncSession, actor: User, branch: Branch, tmp_path: Path
) -> None:
    """ETA e-receipt row reaches a real QR decoder after preview rendering.

    The branch fixture provisions the enrollment for real (device credentials through the
    keystore, seller block through the settings row), so the readiness guard runs rather than
    being overridden. The decoder reads pixels back from the PNG rendered from the printer
    stream, not the in-memory QR string. What this test does NOT do is submit: the transport is
    the simulator, and nothing here is evidence that ETA accepted anything.
    """
    from pharmaos_api.printing.escpos import QR_PREFIX, render_receipt
    from pharmaos_api.services.receipt_service import load_invoice_receipt, to_receipt_data

    med_id, barcode = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, barcode)
    receipt = await load_invoice_receipt(db_session, invoice.id)
    expected_prefix = "http://invoicing.eta.gov.eg/receipts/search/"
    assert receipt.qr_content is not None
    assert receipt.qr_content.startswith(expected_prefix)
    assert f"#Total:{invoice.total},IssuerRIN:123456789" in receipt.qr_content
    assert receipt.eta_uuid and receipt.eta_uuid in receipt.qr_content

    rendered = render_receipt(to_receipt_data(receipt))
    # Stripped: an ASCII run is padded by the paper's inset cells (70c0cf7), so the line's text
    # carries leading cells that are not part of the value.
    printed = [line.text.strip() for line in rendered.lines]
    assert QR_PREFIX in rendered.payload
    assert receipt.qr_content.encode("utf-8") in rendered.payload
    assert receipt.eta_uuid[:32] in printed
    assert receipt.eta_uuid[32:] in printed

    image = tmp_path / "enrolled-receipt.png"
    receipt_png(rendered.payload, image)
    decoded = decode_receipt_png(image)
    assert len(decoded) == 1, f"expected one decodable QR, found {decoded!r}"
    match = _ETA_QR_RE.fullmatch(decoded[0])
    assert match is not None, f"decoded QR is not an ETA receipt payload: {decoded[0]!r}"
    row = await _receipt_row(db_session, invoice.id)
    assert row is not None and row.invoice_id == invoice.id
    assert match.group("uuid") == row.eta_uuid == receipt.eta_uuid
    assert Decimal(match.group("total")) == invoice.total


#: GS ( k — the QR command family. Every command in it is `1d 28 6b pL pH cn fn ...`, and a
#: symbol is a model command, a module-size command, an error-correction command, one stored
#: payload and one print. Reading these bytes is reading what the printer was told to draw.
_QR_COMMAND = b"\x1d\x28\x6b"
#: What a phone still resolves on 203dpi paper. Four dots is 0.5mm per module; below that the
#: mark is a grey smudge by the time a camera has enough pixels on it.
_MIN_MODULE_DOTS = 4
#: ISO/IEC 18004 puts four light modules on every side of the symbol.
_QUIET_ZONE_MODULES = 4


def _qr_command_bodies(payload: bytes) -> list[bytes]:
    """Every GS ( k body in a rendered stream, in the order the printer receives them.

    Raster bands are stepped over by their own header rather than scanned: a logo or a shaped
    Arabic line is arbitrary ink, and one of its bytes can be the QR command prefix.
    """
    from pharmaos_api.printing.raster import RASTER_IMAGE_PREFIX

    bodies: list[bytes] = []
    index = 0
    while index < len(payload):
        if payload.startswith(RASTER_IMAGE_PREFIX, index):
            header = index + len(RASTER_IMAGE_PREFIX)
            if header + 5 > len(payload):
                raise AssertionError("truncated ESC/POS raster header")
            width_bytes = payload[header + 1] | (payload[header + 2] << 8)
            height = payload[header + 3] | (payload[header + 4] << 8)
            index = header + 5 + width_bytes * height
            continue
        if payload.startswith(_QR_COMMAND, index):
            if index + 5 > len(payload):
                raise AssertionError("truncated ESC/POS QR command header")
            length = payload[index + 3] | (payload[index + 4] << 8)
            bodies.append(payload[index + 5 : index + 5 + length])
            index += 5 + length
            continue
        index += 1
    return bodies


async def test_the_enrolled_receipt_tells_the_printer_to_draw_a_qr_a_phone_can_read(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The QR command family itself: what the printer is told to draw, not what a decoder rebuilds.

    The decode test above proves the printed payload is an ETA payload a decoder reads back off
    rendered paper. It cannot fail for the shape of the symbol, because the harness builds that
    symbol itself from the stored payload: measured on this tree, a module size of one dot - a
    mark no phone resolves on 203dpi paper - still decodes. So the properties that decide whether
    a customer's phone sees anything at all are asserted here, on the bytes the printer is handed:
    model 2, error correction M, at least four dots per module, one stored payload, one printed
    symbol, and a symbol that fits the paper at the payload this invoice actually carries.
    """
    from pharmaos_api.printing.escpos import render_receipt
    from pharmaos_api.printing.raster import PAPER_DOTS
    from pharmaos_api.services.receipt_service import load_invoice_receipt, to_receipt_data

    med_id, barcode = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, barcode)
    receipt = await load_invoice_receipt(db_session, invoice.id)
    assert receipt.qr_content is not None
    rendered = render_receipt(to_receipt_data(receipt))

    bodies = _qr_command_bodies(rendered.payload)
    stores = [body for body in bodies if body[:3] == b"\x31\x50\x30"]
    prints = [body for body in bodies if body[:3] == b"\x31\x51\x30"]
    assert len(stores) == 1, f"expected one stored QR payload, found {len(stores)}"
    assert len(prints) == 1, f"expected one printed symbol, found {len(prints)}"
    assert stores[0][3:] == receipt.qr_content.encode("utf-8")

    models = [body[2:3] for body in bodies if body[:2] == b"\x31\x41"]
    assert models == [b"\x32"], f"expected QR model 2, the printer was told {models!r}"
    levels = [body[2:] for body in bodies if body[:2] == b"\x31\x45"]
    assert levels == [b"\x31"], f"expected error correction M, the printer was told {levels!r}"
    sizes = [body[2] for body in bodies if body[:2] == b"\x31\x43"]
    assert len(sizes) == 1, f"expected one module-size command, found {len(sizes)}"
    module_dots = sizes[0]
    assert module_dots >= _MIN_MODULE_DOTS, (
        f"{module_dots} dot(s) per module is {module_dots / 8:.2f}mm at 203dpi: a phone will not "
        "resolve that, however cleanly the payload decodes from an image a decoder built itself"
    )

    # The printer builds the smallest version that holds this payload at the level it was told
    # above, so the symbol's width follows from the payload and the module size.
    symbol = zxingcpp.create_barcode(
        receipt.qr_content, zxingcpp.BarcodeFormat.QRCode, ec_level="M"
    ).to_image(scale=1, add_quiet_zones=False)
    modules = symbol.shape[0]
    width = (modules + 2 * _QUIET_ZONE_MODULES) * module_dots
    assert width <= PAPER_DOTS, (
        f"the QR is {width} dots wide with its quiet zone ({modules} modules at {module_dots} "
        f"dots each), wider than the {PAPER_DOTS}-dot paper: the printer would clip the symbol"
    )


async def test_missing_eta_reference_receipt_png_decodes_no_qr(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    tmp_path: Path,
) -> None:
    med_id, barcode = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, barcode)

    row = await _receipt_row(db_session, invoice.id)
    assert row is not None and row.eta_uuid
    # Simulate the legacy/incomplete state: this enrolled invoice has no stored reference.
    row.eta_uuid = None
    await db_session.commit()

    from pharmaos_api.printing.escpos import QR_PREFIX, render_receipt
    from pharmaos_api.services.receipt_service import load_invoice_receipt, to_receipt_data

    receipt = await load_invoice_receipt(db_session, invoice.id)
    assert receipt.ereceipt_state == "no_reference"
    assert receipt.eta_uuid is None and receipt.qr_content is None
    rendered = render_receipt(to_receipt_data(receipt))
    assert QR_PREFIX not in rendered.payload

    image = tmp_path / "missing-reference-receipt.png"
    receipt_png(rendered.payload, image)
    decoded = decode_receipt_png(image)
    assert decoded == [], f"receipt without a reference unexpectedly decoded QR(s): {decoded!r}"


async def test_invoice_receipt_tax_rows_follow_actual_item_rates(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Only a real zero-rate item adds an exempt row to the loaded invoice receipt."""
    from pharmaos_api.printing.escpos import render_receipt
    from pharmaos_api.services.receipt_service import load_invoice_receipt, to_receipt_data

    taxable_id, taxable_barcode = await _make_med(db_session, price="114.00", is_medicine=False)
    exempt_id, exempt_barcode = await _make_med(db_session, price="50.00", is_medicine=True)
    await _receive(db_session, actor, branch, taxable_id)
    await _receive(db_session, actor, branch, exempt_id)

    taxable_invoice = await _sell(db_session, actor, branch, taxable_barcode)
    taxable_receipt = await load_invoice_receipt(db_session, taxable_invoice.id)
    taxable_text = [
        line.text
        for line in render_receipt(to_receipt_data(taxable_receipt)).lines
        if "معفى" in line.text or "ض.ق.م" in line.text
    ]
    assert taxable_receipt.tax_breakdown == [(Decimal("14.00"), Decimal("14.00"))]
    assert len(taxable_text) == 1, taxable_text
    assert "ض.ق.م 14%" in taxable_text[0] and "14.00" in taxable_text[0]

    mixed_invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(quantity=Decimal(1), barcode=exempt_barcode),
            SaleLine(quantity=Decimal(1), barcode=taxable_barcode),
        ],
        cashier=actor,
    )
    mixed_receipt = await load_invoice_receipt(db_session, mixed_invoice.id)
    mixed_text = [
        line.text
        for line in render_receipt(to_receipt_data(mixed_receipt)).lines
        if "معفى" in line.text or "ض.ق.م" in line.text
    ]
    assert mixed_receipt.tax_breakdown == [
        (Decimal("0.00"), Decimal("0.00")),
        (Decimal("14.00"), Decimal("14.00")),
    ]
    assert len(mixed_text) == 2, mixed_text
    assert any("معفى" in line and "0.00" in line for line in mixed_text)
    assert any("ض.ق.م 14%" in line and "14.00" in line for line in mixed_text)


async def test_drain_builds_signs_submits_and_accepts(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, bc = await _make_med(db_session, price="114.00")  # non-medicine -> 14% VAT
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc)

    result = await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    assert result["processed"] >= 1 and result["accepted"] >= 1, [
        row.last_error for row in (await db_session.execute(select(EReceiptQueue))).scalars()
    ]

    row = await _queue_row(db_session, invoice.id)
    assert row is not None
    assert row.status == "accepted"
    assert row.eta_uuid and row.qr_data and row.qr_data.endswith(row.eta_uuid)
    assert row.signed_payload and row.signed_payload.startswith("SIM-SEAL:")
    assert row.submission_attempts == 1
    # Payload carries the VAT snapshot from the invoice.
    assert row.payload is not None and row.payload["totals"]["tax"] == "14.00"

    audited = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM audit_logs WHERE action = 'ereceipt.submitted' "
                "AND entity_id = :i"
            ).bindparams(i=row.id)
        )
    ).scalar_one()
    assert audited == 1
    # No real ETA acceptance is claimed: the drain ran the simulator, and the signature above is
    # the simulator's own. The assertion used to be `adapter_is_simulated() is True`, which stopped
    # being true when the selection rule changed: a device with NO credentials no longer falls back
    # to a simulator that accepts everything - it gets an adapter that refuses - so the predicate
    # now answers a different question from the one this test is asking. Ask about the adapter that
    # actually ran instead.
    assert eta_adapter.get_adapter().is_simulator is True


async def test_offline_backlog_drains_fully(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """24h-offline acceptance criterion: the queue accumulates, then drains with
    no loss when connectivity returns."""
    med_id, bc = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    invoices = [await _sell(db_session, actor, branch, bc) for _ in range(3)]

    pending = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM ereceipt_queue WHERE branch_id = :b AND status = 'pending'"
            ).bindparams(b=branch.id)
        )
    ).scalar_one()
    assert pending == 3

    result = await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    assert result["processed"] == 3 and result["accepted"] == 3

    for inv in invoices:
        row = await _queue_row(db_session, inv.id)
        assert row is not None and row.status == "accepted"


async def test_no_enqueue_when_branch_not_on_eta(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A non-enrolled branch stays ordinary even under the Egypt ETA country profile."""
    from pharmaos_api.services import config_service

    settings = await config_service.get_settings(db_session, branch.id)
    assert settings is not None
    settings.eta_enrolled = False
    await db_session.commit()

    med_id, _bc = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, _bc)
    # This branch was enrolled by the synthetic fixture, but the false flag makes
    # this an ordinary sale; direct ETA/ZATCA enqueue attempts must also be no-ops.
    await ereceipt_service.enqueue_for_invoice(db_session, invoice=invoice, einvoice_system=None)
    await ereceipt_service.enqueue_for_invoice(db_session, invoice=invoice, einvoice_system="zatca")
    await db_session.flush()
    rows = (
        (
            await db_session.execute(
                select(EReceiptQueue).where(EReceiptQueue.invoice_id == invoice.id)
            )
        )
        .scalars()
        .all()
    )
    # No outbox rows: branch-level enrollment, not the country's ETA profile, controls issue.
    assert rows == []


@pytest.mark.parametrize(
    ("field", "value", "expected_state", "expected_note", "reason_names"),
    (
        # The reason the row carries is a sentence, not a column name: the note maps a STATE to a
        # dictionary sentence and never reads last_error (receipt_service._ereceipt_note), and the
        # only screen that shows last_error is system-health, which prints it as recorded. So the
        # assertion looks for the problem in the words the product writes, and the state code and
        # the Arabic note are asserted separately, above and below.
        ("tax_registration_no", None, "missing", "ERECEIPT_NOTE_MISSING", "tax registration"),
        ("show_qr_code", False, "qr_off", "ERECEIPT_NOTE_QR_OFF", None),
    ),
)
async def test_a_legacy_enrolled_row_with_a_broken_field_still_sells_and_says_why(
    db_session: AsyncSession,
    actor: User,
    branch: Branch,
    field: str,
    value: object,
    expected_state: str,
    expected_note: str,
    reason_names: str | None,
) -> None:
    """A corrupted/legacy enrolled row: the sale and the print stand, and the paper says why.

    THIS TEST WAS OVERRULED DELIBERATELY (patch 18). It used to be
    test_legacy_synthetic_enrollment_without_required_field_fails_at_sale_issue, and it asserted
    that a sale in a branch with no tax registration number, or with the QR switched off, fails
    with E-VAL-003 / E-VAL-004 before anything is printed. The receipt lane built that refusal on
    purpose and it was overruled on 2026-12-17: a tax-document problem never costs a sale and never
    costs a print. Refusing at the counter punishes the patient for the branch's own missing data,
    and it makes the product unusable during the first week of an install, which is when every
    pharmacy is in this state.

    The refusal is not lost, it moved. The paper prints with no QR and a sentence naming the
    problem and what to do, and where a document was meant to exist the row carries the reason:
    a missing RIN reaches the queue row as the seller block naming tax_registration_no (seller.rin).
    A QR switched off is a printing preference, not a document fault, so the document is still
    built and still submitted. That is asserted below, on purpose: a document that is fine,
    submitted, and simply not printed as a QR MUST NOT be quietly stopped from being issued -
    the reason is a printing preference, not a compliance failure, and a "fix" that stopped
    issuing would be worse than the refusal it replaced.
    """
    from pharmaos_api.services import config_service, receipt_service

    settings = await config_service.get_settings(db_session, branch.id)
    assert settings is not None
    setattr(settings, field, value)
    await db_session.commit()

    med_id, barcode = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, barcode)

    printed = await receipt_service.load_invoice_receipt(db_session, invoice.id)
    assert printed.lines, "the receipt printed with no lines - the print did not happen"
    assert printed.qr_content is None
    assert printed.ereceipt_state == expected_state
    assert receipt_service._ereceipt_note(printed.ereceipt_state) == getattr(
        receipt_service, expected_note
    )

    row = await _receipt_row(db_session, invoice.id)
    assert row is not None
    if reason_names is not None:
        assert row.status == "failed", row.last_error
        assert row.last_error and reason_names in row.last_error
        assert printed.eta_uuid is None
    else:
        # The document itself is unaffected by a printing preference: it exists, with a uuid.
        assert row.status == "pending", row.last_error
        assert row.eta_uuid is not None
        assert printed.eta_uuid == row.eta_uuid


# ------------------------------ API layer ------------------------------


async def _seed_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    """A user with `role_code` and, when given, a REAL membership of `branch_id`."""
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name=f"م {role_code}",
            password_hash=hash_password("T3st@user!"),
            role_id=role.id,
        )
    )
    if branch_id is not None:
        await db_session.flush()
        await db_session.execute(
            text(
                "INSERT INTO user_branches (user_id, branch_id) "
                "SELECT id, :b FROM users WHERE username = :u "
                "ON CONFLICT (user_id, branch_id) DO NOTHING"
            ),
            {"b": branch_id, "u": username},
        )
    await db_session.commit()
    return username


async def _login(client: httpx.AsyncClient, username: str) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


async def test_a_receipt_marked_invalid_is_reissued_from_the_api_and_the_old_row_stays(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The screen states the problem; this is the action that fixes it.

    A re-issue is NOT an edit: it adds a second document that names the first, and the row the
    authority rejected stays exactly as it is because it is the evidence of what was rejected.
    So the test asserts both halves - the new row carries referenceOldUUID and a new chain
    position, and the old row is untouched - and the response says so in words a screen can show.
    """
    med_id, bc = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc)
    old = await _queue_row(db_session, invoice.id)
    old.status = "invalid"
    old.invalid_reasons = {"reasons": ["the buyer's name does not match the registration"]}
    await db_session.commit()
    old_uuid, old_id = old.eta_uuid, old.id

    csrf = await _login(client, await _seed_user(db_session, "branch_manager", branch.id))
    ok = await client.post(
        f"/api/v1/compliance/ereceipts/{old_id}/reissue",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "the buyer's name was wrong"},
    )
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert data["replaces_uuid"] == old_uuid
    assert data["old_row_kept"] is True
    assert data["status"] == "pending" and data["id"] != str(old_id)

    await db_session.refresh(old)
    assert old.status == "invalid" and old.eta_uuid == old_uuid, "the evidence was overwritten"
    reissued = (
        await db_session.execute(
            select(EReceiptQueue).where(EReceiptQueue.id == uuid.UUID(data["id"]))
        )
    ).scalar_one()
    assert reissued.reference_old_uuid == old_uuid
    assert reissued.device_sequence == (old.device_sequence or 0) + 1, "the chain must move on"
    # The reason is in the audit row, in the person's own words.
    audit = (
        await db_session.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE entity_id = :e "
                "ORDER BY created_at DESC LIMIT 1"
            ).bindparams(e=reissued.id)
        )
    ).scalar_one()
    assert audit["reason"] == "the buyer's name was wrong", audit

    # The password is the point: a re-issue adds a permanent document naming an earlier one.
    wrong = await client.post(
        f"/api/v1/compliance/ereceipts/{old_id}/reissue",
        headers={"X-CSRF-Token": csrf},
        json={"password": "not-my-password", "reason": "trying again"},
    )
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "E-ETA-004"

    # A wrong password is counted, and a handful of them closes the door for a while. The
    # point is that the endpoint verifies a password: an endpoint that can be hammered is a
    # credential surface whatever it is for.
    for _ in range(4):
        await client.post(
            f"/api/v1/compliance/ereceipts/{old_id}/reissue",
            headers={"X-CSRF-Token": csrf},
            json={"password": "still-not-it", "reason": "guessing"},
        )
    throttled = await client.post(
        f"/api/v1/compliance/ereceipts/{old_id}/reissue",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "the right password, too late"},
    )
    assert throttled.status_code == 429, throttled.text
    assert throttled.json()["error"]["code"] == "E-ETA-005"
    # A correct password clears the window: the person proved who they are.
    from pharmaos_api.security import password_attempts

    password_attempts.reset()

    # Only Invalid is re-issued; a rejected receipt is repaired by correcting its payload.
    second_invoice = await _sell(db_session, actor, branch, bc)
    rejected = await _queue_row(db_session, second_invoice.id)
    rejected.status = "rejected"
    await db_session.commit()
    conflict = await client.post(
        f"/api/v1/compliance/ereceipts/{rejected.id}/reissue",
        headers={"X-CSRF-Token": csrf},
        json={"password": "T3st@user!", "reason": "a rejection is a different repair"},
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "E-ETA-003"

    # And the permission is the compliance one, not "any logged-in user".
    cashier_csrf = await _login(client, await _seed_user(db_session, "cashier", branch.id))
    denied = await client.post(
        f"/api/v1/compliance/ereceipts/{old_id}/reissue",
        headers={"X-CSRF-Token": cashier_csrf},
        json={"password": "T3st@user!", "reason": "no permission to do this"},
    )
    assert denied.status_code == 403


async def test_ereceipt_api_permissions_and_csrf(
    client: httpx.AsyncClient, db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, bc = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    await _sell(db_session, actor, branch, bc)

    # cashier lacks compliance.ereceipt.
    await _login(client, await _seed_user(db_session, "cashier", branch.id))
    denied = await client.get("/api/v1/compliance/ereceipts", params={"branch_id": str(branch.id)})
    assert denied.status_code == 403

    bm_csrf = await _login(client, await _seed_user(db_session, "branch_manager", branch.id))
    listed = await client.get("/api/v1/compliance/ereceipts", params={"branch_id": str(branch.id)})
    assert listed.status_code == 200 and len(listed.json()["data"]) >= 1

    # CSRF required on drain.
    no_csrf = await client.post(
        "/api/v1/compliance/ereceipts/drain", json={"branch_id": str(branch.id)}
    )
    assert no_csrf.status_code == 403 and no_csrf.json()["error"]["code"] == "E-AUTH-004"

    drained = await client.post(
        "/api/v1/compliance/ereceipts/drain",
        headers={"X-CSRF-Token": bm_csrf},
        json={"branch_id": str(branch.id)},
    )
    assert drained.status_code == 200 and drained.json()["data"]["accepted"] >= 1


# --- slice A: a return is its own document (credit note) ---------------------


async def _first_item(db_session: AsyncSession, invoice_id: uuid.UUID) -> InvoiceItem:
    return (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice_id)))
        .scalars()
        .first()
    )


async def test_return_enqueues_a_credit_note_row(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The return transaction enqueues a credit note, with no network call, and
    the sale's receipt row is left exactly as it was."""
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="3")
    receipt = await _queue_row(db_session, invoice.id)
    assert receipt is not None and receipt.document_type == "receipt"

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

    row = (
        await db_session.execute(select(EReceiptQueue).where(EReceiptQueue.return_id == note.id))
    ).scalar_one()
    assert row.document_type == "credit_note"
    assert row.payload_version == 2
    # The credit is against the SAME invoice; the row is keyed by the return.
    assert row.invoice_id == invoice.id
    # The original receipt has not been judged VALID yet - accepted is not valid - so the credit
    # note is HELD rather than built against a receipt that may still turn out invalid, and it
    # carries no reference to it. The refusal names the reason instead of leaving a blank.
    assert row.status == "held"
    assert row.original_eta_uuid is None
    assert "accepted is not valid" in (row.held_reason or "")

    await db_session.refresh(receipt)
    assert receipt.document_type == "receipt" and receipt.status == "pending"
    # get_for_invoice stays unambiguous now that a credit note shares invoice_id.
    sale_row = await ereceipt_service.get_for_invoice(db_session, invoice.id)
    assert sale_row is not None and sale_row["document_type"] == "receipt"


async def test_credit_note_drains_with_the_original_uuid_and_item_codes_pre_client_validation(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="3")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    receipt = await _queue_row(db_session, invoice.id)
    assert receipt is not None and receipt.status == "accepted"
    # Accepted is not valid: the authority judges the receipt afterwards, and only then may a
    # credit note carry its uuid.
    await _judge_valid_pre_client(db_session, invoice.id)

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
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)

    row = (
        await db_session.execute(select(EReceiptQueue).where(EReceiptQueue.return_id == note.id))
    ).scalar_one()
    assert row.status == "accepted" and row.eta_uuid
    assert row.original_eta_uuid == receipt.eta_uuid
    assert row.payload is not None
    assert row.payload["schema_version"] == 2
    assert row.payload["document_type"] == "credit_note"
    assert row.payload["original"]["eta_uuid"] == receipt.eta_uuid
    line = row.payload["lines"][0]
    # The pack has a barcode, so the line names a real code and its type.
    assert line["item_code"] == bc
    assert line["code_type"] in ("GS1", "EAN13", "CODE128", "INTERNAL")
    assert line["unit"] == "علبة" and line["unit_level"] == 1


async def test_a_credit_note_keeps_the_name_the_sale_rang_up(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A rename after the sale does not rename the goods on the credit note.

    The note is built at PROMOTION - when the original receipt is judged valid - which can be
    days after the goods came back. Reading the catalogue at that moment named a product the
    customer never bought, on a note whose own original receipt names the old one; and because
    the note's eta_uuid is the hash of its canonical bytes, the same return built before and
    after a rename was two different documents.
    """
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    await _judge_valid_pre_client(db_session, invoice.id)

    item = await _first_item(db_session, invoice.id)
    sold_name = item.sold_name
    assert sold_name, "the sale froze the name it rang up under"

    # The catalogue is renamed after the sale and before the note exists.
    await db_session.execute(
        text("UPDATE medications SET trade_name_ar = :name WHERE id = :id"),
        {"name": "صنف بعد التغيير", "id": uuid.UUID(med_id)},
    )
    await db_session.commit()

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
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)

    row = (
        await db_session.execute(select(EReceiptQueue).where(EReceiptQueue.return_id == note.id))
    ).scalar_one()
    assert row.payload is not None and row.status == "accepted"
    line = row.payload["lines"][0]
    assert line["description"] == sold_name
    assert line["description"] != "صنف بعد التغيير"


async def test_a_reprint_carries_the_identity_the_sale_was_issued_under(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A reprint is the document that was handed over, not today's settings.

    The printed receipt read the branch's settings row at print time, so a pharmacy that renamed
    itself, moved, or corrected its tax number reprinted old sales under the new identity: the
    customer's copy and the till's copy of one sale said different things.
    """
    from pharmaos_api.services.receipt_service import load_invoice_receipt

    # The identity the branch has when the sale is made: a phone and an address on file, so the
    # snapshot has something to freeze. (An EMPTY value is not frozen - see receipt_service._issued:
    # a branch with no phone then still prints whatever it has now, because a blank line helps
    # nobody. This test is about a value that CHANGED.)
    settings_row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == branch.id))
    ).scalar_one()
    settings_row.phone = "01111111111"
    settings_row.address = "شارع الجيش"
    await db_session.commit()

    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="1")
    issued = await load_invoice_receipt(db_session, invoice.id)
    assert issued.pharmacy_name == "صيدلية الاختبار"
    assert issued.phone == "01111111111"

    # The branch changes its identity AFTER the sale.
    row = (
        await db_session.execute(select(Settings).where(Settings.branch_id == branch.id))
    ).scalar_one()
    row.pharmacy_name = "صيدلية بعد التغيير"
    row.phone = "01000000000"
    row.address = "شارع آخر"
    await db_session.commit()

    reprinted = await load_invoice_receipt(db_session, invoice.id)
    assert reprinted.pharmacy_name == issued.pharmacy_name
    assert reprinted.phone == issued.phone
    assert reprinted.address == issued.address


async def _set_tax_system(db_session: AsyncSession, value: str) -> None:
    """Move the branch's tax profile to another system, the way a re-enrolment would."""
    await db_session.execute(text("UPDATE tax_profiles SET einvoice_system = :v"), {"v": value})
    await db_session.commit()


async def test_a_profile_changed_after_the_sale_still_files_the_credit_note(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """THE SALE'S OWN RECORD DECIDES, NOT TODAY'S PROFILE (20261229000700).

    return_service used to resolve the branch profile at RETURN time and enqueue_for_return returned
    silently when it was not the e-receipt system: a profile changed in between left a returned sale
    valid at the authority with no credit note and nothing on the device saying why.
    """
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")
    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    await _judge_valid_pre_client(db_session, invoice.id)
    assert invoice.einvoice_system == "eta_ereceipt"

    # The branch leaves the e-receipt system AFTER the sale.
    await _set_tax_system(db_session, "other_system")
    try:
        item = await _first_item(db_session, invoice.id)
        note = await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice.id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item.id, quantity=Decimal("1"), condition="sound"
                )
            ],
        )
        row = (
            await db_session.execute(
                select(EReceiptQueue).where(EReceiptQueue.return_id == note.id)
            )
        ).scalar_one_or_none()
        assert row is not None, "the credit note was skipped because the profile moved"
        assert row.document_type == "credit_note"
    finally:
        await _set_tax_system(db_session, "eta_ereceipt")


async def _pre_column_invoice(
    db_session: AsyncSession, invoice: Invoice
) -> tuple[uuid.UUID, uuid.UUID]:
    """A sale that carries NO recorded tax system, written the way a pre-20261229000700 sale was.

    It cannot be manufactured by UPDATE: invoices are append-only ("correct invoices by a reversing
    entry, not by UPDATE"), which is a guard worth keeping rather than disabling for a test. So the
    row is INSERTED, copied from a real sale with `einvoice_system` left out, and one of its lines
    is copied with it so a return has something to return.
    """
    new_id = (
        await db_session.execute(
            text(
                "INSERT INTO invoices (branch_id, invoice_number, business_day, currency_code,"
                " subtotal, tax_amount, total, payment_method, cash_session_id, created_by)"
                " SELECT branch_id, :num, business_day, currency_code, subtotal, tax_amount, total,"
                " payment_method, cash_session_id, created_by FROM invoices WHERE id = :src"
                " RETURNING id"
            ).bindparams(num=f"PRE-{uuid.uuid4().hex[:8].upper()}", src=invoice.id)
        )
    ).scalar_one()
    new_item = (
        await db_session.execute(
            text(
                "INSERT INTO invoice_items (branch_id, invoice_id, medication_id, packaging_id,"
                " batch_id, unbatched_quantity, quantity, qty_smallest, unit_price, line_total,"
                " sold_name, line_no, unit_cost, tax_rate, tax_amount, created_by)"
                " SELECT branch_id, :new, medication_id, packaging_id, batch_id,"
                " unbatched_quantity,"
                " quantity, qty_smallest, unit_price, line_total, sold_name, line_no, unit_cost,"
                " tax_rate, tax_amount, created_by FROM invoice_items"
                " WHERE invoice_id = :src AND batch_id IS NOT NULL LIMIT 1"
                " RETURNING id"
            ).bindparams(new=new_id, src=invoice.id)
        )
    ).scalar_one()
    # AND ITS TENDER. The database refuses an invoice whose totals do not equal its payment rows
    # ("a sale must be paid exactly"), so a copied sale with no payment is not a state the product
    # could ever have been in either.
    await db_session.execute(
        text(
            "INSERT INTO payments (branch_id, invoice_id, amount, method, created_by)"
            " SELECT branch_id, :new, amount, method, created_by FROM payments"
            " WHERE invoice_id = :src"
        ).bindparams(new=new_id, src=invoice.id)
    )
    await db_session.commit()
    return new_id, new_item


async def test_an_unknown_tax_system_is_written_down_rather_than_skipped(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """NULL IS UNKNOWN, NOT "NOT ETA" - and unknown with no e-receipt branch gets a row.

    A sale written before 20261229000700 carries no value. If the branch is not on the e-receipt
    system now, nothing can be filed for that return - but the reason has to be findable, because
    "we cannot tell what this sale was" is exactly what an audit asks. Without this arm the code
    could treat unknown as "not ETA" and rebuild the same silence with a different cause.
    """
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")
    old_invoice, old_item = await _pre_column_invoice(db_session, invoice)
    await _set_tax_system(db_session, "other_system")
    try:
        note = await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=old_invoice,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=old_item, quantity=Decimal("1"), condition="sound"
                )
            ],
        )
        row = (
            await db_session.execute(
                select(EReceiptQueue).where(EReceiptQueue.return_id == note.id)
            )
        ).scalar_one_or_none()
        assert row is not None, "an unknown tax system was skipped in silence"
        assert row.status == "failed"
        assert row.last_error_code == "sale_tax_system_unknown"
        assert row.last_error_params.get("system") == "other_system"
    finally:
        await _set_tax_system(db_session, "eta_ereceipt")


async def test_each_partial_return_gets_its_own_credit_note(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="5")
    item = await _first_item(db_session, invoice.id)

    notes = []
    for _ in range(2):
        notes.append(
            await return_service.create_return(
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
        )

    rows = (
        (
            await db_session.execute(
                select(EReceiptQueue).where(
                    EReceiptQueue.invoice_id == invoice.id,
                    EReceiptQueue.document_type == "credit_note",
                )
            )
        )
        .scalars()
        .all()
    )
    assert {row.return_id for row in rows} == {note.id for note in notes}
    # ... and still exactly one receipt for the sale itself.
    receipts = (
        (
            await db_session.execute(
                select(EReceiptQueue).where(
                    EReceiptQueue.invoice_id == invoice.id,
                    EReceiptQueue.document_type == "receipt",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(receipts) == 1


async def test_a_broken_chain_link_is_refused_rather_than_sent(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """The authority's only check on previousUUID is a format rule, so ours has to be real.

    The second receipt on the device names a previousUUID that is not the first receipt's uuid -
    exactly what a bug in our own allocation would produce. The worker must refuse it, not send
    it and hope the chain is not examined.
    """
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    first = await _sell(db_session, actor, branch, bc, qty="1")
    second = await _sell(db_session, actor, branch, bc, qty="1")
    row = await _queue_row(db_session, second.id)
    first_row_seq = (await _receipt_row(db_session, first.id)).device_sequence
    assert first_row_seq is not None, "the first receipt must have taken a chain position"
    assert row is not None and row.device_sequence == first_row_seq + 1
    row.previous_uuid = "0" * 64
    await db_session.commit()

    await ereceipt_service.drain(db_session, branch_id=branch.id, actor=actor)
    await db_session.refresh(row)
    assert row.status == "failed"
    assert "previousUUID does not match the last document" in (row.last_error or "")
    # The first receipt is untouched by the second one's refusal.
    first_row = await _receipt_row(db_session, first.id)
    assert first_row is not None and first_row.status == "accepted"


async def test_a_held_return_keeps_its_chain_position(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """A return takes its slot when the goods come back, not when it finally submits."""
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="2")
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
    row = (
        await db_session.execute(select(EReceiptQueue).where(EReceiptQueue.return_id == note.id))
    ).scalar_one()
    assert row.status == "held"
    receipt = await _receipt_row(db_session, invoice.id)
    assert row.device_id and row.device_id == receipt.device_id
    assert receipt.device_sequence is not None, "the receipt must have taken a chain position"
    assert row.device_sequence == receipt.device_sequence + 1
    assert row.previous_uuid == receipt.eta_uuid


async def test_the_issued_uuid_is_the_hash_a_fresh_process_computes(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """Byte-for-byte across a process boundary, not just inside this interpreter.

    The uuid is a hash of the document with its own uuid emptied, so it has to survive being
    recomputed somewhere else: the worker is a different process from the sale, and the authority
    recomputes it too. This runs the stored document through a fresh interpreter and compares.
    """
    med_id, bc = await _make_med(db_session, price="114.00")
    await _receive(db_session, actor, branch, med_id)
    invoice = await _sell(db_session, actor, branch, bc, qty="3")
    row = await _queue_row(db_session, invoice.id)
    assert row is not None and row.document_json and row.eta_uuid

    script = (
        "import sys\n"
        "from pharmaos_api.services.compliance import eta_canonical\n"
        # BYTES, DECODED AS UTF-8. sys.stdin.read() decodes with the CHILD's locale codec - cp1252
        # on Windows - so the Arabic in the document arrived as replacement characters and
        # lone surrogates, and re-encoding it for the hash raised "surrogates not allowed"
        # (24 Dec 2026: UnicodeEncodeError at eta_canonical.py:128 in a fresh interpreter). The
        # parent already writes UTF-8; the child now reads UTF-8 instead of guessing.
        "doc = eta_canonical.load_json(sys.stdin.buffer.read().decode('utf-8'))\n"
        "doc['header']['uuid'] = ''\n"
        "print(eta_canonical.receipt_uuid(doc))\n"
    )
    proc = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", script],
        input=row.document_json,
        capture_output=True,
        # encoding, because text=True uses the host's locale codec in both directions and
        # cp1252 cannot encode the Arabic in a receipt document. The child is Python, which
        # reads and writes UTF-8 on stdin/stdout regardless of the console.
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONPATH": os.environ.get("PYTHONPATH", "src")},
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == row.eta_uuid


# --- the document must never cost a sale (regression, 2026-12-17) -----------
#
# A scanned barcode of the catalogue's default type (EAN13) made the document builder raise, and
# the raise escaped through enqueue_for_invoice into the sale transaction: the sale could not be
# completed. ETA's itemType is the coding SCHEMA ("must be GS1 or EGS for this version", and
# itemCode is mandatory), not the symbology the scanner read, so the line goes out as GS1 with the
# same digits. The first test here is the one that should have existed when the builder was written.


async def test_a_sale_with_an_ean13_barcode_completes_and_queues_a_receipt(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    med_id, bc = await _make_med(db_session)  # barcode_type stays at its EAN13 default
    await _receive(db_session, actor, branch, med_id)

    invoice = await _sell(db_session, actor, branch, bc)  # this raised before the fix

    row = await _receipt_row(db_session, invoice.id)
    assert row is not None
    assert row.status == "pending"
    assert row.eta_uuid and len(row.eta_uuid) == 64
    assert row.document_json is not None
    line = json.loads(row.document_json)["itemData"][0]
    assert line["itemType"] == "GS1"
    assert line["itemCode"] == bc


async def test_a_sale_completes_even_when_the_document_cannot_be_built(
    db_session: AsyncSession, actor: User, branch: Branch
) -> None:
    """THE PATHOLOGICAL CASE, and the reason the builder may not raise: an enrolled branch whose
    ETA registration data was never filled in.

    Only the seller block is missing - the tax registration number and the QR stay, so the sale is
    allowed to happen. That is the state a real pharmacy reaches between enrolling and completing
    its setup, and it is the one that must not cost a sale: the receipt prints, the queued document
    is marked failed with the reason, and it takes no chain position. The heal, once the block is
    filled in, is proved in test_eta_seller_block_heals.py.
    """
    med_id, bc = await _make_med(db_session)
    await _receive(db_session, actor, branch, med_id)
    await db_session.execute(
        text(
            "UPDATE settings SET eta_branch_code = NULL, eta_activity_code = NULL, "
            "eta_address_country = NULL, eta_address_governate = NULL, "
            "eta_address_region_city = NULL, eta_address_street = NULL, "
            "eta_address_building_number = NULL WHERE branch_id = :branch_id"
        ),
        {"branch_id": branch.id},
    )
    await db_session.commit()

    invoice = await _sell(db_session, actor, branch, bc)

    row = await _receipt_row(db_session, invoice.id)
    assert row is not None
    assert row.status == "failed"
    assert row.last_error and "branchCode" in row.last_error
    # No chain position was taken, so a row that could not be built cannot break the chain for
    # the receipts that come after it.
    assert row.device_sequence is None and row.eta_uuid is None
