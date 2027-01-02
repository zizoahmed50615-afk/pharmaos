"""Bitmap text rendering for the receipt raster path (GS v 0, pure stdlib).

An 80mm ESC/POS printer has no font engine worth trusting for Arabic: it either
has no Arabic firmware at all, or it shapes badly, or it silently prints the
UTF-8 bytes as Latin-1 mojibake. The one thing every ESC/POS printer in this
class does correctly is a raster image — the PharmaOS logo already relies on it.
So the fallback that cannot fail is: shape and order the text ourselves, look up
committed glyph masks, and hand the printer a picture of the line.

Geometry is deliberately the printer's own Font A grid, so a raster line lands
where the text line it replaces would have landed:

    paper          576 dots (80mm at 203dpi)
    grid           42 columns x 12 dots = 504 dots, with a left inset and a right-edge safety margin
    line height    24 dots, baseline on row 16

Glyphs advance on their own widths (digits are tabular in the source font, so
amount columns still line up), and every raster line is emitted full paper
width. That makes justification irrelevant: the printer cannot shift the line,
so the columns sit where the text path put them.
"""

from __future__ import annotations

from dataclasses import dataclass

from pharmaos_api.printing import arabic
from pharmaos_api.printing.glyphs import BASELINE_ROW, CELL_HEIGHT, WEIGHTS, Glyph
from pharmaos_api.printing.sanitize import sanitize_text

RASTER_IMAGE_PREFIX = b"\x1d\x76\x30"  # GS v 0 — raster bit-image

PAPER_DOTS = 576
CELL_WIDTH = 12

# ONE SYMMETRIC GRID, AND NOTHING DRAWS OUTSIDE IT.
#
# Measured on the four state receipts, 2026-12-20: the grid was 504 dots anchored at 72, so it ran
# 72..576 - flush to the right edge. Centring inside it put every centred band 36 dots right of the
# paper's centre (324 against 288), right-aligned text stopped at 576 minus an inset while the
# dashed
# separators, drawn on their own basis, ended at 571 and 573, and the left margin ran 39, 72, 75 or
# 89 depending on which element you measured. Three margins from one sheet, and a logo pinned to the
# left corner because nothing had ever centred it.
#
# The paper is 576 dots. An inset of 24 each side leaves 528 usable, running 24..552, centred on
# 288.
# Every element - logo, header, separators, item rows, totals, bands, footer - is drawn on this one
# grid. A receipt is read by a customer comparing figures down a column, and a column that drifts by
# a character between rows is the kind of wrong nobody can name but everybody can see.
PAPER_INSET = 24
USABLE_DOTS = PAPER_DOTS - 2 * PAPER_INSET  # 528
PAPER_CENTRE = PAPER_DOTS // 2  # 288
GRID_COLUMNS = USABLE_DOTS // CELL_WIDTH  # 44 - the ASCII line width that fills the grid
GRID_WIDTH = USABLE_DOTS
GRID_LEFT = PAPER_INSET
RIGHT_INSET = PAPER_INSET

LEFT = "left"
CENTER = "center"
RIGHT = "right"

#: Drawn when a character has no committed glyph. Visible on purpose: a receipt
#: must never quietly drop a character, and a box is an honest "I cannot print
#: this" that the cashier can see and report.
_BOX_WIDTH = 10
_BOX_HEIGHT = 13


@dataclass(frozen=True)
class _Op:
    """One glyph to blit, positioned relative to the run origin and baseline."""

    dx: int
    top: int
    width: int
    height: int
    rows: bytes


