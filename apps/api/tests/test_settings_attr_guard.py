"""No code may read a settings attribute that Settings does not declare.

A `getattr(settings, "name", default)` cannot fail and cannot be type-checked, so a field that
was never added reads as a working guard that can never fire: a value that looks configurable
and is not. Two did, both in the compliance path.

  - `eda_tt_api_base`: the EDA factory's "configured" branch could never be reached, so its
    refusing HTTP adapter could never be selected.
  - `eta_national_id_threshold`: a comment said the buyer national-ID threshold was a setting
    and "never hard-coded here", while the value was in fact fixed at 150000 EGP.

The scan is over the syntax tree, not the text: a docstring that quotes the old shape is
documentation, not a read, and a check that cannot tell them apart would fail on its own
explanation.
"""

from __future__ import annotations

import ast
from pathlib import Path

from pharmaos_api.config import Settings

SRC = Path(__file__).resolve().parents[1] / "src"

#: The names this codebase binds settings to before a getattr.
_SETTINGS_NAMES = {"settings", "s"}


def _settings_reads(tree: ast.AST) -> list[tuple[int, str]]:
    """Every `getattr(<settings>, "<name>", ...)` in a module: (line, attribute name)."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id != "getattr" or len(node.args) < 2:
            continue
        name = node.args[1]
        if not (isinstance(name, ast.Constant) and isinstance(name.value, str)):
            continue
        target = node.args[0]
        is_settings = (
            (isinstance(target, ast.Name) and target.id in _SETTINGS_NAMES)
            or (
                isinstance(target, ast.Call)
                and isinstance(target.func, ast.Name)
                and target.func.id == "get_settings"
            )
            or (isinstance(target, ast.Attribute) and target.attr == "_settings")
        )
        if is_settings:
            found.append((node.lineno, name.value))
    return found


def test_every_settings_attribute_read_by_name_is_a_declared_field() -> None:
    declared = set(Settings.model_fields)
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        for lineno, name in _settings_reads(ast.parse(path.read_text(encoding="utf-8"))):
            if name not in declared:
                offenders.append(f"{path.relative_to(SRC)}:{lineno} reads settings.{name}")
    assert not offenders, "settings attributes that Settings does not declare:\n" + "\n".join(
        offenders
    )


def test_the_scan_sees_the_shape_it_was_written_for() -> None:
    """A scan that cannot see the real shape is decoration, so the shapes are asserted here."""
    source = """
x = getattr(get_settings(), "eta_national_id_threshold", "150000")
y = getattr(settings, 'eta_branch_code', None)
z = getattr(self._settings, "eta_api_url", None)
other = getattr(payload, "currency_code", None)
"""
    assert _settings_reads(ast.parse(source)) == [
        (2, "eta_national_id_threshold"),
        (3, "eta_branch_code"),
        (4, "eta_api_url"),
    ]


def test_a_docstring_quoting_the_old_shape_is_not_a_read() -> None:
    """The explanation of this defect must not fail the check that guards it."""
    source = '''
def f() -> None:
    """This used to be getattr(settings, "eda_tt_api_base", None), a field Settings never had."""
'''
    assert _settings_reads(ast.parse(source)) == []
