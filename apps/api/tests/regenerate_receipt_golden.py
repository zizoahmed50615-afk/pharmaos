"""Write the golden receipt bitmap from the current renderer.

Run it, then LOOK at the image before committing: the point of the fixture is
that a human agreed this is a correct receipt, not that the code can reproduce
whatever it currently draws.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_printing_raster_golden import GOLDEN, _decode, _receipt  # noqa: E402

from pharmaos_api.printing.escpos import build_receipt  # noqa: E402


def main() -> None:
    width, height, bitmap = _decode(build_receipt(_receipt(), open_drawer=False))
    stride = (width + 7) // 8
    body = bytearray()
    for row in range(height):
        line = bitmap[row * width : (row + 1) * width]
        packed = bytearray(stride)
        for column, bit in enumerate(line):
            if bit:
                packed[column >> 3] |= 0x80 >> (column & 7)
        body += packed
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_bytes(b"P4\n%d %d\n" % (width, height) + bytes(body))
    print(f"wrote {GOLDEN} ({width}x{height} dots)")


if __name__ == "__main__":
    main()
