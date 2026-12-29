"""A PowerShell script with non-ASCII text must carry a UTF-8 BOM.

Windows PowerShell 5.1 reads a BOM-less .ps1 as ANSI (cp1252 on a Windows
runner). Arabic UTF-8 bytes then land in the 0x80-0xBF range, cp1252 maps some
of those to quote characters, and the parser dies with a confusing message like
"Missing expression after ','" before the script runs a single step. That is
exactly how installer/launch-rehearsal.ps1 failed on the Windows rehearsal.

Two rules, both cheap to check on Linux and both proven to fail when broken:
1. Any .ps1 containing non-ASCII bytes starts with a UTF-8 BOM.
2. No .bat/.cmd file starts with a BOM - cmd.exe would try to execute it as
   part of the first command, so the fix for a script is not the fix for a batch
   file.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
BOM = b"\xef\xbb\xbf"
SKIP_DIRS = {".git", "node_modules", "pgdata", ".venv", "venv", "dist", "build", "__pycache__"}


def _tracked_suffix_files(suffix: str) -> list[Path]:
    found: list[Path] = []
    for path in REPO_ROOT.rglob(f"*{suffix}"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        found.append(path)
    return sorted(found)


def _has_non_ascii(data: bytes) -> bool:
    body = data[len(BOM) :] if data.startswith(BOM) else data
    return any(byte > 0x7F for byte in body)


def test_every_powershell_script_with_non_ascii_has_a_bom() -> None:
    offenders = []
    for path in _tracked_suffix_files(".ps1"):
        data = path.read_bytes()
        if _has_non_ascii(data) and not data.startswith(BOM):
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert not offenders, (
        "these scripts carry non-ASCII text without a UTF-8 BOM, so PowerShell 5.1 "
        f"reads them as ANSI and can shred string literals: {offenders}"
    )


def test_batch_files_never_start_with_a_bom() -> None:
    offenders = []
    for suffix in (".bat", ".cmd"):
        for path in _tracked_suffix_files(suffix):
            if path.read_bytes().startswith(BOM):
                offenders.append(str(path.relative_to(REPO_ROOT)))
    assert not offenders, f"cmd.exe treats a BOM as part of the first command: {offenders}"


def test_the_rehearsal_catalogue_fixture_is_its_own_utf8_file() -> None:
    fixture = REPO_ROOT / "installer" / "rehearsal" / "catalog-import.csv"
    assert (
        fixture.is_file()
    ), "the rehearsal catalogue fixture must be a committed file, not a script literal"
    # utf-8-sig, because the fixture deliberately carries a UTF-8 BOM: that BOM is
    # what makes Windows PowerShell 5.1 read the Arabic trade names correctly, the
    # same reason the .ps1 files above must have one. Reading it as plain utf-8 left
    # a \ufeff on the first header cell and this test failed on every machine.
    text = fixture.read_text(encoding="utf-8-sig")  # raises if the bytes are not valid UTF-8
    lines = [line for line in text.splitlines() if line.strip()]
    assert lines[0].split(",")[:2] == ["trade_name_en", "trade_name_ar"], lines[0]
    assert len(lines) >= 3, "the rehearsal imports at least two products"
    arabic_rows = [line for line in lines[1:] if any("\u0600" <= char <= "\u06ff" for char in line)]
    assert len(arabic_rows) == len(lines) - 1, "every fixture row carries an Arabic trade name"


def test_the_rehearsal_script_no_longer_carries_the_catalogue_literals() -> None:
    script = (REPO_ROOT / "installer" / "launch-rehearsal.ps1").read_text(encoding="utf-8-sig")
    assert "rehearsal\\catalog-import.csv" in script or "rehearsal/catalog-import.csv" in script
    assert (
        "trade_name_en,trade_name_ar" not in script
    ), "the CSV header belongs in the fixture file, not in the script"


def test_batch_files_switch_the_console_to_utf8_before_any_non_ascii() -> None:
    """cmd.exe decodes a .bat with the console codepage, so Arabic in a batch
    file is mojibake unless the file switches the console to UTF-8 first. A BOM
    is not the answer there (cmd would execute it), so `chcp 65001` before the
    first non-ASCII byte is the rule."""
    offenders = []
    for suffix in (".bat", ".cmd"):
        for path in _tracked_suffix_files(suffix):
            data = path.read_bytes()
            if not _has_non_ascii(data):
                continue
            text = data.decode("utf-8", errors="replace")
            lines = text.splitlines()
            first_non_ascii = next(
                (
                    index
                    for index, line in enumerate(lines)
                    if any(ord(char) > 0x7F for char in line)
                ),
                None,
            )
            if (
                first_non_ascii is None
            ):  # pragma: no cover - _has_non_ascii already proved otherwise
                continue
            switched = any(
                "chcp 65001" in line.replace("  ", " ") for line in lines[:first_non_ascii]
            )
            if not switched:
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{first_non_ascii + 1}")
    assert not offenders, (
        "these batch files carry non-ASCII before switching the console to UTF-8, "
        f"so they print mojibake: {offenders}"
    )
