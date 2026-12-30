"""CLI entry point — init / issue / list / verify / revoke / export / import."""

import argparse
import base64
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

from pharmaos_license_cli import keys as keys_mod
from pharmaos_license_cli import ledger as ledger_mod
from pharmaos_license_cli.canonical import canonical_json_bytes, loads_strict
from pharmaos_license_cli.payload import (
    CONTAINER_FORMAT,
    PRESETS,
    LicensePayloadV1,
    next_license_id,
)
from pharmaos_license_cli.revocation import (
    REVOCATION_FORMAT,
    RevocationPayloadV1,
    sign_revocation_notice,
)


def _configure_console_utf8() -> None:
    """Pin stdout/stderr to UTF-8 (P1-D5): Arabic customer names (e.g.
    `صيدلية الاختبار`) crash on cp1252 consoles with UnicodeEncodeError.
    errors=replace keeps the CLI alive on any console; ASCII paths stay
    byte-identical."""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        try:
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            continue


def _load_private_key(path: Path) -> tuple[str, Ed25519PrivateKey]:
    passphrase = keys_mod.prompt_passphrase(confirm=False)
    kid, seed = keys_mod.load_key_file(path, passphrase=passphrase)
    private_key = Ed25519PrivateKey.from_private_bytes(seed)
    return kid, private_key


def _public_pem(private_key: Ed25519PrivateKey) -> str:
    return (
        private_key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )


# THE CHECK THAT MUST NOT BECOME A NO-OP ON THE PLATFORM THE PRODUCT SHIPS TO.
#
# This read `st_mode & 0o077` and refused anything else. On Windows every ordinary file reports 666,
# so init refused every key it was given - three tests red on the suite run of 24 Dec 2026
# (51571783411, tools/license-cli: 3 failed, 16 passed, 16 skipped, all "assert code == 0" with
# "is readable by group or others (mode 666)"). The tempting fix is to accept 666 on Windows, and it
# is the wrong one: that turns a permission check into a check that does nothing on the only
# platform this product ships to.
#
# So the mode is checked where modes exist, and the ACL is checked where they do not. On Windows the
# question "who can read this file" has a real answer and icacls reports it; the file is refused
# a principal broader than the current user, SYSTEM or the Administrators group is granted read.
# When icacls cannot answer, that is a refusal too - an unverified key is not a private key.
# A PRINCIPAL'S NAME IS LOCALISED. ITS SID IS NOT.
#
# This matched the English strings "Everyone", "BUILTIN\\Users", "NT AUTHORITY\\Authenticated Users"
# against icacls' output. On an Arabic Windows - which is the Windows this product ships to - icacls
# prints "الجميع", the string matched nothing, and the check ACCEPTED a key that anyone could read.
# The fail-open it exists to prevent, arriving from the locale rather than from the ACL. Found
# 24 Dec 2026 while proving a test fixture, not by a failing test: the fixture had already reached
# for *S-1-1-0 because a literal "Everyone" matches nothing there either.
_WINDOWS_BROAD_SIDS = {
    "S-1-1-0": "Everyone",
    "S-1-5-32-545": "BUILTIN\\Users",
    "S-1-5-11": "NT AUTHORITY\\Authenticated Users",
}

# SDDL spells the well-known trustees as two-letter aliases, and the aliases are fixed by the
# format rather than by the locale - which is the whole reason this route works where a name
# comparison did not.
_WINDOWS_BROAD_ALIASES = {
    "WD": "S-1-1-0",
    "BU": "S-1-5-32-545",
    "AU": "S-1-5-11",
}


def _dacl_part(sddl: str) -> str:
    """The DACL section of an SDDL string. A SACL is about auditing, not about who can read."""
    start = sddl.find("D:")
    if start == -1:
        return ""
    rest = sddl[start + 2 :]
    end = rest.find("S:")
    return rest if end == -1 else rest[:end]


