"""Receipt printing (P1-M9): ESC/POS builder extensions (QR / signature /
header / drawer control), receipt composition from a real invoice (FEFO slice
re-aggregation + branch-settings merge), and the print endpoints — including a
true end-to-end run against a fake network printer (local TCP server)."""

import asyncio
import datetime as dt
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError
from pharmaos_api.models import (
    Branch,
    Medication,
    MedicationBarcode,
    MedicationBatch,
    MedicationPackaging,
    Role,
    Settings,
    User,
)
from pharmaos_api.printing.capabilities import TextMode
from pharmaos_api.printing.escpos import (
    DRAWER_PULSE,
    INIT,
    QR_PREFIX,
    RASTER_IMAGE_PREFIX,
    ReceiptData,
    ReceiptLine,
    build_receipt,
    pharmaos_logo_raster,
    qr_code,
    render_receipt,
)
from pharmaos_api.services import receipt_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from pharmaos_api.timeutil import pharmacy_today


@pytest.fixture(autouse=True)
async def _settings_are_device_state(db_session: AsyncSession):
    """Settings is device state on a shared database, and this module leaves none behind.

    `test_receipt_aggregates_fefo_slices_and_merges_settings` writes an incomplete settings row on
    purpose - address, phone, licence and tax number all None - to prove the receipt degrades
    instead of printing a blank header. It committed that row and never removed it, so every run
    left an unnamed branch behind on the shared database, visible to every read that is not scoped
    to one branch - the first-run readiness identity check asks "would every branch print its own
    name", and that row is a branch that never got one.

    The row is reset around each test here, the same fixture that
    tests/test_readiness_pharmacy_identity.py and tests/test_first_run_readiness.py use. Measured
    after this module ran: six settings rows on the shared database, one of them the deliberately
    unnamed branch, and an unscoped `first_run_readiness.build()` reporting `branches: 6,
    complete_branches: 5, missing_address: 1, missing_tax_number: 1`. After the reset: zero rows.
    It protects the readiness identity check wherever it is read, `test_receipt_defaults_without_
    settings_row` below (which asserts the no-row path and used to depend on running first), and
    every later file that counts branches or settings.
    """
    await db_session.execute(text("DELETE FROM settings"))
    await db_session.commit()
    yield
    await db_session.execute(text("DELETE FROM settings"))
    await db_session.commit()


# ------------------------------ builder units ------------------------------


def _minimal_receipt(**overrides: object) -> ReceiptData:
    base: dict[str, object] = {
        "pharmacy_name": "صيدلية الاختبار",
        "branch_name": "الفرع الرئيسي",
        "invoice_number": "INV-20260711-0042",
        "created_at_display": "2026-07-11 22:00",
        "lines": [
            ReceiptLine(
                line_no=1,
                name="بنادول ٥٠٠",
                quantity=Decimal(2),
                unit_name="شريط",
                line_total=Decimal("60.00"),
            )
        ],
        "subtotal": Decimal("60.00"),
        "discount": Decimal("0.00"),
        "total": Decimal("60.00"),
        "currency_symbol": "ج.م",
        "thank_you_message": "شكراً لزيارتكم",
    }
    base.update(overrides)
    return ReceiptData(**base)  # type: ignore[arg-type]


def test_qr_code_bytes_structure() -> None:
    payload = qr_code("PHARMAOS|INV-1|60.00")
    assert payload.startswith(QR_PREFIX)  # model command first
    assert b"PHARMAOS|INV-1|60.00" in payload  # data stored
    assert payload.endswith(QR_PREFIX + b"\x03\x00\x31\x51\x30")  # print symbol last


def test_pharmaos_logo_is_encoded_as_escpos_raster() -> None:
    logo = pharmaos_logo_raster()
    # GS v 0 + normal density + 18 bytes/row (144 dots) + 144 rows + bitmap bytes.
    assert logo.startswith(RASTER_IMAGE_PREFIX + b"\x00\x12\x00\x90\x00")
    assert len(logo) == len(RASTER_IMAGE_PREFIX) + 5 + 18 * 144
    assert any(logo[5:])


def test_receipt_starts_with_pharmaos_logo() -> None:
    payload = build_receipt(_minimal_receipt())
    logo_start = len(INIT) + len(b"\x1ba\x01")
    assert payload[logo_start : logo_start + len(RASTER_IMAGE_PREFIX)] == RASTER_IMAGE_PREFIX


