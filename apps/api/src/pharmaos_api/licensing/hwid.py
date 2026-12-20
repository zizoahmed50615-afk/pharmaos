"""Hardware fingerprint (P4 §6 — the HWID failure matrix).

The identity is machine-wide hardware and nothing else: the motherboard serial,
corroborated by the CPU's ProcessorId. Two things are deliberately NOT in it,
because neither makes it a different pharmacy:

  - the disk serial. It is recorded and logged, but a swap, a clone or an added
    NVMe that enumerates as Index 0 does not change who the customer is.
  - the MachineGuid. It changes on every Windows reinstall and re-image, so
    hashing it guarantees that a reinstall breaks a licence.

The CPU alone cannot identify a machine - ProcessorId is CPUID feature bits, so
every CPU of the same model reports the same value - which is why the board
serial is the primary component and the processor only corroborates it.

A board that reports a placeholder serial ("To be filled by O.E.M.", "Default
string") has no usable identity, and hashing the placeholder would give two
hundred pharmacies one fingerprint. That case raises HwidCollectionError, and so
does any other failure to read the hardware: a clear error is better than a
valid-looking number that belongs to no machine.

Two identities were in use before 2026-12-14 and files were issued against them.
`legacy_fingerprints` reproduces both exactly - three components with the guid
substituting for a missing serial (6 Oct - 12 Dec), and four components
(13 Dec) - so a file already in the world keeps opening.

Retries stay (_COLLECT_ATTEMPTS): a launch failure is usually transient, and a
slow CIM call under boot load must not cost the device its identity. A
persistent failure is a failure, and it is loud.

The cache is a best-effort optimization keyed by an HMAC over the value. It is
only ever written from a successful collection, so a cached value is evidence
that collection worked at least once on this machine. It is never trusted on
mismatch, and its domain is versioned so a value cached under a different
scheme is never returned as this scheme's answer.
"""

import base64
import hashlib
import hmac
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

HWID_PATTERN = re.compile(r"^PHAR-[A-Z0-9]{4}(-[A-Z0-9]{4}){3}$")
# The current identity. The domain is versioned so a value from another scheme
# can never be mistaken for this one.
_HWID_DOMAIN_V2 = b"pharmaos.hwid.v2\n"
# The two schemes files were issued against before 2026-12-14.
_HWID_DOMAIN_V1 = b"pharmaos.hwid.v1\n"
# Bumped with the scheme: a cached value written under the old derivation must
# fail its MAC and be recomputed, never returned as this scheme's answer.
_CACHE_DOMAIN = b"pharmaos.hwid.cache.v2\n"
# CIM collection is slow and highly variable on device hardware (measured
# 1.4s–4.2s idle; worse under boot load) — a single 5s budget silently
# degraded to the all-guid fallback and minted a DIFFERENT fingerprint
# mid-boot. Retry with a generous budget; a degraded result is LOUD.
_COLLECT_TIMEOUT_SECONDS = 15.0
_COLLECT_ATTEMPTS = 3

logger = logging.getLogger(__name__)

SOURCE_NAMES = ("baseboard", "processor", "disk", "machine_guid")
#: The sources the identity is actually derived from. The disk and the
#: MachineGuid are collected and reported, never hashed.
IDENTITY_SOURCES = ("baseboard", "processor")

#: What cheap boards put in the serial field instead of a serial. Hashing one of
#: these would give every machine of that model the same fingerprint.
PLACEHOLDER_SERIALS = frozenset(
    {
        "TO BE FILLED BY O.E.M.",
        "TO BE FILLED BY OEM",
        "TO BE FILLED BY O.E.M",
        "DEFAULT STRING",
        "SYSTEM SERIAL NUMBER",
        "NOT SPECIFIED",
        "NOT APPLICABLE",
        "NONE",
        "N/A",
        "NA",
        "UNKNOWN",
        "INVALID",
        "OEM",
        "0",
        "00000000",
        "0123456789",
        "123456789",
        "XXXXXXXX",
        "XXXXXXXXXX",
    }
)

#: Fills the three serial slots on a platform that has no hardware to read. An
#: explicit marker, not an empty string: nothing may derive an identity from a
#: blank component, and a reader must see at once that this is not a bound
#: device.
_POSIX_DEV_COMPONENT = "POSIX-DEV-NO-HARDWARE"


