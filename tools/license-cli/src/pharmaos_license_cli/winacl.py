"""Protecting the issuer key file on Windows: the ACL, not the mode.

POSIX has 0600. NTFS has no mode: `os.chmod` on Windows only flips the read-only attribute, and
every file reports 0o666 to `stat()`, which is why a mode check can never work on the platform this
product ships to. What actually decides who can read the key is the file's DACL - and a file created
in an ordinary folder INHERITS that folder's DACL. A key written into Downloads, a temp directory or
a synced folder can therefore be readable by Everyone or by Authenticated Users without anything in
this tool having said so.

So `init` and `import` no longer rely on `chmod`: after writing the key they REPLACE its DACL with
one that names the owner, SYSTEM and Administrators and nothing else, with inheritance switched off.
That is the write side of the question `cli._require_private` asks on the read side, and it is what
makes the positive case - the vendor's own key, on the vendor's own machine - deterministic instead
of dependent on which folder he happened to export into.

Two routes, in the order they are tried:

  * the Win32 API (advapi32), which needs no external program and no localised string. SDDL names
    the trustees by alias (SY, BA, OW), and aliases are fixed by the format on every locale;
  * `icacls`, by SID (`*S-1-5-18` and friends), as the fallback - the same reason the read side has
    a fallback: a shell-out that depends on nothing is a second chance, not a dependency.

If both fail the file is DELETED and the error is raised. A private key left on disk with an ACL we
could not set is exactly the file this module exists to prevent.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

#: SDDL aliases for the trustees a private key may name: SYSTEM, BUILTIN\Administrators, and the
#: object's own owner. Nothing else - the point of the DACL is that the list is short.
SYSTEM = "SY"
ADMINISTRATORS = "BA"
OWNER_RIGHTS = "OW"

#: A protected DACL (the P after D:) means "do not inherit anything from the parent".
FILE_SDDL = f"D:P(A;;FA;;;{SYSTEM})(A;;FA;;;{ADMINISTRATORS})(A;;FA;;;{OWNER_RIGHTS})"
DIR_SDDL = f"D:P(A;OICI;FA;;;{SYSTEM})(A;OICI;FA;;;{ADMINISTRATORS})(A;OICI;FA;;;{OWNER_RIGHTS})"

#: The SIDs the same list means, for the icacls fallback. SIDs are the same on every locale.
FILE_SIDS = ("*S-1-5-18", "*S-1-5-32-544")

DACL_SECURITY_INFORMATION = 0x00000004
SDDL_REVISION_1 = 1


class WinAclError(RuntimeError):
    """The ACL of a private file could not be replaced. The file must not be left in place."""


def _is_windows() -> bool:
    return os.name == "nt"


def _apply_sddl(path: Path, sddl: str) -> None:
    """Replace the object's DACL with `sddl`, through the API. Raises WinAclError."""
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.ULONG),
    ]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    advapi32.SetFileSecurityW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    advapi32.SetFileSecurityW.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]

    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, SDDL_REVISION_1, ctypes.byref(descriptor), None
    ):
        raise WinAclError(
            f"cannot build the security descriptor for {path} "
            f"(ConvertStringSecurityDescriptor {ctypes.get_last_error()})"
        )
    try:
        if not advapi32.SetFileSecurityW(
            str(path), DACL_SECURITY_INFORMATION, descriptor
        ):
            raise WinAclError(
                f"cannot set the ACL of {path} (SetFileSecurity {ctypes.get_last_error()})"
            )
    finally:
        kernel32.LocalFree(descriptor)


def _apply_icacls(path: Path, sids: tuple[str, ...]) -> None:
    """The fallback: icacls, addressing the trustees by SID so no locale can rename them."""
    argv = ["icacls", str(path), "/inheritance:r", "/grant:r"]
    argv.extend(f"{sid}:F" for sid in sids)
    try:
        done = subprocess.run(  # fixed argv, icacls ships with Windows
            argv, capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise WinAclError(f"cannot set the ACL of {path} ({exc})") from exc
    if done.returncode != 0:
        detail = ((done.stderr or done.stdout) or "").strip().splitlines()
        raise WinAclError(
            f"cannot set the ACL of {path} (icacls exit {done.returncode}: "
            f"{detail[0][:200] if detail else 'no output'})"
        )


def _protect(path: Path, sddl: str, sids: tuple[str, ...]) -> None:
    if not _is_windows():
        return
    try:
        _apply_sddl(path, sddl)
        return
    except WinAclError:
        pass
    _apply_icacls(path, sids)


def harden_private_file(path: Path) -> None:
    """Leave `path` readable by its owner, SYSTEM and Administrators only. No-op off Windows."""
    _protect(path, FILE_SDDL, FILE_SIDS)


def harden_private_dir(path: Path) -> None:
    """The same list on a directory, inherited by the files created inside it."""
    _protect(path, DIR_SDDL, FILE_SIDS)
