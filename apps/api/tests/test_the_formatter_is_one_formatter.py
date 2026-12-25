"""ONE FORMATTER, OR TWO GATES THAT DISAGREE ABOUT THE SAME FILE.

On 25 Dec 2026 a batch passed every preflight step and failed the queue check: the new Python files
were formatted with ruff, the preflight had no Python format step at all, and the queue check runs
black. Two gates, one question, two answers - the same class as an instrument reading a different
copy than the one that ships.

This test holds the two commands together and proves both sides do something: a deliberately
mis-formatted file must fail the command the queue check runs, and a formatted one must pass.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
QUEUE_CHECK = ROOT / ".github" / "workflows" / "queue-check.yml"
PREFLIGHT = ROOT / "tools" / "preflight" / "land.sh"

#: The command the queue check runs over the API. It is the authority: that is the gate that ships.
QUEUE_COMMAND = "python -m black --check src tests"


def test_the_queue_check_still_runs_that_command() -> None:
    assert QUEUE_COMMAND in QUEUE_CHECK.read_text(encoding="utf-8"), (
        "the queue check no longer runs the command this test pins; update the preflight and this "
        "test together rather than letting the two drift"
    )


def test_the_preflight_runs_the_same_formatter() -> None:
    text = PREFLIGHT.read_text(encoding="utf-8")
    assert "black --check src tests" in text, (
        "the preflight does not run the formatter the queue check runs, so a batch can pass one "
        "gate and fail the other"
    )


def _black_check(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the interpreter running this test, on a file it made
        [sys.executable, "-m", "black", "--check", str(path)],
        capture_output=True,
        text=True,
        cwd=ROOT / "apps" / "api",
        timeout=120,
    )


@pytest.mark.parametrize(
    ("source", "should_pass"),
    [
        ('x = {"a": 1}\n', True),
        ('x = {"a": 1,\n  "b": 2}\n', False),
    ],
)
def test_the_command_separates_formatted_from_misformatted(
    tmp_path: Path, source: str, should_pass: bool
) -> None:
    """A negative that proves the check is not a no-op: black must reject the bad one."""
    target = tmp_path / "sample.py"
    target.write_text(source, encoding="utf-8")
    result = _black_check(target)
    assert (result.returncode == 0) is should_pass, result.stdout + result.stderr


def test_the_pinned_versions_agree() -> None:
    """Both gates pin black; a version skew would make them disagree about the same file."""
    versions = set()
    for path in (QUEUE_CHECK, PREFLIGHT):
        text = path.read_text(encoding="utf-8")
        versions |= set(re.findall(r"black==(\d+\.\d+\.\d+)", text))
    assert len(versions) <= 1, f"the two gates pin different black versions: {sorted(versions)}"