class HwidCollectionError(RuntimeError):
    """The hardware identity could not be established on this machine.

    Raised instead of returning a degraded fingerprint. `reason` and `missing`
    exist for logs and tests; the sentence the pharmacist reads comes from the
    API error code, never from this message, so no internal detail reaches a
    customer.
    """

    INTERPRETER_MISSING = "interpreter_missing"
    COLLECTOR_FAILED = "collector_failed"
    INCOMPLETE_SOURCES = "incomplete_sources"
    #: A serial is present but says "To be filled by O.E.M." or similar. Hashing
    #: it would give every machine of that model one fingerprint.
    PLACEHOLDER_SERIAL = "placeholder_serial"

    def __init__(self, reason: str, missing: tuple[str, ...] = ()) -> None:
        self.reason = reason
        self.missing = missing
        detail = f"HWID collection failed ({reason})"
        if missing:
            detail += ": missing " + ", ".join(missing)
        super().__init__(detail)


# Emit one labeled line per source even when PowerShell yields $null. End
# padding alone cannot recover a missing middle value and can shift the hash.
_PS_SCRIPT = (
    "$ErrorActionPreference='SilentlyContinue';"
    "'baseboard=' + [string](Get-CimInstance Win32_BaseBoard | "
    "Select-Object -First 1).SerialNumber;"
    "'processor=' + [string](Get-CimInstance Win32_Processor | "
    "Select-Object -First 1).ProcessorId;"
    "'disk=' + [string](Get-CimInstance Win32_DiskDrive | "
    "Where-Object {$_.Index -eq 0} | Select-Object -First 1).SerialNumber;"
    "'machine_guid=' + [string](Get-ItemProperty "
    "'HKLM:\\SOFTWARE\\Microsoft\\Cryptography').MachineGuid"
)


def normalize_component(raw: str | None) -> str:
    return (raw or "").strip().upper()


def usable_serial(raw: str | None) -> str:
    """The normalized serial, or "" when it is missing or a placeholder."""
    normalized = normalize_component(raw)
    return "" if normalized in PLACEHOLDER_SERIALS else normalized


def _encode(domain: bytes, parts: list[str]) -> str:
    joined = b"\x1f".join(part.encode("utf-8") for part in parts)
    digest = hashlib.sha256(domain + joined).digest()
    encoded = base64.b32encode(digest[:10]).decode("ascii")  # 16 chars, A-Z2-7 ⊂ [A-Z0-9]
    return "PHAR-" + "-".join(encoded[index : index + 4] for index in range(0, 16, 4))


def hwid_from_sources(
    baseboard: str | None, processor: str | None, disk: str | None, machine_guid: str | None
) -> str:
    """The current fingerprint: the motherboard serial, corroborated by the CPU.

    `disk` and `machine_guid` are accepted because every caller already has them
    and they are logged alongside the identity, but neither is hashed: a disk
    swap and a Windows reinstall do not make it a different pharmacy.
    """
    board = usable_serial(baseboard)
    cpu = usable_serial(processor)
    if normalize_component(baseboard) and not board:
        raise HwidCollectionError(HwidCollectionError.PLACEHOLDER_SERIAL, ("baseboard",))
    if normalize_component(processor) and not cpu:
        raise HwidCollectionError(HwidCollectionError.PLACEHOLDER_SERIAL, ("processor",))
    missing = tuple(name for name, value in (("baseboard", board), ("processor", cpu)) if not value)
    if missing:
        raise HwidCollectionError(HwidCollectionError.INCOMPLETE_SOURCES, missing)
    return _encode(_HWID_DOMAIN_V2, [board, cpu])


def legacy_fingerprints(
    baseboard: str | None, processor: str | None, disk: str | None, machine_guid: str | None
) -> tuple[tuple[str, str], ...]:
    """The identities files were issued against before 2026-12-14.

    Reproduced exactly as they were, including the MachineGuid standing in for a
    serial that could not be read. A file stops matching otherwise, and the
    customer sees a device mismatch for a reason that looks like a different
    machine.
    """
    guid = normalize_component(machine_guid)
    board = normalize_component(baseboard)
    cpu = normalize_component(processor)
    disk_serial = normalize_component(disk)
    out: list[tuple[str, str]] = []
    if guid and (board or cpu or disk_serial):
        out.append(
            (
                "v1-three-part",
                _encode(_HWID_DOMAIN_V1, [board or guid, cpu or guid, disk_serial or guid]),
            )
        )
    if all((board, cpu, disk_serial, guid)):
        out.append(("v1-four-part", _encode(_HWID_DOMAIN_V1, [board, cpu, disk_serial, guid])))
    return tuple(out)


