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

# THE STATE FILE MUST PROVE IT MEASURED THIS TREE. Its rows are keyed on chunk number and carried
# no sha and no manifest hash, so a state file left by another tree was indistinguishable from this
# tree's own progress: on 22 Dec the a7d18baf rows were still in place when a run started on
# 5622fd55, and the loop would have exited in seconds reporting COMPLETE on a tree it never touched.
# A stale file is REFUSED, loudly, in words - never reset silently, because a silent reset is the
# same bug with better manners.
REPO_ROOT="$(cd "$API_DIR/../.." && pwd)"
HEAD_SHA="$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
MANIFEST_HASH="$(python3 -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "$MANIFEST")"
if [ -s "$STATE" ]; then
  python3 - "$STATE" "$HEAD_SHA" "$MANIFEST_HASH" <<'PY'
import json, sys
state, sha, mhash = sys.argv[1], sys.argv[2], sys.argv[3]
first = open(state, encoding='utf-8').readline().strip()
try:
    row = json.loads(first)
except json.JSONDecodeError:
    row = {}
h = row.get('header') if isinstance(row, dict) else None
if not h:
    print(f"REFUSING TO CONTINUE: {state} carries rows but no header.", file=sys.stderr)
    print("  It cannot say which tree or which manifest produced those rows, so a resumed run", file=sys.stderr)
    print("  cannot know whether the chunks it would skip were measured on this tree. Archive it", file=sys.stderr)
    print("  (mv it aside) and start a fresh state file, or check out the tree it belongs to.", file=sys.stderr)
    sys.exit(2)
if h.get('sha') != sha:
    print(f"REFUSING TO CONTINUE: {state} was recorded on {h.get('sha')}, and HEAD is {sha}.", file=sys.stderr)
    print("  Its chunk rows are measurements of another tree. Archive the file and start again:", file=sys.stderr)
    print(f"  mv {state} {state}.{h.get('sha')[:8]}.jsonl", file=sys.stderr)
    sys.exit(2)
if h.get('manifest_sha256') != mhash:
    print(f"REFUSING TO CONTINUE: {state} was recorded against manifest {h.get('manifest_sha256')[:16]}", file=sys.stderr)
    print(f"  and this run would use {mhash[:16]}. The chunks are not the same population, so the", file=sys.stderr)
    print("  totals would not be comparable. Archive the file and start again.", file=sys.stderr)
    sys.exit(2)
PY
  [ $? -ne 0 ] && exit 2
else
  python3 - "$STATE" "$HEAD_SHA" "$MANIFEST_HASH" <<'PY'
import json, sys
from datetime import datetime, timezone
state, sha, mhash = sys.argv[1], sys.argv[2], sys.argv[3]
with open(state, 'a', encoding='utf-8') as fh:
    fh.write(json.dumps({"header": {"sha": sha, "manifest_sha256": mhash,
                                    "created": datetime.now(timezone.utc).isoformat()}}) + "\n")
print(f"state header: sha {sha[:8]}, manifest {mhash[:16]}")
PY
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
  xml="$OUT/chunk-$(printf '%02d' "$i").xml"
  prog="$OUT/chunk-$(printf '%02d' "$i").progress.jsonl"
  meta="$OUT/chunk-$(printf '%02d' "$i").meta.json"
  echo "chunk $i: $entries entry(ies) -> $log"

  # A CHUNK IS WALKED IN PIECES, AND THE MANIFEST NEVER CHANGES. The shell ceiling here is two
  # minutes and a chunk can exceed it, so a step does as many tests as fit and records each one as
  # it finishes; the next step deselects what is already recorded and carries on. The alternative -
  # splitting the manifest into smaller chunks - would change the manifest hash, and that hash is
  # what makes these totals comparable with the run before them.
  #
  # IT ALSO FIXES A ROW THAT WAS A LIE. A chunk killed by the ceiling used to be recorded as a
  # measurement: on 22 Dec chunk 4 was cut short and written as `failed 44` with a 134-byte log,
  # because the row's `completed` was "a junit file exists" and the junit from an earlier attempt
  # was still there. Now the xml is removed first, and a row is written only when every test the
  # chunk collects has a recorded result.
  touch "$prog"
  # The node ids already recorded, one per line, turned into a bash array. A string of quoted
  # arguments was split by the shell a second time and pytest saw `]"` as a file name (rc=4,
  # chunk 1) - so the list is a file and the arguments are an array.
  python3 - "$prog" > "$OUT/chunk-$(printf '%02d' "$i").deselect.txt" <<'PYSEL'