def test_receipt_qr_only_when_content_present() -> None:
    without = build_receipt(_minimal_receipt())
    with_qr = build_receipt(_minimal_receipt(qr_content="PHARMAOS|INV-20260711-0042|60.00"))
    assert QR_PREFIX not in without
    assert QR_PREFIX in with_qr
    assert b"PHARMAOS|INV-20260711-0042|60.00" in with_qr


def test_receipt_signature_and_header_fields() -> None:
    # Arabic lines are drawn as raster images, so assert on the receipt's
    # content (render_receipt reports every line) rather than on raw bytes.
    rendered = render_receipt(
        _minimal_receipt(
            address="١٢ شارع الجمهورية",
            phone="0100000000",
            license_number="LIC-9",
            tax_registration_no="TAX-77",
            payment_method_display="نقدي",
            show_signature=True,
        )
    )
    printed = "\n".join(line.text for line in rendered.lines)
    for needle in (
        "١٢ شارع الجمهورية",
        "هاتف: 0100000000",
        "ترخيص: LIC-9",
        "رقم التسجيل الضريبي: TAX-77",
        "طريقة الدفع: نقدي",
        "توقيع الصيدلاني",
    ):
        assert needle in printed, needle
    # ...and none of it leaks out as raw UTF-8 that a printer would garble.
    for needle in ("١٢ شارع الجمهورية", "توقيع الصيدلاني"):
        assert needle.encode() not in rendered.payload, needle


def test_return_policy_is_not_printed_when_unset() -> None:
    rendered = render_receipt(_minimal_receipt())
    assert not any("الاسترجاع" in line.text for line in rendered.lines)


def test_receipt_drawer_pulse_is_conditional() -> None:
    cash = build_receipt(_minimal_receipt(), open_drawer=True)
    card = build_receipt(_minimal_receipt(), open_drawer=False)
    assert cash.startswith(INIT) and cash.endswith(DRAWER_PULSE)
    assert DRAWER_PULSE not in card


# ------------------------------ fixtures ------------------------------