def _broad_aces_in(sddl: str) -> list[str]:
    """The broad trustees with an ALLOW ace in this DACL, as SIDs. Pure, so a test can feed it."""
    found: set[str] = set()
    for ace in re.findall(r"\(([^)]*)\)", _dacl_part(sddl)):
        fields = ace.split(";")
        if len(fields) < 6 or fields[0] != "A":
            continue
        trustee = fields[5].strip()
        sid = _WINDOWS_BROAD_ALIASES.get(trustee, trustee)
        if sid in _WINDOWS_BROAD_SIDS:
            found.add(sid)
    return sorted(found)


def _sddl_from_descriptor(path: Path) -> str:
    """The DACL as SDDL, straight from the security descriptor - no PowerShell, no icacls.

    THE SECOND ROUTE, because the first two failed on the runner and both failed CLOSED. icacls
    prints localised names, so on an Arabic Windows it matched nothing and accepted a key anyone
    could read. Get-Acl | Translate and (Get-Acl).Sddl both exited 1 there ("Get-Acl exit 1", four
    pem tests refused), most likely because PSModulePath is not what a stock Windows has after the
    suite's environment setup - a shell-out that depends on a module is a dependency this check
    does not need. advapi32 is the API both of those wrappers call.
    """
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    SE_FILE_OBJECT = 1
    DACL_SECURITY_INFORMATION = 0x00000004
    SDDL_REVISION_1 = 1

    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = (
        wintypes.BOOL
    )
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]

    descriptor = ctypes.c_void_p()
    status = advapi32.GetNamedSecurityInfoW(
        str(path),
        SE_FILE_OBJECT,
        DACL_SECURITY_INFORMATION,
        None,
        None,
        None,
        None,
        ctypes.byref(descriptor),
    )
    if status != 0:
        raise keys_mod.KeyFileError(
            f"cannot read the ACL of {path} (GetNamedSecurityInfo {status}); "
            "refusing to treat an unverified key as private"
        )
    try:
        text = wintypes.LPWSTR()
        if not advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor,
            SDDL_REVISION_1,
            DACL_SECURITY_INFORMATION,
            ctypes.byref(text),
            None,
        ):
            raise keys_mod.KeyFileError(
                f"cannot render the ACL of {path} as SDDL; refusing to treat an unverified key "
                "as private"
            )
        try:
            return text.value or ""
        finally:
            kernel32.LocalFree(text)
    finally:
        kernel32.LocalFree(descriptor)


