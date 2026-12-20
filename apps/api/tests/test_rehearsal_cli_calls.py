"""Every API command the Windows rehearsal runs must exist and accept its flags.

The rehearsal called `health --json`, but `health` takes no arguments: argparse
rejected it, the HWID came back empty, and licence activation - the point of that
step - was never exercised on a real machine. Nothing on the Linux side noticed,
because nothing compared the script's calls against the CLI's own parser.

This does exactly that comparison, using the real parser, so a flag that drifts
fails here instead of in a nine-minute Windows build.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pharmaos_api.cli import build_parser

REPO_ROOT = Path(__file__).resolve().parents[3]
REHEARSAL = REPO_ROOT / "installer" / "launch-rehearsal.ps1"

# `& $ApiExe device-init | Out-Null`, `$hwid = (& $ApiExe hwid 2>$null ...).hwid`
# The rehearsal drives the API through two wrappers, not through a bare `$ApiExe`
# call any more:
#
#   Invoke-RehearsalProcess -Executable $ApiExe -Arguments 'migrate' `
#       -Operation 'migrate' -TimeoutSeconds 180
#   $adminRun = Invoke-NativeCapped -Executable $ApiExe `
#       -Arguments 'bootstrap-admin --username admin' `
#       -Operation 'bootstrap-admin' -TimeoutSeconds 120
#
# so the arguments can sit on a later line than the command. Matching across those
# continuations is what keeps this gate checking the real calls instead of finding two
# of them and passing.
INVOKE = re.compile(
    r"Invoke-(?:RehearsalProcess|NativeCapped)\s+-Executable\s+\$ApiExe.*?-Arguments\s+'([^']*)'",
    re.S,
)
TOKEN = re.compile(r'"([^"]*)"|(\S+)')


def _tokens(arguments: str) -> list[str]:
    """The arguments as the CLI's own parser will see them."""
    out: list[str] = []
    for quoted, bare in TOKEN.findall(arguments):
        out.append(quoted if quoted or not bare else bare)
    return [token for token in out if token]


def _rehearsal_calls() -> list[list[str]]:
    assert REHEARSAL.is_file(), f"{REHEARSAL} is missing"
    text = REHEARSAL.read_text(encoding="utf-8-sig")
    return [[*_tokens(arguments)] for arguments in INVOKE.findall(text)]


def test_the_rehearsal_runs_some_api_commands() -> None:
    calls = _rehearsal_calls()
    assert len(calls) >= 5, f"expected the rehearsal to drive the API, found {calls}"


def test_every_rehearsal_api_command_parses() -> None:
    parser = build_parser()
    rejected: list[str] = []
    for call in _rehearsal_calls():
        try:
            parser.parse_args(call)
        except SystemExit:  # argparse exits on an unknown command or flag
            rejected.append("pharmaos-api " + " ".join(call))
    assert not rejected, (
        "the Windows rehearsal would fail on these commands because the CLI does "
        f"not accept them: {rejected}"
    )


@pytest.mark.parametrize("command", ["health", "hwid"])
def test_the_health_command_still_takes_no_flags(command: str) -> None:
    """The specific drift that cost a rehearsal: `health --json` is not a thing."""
    parser = build_parser()
    parser.parse_args([command])
    with pytest.raises(SystemExit):
        parser.parse_args([command, "--json"])


def test_every_http_call_in_the_rehearsal_has_a_deadline() -> None:
    """A rehearsal that can hang silently is not a rehearsal.

    Every Invoke-RestMethod and Invoke-WebRequest defaults to no timeout at all, so one
    call that never answers burns the whole CI step budget with no output - which is
    exactly what a seventeen-minute silent hang looked like.

    Three shapes are not a call and used to be reported as one: a comment mentioning the
    cmdlet, the stub `function Invoke-RestMethod {` the licence self-test defines, and
    `Invoke-RestMethod @call` - which is safe only because the splatted hashtable
    carries TimeoutSec. That is asserted here, so the exemption cannot go stale.
    """
    text = REHEARSAL.read_text(encoding="utf-8-sig")
    lines = text.splitlines()

    splat = re.search(r"\$call\s*=\s*@\{([^}]*)\}", text)
    assert splat is not None, "the rehearsal's Invoke-Api no longer builds a $call splat"
    assert "TimeoutSec" in splat.group(1), (
        "$call is splatted into Invoke-RestMethod/Invoke-WebRequest and no longer carries "
        "TimeoutSec, so every call through it can wait forever"
    )

    missing: list[int] = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue  # a comment mentioning the cmdlet is not a call
        if re.match(r"function\s+Invoke-(RestMethod|WebRequest)\b", stripped):
            continue  # the licence self-test's stub, a definition
        if "Invoke-RestMethod" not in line and "Invoke-WebRequest" not in line:
            continue
        window = " ".join(lines[index : index + 7])
        if "@call" in window:
            continue  # covered by the splat assertion above
        if "-TimeoutSec" not in window:
            missing.append(index + 1)
    assert not missing, f"these calls can wait forever: lines {missing}"


def test_the_restore_call_sends_what_the_endpoint_requires() -> None:
    """The endpoint takes multipart form data with password, confirmation and the
    file; a JSON {"file_name": ...} body is answered 422, so the step could never
    have passed, and a silent failure is worse than a loud one."""
    script = REHEARSAL.read_text(encoding="utf-8-sig")
    assert "/system/backup/restore" in script
    tail = script.split("/system/backup/restore", 1)[1][:600]
    assert "-Form @{" in tail, "the restore call must send multipart form data"
    for field in ("password", "confirmation", "file"):
        assert field in tail, f"the restore call must send the {field} field"
    assert "file_name = $backupPath" not in script, "the JSON body shape is what 422'd"