import json, sys
seen, out = set(), []
for line in open(sys.argv[1], encoding='utf-8'):
    try:
        r = json.loads(line)
    except json.JSONDecodeError:
        continue
    n = r.get("nodeid")
    if n and n not in seen:
        seen.add(n)
        out.append(n)
for n in out:
    print(n)
PYSEL
  deselects=()
  while IFS= read -r nodeid; do
    [ -n "$nodeid" ] && deselects+=(--deselect "$nodeid")
  done < "$OUT/chunk-$(printf '%02d' "$i").deselect.txt"
  started=$(date +%s)
  rm -f "$xml"
  # shellcheck disable=SC2086
  collected="$OUT/chunk-$(printf '%02d' "$i").collected.txt"
  ( cd "$API_DIR" && SUITE_PROGRESS="$prog" SUITE_COLLECTED="$collected" \
      PYTHONPATH="scripts${PYTHONPATH:+:$PYTHONPATH}" \
      python -m pytest -p suite_progress $files ${deselects[@]+"${deselects[@]}"} --junit-xml="$xml" ) > "$log" 2>&1
  rc=$?
  ended=$(date +%s)
  elapsed=$((ended - started))
  python3 - "$meta" "$elapsed" <<'PY'
import json, os, sys
meta, secs = sys.argv[1], int(sys.argv[2])
d = {"seconds": 0, "steps": 0}
if os.path.exists(meta):
    try:
        d = json.load(open(meta, encoding='utf-8'))
    except json.JSONDecodeError:
        pass
d["seconds"] = d.get("seconds", 0) + secs
d["steps"] = d.get("steps", 0) + 1
json.dump(d, open(meta, 'w', encoding='utf-8'))
PY
  # THE ROW IS WRITTEN ONLY WHEN THE CHUNK IS WHOLE. Collected node ids come from pytest itself, so
  # "complete" is every test in the chunk has a recorded result - not "the runner stopped waiting".
  python3 - "$STATE" "$i" "$rc" "$log" "$xml" "$prog" "$meta" "$files" "$API_DIR" <<'PY'
import json, os, subprocess, sys
state, chunk, rc, log, xml, prog, meta, files, api_dir = (
    sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5],
    sys.argv[6], sys.argv[7], sys.argv[8], sys.argv[9])
records = []
for line in open(prog, encoding='utf-8'):
    try:
        records.append(json.loads(line))
    except json.JSONDecodeError:
        continue
outcome = {}
for r in records:
    n = r.get("nodeid")
    if not n:
        continue
    # A test's verdict is its call phase; a setup or teardown failure is a failure of that test.
    # The same rule as the plugin: a call-phase verdict, or a setup/teardown that failed, errored or
    # skipped. Without the skip here the plugin recorded eleven skips and this reader ignored them, so
    # the chunk reported 229 of 240 forever.
    if r.get("when") == "call" or r.get("outcome") in ("failed", "error", "skipped"):
        if n not in outcome or r.get("outcome") in ("failed", "error"):
            outcome[n] = r.get("outcome")
# THE POPULATION COMES FROM PYTEST, not from a `--collect-only -q` scrape: on this pytest that
# scrape prints per-file counts and no node ids, so the runner saw an empty population and reported
# NOT MEASURED over a chunk that had three real failures. The plugin writes the ids it collected,
# unioned across steps.
collected_path = prog.replace(".progress.jsonl", ".collected.txt")
ids = []
if os.path.exists(collected_path):
    ids = sorted({line.strip() for line in open(collected_path, encoding='utf-8') if line.strip()})