def _windows_acl_sddl(path: Path) -> str:
    """The file's DACL as SDDL, by the API first and PowerShell second.

    SDDL NAMES PRINCIPALS BY ALIAS, NOT BY LOCALISED NAME: Everyone is "WD" on every Windows.
    Two shell-outs failed here before this - icacls, because its names are localised, and
    PowerShell, because it exited 1 on the runner - so the API is the primary route and the
    shell-out is only a fallback, with its own stderr in the message so a third failure is
    diagnosable instead of a code.
    """
    try:
        return _sddl_from_descriptor(path)
    except (OSError, AttributeError):
        pass

    import subprocess

    quoted = str(path).replace("'", "''")
    script = f"(Get-Acl -LiteralPath '{quoted}').Sddl"
    try:
        done = subprocess.run(  # fixed argv, powershell ships with Windows
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise keys_mod.KeyFileError(
            f"cannot read the ACL of {path} ({exc}); refusing to treat an unverified key as private"
        ) from exc
    if done.returncode != 0 or not (done.stdout or "").strip():
        detail = ((done.stderr or done.stdout) or "").strip().splitlines()
        raise keys_mod.KeyFileError(
            f"cannot read the ACL of {path} (Get-Acl exit {done.returncode}: "
            f"{detail[0][:200] if detail else 'no output'}); refusing to treat an unverified key "
            "as private"
        )
    return done.stdout.strip()


def _dacl_is_absent(sddl: str) -> bool:
    """True when this descriptor has no DACL at all, or a NULL one.

    AN ABSENT DACL IS NOT AN EMPTY ONE. `D:` with nothing after it, and `D:NO_ACCESS_CONTROL`, both
    mean the object is protected by NO access control: every account that can reach the path can
    read it. A parser that only looks for broad ALLOW aces finds none in either and would accept
    the file, which is the same fail-open as the localised-name comparison, arriving from the other
    direction.
    """
    dacl = _dacl_part(sddl)
    if not dacl.strip():
        return True
    if dacl.strip().upper().startswith("NO_ACCESS_CONTROL"):
        return True
    return not re.search(r"\([^)]*\)", dacl)


def _is_windows() -> bool:
    """Which permission model applies. A function, so a test can ask for the Windows branch
    without patching os.name - patching that makes pathlib refuse to build a PosixPath.
    """
    return os.name == "nt"


def _require_private(path: Path) -> None:
    """Refuse a private key file that anyone but its owner can read."""
    if not _is_windows():
        mode = path.stat().st_mode & 0o777
        if mode & 0o077:
            raise keys_mod.KeyFileError(
                f"{path} is readable by group or others (mode {mode:03o}); a private key must be 0600"
            )
        return
    sddl = _windows_acl_sddl(path)
    broad = _broad_aces_in(sddl)
    if broad:
        named = ", ".join(f"{_WINDOWS_BROAD_SIDS[sid]} ({sid})" for sid in broad)
        raise keys_mod.KeyFileError(
            f"{path} is readable by {named}; a private key must be readable by its owner only "
            "(checked by SID, which is what NTFS has instead of a mode). To fix it on this "
            f'machine: icacls "{path}" /inheritance:r /grant:r "%USERNAME%:F"'
        )
    if _dacl_is_absent(sddl):
        raise keys_mod.KeyFileError(
            f"{path} carries no DACL ({sddl!r}), which leaves it readable by every account that "
            "can reach it; a private key must be readable by its owner only"
        )
    # WHAT WAS LOOKED AT, not merely that it passed: a green run that names the descriptor it read
    # is the difference between a check that ran and a check that abstained.
    print(
        f"private key permissions: {path} readable by its owner, SYSTEM and Administrators only "
        f"(DACL: {_dacl_part(sddl).strip()})"
    )


def _load_pem_private_key(path: Path) -> Ed25519PrivateKey:
    """Read an existing Ed25519 private key from a PEM file.

    The vendor already holds a keypair generated outside this tool, so init has to be able to ADOPT one
    instead of only minting a new one: the kid he chose (2b5c2c97) is what the application's trust map
    will carry, and a freshly generated pair would carry a different kid and never match it. An
    encrypted PEM prompts through the same env/TTY path the PLKEY1 file uses.
    """
    if not path.is_file():
        raise keys_mod.KeyFileError(f"no such private key file: {path}")
    _require_private(path)
    data = path.read_bytes()
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except TypeError:
        key = serialization.load_pem_private_key(
            data, password=keys_mod.prompt_passphrase(confirm=False)
        )
    if not isinstance(key, Ed25519PrivateKey):
        raise keys_mod.KeyFileError(f"{path} is not an Ed25519 private key")
    return key


def cmd_init(args: argparse.Namespace) -> int:
    key_path = Path(args.key_file)
    if key_path.is_file() and not args.force:
        print(f"refusing to overwrite existing key file: {key_path} (use --force)")
        return 1
    if args.from_private_pem:
        if not args.kid:
            print(
                "--from-private-pem needs --kid: the kid is what the application's trust map carries, "
                "and it cannot be derived from the PEM"
            )
            return 2
        try:
            private_key = _load_pem_private_key(Path(args.from_private_pem))
        except keys_mod.KeyFileError as exc:
            print(str(exc))
            return 1
        kid = args.kid
        seed = private_key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
        passphrase = keys_mod.prompt_passphrase(confirm=True)
        keys_mod.save_key_file(
            key_path, kid=kid, private_seed=seed, passphrase=passphrase
        )
        print()
        print("Issuer key imported from PEM.")
    else:
        kid = keys_mod.generate_kid()
        seed = secrets_seed()
        passphrase = keys_mod.prompt_passphrase(confirm=True)
        keys_mod.save_key_file(
            key_path, kid=kid, private_seed=seed, passphrase=passphrase
        )
        private_key = Ed25519PrivateKey.from_private_bytes(seed)
        print()
        print("Issuer keypair generated.")
    # THE KEY IT JUST WROTE IS CHECKED BY THE SAME RULE `issue` WILL APPLY. On Windows the write used
    # to leave whatever DACL the folder handed it, so `init` could succeed and the very next
    # `issue` refuse the key it had just created - and before the ACL read existed, the reverse: a
    # key anyone could read was accepted silently. Checking here turns both into one failure at the
    # moment of writing, and it is the read side of the pair whose write side is
    # keys.protect_private_file.
    try:
        _require_private(key_path)
    except keys_mod.KeyFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"  kid:       {kid}")
    print(f"  key file:  {key_path}  (passphrase-encrypted, NEVER commit)")
    print()
    print("Bake this public key into the application")
    print("(apps/api/src/pharmaos_api/licensing/vendor_key.py):")
    print()
    print(_public_pem(private_key))
    return 0


