"""No error code reaches a client without being a member of the registry.

The registry is the contract: `packages/shared/src/errors.ts` and the web dictionary
are built from it, and a code that is not in it is a code no screen can translate -
the user gets the generic fallback sentence instead of "not enough stock in this
batch".

`ErrorCode.SOMETHING` is safe by construction: a name that does not exist raises at
import. A bare string is not. `raise ApiError("E-STK-404", 409)` compiles, passes
review, and fails in front of a pharmacist, and it is the shape an error picked up
from a payload, a queue message or a copied snippet arrives in. So the string
literals are checked, and so is every attribute the codebase reaches for.

Both scans read TOKENS rather than the syntax tree. The API uses 3.12-only generic
syntax (`def run_coro_sync[T](...)`), and a grammar-bound reader would either skip
that module or fail on it - a scanner that silently skips the file it cannot parse is
the defect this test exists to avoid. Tokens do not care about the grammar version.

The two scans are counted, not sampled: every .py under apps/api/src is read, and the
attribute count proves the walk reached the routers.

Mutation: `raise ApiError("E-NEW-999", 400)` anywhere under apps/api/src fails with
"code literal not in the registry: E-NEW-999 (path:line)"; `ErrorCode.STOCK_TOO_LOW`
fails with the attribute named.
"""

from __future__ import annotations

import ast
import re
import tokenize
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
API_SRC = REPO / "apps/api/src"
REGISTRY_FILE = API_SRC / "pharmaos_api/errors.py"

CODE_LITERAL = re.compile(r"^E-[A-Z]{2,4}-\d{3}$")


def _registry() -> dict[str, str]:
    tree = ast.parse(REGISTRY_FILE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "ErrorCode":
            return {
                statement.targets[0].id: statement.value.value
                for statement in node.body
                if isinstance(statement, ast.Assign)
                and isinstance(statement.value, ast.Constant)
                and isinstance(statement.value.value, str)
            }
    raise AssertionError("ErrorCode class not found")


def _sources() -> list[Path]:
    return sorted(
        path
        for path in API_SRC.rglob("*.py")
        if path != REGISTRY_FILE and "__pycache__" not in path.parts
    )


def _tokens(path: Path) -> list[tokenize.TokenInfo]:
    with path.open("rb") as handle:
        return list(tokenize.tokenize(handle.readline))


def _string_literals(path: Path) -> Iterator[tuple[int, str]]:
    for token in _tokens(path):
        if token.type != tokenize.STRING:
            continue
        try:
            value = ast.literal_eval(token.string)
        except (SyntaxError, ValueError):
            continue  # an f-string or a malformed literal: not a code, and not ours
        if isinstance(value, str):
            yield token.start[0], value


def _errorcode_attributes(path: Path) -> Iterator[tuple[int, str]]:
    tokens = _tokens(path)
    for index in range(len(tokens) - 2):
        head, dot, name = tokens[index : index + 3]
        if (
            head.type == tokenize.NAME
            and head.string == "ErrorCode"
            and dot.string == "."
            and name.type == tokenize.NAME
        ):
            yield name.start[0], name.string


def test_the_walk_reached_the_codebase() -> None:
    """The sample size is the assertion: a scan of three files proves nothing."""

    files = _sources()
    assert len(files) > 100, f"only {len(files)} modules under apps/api/src"
    # Every module must be readable as tokens, or the scan below has a blind spot.
    unreadable = []
    for path in files:
        try:
            _tokens(path)
        except (tokenize.TokenError, UnicodeDecodeError) as exc:
            unreadable.append(f"{path.relative_to(REPO)}: {exc}")
    assert not unreadable, "modules the scan cannot read: " + "; ".join(unreadable)


def test_every_code_literal_is_a_registry_member() -> None:
    known = set(_registry().values())
    offenders: list[str] = []
    for path in _sources():
        for line, value in _string_literals(path):
            if CODE_LITERAL.match(value) and value not in known:
                offenders.append(
                    f"code literal not in the registry: {value} "
                    f"({path.relative_to(REPO)}:{line})"
                )
    assert not offenders, "; ".join(offenders)


def test_every_errorcode_attribute_exists() -> None:
    names = set(_registry())
    offenders: list[str] = []
    references = 0
    for path in _sources():
        for line, attribute in _errorcode_attributes(path):
            references += 1
            if attribute not in names:
                offenders.append(
                    f"ErrorCode.{attribute} is not in the registry "
                    f"({path.relative_to(REPO)}:{line})"
                )
    assert references > 400, f"found only {references} ErrorCode.<NAME> references"
    assert not offenders, "; ".join(offenders)
