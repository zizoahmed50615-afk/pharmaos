"""The vendor's own keypair, adopted instead of minted.

The signing key was generated outside this tool. `init` could only generate one, so the tool could
not be pointed at the key that already exists - and the kid he chose (2b5c2c97) is what the
application's trust map will carry, which a freshly generated pair would never match. These tests
prove the adoption path end to end: the PEM goes in, a PLKEY1 file comes out carrying the same
public key and the kid he named, and a licence signed straight from the PEM verifies against that
public key.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pharmaos_license_cli.canonical import canonical_json_bytes
from pharmaos_license_cli.cli import main
from pharmaos_license_cli.keys import load_key_file

PASSPHRASE = b"test-passphrase-only"
KID = "2b5c2c97"


def _write_pem(path: Path, *, mode: int = 0o600) -> Ed25519PrivateKey:
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path.write_bytes(pem)
    os.chmod(path, mode)
    return key


def _make_readable_by_others(path: Path) -> None:
    """Make `path` readable by anyone, on the platform's own terms.

    os.chmod(0o644) DOES NOT DO THIS ON WINDOWS: the mode carries only the read-only flag, and
    NTFS permissions are an ACL, so the file stays owner-only. The check was therefore never
    given a group-readable key on the runner - it was given an owner-only one and correctly
    accepted it, and the test read as "the CLI accepted a world-readable private key", which is
    the worst possible sentence to be wrong about (measured 24 Dec 2026: "assert 0 == 1").
    S-1-1-0 is Everyone's well-known SID, because the name is localised on a non-English Windows
    and a literal "Everyone" would match nothing in icacls' output.
    """
    if os.name != "nt":
        os.chmod(path, 0o644)
        return
    done = subprocess.run(
        ["icacls", str(path), "/grant", "*S-1-1-0:R"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert done.returncode == 0, (
        f"cannot grant Everyone read on {path}, so this test cannot create its own premise: "
        f"icacls exited {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}"
    )


def _public_der(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


@pytest.fixture(autouse=True)
def _passphrase(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHARMAOS_LICENSE_PASSPHRASE", PASSPHRASE.decode())


def test_init_adopts_a_pem_and_keeps_its_public_key(tmp_path: Path) -> None:
    pem = tmp_path / "vendor.pem"
    original = _write_pem(pem)
    key_file = tmp_path / "license-signing.key"

    assert (
        main(
            [
                "--key-file",
                str(key_file),
                "init",
                "--from-private-pem",
                str(pem),
                "--kid",
                KID,
            ]
        )
        == 0
    )

    kid, seed = load_key_file(key_file, passphrase=PASSPHRASE)
    adopted = Ed25519PrivateKey.from_private_bytes(seed)
    assert kid == KID
    assert _public_der(adopted) == _public_der(original)


def test_init_refuses_to_adopt_without_a_kid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pem = tmp_path / "vendor.pem"
    _write_pem(pem)
    key_file = tmp_path / "license-signing.key"

    assert (
        main(["--key-file", str(key_file), "init", "--from-private-pem", str(pem)]) == 2
    )
    assert "--kid" in capsys.readouterr().out
    assert not key_file.exists()


def test_init_refuses_a_pem_others_can_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pem = tmp_path / "vendor.pem"
    _write_pem(pem)
    _make_readable_by_others(pem)
    key_file = tmp_path / "license-signing.key"

    assert (
        main(
            [
                "--key-file",
                str(key_file),
                "init",
                "--from-private-pem",
                str(pem),
                "--kid",
                KID,
            ]
        )
        == 1
    )
    # THE REFUSAL MUST SAY WHY, on the platform's own terms. Asserting the exit code alone would
    # pass on any failure at all, including a crash; the message is the evidence that the ACL check
    # is what refused. POSIX names the mode it found; on Windows the refusal names the principal
    # icacls listed, which is the constant this CLI matches on and therefore English on any locale.
    out = capsys.readouterr().out
    expected = "0600" if os.name != "nt" else "readable by Everyone"
    assert expected in out, f"the refusal must say why the key is refused; it printed: {out!r}"
    assert not key_file.exists()


def test_init_still_refuses_to_overwrite(tmp_path: Path) -> None:
    pem = tmp_path / "vendor.pem"
    _write_pem(pem)
    key_file = tmp_path / "license-signing.key"
    assert (
        main(
            [
                "--key-file",
                str(key_file),
                "init",
                "--from-private-pem",
                str(pem),
                "--kid",
                KID,
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "--key-file",
                str(key_file),
                "init",
                "--from-private-pem",
                str(pem),
                "--kid",
                KID,
            ]
        )
        == 1
    )


def test_issue_signs_from_the_pem_and_stamps_the_kid(tmp_path: Path) -> None:
    pem = tmp_path / "vendor.pem"
    key = _write_pem(pem)
    out = tmp_path / "lic.license"
    ledger = tmp_path / "ledger.jsonl"

    code = main(
        [
            "--ledger",
            str(ledger),
            "issue",
            "--private-pem",
            str(pem),
            "--kid",
            KID,
            "--customer",
            "صيدلية الاختبار",
            "--hwid",
            "PHAR-4F19-A2C7-9B3E-1234",
            "--preset",
            "annual",
            "--out",
            str(out),
        ]
    )
    assert code == 0

    document = json.loads(out.read_bytes())
    assert document["kid"] == KID
    assert document["payload"]["hwid"] == "PHAR-4F19-A2C7-9B3E-1234"
    signature = base64.b64decode(document["signature"])
    key.public_key().verify(signature, canonical_json_bytes(document["payload"]))


def test_issue_refuses_a_pem_without_a_kid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pem = tmp_path / "vendor.pem"
    _write_pem(pem)
    out = tmp_path / "lic.license"

    code = main(
        [
            "--ledger",
            str(tmp_path / "ledger.jsonl"),
            "issue",
            "--private-pem",
            str(pem),
            "--customer",
            "x",
            "--hwid",
            "PHAR-4F19-A2C7-9B3E-1234",
            "--preset",
            "trial",
            "--out",
            str(out),
        ]
    )
    assert code == 2
    assert "--kid" in capsys.readouterr().out
    assert not out.exists()