@pytest.fixture
async def cashier(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


@pytest.fixture(autouse=True)
async def _open_drawer_for_sale(db_session: AsyncSession, cashier, branch) -> None:
    """A sale belongs to an open drawer (17 Dec): open one for every test here."""
    from tests.drawer_support import open_drawer

    await open_drawer(db_session, cashier, branch.id)


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """This file runs under the REAL branch rule for every test.

    Under the compatibility shim every new user holds every branch, so "this role may read
    this branch" and "every user may read every branch" are indistinguishable, and a 403
    would only prove that a user with no branch is refused. Each test states the
    memberships it needs, so the permission verdicts and the isolation assertions mean
    what they say.
    """


async def _make_med_with_stock(
    db_session: AsyncSession,
    branch_id: uuid.UUID,
    *,
    batches: list[tuple[int, int]],
    trade_name_ar: str = "دواء الطباعة",
) -> str:
    """Strip-barcode med (30.00/strip = 10 tablets); batches = [(tablets, days)]."""
    unit_id = (
        await db_session.execute(
            text(
                "INSERT INTO units (name_ar) VALUES ('شريط') "
                "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
            )
        )
    ).scalar_one()
    await db_session.commit()
    med = Medication(trade_name=f"PrnMed {uuid.uuid4().hex[:6]}", trade_name_ar=trade_name_ar)
    db_session.add(med)
    await db_session.flush()
    strip = MedicationPackaging(
        medication_id=med.id,
        level=2,
        unit_id=unit_id,
        name_ar="شريط",
        qty_in_parent=Decimal(10),
        selling_price=Decimal("30.00"),
        is_default_sale=True,
    )
    db_session.add(strip)
    await db_session.flush()
    barcode = f"622{uuid.uuid4().int % 10**10:010d}"
    db_session.add(MedicationBarcode(medication_id=med.id, packaging_id=strip.id, barcode=barcode))
    for tablets, days in batches:
        db_session.add(
            MedicationBatch(
                branch_id=branch_id,
                medication_id=med.id,
                batch_number=f"PRN-{uuid.uuid4().hex[:8]}",
                expiry_date=pharmacy_today() + dt.timedelta(days=days),
                quantity=Decimal(tablets),
                purchase_price=Decimal("2.00"),
            )
        )
    await db_session.commit()
    return barcode


def _full_settings(branch_id: uuid.UUID, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "branch_id": branch_id,
        "pharmacy_name": "صيدلية النور",
        "address": "١٢ شارع الجمهورية، أسيوط",
        "phone": "0101111111",
        "license_number": "LIC-2026-9",
        "tax_registration_no": "123456789",
        "thank_you_message": "نتمنى لكم دوام الصحة",
        "paper_size": "80mm",
        "show_qr_code": True,
        "show_pharmacist_signature": True,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


async def _sale(
    db_session: AsyncSession, branch_id: uuid.UUID, barcode: str, cashier: User, qty: int = 3
):
    return await sales_service.create_sale(
        db_session,
        branch_id=branch_id,
        lines=[SaleLine(quantity=Decimal(qty), barcode=barcode)],
        cashier=cashier,
    )


# ------------------------------ composition ------------------------------


def test_to_receipt_data_prints_missing_band_policy_and_rate_rows() -> None:
    policy = "يُسمح بالاسترجاع خلال سبعة أيام من تاريخ الشراء مع الفاتورة الأصلية"
    receipt = receipt_service.InvoiceReceipt(
        invoice_id=uuid.uuid4(),
        invoice_number="INV-20261217-0001",
        created_at=dt.datetime(2026, 12, 17, 9, 0, tzinfo=dt.UTC),
        payment_method="cash",
        currency_code="EGP",
        subtotal=Decimal("60.00"),
        discount=Decimal("0.00"),
        tax=Decimal("14.00"),
        total=Decimal("74.00"),
        tendered=None,
        change_due=None,
        branch_name="فرع القاهرة",
        pharmacy_name="صيدلية النور",
        address=None,
        phone=None,
        license_number=None,
        tax_registration_no=None,
        thank_you_message="نتمنى لكم دوام الصحة",
        return_policy=policy,
        paper_size="80mm",
        show_qr_code=False,
        show_pharmacist_signature=False,
        qr_content=None,
        lines=[
            receipt_service.ReceiptLineOut(
                line_no=1,
                name="دواء الطباعة",
                unit_name="علبة",
                quantity=Decimal("1"),
                unit_price=Decimal("60.00"),
                line_total=Decimal("60.00"),
            )
        ],
        tax_breakdown=[
            (Decimal("0.00"), Decimal("0.00")),
            (Decimal("14.00"), Decimal("14.00")),
        ],
    )
    data = receipt_service.to_receipt_data(receipt)
    assert data.return_policy == policy
    assert data.tax_breakdown == receipt.tax_breakdown

    rendered = render_receipt(data)
    printed = [line.text for line in rendered.lines]
    # The paper is silent about enrolment: an unenrolled branch's customer is buying medicine,
    # not reading the pharmacy's correspondence with the Tax Authority. The product says it
    # instead, on the POS banner. So the band is gone and must stay gone (8d1447a).
    assert "لم يُسجَّل رقم التسجيل الضريبي لهذا الفرع بعد" not in " ".join(printed)
    # Every Arabic line on this receipt is raster, the header included: that is what makes the
    # glyphs the printer burns the shaped ones rather than a code page guess.
    assert all(
        line.mode is TextMode.RASTER
        for line in rendered.lines
        if any("\u0600" <= ch <= "\u06ff" for ch in line.text)
    )
    tax_lines = [text for text in printed if "معفى" in text or "ض.ق.م" in text]
    assert len(tax_lines) == 2
    assert any("معفى" in text and "0.00" in text for text in tax_lines)
    assert any("ض.ق.م 14%" in text and "14.00" in text for text in tax_lines)
    policy_lines = printed[printed.index("نتمنى لكم دوام الصحة") + 1 :]
    assert " ".join(policy_lines) == policy
    policy_start = len(printed) - len(policy_lines)
    assert all(line.mode is TextMode.RASTER for line in rendered.lines[policy_start:])
    assert len(policy_lines) > 1
    assert rendered.unsupported == frozenset()


async def test_receipt_aggregates_fefo_slices_and_merges_settings(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    db_session.add(
        _full_settings(
            branch.id,
            address=None,
            phone=None,
            license_number=None,
            tax_registration_no=None,
            return_policy="يُسمح بالاسترجاع خلال سبعة أيام من تاريخ الشراء مع الفاتورة الأصلية",
        )
    )
    await db_session.commit()
    # 3 strips = 30 tablets across batches of 15 + 100 -> TWO invoice item slices.
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(15, 30), (100, 365)])
    invoice = await _sale(db_session, branch.id, barcode, cashier)

    receipt = await receipt_service.load_invoice_receipt(db_session, invoice.id)
    assert len(receipt.lines) == 1  # slices re-aggregated for the customer
    line = receipt.lines[0]
    assert line.name == "دواء الطباعة" and line.unit_name == "شريط"
    assert line.quantity == Decimal("3.000")
    assert line.line_total == Decimal("90.00")

    assert receipt.pharmacy_name == "صيدلية النور"
    assert receipt.thank_you_message == "نتمنى لكم دوام الصحة"
    assert receipt.show_qr_code is False
    assert receipt.qr_content is None
    assert receipt.show_pharmacist_signature is True
    assert receipt.currency_symbol == "ج.م"
    assert receipt.payment_method_display == "نقدي"
    assert (
        receipt.return_policy
        == "يُسمح بالاسترجاع خلال سبعة أيام من تاريخ الشراء مع الفاتورة الأصلية"
    )

    rendered = render_receipt(receipt_service.to_receipt_data(receipt))
    printed = [line.text for line in rendered.lines]
    # Silent on paper about enrolment; the settings merged into the receipt are what this test
    # is about, and they still print.
    assert "لم يُسجَّل رقم التسجيل الضريبي لهذا الفرع بعد" not in " ".join(printed)
    policy_lines = printed[printed.index("نتمنى لكم دوام الصحة") + 1 :]
    assert " ".join(policy_lines) == receipt.return_policy
    assert rendered.unsupported == frozenset()

    payload = receipt_service.to_escpos(receipt, open_drawer=True)
    assert payload.startswith(INIT) and payload.endswith(DRAWER_PULSE)
    assert RASTER_IMAGE_PREFIX in payload  # Arabic arrives as bit images
    assert "صيدلية النور".encode() not in payload  # never raw UTF-8 Arabic
    assert QR_PREFIX not in payload  # no ETA UUID means no QR, even if the checkbox is on


async def test_receipt_defaults_without_settings_row(
    db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(100, 365)])
    invoice = await _sale(db_session, branch.id, barcode, cashier)
    receipt = await receipt_service.load_invoice_receipt(db_session, invoice.id)
    assert receipt.pharmacy_name == branch.name
    assert receipt.thank_you_message == receipt_service.DEFAULT_THANK_YOU
    assert receipt.paper_size == "80mm"
    assert receipt.qr_content is None and not receipt.show_qr_code
    rendered = render_receipt(receipt_service.to_receipt_data(receipt))
    printed = [line.text for line in rendered.lines]
    # A branch with no settings row still prints a receipt, and still says nothing on paper
    # about enrolment - the POS banner is where that belongs.
    assert "لم يُسجَّل رقم التسجيل الضريبي لهذا الفرع بعد" not in " ".join(printed)
    assert QR_PREFIX not in rendered.payload