def _box_op(dx: int) -> _Op:
    width, height = _BOX_WIDTH, _BOX_HEIGHT
    stride = (width + 7) // 8
    rows = bytearray(stride * height)
    for y in range(height):
        for x in range(width):
            edge = y in (0, height - 1) or x in (0, width - 1)
            if edge:
                rows[y * stride + x // 8] |= 0x80 >> (x % 8)
    return _Op(dx, -height + 1, width, height, bytes(rows))


def _glyph_op(glyph: Glyph, dx: int) -> _Op:
    _advance, left, top, width, height, data = glyph
    return _Op(dx + left, top, width, height, bytes.fromhex(data))


def _run(text: str, *, bold: bool) -> tuple[list[_Op], int, frozenset[int]]:
    """Lay out one shaped+reordered run; returns ops, advance width, missing.

    Text is sanitized here, the one place raster drawing starts, so every raster
    entry point (``render_line``, ``render_columns``) is covered and a control
    character cannot reach the glyph shaper or the byte stream.
    """
    table = WEIGHTS["bold" if bold else "regular"]
    ops: list[_Op] = []
    missing: set[int] = set()
    pen = 0

    for cluster in arabic.reorder(arabic.shape(sanitize_text(text))):
        base = ord(cluster.text[0])
        glyph = table.get(base)
        start = pen
        if glyph is None:
            missing.add(base)
            ops.append(_box_op(pen))
            advance = CELL_WIDTH
        else:
            ops.append(_glyph_op(glyph, pen))
            advance = glyph[0]
        pen += advance

        # Harakat: zero-width, centred over the letter they belong to.
        for mark in cluster.text[1:]:
            mark_glyph = table.get(ord(mark))
            if mark_glyph is None:
                missing.add(ord(mark))
                continue
            ops.append(_glyph_op(mark_glyph, start + (advance - mark_glyph[3]) // 2))

    return ops, pen, frozenset(missing)


def _ink_bounds(ops: list[_Op]) -> tuple[int, int]:
    """Return the left and exclusive right extents of glyph ink in run units."""
    if not ops:
        return 0, 0
    return min(op.dx for op in ops), max(op.dx + op.width for op in ops)


def _right_align_origin(ops: list[_Op], scale: int) -> int:
    """Place the run's actual glyph ink before the paper's inset on the right."""
    _left, right = _ink_bounds(ops)
    return PAPER_DOTS - PAPER_INSET - right * scale


class _Canvas:
    """1-bit canvas that packs itself into a GS v 0 command."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.stride = (width + 7) // 8
        self.bits = bytearray(self.stride * height)

    def plot(self, x: int, y: int) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self.bits[y * self.stride + x // 8] |= 0x80 >> (x % 8)

    def blit(self, op: _Op, x0: int, baseline: int, scale: int) -> None:
        stride = (op.width + 7) // 8
        for y in range(op.height):
            row = y * stride
            for x in range(op.width):
                if not op.rows[row + x // 8] & (0x80 >> (x % 8)):
                    continue
                px = x0 + (op.dx + x) * scale
                py = baseline + (op.top + y) * scale
                for dy in range(scale):
                    for dx in range(scale):
                        self.plot(px + dx, py + dy)

    def to_escpos(self) -> bytes:
        header = bytes(
            (
                0,  # m: normal density
                self.stride & 0xFF,
                (self.stride >> 8) & 0xFF,
                self.height & 0xFF,
                (self.height >> 8) & 0xFF,
            )
        )
        return RASTER_IMAGE_PREFIX + header + bytes(self.bits)


def _wrap_to_paper(text: str, *, bold: bool, scale: int) -> list[str]:
    """Split a run that is wider than the paper into lines that fit.

    A band sentence is not a name: the e-receipt note is a full sentence, and a sentence drawn as
    one
    raster run that is wider than 576 dots has its START cut off, because a right-aligned run whose
    origin goes negative is clipped rather than wrapped. Measured on the "missing" note: the paper
    began «بر مكتمل» - the first half of «الإيصال الإلكتروني غير مكتمل» was gone, on the document
    the
    customer keeps. Wrapping is the only answer that keeps the words; shrinking them would trade a
    truncation for an unreadable line.
    """
    budget = PAPER_DOTS - 2 * RIGHT_INSET
    words = text.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        _ops, width, _missing = _run(trial, bold=bold)
        if current and width * scale > budget:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines or [text]


def render_line(
    text: str, *, bold: bool = False, scale: int = 1, align: str = RIGHT
) -> tuple[bytes, frozenset[int]]:
    """Render one line to a full-width GS v 0 block, wrapped if it cannot fit.

    Returns the ESC/POS bytes and the codepoints that had no glyph (drawn as
    boxes). The caller appends the line feed, exactly as it does for text; a
    wrapped line is several blocks, each already a full line of its own.
    """
    pieces = _wrap_to_paper(text, bold=bold, scale=scale)
    if len(pieces) > 1:
        payload = b""
        missing: frozenset[int] = frozenset()
        for piece in pieces:
            block, piece_missing = render_line(piece, bold=bold, scale=scale, align=align)
            payload += block
            missing |= piece_missing
        return payload, missing

    ops, width, missing = _run(text, bold=bold)
    canvas = _Canvas(PAPER_DOTS, CELL_HEIGHT * scale)

    if align == LEFT:
        x0 = PAPER_INSET
    elif align == CENTER:
        # Centre the INK on the paper's centre. Centring inside the grid's box put every centred
        # band
        # 36 dots right of 288, because the grid itself was anchored to the right edge.
        left, right = _ink_bounds(ops)
        x0 = PAPER_CENTRE - ((left + right) * scale) // 2
    else:
        x0 = _right_align_origin(ops, scale)

    for op in ops:
        canvas.blit(op, x0, BASELINE_ROW * scale, scale)
    return canvas.to_escpos(), missing


def render_columns(
    amount_text: str,
    label: str,
    *,
    bold: bool = False,
    scale: int = 1,
) -> tuple[bytes, frozenset[int]]:
    """Render an amount row: label flush right, amount flush left.

    This is the raster equivalent of ``label + spaces + amount`` printed on a
    right-to-left line: same two columns, same edges, without depending on the
    printer agreeing about character widths.
    """
    label_ops, _label_width, label_missing = _run(label, bold=bold)
    amount_ops, _amount_width, amount_missing = _run(amount_text, bold=bold)
    canvas = _Canvas(PAPER_DOTS, CELL_HEIGHT * scale)
    baseline = BASELINE_ROW * scale
    label_x0 = _right_align_origin(label_ops, scale)

    # THE AMOUNT'S LEFT EDGE IS THE PAPER'S LEFT INSET, NOT ITS ANCHOR. An RTL run carries negative
    # dx, so blitting at an x0 places the ink to the LEFT of it: anchoring at GRID_LEFT put the
    # amount hard against the paper's left edge (measured: ink from -1). The origin is solved from
    # the run's own ink so the left edge lands on PAPER_INSET.
    amount_left = _ink_bounds(amount_ops)[0]
    amount_x0 = PAPER_INSET - amount_left * scale
    for op in label_ops:
        canvas.blit(op, label_x0, baseline, scale)
    for op in amount_ops:
        canvas.blit(op, amount_x0, baseline, scale)
    return canvas.to_escpos(), label_missing | amount_missing


def text_width(text: str, *, bold: bool = False) -> int:
    """Advance width in dots of a rendered run (used by layout and tests)."""
    return _run(text, bold=bold)[1]