# A CHUNK THAT COLLECTS NOTHING IS NOT A MEASUREMENT. On 22 Dec a run whose pytest refused to start -
# "TEST_DATABASE_URL port must be 55444" - collected zero tests, recorded zero failures and would have
# written a row that said `completed: true` over an empty population. Every test in an empty chunk has
# a result, which is exactly how a vacuous truth gets into a record. Measured 22 Dec on chunk 4.
if not ids:
    print(f"  chunk {chunk}: NOT MEASURED - pytest collected no test (rc={rc}). Nothing written to the state file.")
    print(f"  its own log says why: {log}")
    sys.exit(0)
missing = [n for n in ids if n not in outcome]
# A CHUNK WHOSE TESTS ARE ALL RECORDED IS WHOLE, whatever this step's exit code was. A resumed step
# that finds nothing left to run exits 5 ("no tests ran"), and that is the success case, not an
# interruption: measured 22 Dec on chunk 1, where 112 of 112 were recorded and rc=5 was about to be
# reported as a failure.
if not missing:
    pass
elif rc not in (0, 1, 5):
    # A RUN THAT DID NOT FINISH IS NOT A RESULT EITHER. 0 and 1 are pytest's own verdicts (clean, and
    # tests failed) and 5 is "nothing left to run"; anything else is an interruption, a usage error or
    # a refusal, and the tests that did run are in the progress file for the next step to build on.
    print(f"  chunk {chunk}: INTERRUPTED at rc={rc} - {len(outcome)} test(s) recorded, nothing written to the state file")
    sys.exit(0)
passed = sum(1 for v in outcome.values() if v == "passed")
failed = sum(1 for v in outcome.values() if v in ("failed", "error"))
skipped = sum(1 for v in outcome.values() if v == "skipped")
m = json.load(open(meta, encoding='utf-8')) if os.path.exists(meta) else {"seconds": 0, "steps": 0}
if missing and rc in (0, 1, 5):
    print(f"  chunk {chunk}: NOT FINISHED in this step - {len(outcome)} of {len(ids)} test(s) recorded, "
          f"{len(missing)} to go; nothing written to the state file")
    print(f"  this step: rc={rc}, {m['seconds']}s over {m['steps']} step(s)")
    sys.exit(0)
row = {"chunk": chunk, "rc": rc, "passed": passed, "failed": failed, "skipped": skipped,
       "completed": True, "seconds": m["seconds"], "steps": m["steps"],
       "collected": len(ids), "log": log, "junit": os.path.exists(xml)}
with open(state, "a", encoding='utf-8') as fh:
    fh.write(json.dumps(row) + "\n")
print(f"  chunk {chunk}: COMPLETE rc={rc} passed={passed} failed={failed} skipped={skipped} "
      f"of {len(ids)} collected in {m['seconds']}s over {m['steps']} step(s)")
PY
done

python3 - "$STATE" "$OUT/plan.txt" "$MANIFEST" <<'PY'
import json, sys
state, plan, manifest = sys.argv[1], json.load(open(sys.argv[2])), json.load(open(sys.argv[3]))
rows = [json.loads(l) for l in open(state) if l.strip()]
by_chunk = {}
for r in rows:
    if r.get("completed") and r.get("chunk") is not None:
        by_chunk[r["chunk"]] = r
total, done = len(manifest["chunks"]), len(by_chunk)
passed = sum(r["passed"] for r in by_chunk.values())
failed = sum(r["failed"] for r in by_chunk.values())
skipped = sum(r.get("skipped", 0) for r in by_chunk.values())
seconds = sum(r.get("seconds", 0) for r in by_chunk.values())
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
print(f"recorded: {done}/{total} chunk(s), {passed} test(s) passed, {failed} test(s) failed, "
      f"{skipped} skipped, {seconds}s measured")
if done < total:
    print(f"INCOMPLETE: chunks still to run: {sorted(set(range(total)) - set(by_chunk))}")
    sys.exit(2)
print("COMPLETE" if failed == 0 else "FAILED")
sys.exit(0 if failed == 0 else 1)
PY
