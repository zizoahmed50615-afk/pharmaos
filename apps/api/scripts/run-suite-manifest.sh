#!/usr/bin/env bash
# Run the whole API suite as fixed-order chunks under a written manifest.
#
# Why: the shell that runs these commands has a two-minute ceiling, so a single
# uninterrupted pytest invocation is not available here. Resuming a chunked run by
# hand means the result depends on where the previous run stopped - and a suite whose
# result depends on what ran before it is not a result. The manifest fixes the order
# and the membership of every chunk in a file that is committed, so any machine can
# reproduce the same run, and the aggregate is only reported when every chunk in the
# manifest has a result.
#
# Usage:
#   scripts/run-suite-manifest.sh --write        # (re)write tests/suite-manifest.json
#   scripts/run-suite-manifest.sh <database-url> # run every chunk not yet recorded
#   scripts/run-suite-manifest.sh --report <db>  # print the aggregate from what is recorded
#
# State and logs: /tmp/suite-manifest/<db>/{state.jsonl,chunk-NN.log}
#
# ONE DATABASE, ONE RUN. An ad-hoc pytest session must never be pointed at a database a
# chunk run is using. The test session's start sweeps connections left idle in a
# transaction - which is right, because a connection holding row locks poisons the next
# test - and that sweep does not know whose connection it is ending, so it kills the
# chunk run's connections mid-test. Measured 21 Dec 2026: four tests in three chunks died
# with asyncpg "Connection..." and none of them was a product defect; the cause was a
# second pytest session on the same database. Give an ad-hoc session its own database,
# created and dropped for it, or wait for the chunk run to finish.
set -uo pipefail

API_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST="$API_DIR/tests/suite-manifest.json"
SIZE="${CHUNK_SIZE:-12}"

if [ "${1:-}" = "--write" ]; then
  # A manifest packed from measurements is not replaced by a file count: that
  # would silently drop the measurements the partition was built from.
  if [ -f "$MANIFEST" ] && grep -q '"packed_by": "measured-time"' "$MANIFEST" && [ "${2:-}" != "--force" ]; then
    echo "manifest is packed by measured time; pass --write --force to replace it" >&2
    exit 2
  fi
  python3 - "$API_DIR" "$MANIFEST" "$SIZE" <<'PY'
import json, sys
from pathlib import Path
api = Path(sys.argv[1]); out = Path(sys.argv[2]); size = int(sys.argv[3])
# RECURSIVE, and relative to tests/. The first version globbed tests/test_*.py without
# recursing, so the 19 files under tests/catalog and tests/licensing were never in the
# manifest at all - 180 tests the 22-chunk runner could not see, and its totals were
# quoted as if they were the suite. The runner prefixes "tests/" when it resolves an
# entry, so a path relative to tests/ works for a flat file and a nested one alike.
tests = api / "tests"
files = sorted(
    p.relative_to(tests).as_posix()
    for p in tests.rglob("test_*.py")
    if "__pycache__" not in p.parts
)
chunks = [files[i:i + size] for i in range(0, len(files), size)]
out.write_text(json.dumps({"size": size, "files": files, "chunks": chunks}, indent=1) + "\n")
print(f"manifest: {len(files)} file(s) in {len(chunks)} chunk(s) -> {out}")
PY
  exit 0
fi

DSN="${1:?usage: run-suite-manifest.sh <database-url> | --write | --report <database-url>}"
REPORT_ONLY=0
if [ "$DSN" = "--report" ]; then REPORT_ONLY=1; DSN="${2:?usage: --report <database-url>}"; fi
DB_NAME="$(basename "${DSN%%\?*}")"
OUT="/tmp/suite-manifest/$DB_NAME"
mkdir -p "$OUT"
STATE="$OUT/state.jsonl"
touch "$STATE"

python3 - "$MANIFEST" "$STATE" "$REPORT_ONLY" <<'PY' > "$OUT/plan.txt"
import json, sys
m = json.load(open(sys.argv[1])); state = sys.argv[2]; report_only = sys.argv[3] == "1"
done = set()
for line in open(state):
    try:
        r = json.loads(line)
    except json.JSONDecodeError:
        continue
    if r.get("chunk") is not None and r.get("completed"):
        done.add(int(r["chunk"]))
todo = [i for i in range(len(m["chunks"])) if i not in done]
print(json.dumps({"todo": [] if report_only else todo, "done": sorted(done), "total": len(m["chunks"])}))
PY
TODO="$(python3 -c "import json;print(' '.join(str(i) for i in json.load(open('$OUT/plan.txt'))['todo']))")"

export PYTHONPATH="$API_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
export TEST_DATABASE_URL="$DSN"

# THE SERVER BINARIES, OR NO RUN. Without them on PATH the cluster tests do not fail -
# they SKIP, with a module-level skipif that reads "needs PostgreSQL server binaries",
# and a skip in a chunked run is indistinguishable from a pass in the totals. That is
# how a restore proof became seven skips on a runner whose numbers were quoted. So the
# runner refuses to start rather than produce a green that measured less than the suite.
PGBIN="${PGBIN:-/tmp/pgb17/bin}"
if [ ! -x "$PGBIN/initdb" ]; then
  echo "runner: no PostgreSQL server binaries at $PGBIN (no initdb)." >&2
  echo "runner: tests that start a cluster would SKIP, not fail, and a skip is not a pass - so this run does not start." >&2
  echo "runner: set PGBIN to a PostgreSQL 17 bin directory." >&2
  exit 1
