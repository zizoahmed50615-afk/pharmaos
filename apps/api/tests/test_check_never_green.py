"""The never-green list names a test whose assertion may never have run, and never fails a sweep.

The defect this pins is chunk 24 on 30 Dec 2026: a test red on every sweep anyone could remember,
whose named assertion had never evaluated because the first failure sat four lines above it. The
instrument that finds the next one reads the verdict record the gate already writes, so what it
must get right is the READING, not the gate: which tests appear in nothing but red lines, in what
order, and what clears one.

No database and no pytest subprocess: every case here is a handful of verdict files written to a
temporary directory, in the shape the record writes them.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

API = Path(__file__).resolve().parent.parent

GREEN = "green"
RED = "red"


def _load() -> ModuleType:
    path = API / "scripts/check-never-green.py"
    spec = importlib.util.spec_from_file_location("check_never_green", path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    # REGISTERED BEFORE IT RUNS, because the script declares dataclasses: a dataclass looks its own
    # module up in sys.modules while the class body is being processed, and an unregistered module
    # makes that lookup return None. The other _load helpers in this suite load scripts without
    # dataclasses and do not need this line; this one does.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _verdict(directory: Path, sha: str, colour: str, written: str, reds: list[str]) -> None:
    """One verdict file, in the shape record_gate_verdict.py writes."""
    lines = [sha]
    if colour == GREEN:
        lines.append(f"# Recorded by the CI run that certified this commit, at {written}Z.")
        lines.append("# The gate's own closing line, verbatim: api gate: COMPLETE - 2 of 2 chunks")
        lines.append("verdict: green")
        name = f"{sha}.green.txt"
    else:
        lines.append(f"# Written {written}.000000+00:00 by the run that completed the sweep.")
        lines.append("verdict: red")
        lines.extend(
            f"red: {chunk} (FAILED {node})" for chunk, node in (r.split(" ", 1) for r in reds)
        )
        name = f"{sha}.txt"
    (directory / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40
SHA_D = "d" * 40
SHA_E = "e" * 40
NODE = "tests/test_money.py::test_the_ledger_agrees"


def test_a_test_red_on_every_sweep_it_appears_in_is_named(tmp_path: Path) -> None:
    check = _load()
    _verdict(tmp_path, SHA_A, RED, "2026-12-29T10:00:00", [f"24 {NODE}"])
    _verdict(tmp_path, SHA_B, RED, "2026-12-30T10:00:00", [f"24 {NODE}"])
    candidates, read, ever_red = check.never_green(check.from_dir(tmp_path))
    assert read == 2
    assert ever_red == 1
    assert [c.node for c in candidates] == [NODE]
    assert candidates[0].sweeps == 2
    assert candidates[0].last.sha == SHA_B, "the last failing line must come from the latest sweep"
    assert candidates[0].last_chunk == "24"
    assert "NEVER GREEN" in check.render(candidates, read, ever_red)


def test_one_red_sweep_is_not_a_candidate(tmp_path: Path) -> None:
    """A single red is what a red test is for; masking needs a history."""
    check = _load()
    _verdict(tmp_path, SHA_A, RED, "2026-12-29T10:00:00", [f"24 {NODE}"])
    candidates, read, ever_red = check.never_green(check.from_dir(tmp_path))
    assert (candidates, read, ever_red) == ([], 1, 1)
    assert "none." in check.render(candidates, read, ever_red)


def test_a_later_green_sweep_clears_it(tmp_path: Path) -> None:
    check = _load()
    _verdict(tmp_path, SHA_A, RED, "2026-12-29T10:00:00", [f"24 {NODE}"])
    _verdict(tmp_path, SHA_B, RED, "2026-12-30T10:00:00", [f"24 {NODE}"])
    _verdict(tmp_path, SHA_C, GREEN, "2026-12-30T12:00:00", [])
    candidates, _, _ = check.never_green(check.from_dir(tmp_path))
    assert candidates == [], "a sweep that went fully green passed the test or skipped it"


def test_a_green_sweep_before_the_first_red_does_not_clear_it(tmp_path: Path) -> None:
    """The clearing sweep has to be LATER; an older green says nothing about a newer red."""
    check = _load()
    _verdict(tmp_path, SHA_C, GREEN, "2026-12-28T10:00:00", [])
    _verdict(tmp_path, SHA_A, RED, "2026-12-29T10:00:00", [f"24 {NODE}"])
    _verdict(tmp_path, SHA_B, RED, "2026-12-30T10:00:00", [f"24 {NODE}"])
    candidates, _, _ = check.never_green(check.from_dir(tmp_path))
    assert [c.node for c in candidates] == [NODE]


def test_order_comes_from_the_written_time_and_not_the_filename(tmp_path: Path) -> None:
    """The defect this rules out: verdict files are named by sha, which sorts alphabetically.

    The green here is named with the FIRST sha and written LAST. Ordered by name it would look
    older than the reds and the test would be reported as never green - which it is not.
    """
    check = _load()
    _verdict(tmp_path, SHA_A, GREEN, "2026-12-30T20:00:00", [])
    _verdict(tmp_path, SHA_E, RED, "2026-12-30T10:00:00", [f"24 {NODE}"])
    _verdict(tmp_path, SHA_D, RED, "2026-12-30T12:00:00", [f"24 {NODE}"])
    candidates, _, _ = check.never_green(check.from_dir(tmp_path))
    assert candidates == []


def test_a_regression_after_a_green_sweep_is_not_a_candidate(tmp_path: Path) -> None:
    check = _load()
    _verdict(tmp_path, SHA_A, RED, "2026-12-29T10:00:00", [f"24 {NODE}"])
    _verdict(tmp_path, SHA_B, GREEN, "2026-12-29T12:00:00", [])
    _verdict(tmp_path, SHA_C, RED, "2026-12-30T10:00:00", [f"24 {NODE}"])
    candidates, _, _ = check.never_green(check.from_dir(tmp_path))
    assert candidates == [], "a test that passed once and broke again is a regression, not a mask"


def test_a_file_that_is_not_a_verdict_is_not_counted(tmp_path: Path) -> None:
    """A claim file or a stray note sits in the same directory and must not become a sweep."""
    check = _load()
    (tmp_path / "README.md").write_text("nothing here is a verdict\n", encoding="utf-8")
    (tmp_path / "not-a-verdict.txt").write_text("no sha on the first line\n", encoding="utf-8")
    _verdict(tmp_path, SHA_A, RED, "2026-12-29T10:00:00", [f"24 {NODE}"])
    candidates, read, ever_red = check.never_green(check.from_dir(tmp_path))
    assert (read, ever_red, candidates) == (1, 1, [])


def test_the_check_never_fails_the_sweep_it_runs_in(tmp_path: Path) -> None:
    """It is a question for a person, not a verdict: a failing exit would become one more red."""
    check = _load()
    _verdict(tmp_path, SHA_A, RED, "2026-12-29T10:00:00", [f"24 {NODE}"])
    _verdict(tmp_path, SHA_B, RED, "2026-12-30T10:00:00", [f"24 {NODE}"])
    assert check.main(["--dir", str(tmp_path)]) == 0


def test_an_unreadable_record_says_so_and_never_says_none(tmp_path: Path) -> None:
    """The worst answer this instrument can give is a confident "none" from a ref it never read."""
    check = _load()
    missing = tmp_path / "not-there"
    assert check.from_dir(missing) is None
    printed = check.unreadable(str(missing))
    assert "could not read" in printed
    assert "none" not in printed.split("says nothing")[0].lower()
    assert check.main(["--dir", str(missing)]) == 0


def test_a_missing_record_ref_is_not_reported_as_a_clean_record(tmp_path: Path) -> None:
    """A clone that never fetched the record ref must not read as "every test has passed"."""
    check = _load()
    assert check.from_ref(tmp_path, "refs/heads/api-gate-record") is None
