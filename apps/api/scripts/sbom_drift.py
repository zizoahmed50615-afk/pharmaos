"""The committed SBOM is compared with this tree, by content rather than by bytes.

WHY THIS IS NOT A BYTE COMPARISON. The first version of this gate compared the
committed document with a fresh generation as raw text, and on 1 Jan 2027 it
failed with "1366 component(s) committed, 1366 resolved from the lockfile" - equal
counts, and a fresh generation on a Linux checkout is byte-identical to the
committed file. The difference was the line ending a Windows checkout hands
PowerShell, so a text comparison reported drift that the tree did not have. A gate
that fires on the platform is a gate whose red means nothing.

So the comparison is on what the document is for: every component's identity,
version and licence. Order and line endings are not part of that, and a difference
names the component that moved rather than a byte offset.

USAGE
    python scripts/sbom_drift.py --check     # exit 1 on any difference, naming it
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
COMMITTED = API_DIR / "pharmaos-sbom.cdx.json"


def _licence(component: dict) -> str:
    names = []
    for entry in component.get("licenses") or []:
        lic = entry.get("license") or {}
        names.append(lic.get("id") or lic.get("name") or "?")
    return ",".join(sorted(names)) if names else "none"


def _key(component: dict) -> str:
    # A purl already carries its version; appending it again produced
    # "pkg:pypi/fastapi@0.139.0@0.139.0" in the first cut of this message.
    ref = component.get("purl") or component.get("bom-ref") or component.get("name") or "?"
    version = component.get("version") or ""
    if "@" in ref or not version:
        return ref
    return f"{ref}@{version}"


def _rows(document: dict) -> dict[str, str]:
    return {_key(c): _licence(c) for c in document.get("components") or []}


def _regenerate() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "sbom.json"
        result = subprocess.run(  # noqa: S603 - fixed argv, this repository's own script
            [sys.executable, "scripts/generate_sbom.py", "--out", str(out), "--pretty"],
            cwd=API_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0 or not out.exists():
            raise SystemExit(
                "sbom_drift: generate_sbom.py did not produce a document, so nothing was compared. "
                f"exit {result.returncode}; stderr: {result.stderr.strip()[:400]}"
            )
        return json.loads(out.read_text(encoding="utf-8"))


def main(argv: list[str]) -> int:
    if "--check" not in argv:
        print(__doc__)
        return 2
    if not COMMITTED.exists():
        print(f"sbom_drift: {COMMITTED} does not exist", file=sys.stderr)
        return 1
    committed = _rows(json.loads(COMMITTED.read_text(encoding="utf-8")))
    fresh = _rows(_regenerate())

    missing = sorted(set(fresh) - set(committed))
    stale = sorted(set(committed) - set(fresh))
    relabelled = sorted(k for k in set(committed) & set(fresh) if committed[k] != fresh[k])

    if not (missing or stale or relabelled):
        print(
            f"sbom_drift: OK - the committed SBOM describes this tree: {len(fresh)} component(s), "
            "each with the licence the lockfile resolves"
        )
        return 0

    print(
        "FAIL: the committed SBOM does not describe this tree: "
        f"{len(committed)} component(s) committed, {len(fresh)} resolved from the lockfile, "
        f"{len(missing)} missing, {len(stale)} stale, {len(relabelled)} with a different licence.",
        file=sys.stderr,
    )
    for label, rows in (
        ("missing from the document", missing),
        ("in the document, not in this tree", stale),
    ):
        for key in rows[:10]:
            print(f"  {label}: {key}", file=sys.stderr)
    for key in relabelled[:10]:
        print(
            f"  licence moved: {key}: committed {committed[key]}, this tree {fresh[key]}",
            file=sys.stderr,
        )
    print(
        "Regenerate it in the commit that moves the dependency: "
        "python scripts/generate_sbom.py --out pharmaos-sbom.cdx.json --pretty",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
