"""Is the disk this pharmacy runs on encrypted? (plan 4.11/4.12, decided 30 December 2026.)

THE DECISION THIS IMPLEMENTS, in the plan's own words: selling stops on an unencrypted device, and
reading, exporting and backup keep working. The reason is the one a pharmacist can check: a sale
writes a patient's name, their medicine and their money onto a disk; a stolen laptop with an
unencrypted disk hands over the whole pharmacy. Reading and exporting stay open because a pharmacy
that cannot read its own records or take a copy of them is being held hostage by a disk setting -
the same shape as the licence's read-only state, which also keeps reads and backups open.

WHAT "UNENCRYPTED" MEANS HERE, precisely:

  encrypted    the Windows system volume reports BitLocker protection ON.
  unencrypted  the volume reports protection OFF. This is the state that stops selling.
  unknown      the probe could not answer: not Windows, no PowerShell, a timeout, a permission
               error, a language the parser did not expect.

`unknown` DOES NOT STOP SELLING, and that is a deliberate choice rather than an oversight. The
product ships on Windows, where the probe answers; on a development machine (Linux, CI) it cannot,
and failing closed on `unknown` would make every test run and every support machine unable to sell
while telling nobody why. The honest consequence is written down instead of hidden: a device whose
BitLocker state cannot be read is not proven unencrypted, and the fact that it is unproven is
reported (the refusal's details, the boot log and the audit row carry `status` and `method`).

THE EXCEPTION. The plan's "if this is wrong" column says a documented exception, recorded in the
audit. `PHARMAOS_UNENCRYPTED_DEVICE_EXCEPTION` carries the reason, the boot writes it to the audit
chain, and the refusal stops for that device until the variable is removed. An exception nobody can
find afterwards is not documented, so it is a boot audit row and not a comment.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys

from pharmaos_api.errors import ApiError, ErrorCode

ENCRYPTED = "encrypted"
UNENCRYPTED = "unencrypted"
UNKNOWN = "unknown"

#: The environment variable that documents an exception, carrying its reason.
EXCEPTION_ENV = "PHARMAOS_UNENCRYPTED_DEVICE_EXCEPTION"

_PROBE_TIMEOUT_SECONDS = 20

# The process's one answer. Probed at boot (main), read on every sale.
_state: dict[str, object] = {
    "status": UNKNOWN,
    "method": None,
    "detail": None,
    "checked_at": None,
}


def _resolve(executable: str) -> str:
    """The absolute path of a Windows tool, or the bare name when it cannot be found.

    `shutil.which` first so the probe runs a known binary rather than whatever the working
    directory holds (S607); falling back to the bare name keeps the OSError path - and therefore
    "unknown" - reachable when the tool is genuinely missing.
    """
    return shutil.which(executable) or executable


def _record(status: str, *, method: str | None, detail: str | None) -> dict[str, object]:
    _state.update(
        {
            "status": status,
            "method": method,
            "detail": detail,
            "checked_at": dt.datetime.now(dt.UTC).isoformat(),
        }
    )
    return current()


def current() -> dict[str, object]:
    return dict(_state)


def set_status(status: str, *, method: str | None = None, detail: str | None = None) -> None:
    """Test hook, and the one way a probe result is installed. Never used by product code paths
    other than `refresh`."""
    _record(status, method=method, detail=detail)


def _probe_bitlocker() -> tuple[str, str | None]:
    """Ask Windows about the system volume. Returns (status, detail).

    Two commands, because neither answers on every machine: `Get-BitLockerVolume` is the supported
    one and needs the BitLocker module, `manage-bde -status` is present on every Windows install and
    prints a localised line. `ProtectionStatus` is a number (1 on, 0 off) and therefore survives
    localisation, which is why it is tried first.
    """
    ps = (
        "$v = Get-BitLockerVolume -MountPoint $env:SystemDrive -ErrorAction Stop;"
        "Write-Output ('PS:' + $v.ProtectionStatus)"
    )
    try:
        done = subprocess.run(  # noqa: S603 - fixed command, no user input
            [_resolve("powershell"), "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return UNKNOWN, f"powershell unavailable: {type(exc).__name__}"
    out = (done.stdout or "") + (done.stderr or "")
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("PS:"):
            value = line[3:].strip()
            if value == "1":
                return ENCRYPTED, "Get-BitLockerVolume ProtectionStatus=1"
            if value == "0":
                return UNENCRYPTED, "Get-BitLockerVolume ProtectionStatus=0"
            return UNKNOWN, f"Get-BitLockerVolume answered {value!r}"

    # Fallback: manage-bde. The English and Arabic outputs both print "Protection Status:
    # Protection On/Off"; the parser looks for the word next to the colon rather than a whole
    # sentence, and gives up (unknown) rather than guessing.
    try:
        done = subprocess.run(  # noqa: S603 - fixed command, no user input
            [_resolve("manage-bde"), "-status", os.environ.get("SYSTEMDRIVE", "C:")],
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return UNKNOWN, f"manage-bde unavailable: {type(exc).__name__}"
    lowered = ((done.stdout or "") + (done.stderr or "")).lower()
    if "protection on" in lowered:
        return ENCRYPTED, "manage-bde reports protection on"
    if "protection off" in lowered:
        return UNENCRYPTED, "manage-bde reports protection off"
    return UNKNOWN, "neither probe answered"


def refresh() -> dict[str, object]:
    """Probe once and remember the answer for this process."""
    if sys.platform != "win32":
        return _record(
            UNKNOWN, method=None, detail=f"not Windows ({sys.platform}); nothing to probe"
        )
    status, detail = _probe_bitlocker()
    return _record(status, method="bitlocker", detail=detail)


def exception_reason() -> str | None:
    """The documented exception for this device, if one is configured."""
    reason = (os.environ.get(EXCEPTION_ENV) or "").strip()
    return reason or None


def refusal() -> dict[str, object] | None:
    """Why selling is refused on this device, or None when it may sell.

    The caller (the sale path) raises with this; nothing here writes.
    """
    state = current()
    if state["status"] != UNENCRYPTED:
        return None
    if exception_reason() is not None:
        return None
    return {
        "status": state["status"],
        "method": state["method"],
        "detail": state["detail"],
        "checked_at": state["checked_at"],
    }


def refuse_sale_if_unencrypted() -> None:
    """Raise the refusal the till shows, or return."""
    why = refusal()
    if why is None:
        return
    raise ApiError(
        ErrorCode.DEVICE_DISK_UNENCRYPTED,
        403,
        message=(
            "This device's disk is not encrypted, so selling is stopped. Reading, exporting and "
            "backup still work. Turn on BitLocker for the system drive and restart PharmaOS."
        ),
        details={
            "status": why["status"],
            "method": why["method"],
            "detail": why["detail"],
            "checked_at": why["checked_at"],
            "exception_variable": EXCEPTION_ENV,
        },
    )
