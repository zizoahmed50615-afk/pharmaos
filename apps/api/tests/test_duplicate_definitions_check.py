"""The duplicate-definition check has three answers, and two of them are failures.

It exits 0 for a clean tree, 1 for a duplicate it found, and 2 when it could not read a file and so
could not judge the tree at all. The first version had two answers: a file that did not parse was
appended to the same list as the duplicates, and the summary said "duplicate definitions: 1 in 480
file(s)" for a tree whose only problem was one file the parser could not read. That is a confident
wrong answer where the honest one is "I could not tell", which is the defect the check exists
against, committed by the check itself. It was not hypothetical: run with an interpreter older than
the tree's syntax it reported a duplicate that does not exist.

So the parse failure is asserted here in the direction that matters - the message says the tree
could
not be read, and the duplicate count does not move.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
CHECK = REPO / "apps" / "api" / "scripts" / "check_duplicate_definitions.py"


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - resolved interpreter and path, fixed arguments
        [sys.executable, str(CHECK), str(root)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _could_not_read_count(stdout: str) -> int | None:
    """How many paths the check says it could not read, whatever words it uses to say it.

    THE COUNT IS THE CONTRACT AND THE SENTENCE IS NOT. This file used to assert the exact string
    "duplicate definitions: cannot tell - 1 file(s) did not parse", and on 30 Dec 2026 the script
    began saying "1 path(s) could not be read or parsed" - the check was sound at all three answers
    (clean, real duplicate, unparseable) and the test was the thing that had gone stale. A guard
    whose test watches its wording is a guard nobody is watching: improve the sentence and the test
    reports a red on a tree where the instrument works, which is the state that makes people stop
    reading it. So this reads the number the check names after "cannot tell", and nothing else.
    """
    match = re.search(r"cannot tell\b[^\n]*?\b(\d+)\b", stdout)
    return int(match.group(1)) if match else None


def test_a_clean_tree_is_zero_and_says_none(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text("def one() -> int:\n    return 1\n", encoding="utf-8")
    result = _run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "duplicate definitions: none in 1 file(s)" in result.stdout


def test_a_duplicate_is_one_and_names_both_lines(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text(
        "def handler() -> int:\n    return 1\n\n\ndef handler() -> int:\n    return 2\n",
        encoding="utf-8",
    )
    result = _run(tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "mod.py: handler defined at line 1 and again at line 5" in result.stdout
    assert "duplicate definitions: 1 in 1 file(s)" in result.stdout


def test_a_file_that_does_not_parse_is_two_and_not_a_duplicate(tmp_path: Path) -> None:
    (tmp_path / "broken.py").write_text("def half(\n", encoding="utf-8")
    result = _run(tmp_path)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "broken.py: cannot parse:" in result.stdout
    # The line that would have been a lie: a count of duplicates in a tree the check could not read.
    assert _could_not_read_count(result.stdout) == 1, result.stdout
    assert "duplicate definitions: 1 in" not in result.stdout
    assert "duplicate definitions: none" not in result.stdout


def test_an_unreadable_file_does_not_hide_the_duplicate_beside_it(tmp_path: Path) -> None:
    (tmp_path / "broken.py").write_text("def half(\n", encoding="utf-8")
    (tmp_path / "mod.py").write_text(
        "def handler() -> int:\n    return 1\n\n\ndef handler() -> int:\n    return 2\n",
        encoding="utf-8",
    )
    result = _run(tmp_path)
    assert result.returncode == 2, result.stdout + result.stderr
    # The duplicate is still reported, because it was still found - but the verdict is that the
    # tree could not be judged, not a count of what is in it.
    assert "mod.py: handler defined at line 1 and again at line 5" in result.stdout
    assert _could_not_read_count(result.stdout) == 1, result.stdout
    assert "duplicate definitions: 1 in" not in result.stdout


def test_the_parse_message_names_the_file_the_interpreter_could_not_read(tmp_path: Path) -> None:
    # PEP 695 generics: valid from 3.12, a SyntaxError before it. This is the shape of the real
    # failure - the tree parses, the interpreter does not understand it - and the message has to
    # name the file rather than the tree.
    (tmp_path / "modern.py").write_text(
        "def first[T](value: T) -> T:\n    return value\n", encoding="utf-8"
    )
    result = _run(tmp_path)
    if (
        sys.version_info  # noqa: UP036 - the branch documents the version floor; the interpreter cannot be older than 3.12 here
        >= (  # noqa: UP036 - the branch documents the version floor; the interpreter cannot be older than 3.12 here
            3,
            12,
        )
    ):  # noqa: UP036 - the branch documents the version floor; the interpreter cannot be older than 3.12 here
        pytest.skip("this interpreter parses PEP 695 syntax, so it cannot stand in for an old one")
    assert result.returncode == 2
    assert "modern.py: cannot parse:" in result.stdout


def test_an_overload_block_is_not_a_duplicate_and_a_real_second_def_still_is(
    tmp_path: Path,
) -> None:
    """THE CONTROL, BOTH WAYS.

    typing.overload declares signatures the implementation must satisfy; the stubs are never bound
    at
    runtime, so a module with two stubs and one implementation has ONE definition. Measured 28 Dec
    2026:
    hide_cost_fields gained two overloads and this check reported a duplicate on a module whose
    runtime
    has one function.

    The second half is the control for the skip: a real second definition AFTER an overload block
    must
    still be caught, or the skip has become a hole.
    """
    (tmp_path / "mod.py").write_text(
        "from typing import overload\n"
        "\n"
        "\n"
        "@overload\n"
        "def f(x: int) -> int: ...\n"
        "\n"
        "\n"
        "@overload\n"
        "def f(x: str) -> str: ...\n"
        "\n"
        "\n"
        "def f(x):\n"
        "    return x\n",
        encoding="utf-8",
    )
    result = _run(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "none" in result.stdout

    (tmp_path / "mod.py").write_text(
        "from typing import overload\n"
        "\n"
        "\n"
        "@overload\n"
        "def f(x: int) -> int: ...\n"
        "\n"
        "\n"
        "def f(x):\n"
        "    return x\n"
        "\n"
        "\n"
        "def f(x):\n"
        "    return x\n",
        encoding="utf-8",
    )
    result = _run(tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "f defined at line" in result.stdout
