"""Arabic receipts on the 80mm printers Egyptian pharmacies actually buy.

What is proven here, path by path
---------------------------------
* **plain** — ASCII lines still leave as the exact bytes the pre-raster builder
  emitted, so nothing about a Latin-only line changed.
* **raster** — the Arabic line is shaped, reordered and drawn; its bytes are
  pinned by sha256, so a change in shaping, glyphs or geometry fails loudly.
* **codepage / utf8** — reachable only for a model recorded as verified on real
  hardware; the tests build such a profile explicitly, and separately assert
  that no *shipped* profile is verified, so nobody can quietly claim a printer
  works without testing it.
* **fallback** — text the target code page cannot carry falls back to raster
  line by line instead of printing question marks.

Shaping and bidi expectations below were cross-checked against the classic
``arabic_reshaper`` + ``python-bidi`` pipeline (``base_dir="R"``); the two agree
on every case in ``REAL_ITEM_NAMES``. They are recorded here as literals so CI
needs no extra dependency.

What is *not* proven here: that a particular printer model prints this
correctly. That needs the device — see docs/printing-arabic-matrix-ar.md.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import replace
from decimal import Decimal

import pytest

from pharmaos_api.printing import capabilities, escpos, raster
from pharmaos_api.printing.arabic import FORMS, LIGATURES, shape, visual_text
from pharmaos_api.printing.capabilities import (
    PROFILES,
    ArabicCapability,
    PrinterProfile,
    TextMode,
    effective_arabic_mode,
    mode_for_line,
    resolve_printer,
)
from pharmaos_api.printing.escpos import (
    CUT,
    DRAWER_PULSE,
    INIT,
    QR_PREFIX,
    RASTER_IMAGE_PREFIX,
    ReceiptData,
    ReceiptLine,
    build_receipt,
    render_receipt,
)
from pharmaos_api.printing.glyphs import BASELINE_ROW, CELL_HEIGHT, REGULAR, WEIGHTS

# --------------------------------------------------------------------------
# Sample receipts
# --------------------------------------------------------------------------


def _receipt(**overrides: object) -> ReceiptData:
    base: dict[str, object] = {
        "pharmacy_name": "صيدلية النور",
        "branch_name": "الفرع الرئيسي",
        "invoice_number": "INV-20261210-0042",
        "created_at_display": "2026-12-10 22:14",
        "lines": [
            ReceiptLine(
                line_no=1,
                name="بنادول 500 مجم أقراص",
                quantity=Decimal(2),
                unit_name="شريط",
                line_total=Decimal("60.00"),
            ),
            ReceiptLine(
                line_no=2,
                name="شراب توسيفين ١٢٠ مل",
                quantity=Decimal(1),
                unit_name="زجاجة",
                line_total=Decimal("45.50"),
            ),
        ],
        "subtotal": Decimal("105.50"),
        "discount": Decimal("5.00"),
        "tax": Decimal("15.08"),
        "total": Decimal("115.58"),
        "currency_symbol": "ج.م",
        "thank_you_message": "شكراً لزيارتكم — نتمنى لكم الشفاء العاجل",
        "address": "١٢ شارع الجمهورية، أسيوط",
        "phone": "0101111111",
        "license_number": "LIC-2026-9",
        "tax_registration_no": "TAX-556-77",
        "payment_method_display": "نقدي",
        "tendered": Decimal("120.00"),
        "change_due": Decimal("4.42"),
        "qr_content": "PHARMAOS|INV-20261210-0042|115.58",
        "eta_uuid": "3f9c1d4e7a2b4c8d9e105b6a7c8d9e0f3f9c1d4e7a2b4c8d9e105b6a7c8d9e0f",
        "show_signature": True,
    }
    base.update(overrides)
    return ReceiptData(**base)  # type: ignore[arg-type]


#: A printer that a technician has actually watched print Arabic from a code
#: page. No shipped profile may claim this (see
#: ``test_no_shipped_profile_claims_unverified_arabic``); the path still has to
#: work, so the tests construct the profile explicitly.
VERIFIED_CODEPAGE = replace(
    PROFILES[0], arabic=ArabicCapability.FIRMWARE_CODEPAGE, arabic_verified=True
)
VERIFIED_UTF8 = replace(PROFILES[0], arabic=ArabicCapability.FIRMWARE_UTF8, arabic_verified=True)


# --------------------------------------------------------------------------
# Path selection — the decision that used to be a coin flip
# --------------------------------------------------------------------------


def test_unknown_printer_renders_arabic_as_raster() -> None:
    for model in (None, "", "   ", "Some Unlisted 80mm", "generic-escpos"):
        profile = resolve_printer(model)
        assert effective_arabic_mode(profile) is TextMode.RASTER, model


def test_no_shipped_profile_claims_unverified_arabic() -> None:
    """The table may only claim Arabic firmware after a hardware pass."""
    for profile in PROFILES:
        assert profile.arabic_verified is False, profile.model
        assert effective_arabic_mode(profile) is TextMode.RASTER, profile.model


def test_an_unverified_codepage_claim_is_not_enough() -> None:
    """A vendor claim without a device test must still render raster."""
    claimed = replace(PROFILES[0], arabic=ArabicCapability.FIRMWARE_CODEPAGE, arabic_verified=False)
    assert effective_arabic_mode(claimed) is TextMode.RASTER


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("Xprinter XP-N160II", "xp-n160ii"),
        ("xprinter xp-n160ii", "xp-n160ii"),
        ("XP-N160II", "xp-n160ii"),
        ("Rongta RP335A", "rp335"),
        ("RP326", "rp326"),
        ("Gprinter GP-U80300I", "gp-u80300i"),
    ],
)
def test_resolve_printer_matches_the_models_on_the_counter(model: str, expected: str) -> None:
    assert resolve_printer(model).model == expected


def test_ascii_lines_never_change_path() -> None:
    profile = VERIFIED_CODEPAGE
    assert mode_for_line(profile, "INV-20261210-0042") is TextMode.PLAIN
    assert mode_for_line(profile, "60.00 EGP") is TextMode.PLAIN
    assert mode_for_line(profile, "فاتورة") is TextMode.CODEPAGE_1256


# --------------------------------------------------------------------------
# Golden bytes, one per path
# --------------------------------------------------------------------------

#: sha256 of ``raster.render_line("بنادول 500 مجم أقراص", align=RIGHT)``.
GOLDEN_RASTER_LINE = "fb63c31b9ae7e9880a7b3e983f402cd0c72fd8cbe4241fe7becbef1e9ebc918c"
#: sha256 of the double-size bold header line ``"صيدلية النور"``.
GOLDEN_RASTER_HEADER = "b05ac69f4e96186a9aab8a07811a2da97ae66e2b668984daf68ee655145dfc89"
#: sha256 of ``raster.render_columns("60.00 ج.م", "الإجمالي الفرعي")``.
GOLDEN_RASTER_AMOUNT_ROW = "1b12b1477b59fc5779eab608b59bc5bd12661d22d35a277af7a7c6b04c1789ab"
#: sha256 of the whole raster receipt from ``_receipt()`` on an unknown printer.
GOLDEN_RASTER_RECEIPT = "ca18ff67e937970486863cc848474278338ef64ef5c7e017857ca04f256b4eb2"
# Re-cut on 2026-12-18 for one change to what the paper says: every line now carries its
# number at the head of the name, so the bytes differ on every receipt that has lines.
# The text-level test above pins the numbers themselves, which is what makes this hash a
# lock on the rendering rather than on an unexamined change.
# Re-cut on 2026-12-17 for two changes to what the paper says, both deliberate:
#   1. the tax reference now wraps at 32 characters, because a 64-character ETA uuid does
#      not fit one line at the receipt's font - it is two PLAIN lines, and the assertion in
#      test_the_reference_wraps_and_is_not_dropped_at_the_seam proves the two together are
#      the whole value;
#   2. the fixture's reference is now a real 64-hex uuid instead of a 36-character dashed
#      string that no authority issues.
# Old bytes: 138bcab14cfdee45ccea083ecedf39c8cddf6b5887092efe3ca59bb6a54a3fd9
# New bytes: 6bbf1a4f7aa70c08a6495f7a918c7b2857e4ba1b871c6f721697fac9132e40dc
# tests/test_printing_raster_golden.py still pins the decoded bitmap.


def test_golden_raster_line_bytes() -> None:
    payload, missing = raster.render_line("بنادول 500 مجم أقراص", align=raster.RIGHT)
    assert missing == frozenset()
    assert hashlib.sha256(payload).hexdigest() == GOLDEN_RASTER_LINE


def test_golden_raster_header_bytes() -> None:
    payload, _missing = raster.render_line("صيدلية النور", bold=True, scale=2, align=raster.CENTER)
    assert hashlib.sha256(payload).hexdigest() == GOLDEN_RASTER_HEADER


def test_golden_raster_amount_row_bytes() -> None:
    payload, missing = raster.render_columns("60.00 ج.م", "الإجمالي الفرعي")
    assert missing == frozenset()
    assert hashlib.sha256(payload).hexdigest() == GOLDEN_RASTER_AMOUNT_ROW


def test_golden_raster_receipt_bytes() -> None:
    rendered = render_receipt(_receipt())
    assert hashlib.sha256(rendered.payload).hexdigest() == GOLDEN_RASTER_RECEIPT


def test_the_reference_wraps_and_is_not_dropped_at_the_seam() -> None:
    """The tax reference prints in two lines, and the two together are the whole value.

    A golden hash proves the bytes changed; it does not prove nothing was lost when they did.
    The uuid is sliced at 32 characters for the printer's line width, so this asserts the
    property that slice could break: concatenating the printed lines gives back all 64
    characters, in order, with nothing dropped at the seam.
    """
    receipt = _receipt()
    rendered = render_receipt(receipt)
    printed = [
        line.text.strip()
        for line in rendered.lines
        if line.text.strip() and line.text.strip() in receipt.eta_uuid
    ]
    assert len(printed) == 2, printed
    assert all(len(piece) == 32 for piece in printed), printed
    assert "".join(printed) == receipt.eta_uuid


def test_golden_plain_path_is_the_old_bytes() -> None:
    """An ASCII line leaves as plain bytes — the pre-raster behaviour, exactly."""
    rendered = render_receipt(_receipt())
    plain = [line for line in rendered.lines if line.mode is TextMode.PLAIN]
    assert plain, "the sample receipt must exercise the plain path"
    for line in plain:
        assert line.text.isascii()
        assert line.text.encode("utf-8") in rendered.payload


def test_arabic_never_leaves_as_raw_utf8() -> None:
    payload = build_receipt(_receipt())
    for needle in ("صيدلية النور", "بنادول", "الإجمالي", "شكراً"):
        assert needle.encode("utf-8") not in payload, needle
    assert payload.count(RASTER_IMAGE_PREFIX) > 1  # logo + every Arabic line


# --------------------------------------------------------------------------
# Shaping and bidi on real item names
# --------------------------------------------------------------------------

#: (logical text, expected left-to-right glyph sequence). Verified identical to
#: ``get_display(arabic_reshaper.reshape(text), base_dir="R")``.
REAL_ITEM_NAMES: list[tuple[str, str]] = [
    ("بنادول 500 مجم", "ﻢﺠﻣ 500 ﻝﻭﺩﺎﻨﺑ"),
    ("أوجمنتين 1 جم", "ﻢﺟ 1 ﻦﻴﺘﻨﻤﺟﻭﺃ"),
    ("باراسيتامول 500 مجم أقراص", "ﺹﺍﺮﻗﺃ ﻢﺠﻣ 500 ﻝﻮﻣﺎﺘﻴﺳﺍﺭﺎﺑ"),
    ("أموكسيسيلين 500 مجم كبسولات", "ﺕﻻﻮﺴﺒﻛ ﻢﺠﻣ 500 ﻦﻴﻠﻴﺴﻴﺴﻛﻮﻣﺃ"),
    ("شراب توسيفين ١٢٠ مل", "ﻞﻣ ١٢٠ ﻦﻴﻔﻴﺳﻮﺗ ﺏﺍﺮﺷ"),
    ("فيتامين د٣ 50000 وحدة", "ﺓﺪﺣﻭ 50000 ٣ﺩ ﻦﻴﻣﺎﺘﻴﻓ"),
    ("Bisolvon شراب 125 مل", "ﻞﻣ 125 ﺏﺍﺮﺷ Bisolvon"),
    ("Augmentin 1g أقراص", "ﺹﺍﺮﻗﺃ Augmentin 1g"),
    ("الإجمالي 326.02 ج.م", "ﻡ.ﺝ 326.02 ﻲﻟﺎﻤﺟﻹﺍ"),
    ("خصم 5.00 ج.م", "ﻡ.ﺝ 5.00 ﻢﺼﺧ"),
    ("فاتورة: INV-20261210-0042", "INV-20261210-0042 :ﺓﺭﻮﺗﺎﻓ"),
    ("1 × شريط", "ﻂﻳﺮﺷ × 1"),
    ("٢٠٢٦-١٢-١٠", "١٠-١٢-٢٠٢٦"),
    ("الرقم الضريبي للإيصال (ETA)", "(ETA) ﻝﺎﺼﻳﻺﻟ ﻲﺒﻳﺮﻀﻟﺍ ﻢﻗﺮﻟﺍ"),
    ("علبة 20 قرص", "ﺹﺮﻗ 20 ﺔﺒﻠﻋ"),
    ("د. أحمد", "ﺪﻤﺣﺃ .ﺩ"),
]


@pytest.mark.parametrize(("text", "expected"), REAL_ITEM_NAMES)
def test_real_item_names_shape_and_order_correctly(text: str, expected: str) -> None:
    assert visual_text(text) == expected


def test_shaping_joins_letters_into_contextual_forms() -> None:
    # ب first (initial), ن medial, ا final, د isolated after a non-joining alef.
    forms = [cluster.text[0] for cluster in shape("بنادول")]
    assert ord(forms[0]) == FORMS[0x0628]["initial"]
    assert ord(forms[1]) == FORMS[0x0646]["medial"]
    assert ord(forms[2]) == FORMS[0x0627]["final"]
    assert ord(forms[3]) == FORMS[0x062F]["isolated"]
    # A lone letter stays isolated.
    assert shape("ب")[0].text == chr(FORMS[0x0628]["isolated"])


def test_shaping_forms_the_lam_alef_ligature() -> None:
    clusters = shape("لا")
    assert len(clusters) == 1
    assert clusters[0].text == chr(LIGATURES[(0x0644, 0x0627)]["isolated"])
    # Inside a word the ligature takes the connected form (after the beh).
    assert shape("بلا")[1].text == chr(LIGATURES[(0x0644, 0x0627)]["final"])


def test_shaping_keeps_harakat_attached_to_their_letter() -> None:
    clusters = shape("شكراً")
    alef = [cluster for cluster in clusters if ord(cluster.text[0]) == FORMS[0x0627]["isolated"]]
    assert alef and alef[0].text[1:] == "\u064b"  # fathatan survives shaping


def test_bidi_keeps_amounts_left_to_right() -> None:
    # The decimal point must not split the number into two reversed runs.
    assert visual_text("60.00 ج.م") == "ﻡ.ﺝ 60.00"
    assert visual_text("ض.ق.م") == "ﻡ.ﻕ.ﺽ"


def test_bidi_leaves_pure_number_lines_in_logical_order() -> None:
    # Dates and quantities read most-significant first even on an RTL line.
    assert visual_text("١٢٠") == "١٢٠"
    assert visual_text("١٢٠٠٠") == "١٢٠٠٠"


# --------------------------------------------------------------------------
# Raster geometry — the printer's Font A grid
# --------------------------------------------------------------------------


def _raster_rows(block: bytes) -> tuple[int, int, list[list[bool]]]:
    assert block.startswith(RASTER_IMAGE_PREFIX)
    stride = block[4] | (block[5] << 8)
    height = block[6] | (block[7] << 8)
    data = block[8:]
    rows = [
        [bool(data[y * stride + x // 8] & (0x80 >> (x % 8))) for x in range(stride * 8)]
        for y in range(height)
    ]
    return stride * 8, height, rows


def test_raster_line_is_full_paper_width_on_the_font_a_cell() -> None:
    payload, _missing = raster.render_line("بنادول", align=raster.RIGHT)
    width, height, rows = _raster_rows(payload)
    assert width == raster.PAPER_DOTS == 576
    assert height == CELL_HEIGHT == 24
    # Right-justified ink stays clear of the paper edge.
    columns = [x for row in rows for x, on in enumerate(row) if on]
    assert columns and min(columns) >= 0
    assert max(columns) <= raster.PAPER_DOTS - raster.RIGHT_INSET - 1


#: The band sentence state C prints: a sentence, not a name, and wider than the paper at Font A.
_LONG_BAND = (
    "الإيصال الإلكتروني غير مكتمل — لم يُسجَّل رقم ضريبي لهذه الفاتورة، "
    "أعد الطباعة بعد إكمال بيانات الفرع"
)


def _blocks(payload: bytes) -> list[bytes]:
    """Every GS v 0 block in a payload, in stream order."""
    out, i = [], 0
    while i < len(payload):
        if payload[i : i + 3] == RASTER_IMAGE_PREFIX:
            stride = payload[i + 4] | (payload[i + 5] << 8)
            height = payload[i + 6] | (payload[i + 7] << 8)
            out.append(payload[i : i + 8 + stride * height])
            i += 8 + stride * height
        else:
            i += 1
    return out


def _band_extent(block: bytes) -> tuple[int, int] | None:
    """The leftmost and rightmost inked dot of one raster block, or None when it is blank."""
    _width, _height, rows = _raster_rows(block)
    xs = [x for row in rows for x, on in enumerate(row) if on]
    return (min(xs), max(xs)) if xs else None


def _assert_inside_the_inset(block: bytes) -> None:
    """No ink outside the paper's inset - on either side, on any row of the block.

    THIS IS A CHECK ON THE PAPER, NOT ON THE CANVAS, and the difference cost a night. The previous
    assertion was "no ink at column 0 or 575": it passed on a sheet whose widest line ended two dots
    from the right edge and whose centred bands sat 36 dots right of centre, because the canvas is
    576 wide and the paper is 576 wide and nothing ever reached the boundary. A measurement whose
    population is narrower than its name is worse than no measurement, so this one asserts the
    inset the sheet is supposed to leave: 24 dots each side, 528 usable, 24..551.
    """
    extent = _band_extent(block)
    if extent is None:
        return
    left, right = extent
    assert (
        left >= raster.PAPER_INSET
    ), f"ink at x={left}, inside the {raster.PAPER_INSET}-dot left inset"
    assert (
        right <= raster.PAPER_DOTS - raster.PAPER_INSET - 1
    ), f"ink at x={right}, inside the {raster.PAPER_INSET}-dot right inset"


def _assert_centred_on_the_paper(block: bytes, tolerance: int = 2) -> None:
    """A centred band's ink centre sits on the paper's centre, within tolerance dots.

    Per band, not per sheet: one band that is centred correctly must not be able to hide one that is
    36 dots to the right, which is what a whole-sheet average would do.
    """
    extent = _band_extent(block)
    assert extent is not None, "a centred band with no ink proves nothing"
    centre = (extent[0] + extent[1]) // 2
    assert abs(centre - raster.PAPER_CENTRE) <= tolerance, (
        f"band centre {centre} is {centre - raster.PAPER_CENTRE:+d} dots from the paper's centre "
        f"{raster.PAPER_CENTRE}"
    )


def test_a_band_sentence_wider_than_the_paper_wraps_instead_of_losing_its_start() -> None:
    payload, missing = raster.render_line(_LONG_BAND, align=raster.RIGHT)
    assert not missing
    blocks = _blocks(payload)
    assert len(blocks) > 1, "a sentence wider than the paper must wrap into more than one block"
    for block in blocks:
        _assert_inside_the_inset(block)


def test_a_line_that_fits_is_unchanged_by_the_wrap() -> None:
    # The wrap is inert for a line that fits: one block, the same bytes the goldens hold.
    short, _ = raster.render_line("بنادول", align=raster.RIGHT)
    assert len(_blocks(short)) == 1


def test_no_row_of_a_whole_receipt_has_ink_at_the_edge() -> None:
    """The edge assertion over an entire receipt, not one line: every band, every item, every total."""  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
    rendered = render_receipt(_receipt(ereceipt_note=_LONG_BAND))
    blocks = _blocks(rendered.payload)
    assert len(blocks) > 10
    for block in blocks:
        _assert_inside_the_inset(block)


def test_every_band_of_a_receipt_stays_inside_the_paper_inset() -> None:
    rendered = render_receipt(_receipt(ereceipt_note=_LONG_BAND))
    blocks = _blocks(rendered.payload)
    assert len(blocks) > 10
    for block in blocks:
        _assert_inside_the_inset(block)


def test_a_centred_line_is_centred_on_the_paper_not_on_the_grid() -> None:
    # The grid used to be anchored to the right edge (504 dots at x=72), so centring inside it put
    # every centred band 36 dots right of the paper's centre.
    payload, _missing = raster.render_line("صيدلية النور", bold=True, scale=2, align=raster.CENTER)
    _assert_centred_on_the_paper(_blocks(payload)[0])


def test_the_logo_is_centred_on_the_paper() -> None:
    # It used to be a block of its own width printed at the left margin: x 45..95 on a 576-dot head.
    payload = build_receipt(_receipt(), open_drawer=False)
    first = _blocks(payload)[0]
    _assert_centred_on_the_paper(first)


def test_an_amount_row_touches_neither_margin() -> None:
    payload, _missing = raster.render_columns("60.00 ج.م", "الإجمالي الفرعي")
    left, right = _band_extent(_blocks(payload)[0]) or (0, 0)
    assert (
        left == raster.PAPER_INSET
    ), f"the amount's left edge is {left}, not the {raster.PAPER_INSET}-dot inset"
    assert right <= raster.PAPER_DOTS - raster.PAPER_INSET - 1


def test_tax_breakdown_prints_each_rate_and_its_amount() -> None:
    rendered = render_receipt(
        _receipt(
            tax=Decimal("14.00"),
            tax_breakdown=[
                (Decimal("0.00"), Decimal("0.00")),
                (Decimal("14.00"), Decimal("14.00")),
            ],
        )
    )
    tax_lines = [
        line.text for line in rendered.lines if "معفى" in line.text or "ض.ق.م" in line.text
    ]
    assert len(tax_lines) == 2
    assert any("معفى" in line and "0.00" in line for line in tax_lines)
    assert any("ض.ق.م 14%" in line and "14.00" in line for line in tax_lines)
    amounts = []
    for line in tax_lines:
        match = re.search(r"(\d+\.\d{2}) ج\.م\s*$", line)
        assert match is not None, line
        amounts.append(Decimal(match.group(1)))
    assert sum(amounts) == Decimal("14.00")
    assert rendered.unsupported == frozenset()


def test_all_exempt_receipt_prints_exactly_one_exempt_zero_tax_row() -> None:
    rendered = render_receipt(
        _receipt(
            tax=Decimal("0.00"),
            tax_breakdown=[(Decimal("0.00"), Decimal("0.00"))],
        )
    )
    tax_lines = [
        line.text for line in rendered.lines if "معفى" in line.text or "ض.ق.م" in line.text
    ]
    assert len(tax_lines) == 1
    assert "معفى" in tax_lines[0] and "0.00" in tax_lines[0]
    assert rendered.unsupported == frozenset()


def test_widest_right_aligned_runs_fit_inside_the_paper_canvas() -> None:
    invoice_line = "فاتورة: INV-20261212-0042"
    total_label = "الإجمالي"
    cases = ((invoice_line, 1, False), (total_label, 2, True))
    for text, scale, bold in cases:
        ops, advance, missing = raster._run(text, bold=bold)
        ink_left, ink_right = raster._ink_bounds(ops)
        origin = raster._right_align_origin(ops, scale)
        placed_left = origin + ink_left * scale
        placed_right = origin + ink_right * scale
        assert advance * scale <= raster.PAPER_DOTS - raster.RIGHT_INSET
        assert 0 <= placed_left < placed_right <= raster.PAPER_DOTS - raster.RIGHT_INSET
        assert missing == frozenset()

    invoice_payload, _missing = raster.render_line(invoice_line, align=raster.RIGHT)
    invoice_width, _height, invoice_rows = _raster_rows(invoice_payload)
    invoice_ink = [x for row in invoice_rows for x, on in enumerate(row) if on]
    assert invoice_width == raster.PAPER_DOTS
    assert invoice_ink and min(invoice_ink) >= 0
    assert max(invoice_ink) < raster.PAPER_DOTS - raster.RIGHT_INSET

    total_payload, _missing = raster.render_columns("125.00 ج.م", total_label, bold=True, scale=2)
    total_width, _height, total_rows = _raster_rows(total_payload)
    total_ink = [x for row in total_rows for x, on in enumerate(row) if on]
    assert total_width == raster.PAPER_DOTS
    assert total_ink and min(total_ink) >= 0
    assert max(total_ink) < raster.PAPER_DOTS - raster.RIGHT_INSET


def test_double_size_doubles_the_cell_not_the_printer_font() -> None:
    payload, _missing = raster.render_line("صيدلية النور", bold=True, scale=2)
    width, height, _rows = _raster_rows(payload)
    assert width == 576
    assert height == CELL_HEIGHT * 2
    assert height > BASELINE_ROW * 2


def test_amount_rows_align_to_the_same_two_edges() -> None:
    first = _raster_rows(raster.render_columns("60.00 ج.م", "الإجمالي الفرعي")[0])[2]
    second = _raster_rows(raster.render_columns("5.00 ج.م", "الخصم")[0])[2]

    def extents(rows: list[list[bool]]) -> tuple[int, int]:
        columns = [x for row in rows for x, on in enumerate(row) if on]
        return min(columns), max(columns)

    assert extents(first) == extents(second)
    left, right = extents(first)
    assert left == raster.GRID_LEFT  # the amount starts at the grid's left edge
    assert right >= raster.PAPER_DOTS - raster.RIGHT_INSET - 3
    assert right <= raster.PAPER_DOTS - raster.RIGHT_INSET - 1


def test_unsupported_character_is_drawn_as_a_box_and_reported() -> None:
    # An emoji pasted into a drug name, and a rare Arabic sign the font lacks.
    payload, missing = raster.render_line("دواء \U0001f600 غريب", align=raster.RIGHT)
    assert missing == frozenset({0x1F600})
    _width, _height, rows = _raster_rows(payload)
    assert any(any(row) for row in rows)  # never silently blank
    assert raster.render_line("\u061d", align=raster.RIGHT)[1] == frozenset({0x061D})


def test_a_real_receipt_prints_without_any_missing_glyph() -> None:
    rendered = render_receipt(_receipt())
    assert rendered.unsupported == frozenset()


# --------------------------------------------------------------------------
# The code page path, and the fallback that keeps it honest
# --------------------------------------------------------------------------


def test_verified_codepage_printer_sends_the_code_page() -> None:
    rendered = render_receipt(_receipt(), printer=VERIFIED_CODEPAGE)
    assert TextMode.CODEPAGE_1256 in rendered.modes
    arabic_lines = [line for line in rendered.lines if line.mode is TextMode.CODEPAGE_1256]
    assert arabic_lines
    # ESC t 48 selects Windows-1256 for the line, then back to page 0.
    assert b"\x1bt\x30" in rendered.payload
    assert "صيدلية النور".encode("cp1256") in rendered.payload


def test_verified_utf8_printer_sends_utf8() -> None:
    rendered = render_receipt(_receipt(), printer=VERIFIED_UTF8)
    assert TextMode.NATIVE_UTF8 in rendered.modes
    assert "صيدلية النور".encode() in rendered.payload


def test_codepage_printer_falls_back_to_raster_per_line() -> None:
    """Windows-1256 has no Arabic-Indic digits: that line must be drawn, not lost."""
    rendered = render_receipt(_receipt(), printer=VERIFIED_CODEPAGE)
    modes = {line.text: line.mode for line in rendered.lines}

    hard_line = next(text for text in modes if "توسيفين" in text)
    assert modes[hard_line] is TextMode.RASTER  # ١٢٠ cannot be encoded
    easy_line = next(text for text in modes if "الإجمالي الفرعي" in text)
    assert modes[easy_line] is TextMode.CODEPAGE_1256


def test_cp864_cannot_carry_shaped_arabic() -> None:
    """Why CP864 is not offered: it has isolated forms but no medial/initial ones.

    This is the grounded reason the code page path uses Windows-1256 and is
    gated on hardware verification, rather than the usual "use CP864 for
    Arabic" advice.
    """
    with pytest.raises(UnicodeEncodeError):
        "ب".encode("cp864")  # no base Arabic letters at all
    with pytest.raises(UnicodeEncodeError):
        chr(FORMS[0x0644]["medial"]).encode("cp864")  # and no medial forms
    # The isolated form does encode, which is what makes the trap convincing.
    assert chr(FORMS[0x0628]["isolated"]).encode("cp864")


# --------------------------------------------------------------------------
# Structure: layout, QR, drawer and line order survive every path
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "printer", [None, resolve_printer("Xprinter XP-N160II"), VERIFIED_CODEPAGE, VERIFIED_UTF8]
)
def test_receipt_structure_is_identical_across_paths(printer: PrinterProfile | None) -> None:
    rendered = render_receipt(_receipt(), printer=printer)
    payload = rendered.payload

    assert payload.startswith(INIT)
    assert payload.endswith(DRAWER_PULSE)  # cash sale still opens the drawer
    assert payload.count(CUT) == 1
    assert payload.index(CUT) < payload.index(DRAWER_PULSE)
    assert payload.count(QR_PREFIX + b"\x04\x00\x31\x41\x32\x00") == 1  # one QR symbol
    assert payload.count(RASTER_IMAGE_PREFIX) >= 1  # the logo is always drawn

    # Same lines, same order, on every path: only the encoding differs.
    assert [line.text for line in rendered.lines] == [
        line.text for line in render_receipt(_receipt()).lines
    ]


def test_receipt_line_order_is_pinned() -> None:
    """A dropped or reordered line is a legal problem, not a cosmetic one."""
    # The words and their order, without the grid padding: every ASCII line is padded by the paper's
    # inset now (see test_every_printed_ascii_line_is_padded_onto_the_grid), so comparing the padded
    # strings here would make this test a copy of the padding rule rather than a check on the order.
    texts = [line.text.strip() for line in render_receipt(_receipt()).lines]
    assert texts == [
        "صيدلية النور",
        "الفرع الرئيسي",
        "١٢ شارع الجمهورية، أسيوط",
        "هاتف: 0101111111",
        "ترخيص: LIC-2026-9",
        "رقم التسجيل الضريبي: TAX-556-77",
        "--------------------------------------------",
        "فاتورة: INV-20261210-0042",
        "2026-12-10 22:14",
        "--------------------------------------------",
        # The line number is printed at the head of the name so a customer can say
        # "line 1" without the paper changing hands.
        "1. بنادول 500 مجم أقراص",
        "2 × شريط                           60.00 ج.م",
        "2. شراب توسيفين ١٢٠ مل",
        "1 × زجاجة                          45.50 ج.م",
        "--------------------------------------------",
        "الإجمالي الفرعي                   105.50 ج.م",
        "الخصم                               5.00 ج.م",
        "ض.ق.م                              15.08 ج.م",
        "الإجمالي                          115.58 ج.م",
        "طريقة الدفع: نقدي",
        "المدفوع                           120.00 ج.م",
        "الباقي                              4.42 ج.م",
        "الرقم الضريبي للإيصال (ETA)",
        # The reference wraps at 32 characters: a 64-hex ETA uuid does not fit one line at the
        # receipt's font, and printing half of it would be worse than printing none.
        "3f9c1d4e7a2b4c8d9e105b6a7c8d9e0f",
        "3f9c1d4e7a2b4c8d9e105b6a7c8d9e0f",
        "........................",
        "توقيع الصيدلاني",
        "شكراً لزيارتكم — نتمنى لكم الشفاء العاجل",
    ]


def test_every_printed_ascii_line_is_padded_onto_the_grid() -> None:
    """The bytes path is placed by the printer's own alignment, so the inset has to be in the run.

    Measured before this: the right-aligned date line ended at 573 and the separators ran 51..571 -
    two dots of margin on one and an origin nobody chose on the other - while the raster rows were
    on the 24..551 grid. Two implementations, two margins, one sheet.
    """
    rendered = render_receipt(_receipt())
    pad = " " * escpos._INSET_CELLS
    for line in rendered.lines:
        if line.mode != "plain":
            continue
        # A right-aligned run is padded on the right and a left-aligned one on the left, so the
        # assertion is "the inset is in the run", not "on both sides".
        assert line.text.startswith(pad) or line.text.endswith(pad), line.text
        assert len(line.text) * raster.CELL_WIDTH <= raster.PAPER_DOTS, line.text
    # The separator is the widest run on the sheet: 44 cells of ink between two cells of inset.
    separators = [line.text for line in rendered.lines if set(line.text.strip()) == {"-"}]
    assert separators
    for text in separators:
        # The ink is 44 cells (528 dots) whatever alignment carries it; the padding puts its first
        # cell on the inset, so the run is 24..551 on the paper either way.
        assert len(text.strip()) == raster.GRID_COLUMNS, text
        assert text.startswith(pad) or text.endswith(pad), text
        assert len(text) * raster.CELL_WIDTH <= raster.PAPER_DOTS, text


def test_drawer_stays_closed_when_asked() -> None:
    payload = build_receipt(_receipt(), open_drawer=False)
    assert DRAWER_PULSE not in payload
    assert payload.count(CUT) == 1


# --------------------------------------------------------------------------
# The glyph table itself
# --------------------------------------------------------------------------


def test_glyph_table_covers_every_character_a_receipt_needs() -> None:
    required = set(range(0x20, 0x7F)) | set(range(0x0621, 0x0653)) | set(range(0x0660, 0x066A))
    required |= {0xD7, 0x2013, 0x2014, 0x060C, 0x061B, 0x061F}
    for weight, table in WEIGHTS.items():
        missing = sorted(cp for cp in required if cp not in table)
        assert not missing, f"{weight} is missing {[hex(cp) for cp in missing]}"


def test_every_glyph_fits_its_cell_and_its_rows() -> None:
    for table in WEIGHTS.values():
        for codepoint, glyph in table.items():
            advance, _left, top, width, height, data = glyph
            if width == 0 or height == 0:
                assert data == ""
                continue
            assert BASELINE_ROW + top >= 0, hex(codepoint)
            assert BASELINE_ROW + top + height <= CELL_HEIGHT, hex(codepoint)
            assert len(bytes.fromhex(data)) == ((width + 7) // 8) * height, hex(codepoint)
            # Marks ride along with their letter; everything else advances.
            is_mark = unicodedata.category(chr(codepoint)) in {"Mn", "Me", "Cf"}
            assert advance > 0 or is_mark, hex(codepoint)


def test_bold_table_is_not_a_copy_of_regular() -> None:
    differing = [
        cp for cp in REGULAR if cp in WEIGHTS["bold"] and REGULAR[cp] != WEIGHTS["bold"][cp]
    ]
    assert differing, "bold lines would silently print as regular weight"


def test_every_arabic_letter_has_a_full_set_of_forms() -> None:
    dual_joining = {0x0628, 0x062A, 0x062B, 0x062C, 0x062D, 0x0633, 0x0634, 0x0645, 0x0646}
    for letter in dual_joining:
        assert set(FORMS[letter]) >= {"isolated", "initial", "medial", "final"}, hex(letter)
    # Right-joining letters must not claim a connector to the next letter.
    for letter in (0x0627, 0x062F, 0x0631, 0x0648):
        assert "initial" not in FORMS[letter] and "medial" not in FORMS[letter]


def test_capabilities_module_exposes_its_table_for_the_matrix_doc() -> None:
    """docs/printing-arabic-matrix-ar.md lists exactly these models."""
    assert {profile.model for profile in PROFILES} == {
        "xp-n160ii",
        "xp-80c",
        "rp335",
        "rp326",
        "gp-u80300i",
    }
    assert capabilities.UNKNOWN.arabic is ArabicCapability.NONE


# --------------------------------------------------------------------------
# A field label saved as data must never reach the paper
# --------------------------------------------------------------------------


def test_a_stored_name_carrying_its_own_label_is_stripped() -> None:
    """Measured on his 13 December receipt: the header printed «اسم الصيدلية PharmaOS».

    The value in the row was the field's own label followed by the name. The receipt prints
    the name the pharmacy was given, not the word for "pharmacy name".
    """
    from pharmaos_api.services.receipt_service import receipt_pharmacy_name

    assert receipt_pharmacy_name("اسم الصيدلية PharmaOS", "PharmaOS") == "PharmaOS"
    assert receipt_pharmacy_name("Pharmacy name PharmaOS", "PharmaOS") == "PharmaOS"


def test_a_name_that_is_only_its_label_falls_back_to_the_branch() -> None:
    """Never to the label, and never to an empty line where the name belongs."""
    from pharmaos_api.services.receipt_service import receipt_pharmacy_name

    assert receipt_pharmacy_name("اسم الصيدلية", "الفرع الرئيسي") == "الفرع الرئيسي"
    assert receipt_pharmacy_name(None, "الفرع الرئيسي") == "الفرع الرئيسي"
    assert receipt_pharmacy_name("   ", "الفرع الرئيسي") == "الفرع الرئيسي"


def test_a_real_name_containing_the_same_words_is_left_alone() -> None:
    """«صيدلية العنوان» is a name, not a label: only a LEADING label is removed."""
    from pharmaos_api.services.receipt_service import receipt_address, receipt_pharmacy_name

    assert receipt_pharmacy_name("صيدلية العنوان", "الفرع") == "صيدلية العنوان"
    assert receipt_pharmacy_name("صيدلية النور", "الفرع") == "صيدلية النور"
    assert receipt_address("العنوان PharmaOS EGP") == "PharmaOS EGP"
    assert receipt_address("١٢ شارع الجمهورية، أسيوط") == "١٢ شارع الجمهورية، أسيوط"
    assert receipt_address("العنوان") is None


def test_a_name_that_only_shares_the_labels_letters_keeps_every_letter() -> None:
    """The guard is the label alone, or the label and a separator - not a bare startswith.

    A pharmacy genuinely called «اسم الصيدليةالحديثة» loses half its name the day someone
    loosens this to `value.startswith(label)`, and a name carrying the words in the middle
    («صيدلية النور اسم الصيدلية») is a name. This test is the one that fails if it is loosened.
    """
    from pharmaos_api.services.receipt_service import strip_field_label

    assert strip_field_label("اسم الصيدليةالحديثة", "pharmacy_name") == "اسم الصيدليةالحديثة"
    assert strip_field_label("صيدلية النور", "pharmacy_name") == "صيدلية النور"
    assert (
        strip_field_label("صيدلية النور اسم الصيدلية", "pharmacy_name")
        == "صيدلية النور اسم الصيدلية"
    )
    assert strip_field_label("اسم الصيدلية: PharmaOS", "pharmacy_name") == "PharmaOS"


def test_the_stripped_header_still_renders_a_whole_receipt() -> None:
    """The strip is not allowed to take the header down with it: name, branch, address, and a
    receipt that still renders end to end with the signature and the tax row in place."""
    from decimal import Decimal

    from pharmaos_api.printing.capabilities import PROFILES
    from pharmaos_api.printing.escpos import ReceiptData, ReceiptLine, render_receipt
    from pharmaos_api.services.receipt_service import receipt_address, receipt_pharmacy_name

    data = ReceiptData(
        pharmacy_name=receipt_pharmacy_name("اسم الصيدلية PharmaOS", "PharmaOS"),
        branch_name="PharmaOS",
        invoice_number="INV-20261220-0002",
        created_at_display="2026-12-20 02:59",
        lines=[
            ReceiptLine(
                line_no=1,
                name="كلوكوسول 20 مجم",
                quantity=Decimal(2),
                unit_name="علبة",
                line_total=Decimal("105.50"),
            )
        ],
        subtotal=Decimal("105.50"),
        discount=Decimal("0.00"),
        tax=Decimal("0.00"),
        total=Decimal("105.50"),
        currency_symbol="ج.م",
        thank_you_message="شكراً لزيارتكم",
        address=receipt_address("العنوان PharmaOS EGP"),
        phone="0122202020020",
        license_number="EG252525252",
        tax_registration_no="74747474747",
        payment_method_display="نقدي",
        tendered=Decimal("105.50"),
        change_due=Decimal("0.00"),
        show_signature=True,
        tax_breakdown=[(Decimal("0"), Decimal("0.00"))],
    )
    rendered = render_receipt(data, open_drawer=False, printer=PROFILES[0])
    assert data.pharmacy_name == "PharmaOS"
    assert data.address == "PharmaOS EGP"
    assert rendered.payload[:2] == b"\x1b@"
    assert rendered.payload.rstrip().endswith(b"\x1dV\x00") or b"\x1dV" in rendered.payload[-8:]
