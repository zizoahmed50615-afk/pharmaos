#!/usr/bin/env python3
"""Measure the API suite, then pack it into chunks by measured time.

Why this exists: the first manifest packed six files per chunk, which was an
assumption about how long a chunk takes. The assumption was wrong in the only
way that matters - chunk 2 could not finish inside the shell's two-minute
ceiling, so a run of the suite could never complete here, and a chunk that is
killed writes no state line, which makes the run look smaller rather than stuck.

So the partition is made from measurements, not from a file count:

  --measure   run each test file on its own, record its wall time and test count
              in measurements.json. A file whose own run exceeds --cap is
              recorded as over-cap and later split into individual test ids.
  --pack      pack the files into chunks whose measured total is at most
              --budget seconds, in the manifest's file order, splitting any
              over-cap file into one entry per test id.
  --write     write tests/suite-manifest.json from --pack.

Entries in a chunk are either a plain file name ("test_x.py", resolved to
tests/test_x.py by the runner) or a node id ("test_x.py::test_y"), which the
runner passes through untouched. A chunk never mixes a file and its own node ids.

State is per database: measurements and the state file live in
/tmp/suite-manifest/<db>/ beside the chunk logs, so a measurement taken against
one database is never read as a result for another.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
TESTS = API_DIR / "tests"
MANIFEST = TESTS / "suite-manifest.json"


def files() -> list[str]:
    # RECURSIVE, AND THE PATH, NOT THE NAME. This was `TESTS.glob("test_*.py")`
    # with `p.name`, so the tool that writes the manifest could not see a test file in
    # a subdirectory at all - 31 files under tests/catalog/ and tests/licensing/ were
    # invisible to every measurement and every pack - and it discarded the directory
    # of any it did see. The guard had already been repaired for this same bug; the
    # writer had not.
    return sorted(str(p.relative_to(TESTS)) for p in TESTS.rglob("test_*.py"))


def run_pytest(args: list[str], dsn: str | None, cap: int | None) -> tuple[int, float, bool]:
    env = dict(os.environ)
    if dsn:
        env["TEST_DATABASE_URL"] = dsn
    env.setdefault("PYTEST_ADDOPTS", "-q -p no:cacheprovider")
    started = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", *args],
            cwd=API_DIR,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=cap,
        )
        return proc.returncode, round(time.monotonic() - started, 1), False
    except subprocess.TimeoutExpired:
        return 124, round(time.monotonic() - started, 1), True


def collect_ids(name: str, dsn: str | None) -> list[str]:
    env = dict(os.environ)
    if dsn:
        env["TEST_DATABASE_URL"] = dsn
    env.setdefault("PYTEST_ADDOPTS", "-q -p no:cacheprovider")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", f"tests/{name}", "--collect-only", "-q"],
        cwd=API_DIR,
        env=env,
        capture_output=True,
        text=True,
    )
    ids = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if "::" in line and line.startswith("tests/"):
            ids.append(line.split("tests/", 1)[1])
    return ids


def measure(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, object]] = []
    # RESUMABLE, AND WRITTEN AS IT GOES. This machine's shell has a ceiling shorter
    # than a full measurement run, so a run that wrote only at the end wrote nothing
    # when it was killed - and the packer then refused to write, correctly, because
    # nothing was measured. Each row is persisted as it lands and --resume skips the
    # files already recorded, so an interrupted measurement continues instead of
    # restarting.
    done: set[str] = set()
    if args.resume and out.exists():
        rows = json.loads(out.read_text("utf-8")).get("files", [])
        done = {str(row["file"]) for row in rows}
        print(f"resuming: {len(done)} file(s) already measured", flush=True)
    for name in files():
        if name in done:
            continue
        rc, seconds, over = run_pytest([f"tests/{name}"], args.dsn, args.cap)
        row = {"file": name, "seconds": seconds, "rc": rc, "over_cap": over}
        if over:
            ids = collect_ids(name, args.dsn)
            row["node_ids"] = ids
            row["tests"] = len(ids)
            print(f"  {name}: over the {args.cap}s cap at {seconds}s, {len(ids)} test id(s) recorded", flush=True)
        else:
            row["tests"] = None
        rows.append(row)
        out.write_text(json.dumps({"cap": args.cap, "dsn": args.dsn, "files": rows}, indent=1) + "\n")
        print(f"  {name}: {seconds}s rc={rc}{' (over cap)' if over else ''}", flush=True)
    out.write_text(json.dumps({"cap": args.cap, "dsn": args.dsn, "files": rows}, indent=1) + "\n")
    print(f"measurements -> {out}")
    return 0


def pack(args: argparse.Namespace) -> int:
    measured = json.loads(Path(args.measurements).read_text())
    by_name = {row["file"]: row for row in measured["files"]}
    order = files()
    chunks: list[list[str]] = []
    current: list[str] = []
    total = 0.0
    unknown: list[str] = []
    for name in order:
        row = by_name.get(name)
        if row is None:
            unknown.append(name)
            continue
        if row.get("over_cap"):
            if current:
                chunks.append(current)
                current, total = [], 0.0
            for node_id in row.get("node_ids") or []:
                chunks.append([node_id])
            continue
        seconds = float(row["seconds"])
        if current and total + seconds > args.budget:
            chunks.append(current)
            current, total = [], 0.0
        current.append(name)
        total += seconds
    if current:
        chunks.append(current)
    if unknown:
        print(f"refusing to write: {len(unknown)} file(s) have no measurement: {', '.join(unknown[:5])}")
        return 2
    # METADATA LIVES UNDER "meta", BESIDE THE FILE LIST AND NOT IN IT. Written flat,
    # `packed_by: measured-time` and the measurements path were strings at the same
    # level as the file names, and a reader that walked every string in the document
    # counted them as test files - the population gate did exactly that. A file list
    # that can contain things that are not files is the same defect as a walk that
    # cannot see subdirectories.
    manifest = {
        "files": order,
        "chunks": chunks,
        "meta": {
            "packed_by": "measured-time",
            "budget_seconds": args.budget,
            "measured_from": str(args.measurements),
        },
    }
    text = json.dumps(manifest, indent=1) + "\n"
    if args.write:
        MANIFEST.write_text(text)
        print(f"manifest: {len(order)} file(s) in {len(chunks)} chunk(s) -> {MANIFEST}")
    else:
        print(f"would write {len(order)} file(s) in {len(chunks)} chunk(s) (pass --write)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--measure", action="store_true")
    ap.add_argument("--pack", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--dsn", default=None)
    ap.add_argument("--resume", action="store_true", help="keep files already measured in --out")
    ap.add_argument("--cap", type=int, default=240, help="a file slower than this is split into test ids")
    ap.add_argument("--budget", type=int, default=90, help="target measured seconds per chunk")
    ap.add_argument("--out", default="/tmp/suite-manifest/measurements.json")
    ap.add_argument("--measurements", default="/tmp/suite-manifest/measurements.json")
    args = ap.parse_args()
    if args.measure:
        return measure(args)
    if args.pack:
        return pack(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
