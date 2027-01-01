#!/usr/bin/env python3
"""A default codec is a machine-specific answer to a question that has one right answer.

On 1 January 2027 the Windows suite aborted at COLLECTION: 4042 of 4043 tests never ran, because one test read a
stylesheet with `read_text()` and no encoding, and Python on Windows uses the locale codec - cp1252 - for that.
The stylesheet carries Arabic. Linux reads UTF-8 by default, so every green before that run was a Linux green and
nothing said so.

This guard exists because the same call is easy to write again: 95 of them were in this tree on the day the
Windows run found the first. It reads Python source with `ast`, so it sees the call rather than a line that looks
like one, and it names the file and the line.

WHAT IT DOES NOT SEE, stated rather than implied: it reads `read_text` and `write_text` only. A text-mode
`open()` without an encoding is the same defect and a larger population; it is not in this guard because the
guard's first job is to be trusted, and a noisy gate is one people learn to skip. `PYTHONUTF8=1` in the Windows
harness covers the rest until this guard is widened on purpose.

Exit 1 for a finding, 2 for a population of zero - a clean sweep of nothing is not a pass.
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ROOTS = (
    "apps/api/src",
    "apps/api/tests",
    "apps/api/scripts",
    "tools",
    "apps/web/scripts",
    "installer",
)
SKIP_PARTS = {".venv", "venv", "node_modules", "__pycache__", ".git"}
METHODS = {"read_text", "write_text"}


def scan_source(source: str) -> list[tuple[int, str]]:
    """(line, method) for every read_text/write_text call that names no encoding."""
    tree = ast.parse(source)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        method = getattr(node.func, "attr", None)
        if method not in METHODS:
            continue
        if any(keyword.arg == "encoding" for keyword in node.keywords):
            continue
        # **kwargs could carry an encoding this guard cannot see; refusing to guess is the honest answer, and
        # a call shaped that way is named rather than passed.
        if any(keyword.arg is None for keyword in node.keywords):
            found.append((node.lineno, f"{method}(**kwargs)"))
            continue
        found.append((node.lineno, method))
    return sorted(found)


def files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if not (SKIP_PARTS & set(p.parts)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="repository root to scan")
    parser.add_argument("--plant", action="store_true", help="prove both directions on fabricated sources")
    args = parser.parse_args()

    if args.plant:
        violations = 'from pathlib import Path\n\ntext = Path("a.txt").read_text()\nPath("b.txt").write_text("x")\n'
        clean = (
            'from pathlib import Path\n\ntext = Path("a.txt").read_text(encoding="utf-8")\n'
            'Path("b.txt").write_text("x", encoding="utf-8")\n'
        )
        caught = scan_source(violations)
        missed = scan_source(clean)
        ok = len(caught) == 2 and missed == []
        print(
            f"plant: two violations found ({len(caught)}), the compliant source is clean ({len(missed)})"
            if ok
            else f"plant FAILED: found {caught} in the violating source and {missed} in the clean one"
        )
        return 0 if ok else 1

    root = Path(args.root).resolve()
    scanned = 0
    findings: list[str] = []
    unreadable: list[str] = []
    for relative in ROOTS:
        directory = root / relative
        if not directory.exists():
            continue
        for path in files(directory):
            scanned += 1
            try:
                source = path.read_text(encoding="utf-8")
                hits = scan_source(source)
            except SyntaxError as error:
                # A file this interpreter cannot parse is NOT RUN for that file, and saying so beats a pass.
                unreadable.append(f"{path.relative_to(root)}:{error.lineno}")
                continue
            for line, method in hits:
                findings.append(f"{path.relative_to(root)}:{line}  {method} names no encoding")

    if scanned == 0:
        print(
            "NOT RUN check:text-encoding: no Python file under "
            + ", ".join(ROOTS)
            + " - a clean sweep of nothing is not a pass"
        )
        return 2

    for finding in findings:
        print(f"FAIL check:text-encoding: {finding}")
    if findings:
        print(
            f"FAIL check:text-encoding: {len(findings)} call(s) in {scanned} file(s) use the locale codec. "
            "On Windows that is cp1252, and this repository is full of Arabic."
        )
        return 1
    if unreadable:
        print(
            f"NOT RUN check:text-encoding: {len(unreadable)} file(s) could not be parsed by this interpreter, "
            f"so they were not scanned: {', '.join(unreadable[:5])}"
        )
        return 2
    print(f"check:text-encoding: {scanned} Python file(s) scanned, every read_text/write_text names an encoding")
    return 0


if __name__ == "__main__":
    sys.exit(main())
