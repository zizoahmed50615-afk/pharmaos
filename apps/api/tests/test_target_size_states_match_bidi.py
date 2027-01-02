"""
The state rows check:target-size measures are the states check:bidi opens, or one of them is lying.

check:target-size used to measure the screen each page OPENS on and nothing else, so a control that
only exists in the cart, in the fullscreen cart, in the search results or in the alternatives sheet
was never measured, and its page was reported clean. check:bidi saw the hole from the other side: at
390 it refuses "pos/default and pos/cart measure identically", which on target-size's population was
true, because those two really were the same screen there.

The state list target-size now carries is copied from check:bidi's own table, and this test is what
keeps the copy honest. A suffix edited in one gate and not the other opens a different screen under
the same name, and the two gates would then disagree about a screen neither of them names correctly.

The count is asserted too: fourteen states (the till's six, the exchange driver's two, the support
screen's six). A row that disappears from the list is a screen that stops being measured, and it
must be a deliberate edit with a commit message rather than a deletion nobody notices.

"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TARGET_SIZE = REPO / "apps" / "web" / "harness" / "check-target-size.mjs"
BIDI = REPO / "apps" / "web" / "harness" / "check-bidi.mjs"

STATE_ROW = re.compile(
    r"\{\s*page:\s*'(?P<page>[a-z-]+)',\s*state:\s*'(?P<state>[a-z-]+)',\s*suffix:\s*'(?P<suffix>[^']*)'"
)


def target_size_states() -> list[tuple[str, str, str]]:
    text = TARGET_SIZE.read_text(encoding="utf-8")
    block = text.split("const STATE_ROWS = [", 1)
    assert len(block) == 2, "check-target-size.mjs has no STATE_ROWS table"
    rows = block[1].split("\n];", 1)[0]
    return [(m["page"], m["state"], m["suffix"]) for m in STATE_ROW.finditer(rows)]


def bidi_states() -> dict[str, set[tuple[str, str]]]:
    """
    (page -> {(state, suffix)}) from check:bidi's own STATES table, read as text rather than
    executed: that file spawns a browser at import time and a test must not need one.

    Each entry is read as a slice: from one `name:` to the next, and the first `suffix:` in that
    slice is the entry's own. A comment can sit between the two - pos/alternatives has four lines of
    it - and a regex that expected the suffix immediately after the name reported that state as
    having no suffix at all, which is the difference between a test that checks the screen and one
    that checks a name.

    """
    text = BIDI.read_text(encoding="utf-8")
    start = text.index("const STATES = {")
    table = text[start:]
    table = table[: table.index("\n};", 1)]
    states: dict[str, set[tuple[str, str]]] = {}
    for page, block in _page_blocks(table).items():
        names = [(m.start(), m.group(1)) for m in re.finditer(r"name: '([a-z-]+)'", block)]
        for i, (pos, name) in enumerate(names):
            stop = names[i + 1][0] if i + 1 < len(names) else len(block)
            slice_ = block[pos:stop]
            suffix = re.search(r"suffix:\s*'([^']*)'", slice_, re.S)
            states.setdefault(page, set()).add((name, suffix.group(1) if suffix else ""))
    return states


def _page_blocks(table: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    current = None
    for line in table.splitlines():
        header = re.match(r"^  ([a-z-]+): \[", line)
        if header:
            current = header.group(1)
            blocks[current] = ""
        elif current:
            blocks[current] += line + "\n"
    return blocks


def test_the_state_list_is_fourteen_and_each_one_is_in_bidi_s_table() -> None:
    rows = target_size_states()
    assert len(rows) == 14, f"check:target-size declares {len(rows)} state(s), not 14: {rows}"
    bidi = bidi_states()
    missing = [
        (page, state)
        for page, state, _ in rows
        if (state, "") not in {(s, "") for s, _ in bidi.get(page, set())}
    ]
    assert (
        not missing
    ), f"states check:target-size measures that check:bidi does not open: {missing}"


def test_every_suffix_is_the_suffix_bidi_opens_for_that_state() -> None:
    """
    THE SUFFIX IS THE SCREEN. A name that matches and a suffix that does not is the worst of both:
    the row looks like the state and measures another one.
    """
    rows = target_size_states()
    bidi = bidi_states()
    wrong = []
    for page, state, suffix in rows:
        pairs = bidi.get(page, set())
        if (state, suffix) not in pairs:
            wrong.append((page, state, suffix, sorted(pairs)))
    assert not wrong, "suffixes that differ from check:bidi's own table: " + repr(wrong)


def test_the_three_pages_and_their_counts() -> None:
    rows = target_size_states()
    per_page: dict[str, int] = {}
    for page, _, _ in rows:
        per_page[page] = per_page.get(page, 0) + 1
    assert per_page == {"pos": 6, "exchange": 2, "about": 6}, per_page
