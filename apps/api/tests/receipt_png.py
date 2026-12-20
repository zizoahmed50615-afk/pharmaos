"""Minimal software rendering for ESC/POS receipt QR tests.

The thermal printer renders GS ( k QR commands in firmware. This helper interprets
that QR command family into the same grayscale paper preview used for GS v 0 raster
bands, then writes a plain grayscale PNG so the QR decoder sees an image, not the
original QR payload bytes.
"""

from __future__ import annotations

import ctypes
import struct
import zlib
from pathlib import Path

import zxingcpp

from pharmaos_api.printing.raster import RASTER_IMAGE_PREFIX

QR_PREFIX = b"\x1d\x28\x6b"
PAPER_DOTS = 576
LINE_PITCH = 24


def receipt_png(payload: bytes, path: Path) -> None:
    """Render raster bands and QR commands from a receipt stream to a grayscale PNG."""
    blocks: list[tuple[str, object]] = []
    index = 0
    qr_payload: bytes | None = None
    module_size = 6

    while index < len(payload):
        if payload.startswith(RASTER_IMAGE_PREFIX, index):
            header_start = index + len(RASTER_IMAGE_PREFIX)
            if header_start + 5 > len(payload):
                raise AssertionError("truncated ESC/POS raster header")
            width_bytes = payload[header_start + 1] | (payload[header_start + 2] << 8)
            height = payload[header_start + 3] | (payload[header_start + 4] << 8)
            image_start = header_start + 5
            image_end = image_start + width_bytes * height
            if image_end > len(payload):
                raise AssertionError("truncated ESC/POS raster image")
            blocks.append(("raster", (width_bytes * 8, height, payload[image_start:image_end])))
            index = image_end
            continue

        if payload.startswith(QR_PREFIX, index):
            if index + 5 > len(payload):
                raise AssertionError("truncated ESC/POS QR command header")
            command_length = payload[index + 3] | (payload[index + 4] << 8)
            command_start = index + 5
            command_end = command_start + command_length
            if command_end > len(payload):
                raise AssertionError("truncated ESC/POS QR command")
            command = payload[command_start:command_end]
            if command[:2] == b"\x31\x43" and len(command) == 3:
                module_size = command[2]
            elif command[:3] == b"\x31\x50\x30":
                qr_payload = command[3:]
                if not qr_payload:
                    raise AssertionError("ESC/POS stored an empty QR payload")
            elif command[:3] == b"\x31\x51\x30":
                if qr_payload is None:
                    raise AssertionError("ESC/POS printed a QR without stored content")
                blocks.append(("qr", (qr_payload, module_size)))
                qr_payload = None
            index = command_end
            continue

        if payload[index] == 0x0A:
            blocks.append(("feed", None))
        index += 1

    height = sum(
        block[1][1] if block[0] == "raster" else _qr_dimensions(block[1])[1]
        if block[0] in {"raster", "qr"}
        else LINE_PITCH
        for block in blocks
    )
    height = max(height, LINE_PITCH)
    paper = bytearray([255]) * (PAPER_DOTS * height)
    y = 0

    for kind, value in blocks:
        if kind == "raster":
            width, block_height, bits = value  # type: ignore[misc]
            stride = (width + 7) // 8
            x_offset = max(0, (PAPER_DOTS - width) // 2)
            for row in range(block_height):
                source = bits[row * stride : (row + 1) * stride]
                target_start = (y + row) * PAPER_DOTS + x_offset
                for col in range(min(width, PAPER_DOTS - x_offset)):
                    if source[col // 8] & (0x80 >> (col & 7)):
                        paper[target_start + col] = 0
            y += block_height
        elif kind == "qr":
            qr_pixels, qr_width, qr_height = _qr_pixels(value)
            if qr_width > PAPER_DOTS:
                raise AssertionError(f"QR image is wider than the receipt: {qr_width} dots")
            x_offset = (PAPER_DOTS - qr_width) // 2
            for row in range(qr_height):
                start = row * qr_width
                target = (y + row) * PAPER_DOTS + x_offset
                paper[target : target + qr_width] = qr_pixels[start : start + qr_width]
            y += qr_height
        else:
            # A faint line stands in for text-mode glyphs, matching preview_receipt.py.
            marker_y = y + LINE_PITCH - 2
            paper[marker_y * PAPER_DOTS : (marker_y + 1) * PAPER_DOTS] = bytes(
                [200]
            ) * PAPER_DOTS
            y += LINE_PITCH

    path.write_bytes(_encode_gray_png(PAPER_DOTS, height, bytes(paper)))


def decode_receipt_png(path: Path) -> list[str]:
    """Decode QR codes from the pixels read back from the generated PNG."""
    width, height, pixels = _read_gray_png(path)
    codes = zxingcpp.read_barcodes(
        _GrayPngPixels(width, height, pixels), formats=zxingcpp.BarcodeFormat.QRCode
    )
    return [code.text for code in codes]


class _GrayPngPixels:
    """Expose grayscale PNG pixels through zxing-cpp's NumPy-array protocol."""

    def __init__(self, width: int, height: int, pixels: bytes) -> None:
        self._buffer = ctypes.create_string_buffer(pixels, len(pixels))
        self.__array_interface__ = {
            "version": 3,
            "shape": (height, width),
            "typestr": "|u1",
            "data": (ctypes.addressof(self._buffer), False),
        }


def _qr_pixels(value: object) -> tuple[bytes, int, int]:
    qr_payload, module_size = value  # type: ignore[misc]
    text = qr_payload.decode("utf-8")
    barcode = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode)
    image = zxingcpp.write_barcode_to_image(
        barcode, scale=module_size, add_quiet_zones=True
    )
    height, width = image.shape
    return bytes(image), width, height


def _qr_dimensions(value: object) -> tuple[int, int]:
    pixels, width, height = _qr_pixels(value)
    del pixels
    return width, height


def _encode_gray_png(width: int, height: int, pixels: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    scanlines = b"".join(
        b"\x00" + pixels[row * width : (row + 1) * width] for row in range(height)
    )
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(scanlines))
        + chunk(b"IEND", b"")
    )


def _read_gray_png(path: Path) -> tuple[int, int, bytes]:
    raw = path.read_bytes()
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError("receipt preview is not a PNG")
    offset = 8
    width: int | None = None
    height: int | None = None
    bit_depth: int | None = None
    color_type: int | None = None
    interlace: int | None = None
    image_data = bytearray()
    while offset < len(raw):
        length = struct.unpack_from(">I", raw, offset)[0]
        kind = raw[offset + 4 : offset + 8]
        data_start = offset + 8
        data = raw[data_start : data_start + length]
        if kind == b"IHDR":
            width, height, bit_depth, color_type, compression, filtering, interlace = (
                struct.unpack(">IIBBBBB", data)
            )
            if compression != 0 or filtering != 0:
                raise AssertionError("unsupported PNG compression or filter method")
        elif kind == b"IDAT":
            image_data.extend(data)
        elif kind == b"IEND":
            break
        offset = data_start + length + 4

    if width is None or height is None or bit_depth != 8 or color_type != 0 or interlace != 0:
        raise AssertionError("receipt PNG must be non-interlaced 8-bit grayscale")
    decoded = zlib.decompress(image_data)
    stride = width
    pixels = bytearray()
    for row in range(height):
        start = row * (stride + 1)
        if decoded[start] != 0:
            raise AssertionError("receipt PNG uses an unsupported row filter")
        pixels.extend(decoded[start + 1 : start + 1 + stride])
    return width, height, bytes(pixels)
