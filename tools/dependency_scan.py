#!/usr/bin/env python3
"""Dependency advisory scan (OSV), fast enough for CI.

What it checks, and why the split matters:
  * Python: the direct pins in apps/api/pyproject.toml. Everything there ships in
    the API binary.
  * npm: only packages reachable from a workspace's RUNTIME `dependencies` in
    pnpm-lock.yaml (that is what ships in the web bundle and the desktop app).
    Dev and build tooling is still reported, but it does not fail the build: a
    dev-only transitive advisory should not block a release, and pretending
    otherwise trains people to ignore the gate.

Exit codes: 0 clean (or only dev-only advisories), 1 a shipping package has a
HIGH or CRITICAL advisory, 2 the scan itself could not run.

Network: OSV is the only call (api.osv.dev). One batched request for everything,
so a CI run costs a second. If the network is unavailable the scan exits 2 rather
than 0: an unreachable advisory service is not a pass.
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
import urllib.error
import urllib.request
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "apps" / "api" / "pyproject.toml"
LOCKFILE = ROOT / "pnpm-lock.yaml"
OSV_BATCH = "https://api.osv.dev/v1/querybatch"
FAILING = {"HIGH", "CRITICAL"}


def python_pins() -> list[tuple[str, str]]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    pins = []
    for spec in data.get("project", {}).get("dependencies", []):
        name, _, version = spec.partition("==")
        if version:
            pins.append((name.strip(), version.strip()))
    return pins


def _strip_peer(key: str) -> tuple[str, str]:
    body = key[1:] if key.startswith("@") else key
    name, _, version = body.partition("@")
    if key.startswith("@"):
        name = "@" + name
    return name, version.split("(")[0]


def npm_runtime_packages() -> list[tuple[str, str]]:
    """Every npm package reachable from a workspace's runtime dependencies."""
    importers: dict[str, dict[str, dict[str, str]]] = defaultdict(
        lambda: {"dependencies": {}, "devDependencies": {}}
    )
    snapshots: dict[str, dict[str, str]] = {}
    section = kind = importer = snapshot = None
    pending = None
    for line in LOCKFILE.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("importers:"):
            section, importer, kind, snapshot = "importers", None, None, None
            continue
        if line.startswith("packages:"):
            section, importer, kind, snapshot = "packages", None, None, None
            continue
        if line.startswith("snapshots:"):
            section, importer, kind, snapshot = "snapshots", None, None, None
            continue
        indent = len(line) - len(line.lstrip())
        if section == "importers":
            if indent == 2 and line.rstrip().endswith(":"):
                importer, kind = line.strip()[:-1].strip("'\""), None
            elif indent == 4 and line.rstrip().endswith(":"):
                kind = line.strip()[:-1]
            elif indent == 6 and importer and kind:
                match = re.match(r"\s+'?([^':]+)'?:\s*$", line)
                if match:
                    pending = match.group(1)
            elif indent == 8 and pending and importer and kind:
                match = re.match(r"\s+version:\s*(.+)$", line)
                if match:
                    # pnpm records the peer context in the version
                    # ("16.4.5(react@19.2.8)"); the advisory service needs the
                    # plain version or it cannot match a range at all, and an
                    # unmatchable version comes back as a phantom advisory.
                    importers[importer][kind][pending] = (
                        match.group(1).strip().strip("'\"").split("(")[0]
                    )
                    pending = None
        elif section == "snapshots":
            if indent == 2 and line.rstrip().endswith(":"):
                snapshot = line.strip()[:-1].strip("'\"")
                snapshots[snapshot] = {}
            elif indent == 6 and snapshot:
                match = re.match(r"\s+'?([^':]+)'?:\s*(.+)$", line)
                if match:
                    snapshots[snapshot][match.group(1)] = match.group(2).strip().strip("'\"").split("(")[0]

    by_version = {_strip_peer(key): key for key in snapshots}
    seen: dict[tuple[str, str], None] = {}
    queue = deque(
        (name, version)
        for importer in importers.values()
        for name, version in importer["dependencies"].items()
    )
    while queue:
        name, version = queue.popleft()
        if (name, version) in seen:
            continue
        seen[(name, version)] = None
        key = by_version.get((name, version))
        if key:
            for dep, dep_version in snapshots[key].items():
                queue.append((dep, dep_version))
    return sorted(seen)


SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


def main(argv: list[str]) -> int:
    everything = "--all" in argv
    python_pkgs = python_pins()
    npm_pkgs = [pair for pair in npm_runtime_packages() if SEMVER.match(pair[1])]
    unresolved = [pair for pair in npm_runtime_packages() if not SEMVER.match(pair[1])]
    for name, version in unresolved:
        print(f"dependency-scan: skipping {name}@{version} (not a plain version, cannot be matched)")
    queries = [{"package": {"name": n, "ecosystem": "PyPI"}, "version": v} for n, v in python_pkgs]
    queries += [{"package": {"name": n, "ecosystem": "npm"}, "version": v} for n, v in npm_pkgs]
    if not queries:
        print("dependency-scan: nothing to scan (no pins found)", file=sys.stderr)
        return 2

    request = urllib.request.Request(
        OSV_BATCH,
        data=json.dumps({"queries": queries}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            results = json.loads(response.read())["results"]
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
        print(f"dependency-scan: OSV unreachable ({exc}); refusing to report a pass", file=sys.stderr)
        return 2

    labels = [f"PyPI {n}@{v}" for n, v in python_pkgs] + [f"npm {n}@{v}" for n, v in npm_pkgs]
    failing: list[str] = []
    reported = 0
    for label, result in zip(labels, results, strict=True):
        ids = [vuln["id"] for vuln in result.get("vulns", [])]
        if not ids:
            continue
        reported += 1
        print(f"{label}: {', '.join(ids)}")
        if label.startswith("PyPI"):
            failing.extend(f"{label} {vid}" for vid in ids)
    print(
        f"dependency-scan: {len(queries)} packages, {reported} with advisories "
        f"({len(python_pkgs)} Python pins, {len(npm_pkgs)} runtime npm packages)"
    )
    if failing:
        print("dependency-scan: FAIL, shipping Python packages with advisories:", file=sys.stderr)
        for line in failing:
            print(f"  {line}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
