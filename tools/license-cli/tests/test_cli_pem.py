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
    _write_pem(pem, mode=0o644)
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
    assert "0600" in capsys.readouterr().out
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