async def test_receipt_unknown_invoice_404(db_session: AsyncSession) -> None:
    with pytest.raises(ApiError) as exc:
        await receipt_service.load_invoice_receipt(db_session, uuid.uuid4())
    assert exc.value.http_status == 404


# ------------------------------ HTTP layer ------------------------------


async def _seed_role_user(db_session: AsyncSession, role_code: str, branch_id: uuid.UUID) -> str:
    """A user with `role_code` and a REAL membership of `branch_id`."""
    from pharmaos_api.security.passwords import hash_password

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


async def test_receipt_endpoint_readable_by_viewer(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    db_session.add(_full_settings(branch.id))
    await db_session.commit()
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(100, 365)])
    invoice = await _sale(db_session, branch.id, barcode, cashier)

    await _login(
        client, await _seed_role_user(db_session, "viewer", branch.id)
    )  # sales.view: all roles
    r = await client.get(f"/api/v1/pos/invoices/{invoice.id}/receipt")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["invoice_number"] == invoice.invoice_number
    assert data["pharmacy_name"] == "صيدلية النور"
    assert data["show_qr_code"] is False and data["qr_content"] is None
    assert data["thermal_ready"] is False  # no printer configured in test env
    assert data["lines"][0]["unit_name"] == "شريط"

    missing = await client.get(f"/api/v1/pos/invoices/{uuid.uuid4()}/receipt")
    assert missing.status_code == 404


