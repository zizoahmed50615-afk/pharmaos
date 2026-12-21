"""The two error-code registries are one registry, and nothing checked that.

`apps/api/src/pharmaos_api/errors.py` says in its first line that it is a mirror of
`packages/shared/errors.ts`, and the TypeScript file says the same thing back ("Kept
identical to apps/api/.../errors.py"). Both are hand-maintained lists. The only
existing check is `test_restore_rollback_error_code`, which looks up ONE code it was
written for, so a code added to the API and not to the mirror is a code the desktop
shell and the web client cannot name - the screen falls back to the general sentence
and nobody finds out until a pharmacist hits it.

What this pins is the SET, in both directions, name by name and value by value. A
code may be added to both files freely; what it forbids is the drift, and the drift
is what the two comments promise cannot happen.

Mutation: adding `NEW_THING: 'E-NEW-001'` to errors.ts only fails with
"only in packages/shared/errors.ts: NEW_THING='E-NEW-001'"; renaming a Python
attribute without renaming its mirror fails the same way with the name named.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
API_ERRORS = REPO / "apps/api/src/pharmaos_api/errors.py"
SHARED_ERRORS = REPO / "packages/shared/src/errors.ts"

CODE = re.compile(r"^E-[A-Z]{2,4}-\d{3}$")


def _python_registry() -> dict[str, str]:
    """Attribute name -> code, from the ErrorCode class body."""
    tree = ast.parse(API_ERRORS.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "ErrorCode":
            registry: dict[str, str] = {}
            for statement in node.body:
                if (
                    isinstance(statement, ast.Assign)
                    and isinstance(statement.value, ast.Constant)
                    and isinstance(statement.value.value, str)
                    and statement.value.value.startswith("E-")
                ):
                    for target in statement.targets:
                        if isinstance(target, ast.Name):
                            registry[target.id] = statement.value.value
            return registry
    raise AssertionError("ErrorCode class not found in errors.py")


def _typescript_registry() -> dict[str, str]:
    """Attribute name -> code, from the ERROR_CODES object literal."""
    source = SHARED_ERRORS.read_text(encoding="utf-8")
    start = source.index("ERROR_CODES")
    end = source.index("} as const;", start)
    body = source[start:end]
    return {
        name: code
        for name, code in re.findall(r"^\s{2}([A-Z][A-Z0-9_]*):\s*'(E-[A-Z]+-\d+)'", body, re.M)
    }


def test_both_registries_are_readable() -> None:
    """A reader that found nothing would make the comparison below vacuous."""

    python = _python_registry()
    typescript = _typescript_registry()

    assert len(python) >= 80, f"parsed only {len(python)} Python codes"
    assert len(typescript) >= 80, f"parsed only {len(typescript)} TypeScript codes"
    assert len(python) == len(_python_registry()), "the Python reader is not deterministic"


def test_the_two_registries_hold_the_same_codes() -> None:
    python = _python_registry()
    typescript = _typescript_registry()

    only_python = sorted(
        f"{name}={code}" for name, code in python.items() if typescript.get(name) != code
    )
    only_typescript = sorted(
        f"{name}={code}" for name, code in typescript.items() if python.get(name) != code
    )

    assert not only_python, "only in errors.py (the mirror cannot name it): " + ", ".join(
        only_python
    )
    assert (
        not only_typescript
    ), "only in packages/shared/errors.ts (the API cannot raise it): " + ", ".join(only_typescript)


def test_no_code_is_reused_and_every_code_is_well_formed() -> None:
    for label, registry in (
        ("errors.py", _python_registry()),
        ("errors.ts", _typescript_registry()),
    ):
        codes = list(registry.values())
        duplicates = sorted({code for code in codes if codes.count(code) > 1})
        assert not duplicates, f"{label} reuses codes: {duplicates}"
        malformed = sorted(code for code in codes if not CODE.match(code))
        assert not malformed, f"{label} has codes that do not fit E-XXX-000: {malformed}"
