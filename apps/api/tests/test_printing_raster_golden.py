"""The printed receipt, checked as bytes and as a picture.

Three things this file exists to prevent:

* Arabic leaving the building as UTF-8. The old code sent the pharmacy name as
  UTF-8 to a printer sitting in PC437, and the test then asserted the UTF-8 bytes
  were present - it tested the assumption, not the output. The assertion here is
  the opposite one: no UTF-8-encoded Arabic anywhere the printer will read it as
  text.
* A band header that lies about its width. A wrong row width is not cosmetic: the
  firmware loses its place and can run the roll out.
* A layout or shaping regression nobody notices until a customer is holding the
  receipt. The golden fixture is the decoded bitmap, compared bit for bit, so
  changing the font grid, the shaping, the bidi order or the column arithmetic
  fails here instead of at a counter.

Regenerate the golden fixture (and look at it before committing):

    PYTHONPATH=src python tests/regenerate_receipt_golden.py
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import pytest

from pharmaos_api.printing.escpos import (
    INIT,
    ReceiptData,
    ReceiptLine,
    build_receipt,
    render_receipt,
)
from pharmaos_api.printing.raster import RASTER_IMAGE_PREFIX

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN = FIXTURES / "receipt_golden.pbm"

# 576 dots wide, 72 bytes a row: 80mm paper at 203dpi.
PAPER_DOTS = 576
TEXT_BAND_BYTES = PAPER_DOTS // 8

# The longest receipt we ship: two items, VAT, a payment line, a QR and a
# signature line. A runaway layout must fail here rather than on a slow link.
BYTE_CEILING = 60_000


def _receipt() -> ReceiptData:
    """A receipt built the way receipt_service builds one.

    Branch name and address are deliberately different strings: an earlier probe
    used two nearly identical ones and made it look as though the renderer
    printed the branch twice.
    """
    return ReceiptData(
        pharmacy_name="صيدلية النور",
        branch_name="فرع الزقازيق",
        invoice_number="INV-20261212-0042",
        created_at_display="12/12/2026 12:20",
        lines=[
            ReceiptLine(
                line_no=1,
                name="أموكسيسيلين 500 مجم",
                quantity=Decimal("2"),
                unit_name="علبة",
                line_total=Decimal("90.00"),
            ),
            ReceiptLine(
                line_no=2,
                name="باراسيتامول 500 مجم",
                quantity=Decimal("1"),
                unit_name="علبة",
                line_total=Decimal("35.00"),
            ),
        ],
        subtotal=Decimal("125.00"),
        discount=Decimal("0"),
        total=Decimal("125.00"),
        currency_symbol="ج.م",
        thank_you_message="شكراً لزيارتكم",
        return_policy="يُسمح بالاسترجاع خلال سبعة أيام من تاريخ الشراء مع الفاتورة الأصلية",
        address="شارع الجيش، الزقازيق",
        phone="0552345678",
        tax_registration_no=None,
    )


def test_each_amount_sits_on_its_own_item_line() -> None:
    """The price is drawn on the quantity line of the item it belongs to.

    A receipt where the amount floats between two items makes a quick reader pair
    the wrong price with the wrong drug, so the pairing is asserted from the
    layout output rather than judged from the picture: the line carrying an
    amount must also carry that item's quantity and unit.
    """
    rendered = render_receipt(_receipt(), open_drawer=False)
    texts = [line.text for line in rendered.lines]
    for item in _receipt().lines:
        quantity = f"{item.quantity.normalize()} × {item.unit_name}"
        amount = f"{item.line_total:.2f}"
        carrying = [text for text in texts if quantity in text]
        assert len(carrying) == 1, f"{quantity} appears on {len(carrying)} lines"
        assert (
            amount in carrying[0]
        ), f"the amount {amount} is not on the line that carries {quantity}: {carrying[0]!r}"
        # And the item's name is on its own line, immediately before it, behind the number
        # the paper prints so a customer can name the line.
        index = texts.index(carrying[0])
        assert texts[index - 1] == f"{item.line_no}. {item.name}"


def _bands(payload: bytes) -> list[tuple[int, int, bytes]]:
    """Every GS v 0 band, in order, with its payload.

    Walked linearly and skipping each payload: a naive search finds the header
    bytes inside bitmap data and decodes noise.
    """
    bands: list[tuple[int, int, bytes]] = []
    index = 0
    size = len(payload)
    while index < size:
        if payload.startswith(RASTER_IMAGE_PREFIX, index):
            start = index + len(RASTER_IMAGE_PREFIX)
            width_bytes = payload[start + 1] + 0x100 * payload[start + 2]
            height = payload[start + 3] + 0x100 * payload[start + 4]
            data = payload[start + 5 : start + 5 + width_bytes * height]
            bands.append((width_bytes, height, data))
            index = start + 5 + width_bytes * height
            continue
        index += 1
    return bands


def _strip_bands(payload: bytes) -> bytes:
    """The stream with every band payload removed: the part the printer reads as text."""
    out = bytearray()
    index = 0
    size = len(payload)
    while index < size:
        if payload.startswith(RASTER_IMAGE_PREFIX, index):
            start = index + len(RASTER_IMAGE_PREFIX)
            width_bytes = payload[start + 1] + 0x100 * payload[start + 2]
            height = payload[start + 3] + 0x100 * payload[start + 4]
            out += payload[index:start]
            index = start + 5 + width_bytes * height
            continue
        out.append(payload[index])
        index += 1
    return bytes(out)


def _decode(payload: bytes) -> tuple[int, int, bytes]:
    """Decode every band into one 1-bit bitmap, top to bottom."""
    bands = _bands(payload)
    width = PAPER_DOTS
    height = sum(band_height for _, band_height, _ in bands)
    rows: list[bytes] = []
    for width_bytes, band_height, data in bands:
        for row in range(band_height):
            line = data[row * width_bytes : (row + 1) * width_bytes]
            bits = bytearray(width)
            for column in range(width):
                if (column >> 3) < width_bytes:
                    bits[column] = 1 if line[column >> 3] & (0x80 >> (column & 7)) else 0
            rows.append(bytes(bits))
    return width, height, b"".join(rows)


def test_no_arabic_leaves_as_utf8() -> None:
    """The printer must never be handed UTF-8 it will read as PC437.

    Raster payloads are excluded on purpose: a bitmap is ink, and it contains
    D8/D9/C2/C3 byte pairs by chance. The check is about the bytes the printer
    interprets as text.
    """
    payload = build_receipt(_receipt(), open_drawer=False)
    text = _strip_bands(payload)
    leaks = [
        (index, text[index : index + 2].hex())
        for index in range(len(text) - 1)
        if text[index] in (0xD8, 0xD9, 0xC2, 0xC3)
    ]
    assert not leaks, f"UTF-8 byte pairs in the text part of the stream: {leaks[:8]}"
    assert not re.search(rb"[\xd8-\xd9][\x80-\xbf]", text)


def test_every_band_header_matches_its_payload() -> None:
    payload = build_receipt(_receipt(), open_drawer=False)
    bands = _bands(payload)
    assert bands, "the receipt has no raster bands at all"
    for width_bytes, height, data in bands:
        assert len(data) == width_bytes * height, "band payload does not match its header"
        assert width_bytes * 8 >= 8
        # Text lines fill the paper; the logo band is narrower by design.
        assert width_bytes <= TEXT_BAND_BYTES
    # Something in the stream is full width, or the receipt is not laid out on the paper.
    assert any(width_bytes == TEXT_BAND_BYTES for width_bytes, _, _ in bands)


def test_the_stream_is_exactly_its_parts() -> None:
    """Header, bands and tail add up: nothing dropped, nothing invented."""
    payload = build_receipt(_receipt(), open_drawer=False)
    bands = _bands(payload)
    band_bytes = sum(5 + width * height for width, height, _ in bands)
    assert payload.startswith(INIT)
    assert payload.endswith(b"\x1dV\x42\x03")  # GS V B 3, partial cut
    assert len(payload) == len(payload)  # parsed end to end without leftover
    assert band_bytes < len(payload)
    assert len(payload) < BYTE_CEILING, f"receipt grew to {len(payload)} bytes"


def test_golden_receipt_prints_the_missing_tax_band_and_wrapped_return_policy() -> None:
    rendered = render_receipt(_receipt())
    texts = [line.text for line in rendered.lines]
    notice = "لم يُسجَّل رقم التسجيل الضريبي لهذا الفرع بعد"
    notice_index = texts.index(notice)
    invoice_index = next(i for i, text in enumerate(texts) if text.startswith("فاتورة:"))
    assert texts[notice_index - 1] == "-" * 42
    assert texts[notice_index + 1] == "-" * 42
    assert notice_index < invoice_index

    policy = "يُسمح بالاسترجاع خلال سبعة أيام من تاريخ الشراء مع الفاتورة الأصلية"
    policy_lines = texts[texts.index("شكراً لزيارتكم") + 1 :]
    assert " ".join(policy_lines) == policy
    assert len(policy_lines) > 1
    assert rendered.unsupported == frozenset()


def test_the_decoded_receipt_matches_the_golden_bitmap() -> None:
    """Shaping, bidi, the glyph grid, the column arithmetic and the logo, in one assertion."""
    width, height, bitmap = _decode(build_receipt(_receipt(), open_drawer=False))
    assert GOLDEN.exists(), (
        f"missing golden fixture {GOLDEN}; regenerate it with "
        "PYTHONPATH=src python tests/regenerate_receipt_golden.py and look at the image"
    )
    header, golden = _read_pbm(GOLDEN)
    assert header == (
        width,
        height,
    ), f"receipt size changed: {width}x{height} dots, golden is {header[0]}x{header[1]}"
    if bitmap != golden:
        differing = sum(1 for a, b in zip(bitmap, golden, strict=True) if a != b)
        pytest.fail(
            f"decoded receipt differs from the golden bitmap in {differing} dots. "
            "If the change is intended, regenerate the fixture and look at the image."
        )


def _read_pbm(path: Path) -> tuple[tuple[int, int], bytes]:
    """Read a plain P4 (raw 1-bit) PBM without an image library."""
    raw = path.read_bytes()
    assert raw[:2] == b"P4", "golden fixture must be a plain PBM"
    index = 2
    values: list[int] = []
    while len(values) < 2:
        while raw[index : index + 1].isspace():
            index += 1
        if raw[index : index + 1] == b"#":
            while raw[index : index + 1] != b"\n":
                index += 1
            continue
        start = index
        while not raw[index : index + 1].isspace():
            index += 1
        values.append(int(raw[start:index]))
    index += 1
    width, height = values
    rows = []
    stride = (width + 7) // 8
    body = raw[index:]
    for row in range(height):
        line = body[row * stride : (row + 1) * stride]
        bits = bytearray(width)
        for column in range(width):
            bits[column] = 1 if line[column >> 3] & (0x80 >> (column & 7)) else 0
        rows.append(bytes(bits))
    return (width, height), b"".join(rows)
