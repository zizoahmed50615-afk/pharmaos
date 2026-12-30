"""The Windows arm, EXECUTED: init writes a key, issue signs with it, verify confirms the signature.

WHY THIS FILE IS SKIPPED EVERYWHERE ELSE. The other licensing tests drive the ACL check with SDDL
strings fed in by hand, which proves the parser and proves nothing about Windows: the check refused
every key on the vendor's own machine for a week while those tests were green, because the code that
had to run was `stat()` on NTFS, and no test on Linux can run it. Every assertion here reads a real
descriptor that Windows produced, through the same functions the CLI uses, so the skip on any other
platform is the point rather than an inconvenience.

WHAT IT PROVES, in the order the launch act happens:

  1. `init` on Windows writes a passphrase-encrypted key file and the CLI's own permission rule
     ACCEPTS it - the positive case that was failing. It also asserts that the file reports 0o666 to
     `stat()`, which is why the mode check could never be the control here.
  2. `issue` signs a licence with that key, and `verify` confirms the signature over the canonical
     payload. A fix that made the check pass while the key or the signature was wrong would fail
     here, and it would have looked identical from the check's side.
  3. The adoption path - `init --from-private-pem` with the kid the build trusts - works on Windows
     too, which is the route the vendor's real key takes: the private half is in his vault and the
     application trusts exactly one kid.
  4. A key EVERYONE can read is refused, and the refusal names the trustee and the SID behind it, so
     the negative case fails for the reason it exists rather than by accident.
  5. A descriptor with no DACL at all is refused: no access control is not "no broad trustee".
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from pharmaos_license_cli import cli
from pharmaos_license_cli import keys as keys_mod

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("win"),
    reason="a real Windows descriptor is the instrument; there is no substitute on another platform",
)

PASSPHRASE = "windows-ci-passphrase"
HWID = "PHAR-A1B2-C3D4-E5F6-7890"
EVERYONE = "S-1-1-0"
CUSTOMER = "صيدلية الاختبار"  # an Arabic customer name, because cp1252 consoles were a defect here


@pytest.fixture
def issuer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PHARMAOS_LICENSE_PASSPHRASE", PASSPHRASE)
    return tmp_path / "vendor" / "license-signing.key"


def _run(argv: list[str]) -> int:
    return cli.main(argv)


def _key_args(key_file: Path, ledger: Path) -> list[str]:
    return ["--key-file", str(key_file), "--ledger", str(ledger)]


def _grant_everyone_read(path: Path) -> None:
    """Make the file readable by Everyone, addressing the trustee by SID.

    By SID because the name is localised - "Everyone" is "الجميع" on the Windows this product ships
    to - and a test that grants by name would pass on the CI runner and prove nothing about his
    machine. This is the fixture the 24 December defect was found by writing.
    """
    done = subprocess.run(
        ["icacls", str(path), "/grant", f"*{EVERYONE}:(R)"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, f"icacls could not grant Everyone read: {done.stdout}{done.stderr}"


def test_init_writes_a_key_that_issue_will_accept(
    issuer: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The positive case: the vendor's own tool, on the platform it ships to."""
    ledger = tmp_path / "ledger.jsonl"
    assert _run([*_key_args(issuer, ledger), "init"]) == 0

    out = capsys.readouterr().out
    assert "readable by its owner, SYSTEM and Administrators only" in out, (
        "the positive case must print what it verified, not merely that it passed"
    )
    assert "DACL:" in out, "the check must name the descriptor it read"

    # The rule `issue` applies, applied to the file init just wrote.
    cli._require_private(issuer)

    # And the reason a mode check cannot be the control on this platform: every file reports 666.
    assert issuer.stat().st_mode & 0o777 == 0o666

    broad = cli._broad_aces_in(cli._windows_acl_sddl(issuer))
    assert broad == [], f"init left a key readable by {broad}"


def test_issue_signs_and_verify_confirms_the_signature(
    issuer: Path, tmp_path: Path
) -> None:
    """The whole chain, because a check that passes over a broken signature looks the same green."""
    ledger = tmp_path / "ledger.jsonl"
    licence = tmp_path / "customer.license"
    assert _run([*_key_args(issuer, ledger), "init"]) == 0
    assert (
        _run(
            [
                *_key_args(issuer, ledger),
                "issue",
                "--customer",
                CUSTOMER,
                "--hwid",
                HWID,
                "--preset",
                "annual",
                "--out",
                str(licence),
            ]
        )
        == 0
    )
    assert licence.is_file() and licence.stat().st_size > 0
    assert _run([*_key_args(issuer, ledger), "verify", "--file", str(licence)]) == 0


def test_adopting_a_pem_is_the_route_the_vendor_key_takes(
    issuer: Path, tmp_path: Path
) -> None:
    """`init --from-private-pem` is how the build's one trusted kid gets onto this machine.

    The vendor's private half lives in his vault and the application trusts exactly one kid, so this
    - not a freshly generated keypair - is the path a real customer licence is signed through.
    """
    ledger = tmp_path / "ledger.jsonl"
    pem = tmp_path / "vendor.pem"
    private = Ed25519PrivateKey.generate()
    pem.write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    keys_mod.protect_private_file(pem)  # as a careful operator would before adopting it

    assert (
        _run(
            [
                *_key_args(issuer, ledger),
                "init",
                "--from-private-pem",
                str(pem),
                "--kid",
                "35a6ff5e",
            ]
        )
        == 0
    )
    licence = tmp_path / "adopted.license"
    assert (
        _run(
            [
                *_key_args(issuer, ledger),
                "issue",
                "--customer",
                CUSTOMER,
                "--hwid",
                HWID,
                "--preset",
                "annual",
                "--out",
                str(licence),
            ]
        )
        == 0
    )
    assert _run([*_key_args(issuer, ledger), "verify", "--file", str(licence)]) == 0


def test_a_key_everyone_can_read_is_refused_for_that_reason(
    tmp_path: Path,
) -> None:
    """The negative case, on a real descriptor, refused because of WHO can read it."""
    pem = tmp_path / "shared" / "vendor.pem"
    pem.parent.mkdir()
    pem.write_bytes(b"not even a key: the refusal must happen before it is parsed")
    _grant_everyone_read(pem)

    with pytest.raises(keys_mod.KeyFileError) as refused:
        cli._require_private(pem)

    message = str(refused.value)
    assert "Everyone" in message, "the refusal must name the trustee"
    assert EVERYONE in message, "the refusal must name the SID it found"
    assert "icacls" in message, "the refusal must say how to fix it on this machine"


def test_a_descriptor_with_no_dacl_is_refused() -> None:
    """No access control is not the same as no broad trustee: everyone can read it."""
    assert cli._dacl_is_absent("D:")
    assert cli._dacl_is_absent("D:NO_ACCESS_CONTROL")
    assert cli._dacl_is_absent("O:AOG:D")  # a well-formed owner/group and an empty DACL
    assert not cli._dacl_is_absent("D:P(A;;FA;;;SY)")
