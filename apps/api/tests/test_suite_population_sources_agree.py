"""The two components that decide the suite's population must agree about it.

`scripts/measure-suite.py` writes the manifest and `scripts/check-suite-population.py`
guards it. They compute the same set by different means, and they drifted: the writer
walked `tests/*.py` with `p.name` - no subdirectories, no path - while the guard walked
recursively, so 31 files under tests/catalog/ and tests/licensing/ were visible to the
check and invisible to the tool. The check was repaired when the bug was found; the
writer was not, which is how a guard ends up able to see files the tool cannot write.

Two components computing one population is exactly how they drift apart, so this asserts
they agree rather than trusting that they do. No database, no pytest subprocess: it
imports both walks and compares their output on the tree as it is.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

API = Path(__file__).resolve().parent.parent


def _load(relative: str) -> ModuleType:
    path = API / relative
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_writer_and_the_guard_name_the_same_population() -> None:
    """The writer walks the tree; the guard asks git. They must name the same files.

    The guard reads `git ls-files` rather than a walk, because a walk cannot tell a
    tracked file from a leftover and it missed nested files once already. The writer still
    walks, so this test is the place the two populations are held together.
    """
    writer = _load("scripts/measure-suite.py")
    guard = _load("scripts/check-suite-population.py")

    written = set(writer.files())
    guarded = set(guard.tracked_files())

    assert written == guarded, (
        "the manifest writer and the population guard disagree about the suite:\n"
        f"  in the writer, not the guard: {sorted(written - guarded)[:10]}\n"
        f"  in the guard, not the writer: {sorted(guarded - written)[:10]}"
    )


def test_neither_side_misses_a_file_in_a_subdirectory() -> None:
    """The specific defect: a walk that does not recurse, or one that keeps only the name."""
    guard = _load("scripts/check-suite-population.py")
    guarded = set(guard.tracked_files())
    nested = {name for name in guarded if "/" in name}
    assert nested, "the suite has subdirectories; a walk that sees none of them is not recursing"
    for name in sorted(nested)[:5]:
        assert (API / "tests" / name).is_file(), f"{name} is not a path relative to tests/"
