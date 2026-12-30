"""The recorded suite manifest names the suite that is actually on disk.

`tests/suite-manifest.json` is what `scripts/run-suite-manifest.sh` runs, chunk by
chunk, and resumes after a kill. It is HAND-MAINTAINED: `--write` refuses (exit 78)
because a manifest is a measured budget and the script cannot time the suite, so a new
test file is added to it by hand, in the chunk that holds files of similar cost, and
this test is what proves the hand edit was complete. Without that, the file is a
recorded fact about the tree that nothing re-checks. On 2026-12-17 it
listed 213 files while the tree held 234: twenty-one test files that the resumable
runner would never execute, with no line anywhere saying so. A test that never runs
is indistinguishable from a test that passes, and this file is the reason the other
239 can be trusted.

The rule is equality, not a floor: the manifest lists exactly the tree, the chunks
cover every file exactly once, and the count is plausible. Regenerating is one
command (`bash scripts/run-suite-manifest.sh --write`) and the failure message says so.

Mutation: adding any `tests/test_*.py` - at the top level OR one directory down -
without regenerating fails with the file named in "on disk but not in the manifest";
deleting a file it lists fails the other way round. The directory case is not
hypothetical: the writer and this guard were both blind to tests/catalog and
tests/licensing until 18 December 2026, and the pair of them agreeing was the reason
nobody saw it.
"""

from __future__ import annotations

import json
from pathlib import Path

TESTS = Path(__file__).resolve().parent
MANIFEST = TESTS / "suite-manifest.json"


def _on_disk() -> list[str]:
    """Every test file under tests/, at any depth, relative to tests/.

    This was `TESTS.glob("test_*.py")` with `path.name`, so the guard and the writer
    shared one blind spot: both saw only the files at the top level, agreed with each
    other, and went green while 19 files in tests/catalog and tests/licensing were in
    neither. A guard built on the same assumption as the thing it guards cannot catch
    that assumption - it can only confirm it. The set is relative to tests/ because
    that is the form the runner resolves ("tests/" + entry).
    """
    return sorted(
        path.relative_to(TESTS).as_posix()
        for path in TESTS.rglob("test_*.py")
        if "__pycache__" not in path.parts
    )


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_the_manifest_lists_exactly_the_suite() -> None:
    listed = sorted(_manifest().get("files", []))
    on_disk = _on_disk()
    assert len(on_disk) > 200, f"only {len(on_disk)} test files on disk - wrong directory?"

    missing_from_manifest = sorted(set(on_disk) - set(listed))
    stale_in_manifest = sorted(set(listed) - set(on_disk))
    detail = (
        f"on disk but not in the manifest: {missing_from_manifest}; "
        f"in the manifest but not on disk: {stale_in_manifest}. "
        "Add the missing ones to tests/suite-manifest.json by hand, in the chunk that holds "
        "files of similar cost, and delete the stale ones: run-suite-manifest.sh --write "
        "refuses to partition without timings (exit 78), and that refusal is correct."
    )
    assert not missing_from_manifest and not stale_in_manifest, detail
    # AND EVERY FILE IT LISTS IS IN A CHUNK, IN THE SAME TEST.
    #
    # On 28 Dec 2026 the API gate went red on test_the_chunks_cover_every_file_exactly_once
    # because test_bootstrap_password_gate.py was in "files" and in no chunk. The two invariants
    # were two tests, and a contributor adding a test file satisfied the one NAMED for the whole
    # suite by doing half of it: add the file to "files", watch this test pass, stop. A pair of
    # assertions that can be satisfied one at a time is not a partition check - it is two unrelated
    # assertions that happen to sit near each other. So the test that says "the manifest lists
    # exactly the suite" now also requires the manifest to say WHERE each file runs, and its failure
    # names the file and the fix.
    chunks = _manifest().get("chunks") or []
    chunked = {name for chunk in chunks for name in chunk}
    not_in_a_chunk = sorted(set(listed) - chunked)
    assert not not_in_a_chunk, (
        f"in the manifest's files but in no chunk: {not_in_a_chunk}. "
        "A file no chunk carries is a file the gate never runs. Add it to the chunk that "
        "holds files of similar cost, by hand - run-suite-manifest.sh --write refuses to "
        "partition without timings, and that refusal is correct."
    )


def test_the_chunks_cover_every_file_exactly_once() -> None:
    manifest = _manifest()
    chunks = manifest.get("chunks") or []
    assert chunks, "the manifest carries no chunks - run-suite-manifest.sh has nothing to run"
    flattened = [name for chunk in chunks for name in chunk]
    assert sorted(flattened) == sorted(
        manifest["files"]
    ), "the chunks are not a partition of the manifest's files"
    assert len(flattened) == len(set(flattened)), "a file appears in two chunks"
