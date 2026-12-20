"""Every NSIS variable we use must be one NSIS 3.0.4.1 actually defines.

electron-builder builds the Windows installer with NSIS 3.0.4.1 and treats
warnings as errors, so an unknown constant is a hard build failure, not a
cosmetic one: `warning 6000: unknown variable/constant "COMMONAPPDATA..."` stopped
the installer compiling because $COMMONAPPDATA does not exist in that version.
Neither ruff nor mypy can see a NSIS constant, which is how that reached CI.

The lesson generalises: reach the common folders through the shell context
(SetShellVarContext all makes $APPDATA resolve to the common application data),
and never bake a path into a message string.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SKIP_DIRS = {".git", "node_modules", "pgdata", "dist", "build", "__pycache__"}

# Documented NSIS 3.x variables (not a superset: adding a name here weakens the
# check, so a name is only listed when NSIS 3.0.4.1 defines it).
NSIS_VARIABLES = {
    "INSTDIR",
    "OUTDIR",
    "CMDLINE",
    "LANGUAGE",
    "PROGRAMFILES",
    "PROGRAMFILES32",
    "PROGRAMFILES64",
    "COMMONFILES",
    "COMMONFILES32",
    "COMMONFILES64",
    "DESKTOP",
    "EXEDIR",
    "EXEFILE",
    "EXEPATH",
    "WINDIR",
    "SYSDIR",
    "TEMP",
    "STARTMENU",
    "SMPROGRAMS",
    "SMSTARTUP",
    "QUICKLAUNCH",
    "DOCUMENTS",
    "SENDTO",
    "RECENT",
    "FAVORITES",
    "MUSIC",
    "PICTURES",
    "VIDEOS",
    "NETHOOD",
    "FONTS",
    "TEMPLATES",
    "APPDATA",
    "LOCALAPPDATA",
    "PROFILE",
    "ADMINTOOLS",
    "RESOURCES",
    "RESOURCES_LOCALIZED",
    "CDBURN_AREA",
    "HWNDPARENT",
    "PLUGINSDIR",
    "INTERNET_CACHE",
    "COOKIES",
    "HISTORY",
    "R0",
    "R1",
    "R2",
    "R3",
    "R4",
    "R5",
    "R6",
    "R7",
    "R8",
    "R9",
}

VARIABLE_USE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
DECLARED = re.compile(r"^\s*Var\s+(?:/GLOBAL\s+)?([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)


def _scripts() -> list[Path]:
    found: list[Path] = []
    for suffix in (".nsh", ".nsi"):
        for path in REPO_ROOT.rglob(f"*{suffix}"):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            found.append(path)
    return sorted(found)


def _code(text: str) -> str:
    """Drop NSIS comments; they carry prose, and prose may quote a constant."""
    return "\n".join(line.split(";", 1)[0] for line in text.splitlines())


def test_installer_scripts_exist_to_check() -> None:
    assert _scripts(), "no .nsh or .nsi found; this guard would pass on an empty set"


def test_every_nsis_variable_is_defined_by_nsis_3_0_4_1() -> None:
    scripts = _scripts()
    declared: set[str] = set()
    for path in scripts:
        declared.update(
            DECLARED.findall(_code(path.read_text(encoding="utf-8-sig", errors="replace")))
        )

    unknown: list[str] = []
    for path in scripts:
        for name in sorted(
            set(VARIABLE_USE.findall(_code(path.read_text(encoding="utf-8-sig", errors="replace"))))
        ):
            if name in NSIS_VARIABLES or name in declared:
                continue
            unknown.append(f"{path.relative_to(REPO_ROOT)}: ${name}")
    assert not unknown, (
        "these NSIS variables are not defined by NSIS 3.0.4.1 and will fail the "
        f"installer build (warning 6000 is an error there): {unknown}"
    )


def test_no_installer_message_bakes_in_a_shell_path() -> None:
    """A path in a MessageBox string is compiled, not resolved, so a wrong
    constant breaks the build and a right one shows a stale path."""
    offenders: list[str] = []
    for path in _scripts():
        for number, line in enumerate(
            path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1
        ):
            if "MessageBox" not in line:
                continue
            if re.search(r"\$[A-Za-z_][A-Za-z0-9_]*\\", line):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{number}")
    assert not offenders, f"MessageBox strings must not embed a shell path: {offenders}"