@dataclass(frozen=True)
class HwidMatch:
    """Which identity a licence file matched - for the log, and for support."""

    tier: int
    label: str
    device_hwid: str
    disk: str


def match_licence_hwid(
    licence_hwid: str,
    baseboard: str | None,
    processor: str | None,
    disk: str | None,
    machine_guid: str | None,
) -> HwidMatch | None:
    """Tier 1 = the current identity, tier 3 = one this product used to derive.
    None means the file belongs to a different machine.

    There is deliberately no tier 2. The disk is not part of the identity, so a
    swapped disk cannot break a current file; and an old file cannot be rescued by
    its disk, because a hash cannot be recomputed from a different one. A licence
    issued now survives a disk swap by construction rather than by tolerance.
    """
    current = hwid_from_sources(baseboard, processor, disk, machine_guid)
    if licence_hwid == current:
        return HwidMatch(1, "v2", current, normalize_component(disk))
    for label, value in legacy_fingerprints(baseboard, processor, disk, machine_guid):
        if licence_hwid == value:
            return HwidMatch(3, label, current, normalize_component(disk))
    return None


def collect_sources() -> tuple[str, str, str, str]:
    """(baseboard, processor, disk, machine_guid) — platform-dependent.

    Raises HwidCollectionError when the four components cannot be established.
    """
    if sys.platform == "win32":
        return _collect_windows()
    return _collect_posix()


def _windows_powershell() -> Path | None:
    """The system Windows PowerShell, resolved by absolute path.

    None means it cannot be resolved (no SYSTEMROOT, or the file is absent).
    There is deliberately no PATH search: a `powershell` on PATH could be a
    shim, a script or another product's binary, and the identity would then
    depend on which one happened to win.
    """
    system_root = os.environ.get("SYSTEMROOT", "")
    powershell = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not powershell.is_absolute() or not powershell.is_file():
        return None
    return powershell


