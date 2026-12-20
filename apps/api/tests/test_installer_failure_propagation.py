"""The installer must not report success for work it did not do.

These are static guards over the Windows-only install path (NSIS include plus the
two PowerShell helpers). They cannot run the installer, but they can stop the
specific regression that cost a 51-minute silent hang: nsExec::Exec discarding
the helper's exit code, and a helper that ends in an unconditional `exit 0` with
every failure swallowed.

A revert of the fix must make this file fail; that is the whole point of it.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
INSTALLER = REPO_ROOT / "installer"
NSH = INSTALLER / "installer.nsh"
INSTALL_STEPS = INSTALLER / "install-steps.ps1"
UNINSTALL_STEPS = INSTALLER / "uninstall-steps.ps1"


def _read(path: Path) -> str:
    assert path.is_file(), f"{path} is missing"
    return path.read_text(encoding="utf-8")


def _code_lines(text: str) -> list[str]:
    # PowerShell comments start with #, NSIS comments with ;. Neither language
    # starts a meaningful line with either, so both are stripped.
    return [line for line in text.splitlines() if not line.lstrip().startswith(("#", ";"))]


def test_nsis_keeps_the_helper_exit_code() -> None:
    text = _read(NSH)
    assert "nsExec::ExecToLog" in text, "install/uninstall helper output must go to the log"
    assert not re.search(
        r"nsExec::Exec\s+'", "\n".join(_code_lines(text))
    ), "nsExec::Exec discards the exit code; use ExecToLog and Pop it"
    assert (
        text.count("Pop $0") >= 2
    ), "both the install and the uninstall helper must Pop their exit code"

    # Per invocation, not first-in-file. The installer runs three helpers - upgrade
    # stop (inside a macro), install steps, upgrade resume - and each exit code must be
    # captured and guarded. The old check compared the FIRST "Pop $0" with the FIRST
    # "Abort" in the whole file, and the upgrade-stop guard, which pops into $R8 and
    # lives at the macro's call site, legitimately comes before both (run 49408996655).
    code = _code_lines(text)

    # 1. Every helper invocation captures its exit code immediately.
    invocations = [i for i, line in enumerate(code) if "nsExec::ExecToLog" in line]
    assert invocations, "no helper invocation found"
    for index in invocations:
        following = code[index + 1 : index + 3]
        assert any(re.match(r"\s*Pop\s+\$", line) for line in following), (
            f"the helper run at line {index + 1} never pops its exit code: "
            f"{code[index].strip()}"
        )

    # 2. Every register that receives an exit code is compared to a failure. A macro
    #    pops into its parameter, so the registers that matter include the ones the
    #    macro is called with.
    registers = set(re.findall(r"^\s*Pop\s+(\$\w+|\$\{\w+\})\s*$", "\n".join(code), re.M))
    registers |= set(re.findall(r"!insertmacro\s+\w+\s+(\$\w+)", text))
    registers = {reg for reg in registers if not reg.startswith("${")}
    assert registers, "no exit-code register found"
    joined = "\n".join(code)
    for register in sorted(registers):
        assert re.search(re.escape(register) + r'\s*!=\s*"0"', joined), (
            f"{register} receives a helper's exit code but is never compared to a failure "
            f'("{register} != 0"), so a failed helper would be ignored'
        )

    # 3. Every Abort is the failure path: the nearest guard above it compares a register
    #    to a NON-zero code. An inverted guard (== "0") aborts a successful install and
    #    lets a failed one through, which is the regression this exists for.
    aborts = [i for i, line in enumerate(code) if re.search(r"\bAbort\b", line)]
    assert aborts, "a failed install step must abort the install instead of continuing"
    for index in aborts:
        guards = [
            line
            for line in code[max(0, index - 15) : index]
            if re.search(r"\$\w+\s*(==|!=)\s*\"0\"", line)
        ]
        assert guards, (
            f"the Abort at line {index + 1} has no exit-code guard above it: "
            f"{code[index].strip()}"
        )
        assert '!= "0"' in guards[-1], (
            f"the Abort at line {index + 1} is guarded by the success branch "
            f"({guards[-1].strip()}), so it fires when the helper SUCCEEDED"
        )
