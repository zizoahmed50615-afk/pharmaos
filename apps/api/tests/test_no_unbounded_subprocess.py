"""No subprocess in the API may run without a deadline.

A child process with no timeout is a call that can block forever, and the caller
has no way to tell "slow" from "stuck". That is the same shape as the rehearsal
hang and the install hang earlier today: silence instead of a failure. The one
deliberate exception is the detached postgres start, which is meant to outlive
the process that launches it.

The scan is AST-based, and that is not a detail. It was a regular expression over
text with a fixed twelve-line window, which failed in both directions:

  * a false positive - the initdb locale probe in gate_environment.py passes
    `timeout=120` eighteen lines below the call, because its argument list is
    eleven elements long, so the window ended first and a bounded call was
    reported as unbounded;
  * a false negative behind it - a `timeout=` belonging to a DIFFERENT call
    thirteen lines down would have satisfied the check for the wrong one.

Parsing the call node and asking whether it carries a `timeout` keyword cannot be
fooled either way: the keyword either belongs to that call or it does not.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

SPAWNERS = {"run", "check_output", "call", "check_call", "Popen"}

# file name -> substring that identifies the intentional exception
ALLOWED = {
    "backup_service.py": "postgres",  # detached server start, outlives its parent
}


def _is_spawn(node: ast.Call) -> bool:
    """True for subprocess.run(...) and friends, however the module is imported."""
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr not in SPAWNERS:
        return False
    owner = func.value
    if isinstance(owner, ast.Name):
        return owner.id == "subprocess"
    # subprocess.<something>.run is not a spawner; anything else here is not ours.
    return False


def _call_sites() -> list[tuple[Path, int, ast.Call, str]]:
    sites: list[tuple[Path, int, ast.Call, str]] = []
    for path in sorted(SRC.rglob("*.py")):
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_spawn(node):
                segment = ast.get_source_segment(source, node) or ""
                sites.append((path, node.lineno, node, segment))
    return sites


def _has_timeout(node: ast.Call) -> bool:
    return any(keyword.arg == "timeout" for keyword in node.keywords)


def test_the_scan_finds_the_subprocess_calls() -> None:
    sites = _call_sites()
    assert len(sites) >= 5, f"expected the API to spawn PostgreSQL tools, found {len(sites)}"


def test_every_subprocess_call_has_a_timeout() -> None:
    missing: list[str] = []
    for path, line, node, segment in _call_sites():
        if _has_timeout(node):
            continue
        allowed = ALLOWED.get(path.name)
        if allowed and allowed in segment:
            continue
        missing.append(f"{path.relative_to(SRC.parent)}:{line}")
    assert not missing, (
        "these calls can wait forever and the caller cannot tell a hang from slow work: "
        f"{missing}"
    )


def test_the_scan_sees_a_timeout_far_below_the_call() -> None:
    """The false positive that made this AST-based, pinned as a regression.

    A call whose keyword arguments are spread over many lines is still bounded, and
    the old text window said it was not. Parsed, the timeout belongs to the call
    however far down the argument list it sits.
    """
    source = (
        "import subprocess\n"
        "def f():\n"
        "    return subprocess.run(\n"
        "        [\n"
        "            'initdb',\n"
        "            '-D', 'x',\n"
        "            '-U', 'probe',\n"
        "            '-A', 'trust',\n"
        "            '-E', 'UTF8',\n"
        "            '--locale-provider=icu',\n"
        "            '--icu-locale=ar-EG',\n"
        "        ],\n"
        "        capture_output=True,\n"
        "        text=True,\n"
        "        check=False,\n"
        "        timeout=120,\n"
        "    )\n"
    )
    tree = ast.parse(source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _is_spawn(n)]
    assert len(calls) == 1
    assert _has_timeout(calls[0]), "a timeout eighteen lines below the call was not seen"


def test_the_scan_sees_an_unbounded_call() -> None:
    """The other direction: no timeout keyword means unbounded, wherever it is written."""
    source = "import subprocess\ndef f():\n    return subprocess.run(['pg_dump', 'x'])\n"
    tree = ast.parse(source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _is_spawn(n)]
    assert len(calls) == 1
    assert not _has_timeout(calls[0])