def _collect_windows() -> tuple[str, str, str, str]:
    powershell = _windows_powershell()
    if powershell is None:
        logger.error("HWID collection: system Windows PowerShell executable is missing")
        raise HwidCollectionError(HwidCollectionError.INTERPRETER_MISSING)

    best: tuple[str, str, str, str] | None = None
    for attempt in range(1, _COLLECT_ATTEMPTS + 1):
        try:
            result = subprocess.run(  # noqa: S603  # fixed binary, fully controlled args
                [
                    str(powershell),
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    _PS_SCRIPT,
                ],
                capture_output=True,
                text=True,
                timeout=_COLLECT_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            logger.warning("hwid collection attempt %d/%d failed", attempt, _COLLECT_ATTEMPTS)
            continue
        fields: dict[str, str] = {}
        for line in result.stdout.splitlines():
            name, separator, value = line.partition("=")
            if separator and name in SOURCE_NAMES:
                fields[name] = value.strip()
        tup = (
            fields.get("baseboard", ""),
            fields.get("processor", ""),
            fields.get("disk", ""),
            fields.get("machine_guid", "") or _machine_guid_winreg(),
        )
        if usable_serial(tup[0]) and usable_serial(tup[1]):
            return tup
        if best is None or sum(bool(x) for x in tup) > sum(bool(x) for x in best):
            best = tup
    # Every attempt returned a tuple with no usable identity in it. The disk and
    # the MachineGuid are not required, because neither is hashed.
    present = best if best is not None else ("", "", "", "")
    placeholder = tuple(
        name
        for name, value in zip(SOURCE_NAMES, present, strict=True)
        if name in IDENTITY_SOURCES and normalize_component(value) and not usable_serial(value)
    )
    missing = tuple(
        name
        for name, value in zip(SOURCE_NAMES, present, strict=True)
        if name in IDENTITY_SOURCES and not normalize_component(value)
    )
    logger.error(
        "HWID collection failed after %d attempts; missing: %s; placeholder: %s",
        _COLLECT_ATTEMPTS,
        ", ".join(missing) or "none",
        ", ".join(placeholder) or "none",
    )
    if placeholder:
        # A serial that is present but says "To be filled by O.E.M." is worse than
        # a missing one: hashing it would give every machine of that model one
        # fingerprint, and the licence would open on all of them.
        raise HwidCollectionError(HwidCollectionError.PLACEHOLDER_SERIAL, placeholder)
    reason = (
        HwidCollectionError.COLLECTOR_FAILED
        if best is None
        else HwidCollectionError.INCOMPLETE_SOURCES
    )
    raise HwidCollectionError(reason, missing)


def _machine_guid_winreg() -> str:
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        hkey = winreg.HKEY_LOCAL_MACHINE
        open_key = winreg.OpenKey
        query_value = winreg.QueryValueEx
        with open_key(hkey, r"SOFTWARE\Microsoft\Cryptography") as key:
            value, _ = query_value(key, "MachineGuid")
            return str(value)
    except OSError:
        return ""


# Where the POSIX dev/CI identity comes from. Module-level so a test can point
# them at a temporary directory and exercise this path on any OS: on Windows the
# real files do not exist, and a test that needs the host to have them proves
# only something about the host.
_MACHINE_ID_PATHS: tuple[str, ...] = ("/etc/machine-id", "/var/lib/dbus/machine-id")
_BOARD_SERIAL_PATH = "/sys/class/dmi/id/board_serial"


def _collect_posix() -> tuple[str, str, str, str]:
    """Dev/CI identity — explicitly NOT a hardware fingerprint.

    Linux CI has no baseboard, processor id or disk serial to read, and this
    module refuses to invent one. The three serial slots carry an explicit
    marker so no empty string ever reaches the derivation, and the identity is
    stable for a given machine-id. The shipped product is Windows-only: the
    identity a customer's licence binds to is the win32 path above.
    """

    def _read(path: str) -> str:
        try:
            return Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    guid = next((value for value in (_read(path) for path in _MACHINE_ID_PATHS) if value), "")
    if not guid:
        raise HwidCollectionError(HwidCollectionError.COLLECTOR_FAILED, ("machine_guid",))
    board = _read(_BOARD_SERIAL_PATH) or _POSIX_DEV_COMPONENT
    # The identity is board|processor, so the per-host value has to sit in one of
    # those two slots: the machine-id is the only per-host value a POSIX box has,
    # and the marker stays visible in the value itself.
    cpu = f"{_POSIX_DEV_COMPONENT}-{guid}"
    return (board, cpu, _POSIX_DEV_COMPONENT, guid)


def compute_hwid(*, cache_path: Path | None = None, ext_key: bytes | None = None) -> str:
    """Full computation with the best-effort MAC'd cache. Without the clock key
    the cache is skipped entirely (nothing to authenticate it with)."""
    if cache_path is not None and ext_key is not None:
        cached = _read_hwid_cache(cache_path, ext_key)
        if cached is not None:
            return cached
    hwid = hwid_from_sources(*collect_sources())
    if cache_path is not None and ext_key is not None:
        _write_hwid_cache(cache_path, ext_key, hwid)
    return hwid


def _read_hwid_cache(cache_path: Path, ext_key: bytes) -> str | None:
    try:
        raw = cache_path.read_text(encoding="utf-8")
        hwid, mac = raw.split("\n", 1)
        expected = hmac.new(ext_key, _CACHE_DOMAIN + hwid.encode("utf-8"), hashlib.sha256)
        if not hmac.compare_digest(expected.hexdigest(), mac.strip()):
            return None
        return hwid
    except (OSError, ValueError):
        return None


def _write_hwid_cache(cache_path: Path, ext_key: bytes, hwid: str) -> None:
    try:
        mac = hmac.new(ext_key, _CACHE_DOMAIN + hwid.encode("utf-8"), hashlib.sha256).hexdigest()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(f"{hwid}\n{mac}\n", encoding="utf-8")
        os.chmod(cache_path, 0o600)
    except OSError:
        pass  # the cache is an optimization — a failed write never blocks boot