fi
export PATH="$PGBIN:$PATH"
export LD_LIBRARY_PATH="$PGBIN/../lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PG_BIN_DIR="$PGBIN"
export PYTEST_ADDOPTS="${PYTEST_ADDOPTS:--q -p no:cacheprovider}"

# ONE RUNNER PER DATABASE, ENFORCED, NOT REMEMBERED.
#
# On 21 Dec two invocations of this script ran at once against one database - the second
# started from another shell while the first was still working - and each one's connections
# were the other's "leak": 88 guard failures across three chunks, every one of them blaming a
# test that had done nothing wrong. The rule "one database, one run" was already written down
# and was still broken twice, because a rule in a document does not stop a second shell.
#
# The lock is the state directory itself: a run owns <state>/run.lock for its lifetime, and a
# second run refuses rather than sharing. flock is released by the kernel when the process
# dies, so a killed run cannot leave a lock behind and block the next one.
STATE_DIR="$(dirname "$STATE")"
mkdir -p "$STATE_DIR"
exec 9>"$STATE_DIR/run.lock"
if ! flock -n 9; then
  echo "REFUSING TO RUN: another suite run holds $STATE_DIR/run.lock." >&2
  echo "  One database, one run. Two runs on one database make each other's connections" >&2
  echo "  look like leaks, and the reds land on tests that did nothing wrong. Wait for it," >&2
  echo "  or run against another database." >&2
  exit 75
fi

# One chunk per invocation by default: the shell ceiling here is two minutes and a
# single chunk can exceed it. Making each call do a bounded amount of work is what
# lets a resumed run still be a fixed-order run - the manifest decides the order, not
# the ceiling. MAX_CHUNKS raises it on a machine without that ceiling.
LIMIT="${MAX_CHUNKS:-1}"
count=0
for i in $TODO; do
  if [ "$count" -ge "$LIMIT" ]; then break; fi
  count=$((count + 1))
  # A chunk entry is either a file name or a node id. Both resolve the same way -
  # the node id already carries its file - so one rule serves the file-count
  # manifest and the measured-time one that splits a slow file into its tests.
  files="$(python3 -c "import json;m=json.load(open('$MANIFEST'));print(' '.join('tests/'+f for f in m['chunks'][$i]))")"
  entries="$(python3 -c "import json;m=json.load(open('$MANIFEST'));c=m['chunks'][$i];print(len(c))")"
  log="$OUT/chunk-$(printf '%02d' "$i").log"
  echo "chunk $i: $entries entry(ies) -> $log"
  xml="$OUT/chunk-$(printf '%02d' "$i").xml"
  # The terminal summary line is suppressed in this environment, so the counts come
  # from pytest's own junit xml rather than from scraping a summary that is not
  # printed. A count taken from a log that never had the line would be zero.
  ( cd "$API_DIR" && python -m pytest $files --junit-xml="$xml" ) > "$log" 2>&1
  rc=$?
  python3 - "$STATE" "$i" "$rc" "$log" "$xml" <<'PY'
import json, os, sys
import xml.etree.ElementTree as ET
state, chunk, rc, log, xml = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5]
p = f = 0
completed = os.path.exists(xml)
if completed:
    root = ET.parse(xml).getroot()
    suites = [root] if root.tag == "testsuite" else list(root)
    for suite in suites:
        p += int(suite.get("tests", 0)) - int(suite.get("failures", 0)) - int(suite.get("errors", 0)) - int(suite.get("skipped", 0))
        f += int(suite.get("failures", 0)) + int(suite.get("errors", 0))
with open(state, "a") as fh:
    fh.write(json.dumps({"chunk": chunk, "rc": rc, "passed": p, "failed": f, "completed": completed, "log": log}) + "\n")
print(f"  rc={rc} passed={p} failed={f}")
PY
done

python3 - "$STATE" "$OUT/plan.txt" "$MANIFEST" <<'PY'
import json, sys
state, plan, manifest = sys.argv[1], json.load(open(sys.argv[2])), json.load(open(sys.argv[3]))
rows = [json.loads(l) for l in open(state) if l.strip()]
by_chunk = {}
for r in rows:
    if r.get("completed"):
        by_chunk[r["chunk"]] = r
total, done = len(manifest["chunks"]), len(by_chunk)
passed = sum(r["passed"] for r in by_chunk.values())
failed = sum(r["failed"] for r in by_chunk.values())
# A MANIFEST HAS TWO SHAPES AND THE REPORT MUST READ BOTH. The file-count one carries
# "size" (files per chunk); the measured-time one packs by seconds and has no fixed size,
# so reading manifest['size'] unconditionally raised KeyError: 'size' and killed the run
# AFTER its chunk had passed - measured 21 Dec: chunk 0 green with 211 passed, then a
# traceback, and a resumed run that could only ever do one chunk per invocation.
if "size" in manifest:
    packing = f"{manifest['size']} file(s) per chunk"
else:
    packing = "packed by measured time"
print(f"\nmanifest: {total} chunk(s), {len(manifest['files'])} file(s) total ({packing})")
print(f"recorded: {done}/{total} chunk(s), {passed} test(s) passed, {failed} test(s) failed")
if done < total:
    print(f"INCOMPLETE: chunks still to run: {sorted(set(range(total)) - set(by_chunk))}")
    sys.exit(2)
print("COMPLETE" if failed == 0 else "FAILED")
sys.exit(0 if failed == 0 else 1)
PY