async def test_invoice_list_finds_a_past_sale_for_reprinting(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The reprint path's lookup.

    A receipt could only be printed from the screen that had just made the sale, so a
    copy asked for after «بيع جديد» had no route at all. This is the endpoint that
    route needs: the branch's retail sales, newest first, and a fragment of the printed
    invoice number is enough to find one - which is all a customer's paper gives.
    """
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(100, 365)])
    first = await _sale(db_session, branch.id, barcode, cashier)
    second = await _sale(db_session, branch.id, barcode, cashier)

    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))

    listed = await client.get(
        "/api/v1/pos/invoices", params={"branch_id": str(branch.id), "limit": 5}
    )
    assert listed.status_code == 200, listed.text
    rows = listed.json()["data"]
    numbers = [row["invoice_number"] for row in rows]
    assert numbers[:2] == [second.invoice_number, first.invoice_number]
    assert rows[0]["total"] == f"{second.total:.2f}"
    assert rows[0]["currency_code"] == second.currency_code
    assert rows[0]["status"] == second.status

    # The last four digits of the number are the handle a cashier usually has.
    fragment = second.invoice_number[-4:]
    found = await client.get(
        "/api/v1/pos/invoices", params={"branch_id": str(branch.id), "number": fragment}
    )
    assert found.status_code == 200, found.text
    assert [row["id"] for row in found.json()["data"]] == [str(second.id)]

    # A fragment that matches nothing is an empty list, not an error: "no such sale"
    # is an answer the cashier reads, and the screen states it in words.
    nothing = await client.get(
        "/api/v1/pos/invoices", params={"branch_id": str(branch.id), "number": "ZZZZZZ"}
    )
    assert nothing.status_code == 200, nothing.text
    assert nothing.json()["data"] == []

    # The branch is required: a lookup without one would list every branch's sales.
    missing_branch = await client.get("/api/v1/pos/invoices")
    assert missing_branch.status_code == 422


async def test_print_requires_configured_printer_and_thermal_paper(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(100, 365)])
    invoice = await _sale(db_session, branch.id, barcode, cashier)
    csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))

    # No PRINTER_HOST in the test env and no override -> E-PRN-001.
    r = await client.post(
        f"/api/v1/pos/invoices/{invoice.id}/print", headers={"X-CSRF-Token": csrf}, json={}
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "E-PRN-001"

    # A4 paper -> thermal refused with E-PRN-003 (browser printing instead).
    db_session.add(_full_settings(branch.id, paper_size="A4"))
    await db_session.commit()
    r2 = await client.post(
        f"/api/v1/pos/invoices/{invoice.id}/print",
        headers={"X-CSRF-Token": csrf},
        json={"printer_host": "127.0.0.1"},
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "E-PRN-003"


async def test_print_endpoint_sends_escpos_for_a_receipt_with_no_tax_reference(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """End-to-end: POST print -> raw ESC/POS bytes arrive at a (fake) printer."""
    db_session.add(_full_settings(branch.id))
    await db_session.commit()
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(100, 365)])
    invoice = await _sale(db_session, branch.id, barcode, cashier)
    csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))

    received = bytearray()
    got_payload = asyncio.Event()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.extend(await reader.read(-1))
        got_payload.set()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        r = await client.post(
            f"/api/v1/pos/invoices/{invoice.id}/print",
            headers={"X-CSRF-Token": csrf},
            json={"printer_host": "127.0.0.1", "printer_port": port},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["printed"] is True and data["drawer"] is True  # cash sale
        await asyncio.wait_for(got_payload.wait(), timeout=5)
    finally:
        server.close()
        await server.wait_closed()

    assert bytes(received).startswith(INIT)
    assert RASTER_IMAGE_PREFIX in received  # logo + every Arabic line
    assert "صيدلية النور".encode() not in received  # never raw UTF-8 Arabic
    # This sale has no usable tax reference, so the paper carries the band and NO symbol. The
    # assertion used to read "INV-..." out of the symbol's DATA payload and call that a printed
    # line; with no reference there is no symbol to read, and a receipt is not a place to
    # invent one.
    assert QR_PREFIX not in received
    assert bytes(received).endswith(DRAWER_PULSE)  # drawer opens for cash
    assert data["bytes"] == len(received)

    # Reprint with the drawer explicitly closed -> no pulse in the stream.
    received.clear()
    got_payload.clear()
    server2 = await asyncio.start_server(handle, "127.0.0.1", 0)
    port2 = server2.sockets[0].getsockname()[1]
    try:
        r2 = await client.post(
            f"/api/v1/pos/invoices/{invoice.id}/print",
            headers={"X-CSRF-Token": csrf},
            json={"printer_host": "127.0.0.1", "printer_port": port2, "open_drawer": False},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["data"]["drawer"] is False
        await asyncio.wait_for(got_payload.wait(), timeout=5)
    finally:
        server2.close()
        await server2.wait_closed()
    assert DRAWER_PULSE not in received


async def test_print_unreachable_printer_returns_503(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(100, 365)])
    invoice = await _sale(db_session, branch.id, barcode, cashier)
    csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))

    # A closed port on localhost -> immediate connection refusal -> E-PRN-002.
    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    dead_port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()

    r = await client.post(
        f"/api/v1/pos/invoices/{invoice.id}/print",
        headers={"X-CSRF-Token": csrf},
        json={"printer_host": "127.0.0.1", "printer_port": dead_port},
    )
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "E-PRN-002"


async def test_print_permissions_and_csrf(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(100, 365)])
    invoice = await _sale(db_session, branch.id, barcode, cashier)

    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    no_csrf = await client.post(f"/api/v1/pos/invoices/{invoice.id}/print", json={})
    assert no_csrf.status_code == 403  # logged in, but the CSRF header is missing
    assert no_csrf.json()["error"]["code"] == "E-AUTH-004"

    viewer_csrf = await _login(client, await _seed_role_user(db_session, "viewer", branch.id))
    r = await client.post(
        f"/api/v1/pos/invoices/{invoice.id}/print",
        headers={"X-CSRF-Token": viewer_csrf},
        json={},
    )
    assert r.status_code == 403  # sales.create excludes viewer
    assert r.json()["error"]["code"] == "E-AUTH-002"


# ---------------------- the missing-glyph report ---------------------------
# A drug name can carry a codepoint the glyph table has no mask for. The line is
# drawn as a visible box and the sale still goes through, so the only way the
# counter learns about it is the print response telling them.


async def _print_to_a_fake_printer(
    client: httpx.AsyncClient, invoice_id: uuid.UUID, csrf: str
) -> dict[str, object]:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(-1)
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        r = await client.post(
            f"/api/v1/pos/invoices/{invoice_id}/print",
            headers={"X-CSRF-Token": csrf},
            json={"printer_host": "127.0.0.1", "printer_port": port},
        )
    finally:
        server.close()
        await server.wait_closed()
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def test_print_reports_a_glyph_the_receipt_could_not_draw(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """An emoji in the drug name: printed as a box, sale completes, and the
    response names the codepoint instead of letting the box pass unnoticed."""
    db_session.add(_full_settings(branch.id))
    await db_session.commit()
    barcode = await _make_med_with_stock(
        db_session, branch.id, batches=[(100, 365)], trade_name_ar="دواء \U0001f600 غريب"
    )
    invoice = await _sale(db_session, branch.id, barcode, cashier)
    csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))

    data = await _print_to_a_fake_printer(client, invoice.id, csrf)
    assert data["printed"] is True
    assert data["missing_glyphs"] == ["0x1f600"]


async def test_print_reports_no_missing_glyph_for_a_normal_arabic_name(
    client: httpx.AsyncClient, db_session: AsyncSession, branch: Branch, cashier: User
) -> None:
    """The ordinary receipt must not claim a problem it does not have."""
    db_session.add(_full_settings(branch.id))
    await db_session.commit()
    barcode = await _make_med_with_stock(db_session, branch.id, batches=[(100, 365)])
    invoice = await _sale(db_session, branch.id, barcode, cashier)
    csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))

    data = await _print_to_a_fake_printer(client, invoice.id, csrf)
    assert data["printed"] is True
    assert data["missing_glyphs"] == []