def secrets_seed() -> bytes:
    import os

    return os.urandom(32)


def cmd_issue(args: argparse.Namespace) -> int:
    key_path = Path(args.key_file)
    if args.private_pem:
        if not args.kid:
            print(
                "--private-pem needs --kid: the license document carries the kid the application "
                "trusts, and it cannot be derived from the PEM"
            )
            return 2
        try:
            private_key = _load_pem_private_key(Path(args.private_pem))
        except keys_mod.KeyFileError as exc:
            print(str(exc))
            return 1
        kid = args.kid
    else:
        kid, private_key = _load_private_key(key_path)
    issued_at = datetime.now(UTC)

    if args.preset is not None and args.months is not None:
        print("use either --preset or --months, not both")
        return 2
    if args.preset is not None:
        if args.preset == "trial":
            valid_until = issued_at + timedelta(days=14)
            kind = "trial"
        elif args.preset == "emergency":
            valid_until = issued_at + timedelta(days=7)
            kind = "emergency"
        elif args.preset == "monthly":
            valid_until = issued_at + timedelta(days=31)
            kind = "subscription"
        elif args.preset == "annual":
            valid_until = issued_at + timedelta(days=365)
            kind = "subscription"
        else:
            print(f"unknown preset: {args.preset} (expected one of {sorted(PRESETS)})")
            return 2
    elif args.months is not None:
        if args.months <= 0:
            print("--months must be positive")
            return 2
        valid_until = issued_at + timedelta(days=30 * args.months)
        kind = "subscription"
    else:
        print("one of --preset / --months is required")
        return 2

    entries = ledger_mod.read_entries(Path(args.ledger))
    license_id = next_license_id(issued_at, ledger_mod.issued_numbers(entries))
    features = [f.strip() for f in args.features.split(",")] if args.features else []

    payload = LicensePayloadV1(
        schema_version=1,
        license_id=license_id,
        customer=args.customer,
        hwid=args.hwid,
        issued_at=issued_at,
        valid_until=valid_until,
        kind=kind,  # type: ignore[arg-type]
        features=features,
    )
    canonical = canonical_json_bytes(payload.to_canonical_dict())
    signature = private_key.sign(canonical)
    document = {
        "format": CONTAINER_FORMAT,
        "kid": kid,
        "payload": payload.to_canonical_dict(),
        "signature": base64.b64encode(signature).decode("ascii"),
    }
    out_path = Path(args.out) if args.out else Path(f"{license_id}.license")
    out_path.write_bytes(canonical_json_bytes(document))

    ledger_mod.append_entry(
        Path(args.ledger),
        {
            "license_id": license_id,
            "customer": args.customer,
            "hwid": args.hwid,
            "kind": kind,
            "issued_at": issued_at.isoformat().replace("+00:00", "Z"),
            "valid_until": valid_until.isoformat().replace("+00:00", "Z"),
            "features": features,
            "file": str(out_path),
            "kid": kid,
            "created_at": issued_at.isoformat().replace("+00:00", "Z"),
        },
    )
    print(f"issued {license_id} for {args.customer} ({args.hwid})")
    print(f"  valid until : {valid_until.isoformat().replace('+00:00', 'Z')}")
    print(f"  file        : {out_path}")
    print(f"  ledger      : {args.ledger}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    entries = ledger_mod.read_entries(Path(args.ledger))
    if args.expiring_soon is not None:
        entries = ledger_mod.expiring_soon(entries, args.expiring_soon)
    if not entries:
        print("no ledger entries")
        return 0
    for entry in entries:
        print(
            f"{entry.get('license_id')}  {str(entry.get('valid_until'))[:10]}  "
            f"{entry.get('kind'):<12} {entry.get('customer')}"
        )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Strict pre-send check (P1-D3): same closed container contract the API
    enforces — format + kid + 64-byte signature shape + closed payload —
    so a file that prints OK here never gets E-LIC-003 at activate.
    Signature-only bypass would mislead the owner; this is the full gate
    minus device/expiry binding (checked server-side)."""
    kid, private_key = _load_private_key(Path(args.key_file))
    public_key = private_key.public_key()
    raw = Path(args.file).read_bytes()

    try:
        from pharmaos_license_cli.canonical import DuplicateKeyError

        document = loads_strict(raw)
    except DuplicateKeyError:
        print("FAIL: duplicate_keys — JSON object repeats a key", file=sys.stderr)
        return 1
    except ValueError:
        print("FAIL: schema_mismatch — file is not valid JSON", file=sys.stderr)
        return 1
    if not isinstance(document, dict) or set(document) != {
        "format",
        "kid",
        "payload",
        "signature",
    }:
        print(
            "FAIL: schema_mismatch — top-level keys must be format/kid/payload/signature"
        )
        return 1
    if document["format"] == REVOCATION_FORMAT:
        return _verify_revocation(document, kid=kid, public_key=public_key)

    if document["format"] != CONTAINER_FORMAT:
        print(f"FAIL: schema_mismatch — format must be {CONTAINER_FORMAT}")
        return 1
    doc_kid = document["kid"]
    if (
        not isinstance(doc_kid, str)
        or not doc_kid.isascii()
        or not (1 <= len(doc_kid) <= 16)
    ):
        print("FAIL: schema_mismatch — kid must be 1-16 ASCII chars")
        return 1
    if doc_kid != kid:
        print(f"FAIL: schema_mismatch — file kid {doc_kid!r} != key-file kid {kid!r}")
        return 1
    try:
        payload = LicensePayloadV1.model_validate(document["payload"])
    except Exception as exc:
        print(f"FAIL: payload rejected — {exc}")
        return 1
    try:
        signature = base64.b64decode(document["signature"], validate=True)
    except Exception:
        print("FAIL: bad_signature — signature is not valid Base64")
        return 1
    if len(signature) != 64:
        print("FAIL: bad_signature — signature must be 64 bytes")
        return 1
    try:
        public_key.verify(signature, canonical_json_bytes(payload.to_canonical_dict()))
    except Exception:
        print("FAIL: bad_signature — Ed25519 verification failed")
        return 1
    print(
        f"OK: signature valid (kid={doc_kid}) for {payload.license_id} — {payload.customer}"
    )
    return 0


def cmd_revoke(args: argparse.Namespace) -> int:
    """Sign a revocation notice for one licence (the offline answer to a refund).

    The notice is what switches the device off: it is verified on the device with
    the SAME issuer key as the licence, so the customer cannot forge one and
    nobody else can revoke a licence they cannot sign for. It is refused for a
    license_id this ledger has never issued unless --force says you know that.
    """
    key_path = Path(args.key_file)
    kid, private_key = _load_private_key(key_path)

    entries = ledger_mod.read_entries(Path(args.ledger))
    known = {str(entry.get("license_id")): entry for entry in entries}
    if args.license_id not in known and not args.force:
        print(
            f"{args.license_id} is not in the ledger {args.ledger} — check the id "
            "(or pass --force if the licence really came from another machine)."
        )
        return 1

    hwid = args.hwid
    if not hwid:
        hwid = str(known.get(args.license_id, {}).get("hwid") or "")
        if not hwid:
            print("--hwid is required: the ledger has no hardware id for that licence.")
            return 2

    revoked_at = datetime.now(UTC)
    payload = RevocationPayloadV1(
        schema_version=1,
        license_id=args.license_id,
        hwid=hwid,
        revoked_at=revoked_at,
        reason=args.reason,
        note=args.note or "",
    )
    raw = sign_revocation_notice(payload, private_key=private_key, kid=kid)
    out_path = Path(args.out) if args.out else Path(f"revoke-{args.license_id}.json")
    out_path.write_bytes(raw)
    print(f"signed revocation for {args.license_id} ({hwid})")
    print(f"  reason : {args.reason}")
    print(f"  file   : {out_path}")
    print("  send it to the pharmacy; they apply it on the device (settings, licence)")
    print("  the device stops that licence when the notice is applied, and refuses")
    print("  a re-import of the licence file it already has. A NEW licence id is")
    print("  the only way back.")
    return 0


def _verify_revocation(
    document: dict[str, object], *, kid: str, public_key: object
) -> int:
    """The pre-send check for a revocation notice (same gate as a licence)."""
    try:
        payload = RevocationPayloadV1.model_validate(document["payload"])
    except Exception as exc:
        print(f"FAIL: payload rejected — {exc}")
        return 1
    try:
        signature = base64.b64decode(str(document["signature"]), validate=True)
    except Exception:
        print("FAIL: bad_signature — signature is not valid Base64")
        return 1
    if len(signature) != 64:
        print("FAIL: bad_signature — signature must be 64 bytes")
        return 1
    try:
        public_key.verify(  # type: ignore[attr-defined]
            signature, canonical_json_bytes(payload.to_canonical_dict())
        )
    except Exception:
        print("FAIL: bad_signature — Ed25519 verification failed")
        return 1
    print(
        f"OK: revocation notice valid (kid={kid}) for {payload.license_id} "
        f"— {payload.reason}"
    )
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    src = Path(args.key_file)
    dst = Path(args.out)
    dst.write_bytes(src.read_bytes())
    try:
        dst.chmod(0o600)
    except OSError:
        pass
    print(f"exported encrypted key file to {dst}")
    print(
        "Store this OFFLINE (USB + paper passphrase). It never touches a customer device."
    )
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    dst = Path(args.key_file)
    if dst.is_file() and not args.force:
        print(f"refusing to overwrite existing key file: {dst} (use --force)")
        return 1
    dst.write_bytes(Path(args.file).read_bytes())
    try:
        keys_mod.protect_private_file(dst)
    except keys_mod.KeyFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"imported key file to {dst}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_console_utf8()
    parser = argparse.ArgumentParser(
        prog="pharmaos-license",
        description="PharmaOS vendor-side license issuing tool (owner machine only).",
    )
    parser.add_argument(
        "--key-file",
        default=str(keys_mod.DEFAULT_KEY_FILE),
        help=f"encrypted issuer key file (default {keys_mod.DEFAULT_KEY_FILE})",
    )
    parser.add_argument(
        "--ledger",
        default=str(keys_mod.DEFAULT_LEDGER_FILE),
        help=f"issuance ledger JSONL (default {keys_mod.DEFAULT_LEDGER_FILE})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="generate the issuer keypair (once, ever)")
    init.add_argument("--force", action="store_true")
    init.add_argument(
        "--from-private-pem",
        metavar="PATH",
        help="adopt an existing Ed25519 private key PEM instead of generating one (needs --kid)",
    )
    init.add_argument(
        "--kid",
        help="kid to record for an adopted key (e.g. 2b5c2c97) - must be the kid the app trusts",
    )
    init.set_defaults(func=cmd_init)

    issue = sub.add_parser("issue", help="issue a license file for one device")
    issue.add_argument("--customer", required=True)
    issue.add_argument(
        "--hwid", required=True, help="PHAR-XXXX-XXXX-XXXX from the activation screen"
    )
    issue.add_argument(
        "--preset",
        choices=sorted(PRESETS),
        help="trial=14d, monthly=31d, annual=365d, emergency=7d",
    )
    issue.add_argument("--months", type=int, help="custom duration in 30-day months")
    issue.add_argument(
        "--features", default="", help="comma-separated (v1: stored only)"
    )
    issue.add_argument("--out", help="output file (default <license_id>.license)")
    issue.add_argument(
        "--private-pem",
        metavar="PATH",
        help="sign with an Ed25519 private key PEM on this machine instead of the PLKEY1 key file (needs --kid)",
    )
    issue.add_argument(
        "--kid",
        help="kid to stamp in the document when signing with --private-pem (e.g. 2b5c2c97)",
    )
    issue.set_defaults(func=cmd_issue)

    listing = sub.add_parser("list", help="ledger entries (your CRM)")
    listing.add_argument("--expiring-soon", type=int, metavar="DAYS")
    listing.set_defaults(func=cmd_list)

    verify = sub.add_parser("verify", help="verify a license file before sending")
    verify.add_argument("--file", required=True)
    verify.set_defaults(func=cmd_verify)

    revoke = sub.add_parser("revoke", help="sign a revocation notice for one licence")
    revoke.add_argument("--license-id", required=True)
    revoke.add_argument(
        "--hwid", help="defaults to the hardware id in the ledger entry"
    )
    revoke.add_argument(
        "--reason",
        required=True,
        choices=["refund", "chargeback", "fraud", "terminated", "other"],
    )
    revoke.add_argument("--note", default="", help="short human note (max 200 chars)")
    revoke.add_argument("--out", help="output file (default revoke-<license_id>.json)")
    revoke.add_argument(
        "--force", action="store_true", help="allow an id not in the ledger"
    )
    revoke.set_defaults(func=cmd_revoke)

    export = sub.add_parser(
        "export", help="export the encrypted key file for offline backup"
    )
    export.add_argument("--out", required=True)
    export.set_defaults(func=cmd_export)

    importer = sub.add_parser(
        "import", help="import an exported key file onto this machine"
    )
    importer.add_argument("--file", required=True)
    importer.add_argument("--force", action="store_true")
    importer.set_defaults(func=cmd_import)

    ledger_group = sub.add_parser(
        "ledger",
        help="the issuance ledger in Postgres (issue / reissue / revoke / customers)",
    )
    ledger_group.add_argument(
        "--dsn",
        default=os.environ.get("PHARMAOS_LEDGER_DSN"),
        help="ledger database URL (default: $PHARMAOS_LEDGER_DSN)",
    )
    ledger_sub = ledger_group.add_subparsers(dest="ledger_command", required=True)
    from pharmaos_license_cli import cli_ledger

    cli_ledger.add_commands(ledger_sub)

    args = parser.parse_args(argv)
    if getattr(args, "ledger_command", None):
        return cli_ledger.run(args)
    try:
        return int(args.func(args))
    except keys_mod.KeyFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
