"""F-07b — an update package has to prove where it came from before it is applied.

Each test is one way a package can lie: no signature, the wrong key, a manifest
edited after signing, a file that is not the bytes the vendor hashed, a package
that would migrate the database backwards, and the pre-launch state where no
update key is baked at all. The valid case is there so the refusals mean
something.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pharmaos_api.licensing.update_errors import (
    UPDATE_INVALID_SIGNATURE,
    UPDATE_KEY_NOT_BAKED,
    UPDATE_MANIFEST_INVALID,
    UPDATE_SCHEMA_DOWNGRADE,
    UPDATE_TAMPERED,
    UPDATE_UNKNOWN_KEY,
    UPDATE_UNSIGNED,
    UpdateVerificationError,
)
from pharmaos_api.licensing.update_manifest import (
    build_manifest_body,
    parse_update_manifest,
    sign_update_manifest,
    verify_update_manifest,
)

KID = "3f9a1c2d"


@pytest.fixture
def keypair() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """A package directory that looks like a release: setup exe + an asset."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "PharmaOS-Setup-1.2.0.exe").write_bytes(b"MZ" + b"\x00" * 4094)
    (dist / "app.asar").write_bytes(b"asar-bytes" * 128)
    return dist


def _sign(
    package: Path,
    key: Ed25519PrivateKey,
    *,
    version: str = "1.2.0",
    schema_version: str = "20261212001500",
    kid: str = KID,
) -> bytes:
    body = build_manifest_body(
        version=version,
        build="20261212000000",
        channel="stable",
        kid=kid,
        min_from_version="1.1.0",
        schema_version=schema_version,
        package_dir=package,
        files=["PharmaOS-Setup-1.2.0.exe", "app.asar"],
    )
    return sign_update_manifest(body, private_key=key, kid=kid)


def _trust(key: Ed25519PrivateKey, kid: str = KID) -> dict[str, object]:
    public = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    assert b"PUBLIC KEY" in public
    return {"public_key": key.public_key(), "accepted_kids": frozenset({kid})}


def test_a_correctly_signed_package_is_accepted(package: Path, keypair: Ed25519PrivateKey) -> None:
    signed = _sign(package, keypair)
    manifest = verify_update_manifest(signed, package_dir=package, **_trust(keypair))  # type: ignore[arg-type]
    assert manifest.version == "1.2.0"
    assert manifest.schema_version == "20261212001500"
    assert {entry.path for entry in manifest.files} == {"PharmaOS-Setup-1.2.0.exe", "app.asar"}


def test_an_unsigned_manifest_is_refused(package: Path, keypair: Ed25519PrivateKey) -> None:
    document = json.loads(_sign(package, keypair))
    document.pop("signature")
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(json.dumps(document), **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_UNSIGNED


def test_an_empty_signature_is_refused(package: Path, keypair: Ed25519PrivateKey) -> None:
    document = json.loads(_sign(package, keypair))
    document["signature"] = ""
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(json.dumps(document), **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_UNSIGNED


def test_a_signature_from_another_key_is_refused(package: Path, keypair: Ed25519PrivateKey) -> None:
    signed = _sign(package, keypair)
    attacker = Ed25519PrivateKey.generate()
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(signed, **_trust(attacker))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_INVALID_SIGNATURE
    assert excinfo.value.reason == "signature_does_not_match_manifest"


def test_a_manifest_edited_after_signing_is_refused(
    package: Path, keypair: Ed25519PrivateKey
) -> None:
    document = json.loads(_sign(package, keypair))
    document["version"] = "1.2.1"
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(json.dumps(document), **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_INVALID_SIGNATURE


def test_a_swapped_hash_is_refused(package: Path, keypair: Ed25519PrivateKey) -> None:
    document = json.loads(_sign(package, keypair))
    document["files"][0]["sha256"] = "0" * 64
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(json.dumps(document), **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_INVALID_SIGNATURE


def test_package_bytes_that_do_not_match_the_hash_are_refused(
    package: Path, keypair: Ed25519PrivateKey
) -> None:
    signed = _sign(package, keypair)
    target = package / "app.asar"
    target.write_bytes(target.read_bytes() + b"evil")
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(signed, package_dir=package, **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_TAMPERED
    assert "app.asar" in str(excinfo.value.reason)


def test_a_missing_package_file_is_refused(package: Path, keypair: Ed25519PrivateKey) -> None:
    signed = _sign(package, keypair)
    (package / "PharmaOS-Setup-1.2.0.exe").unlink()
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(signed, package_dir=package, **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_TAMPERED
    assert "file_missing" in str(excinfo.value.reason)


def test_a_kid_this_build_does_not_accept_is_refused(
    package: Path, keypair: Ed25519PrivateKey
) -> None:
    signed = _sign(package, keypair, kid="deadbeef")
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(signed, **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_UNKNOWN_KEY


def test_no_baked_update_key_refuses_everything(package: Path, keypair: Ed25519PrivateKey) -> None:
    """The pre-launch state: the tree has no update key, so nothing is accepted."""
    signed = _sign(package, keypair)
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(signed, package_dir=package)
    assert excinfo.value.code == UPDATE_KEY_NOT_BAKED


def test_a_package_that_would_migrate_backwards_is_refused(
    package: Path, keypair: Ed25519PrivateKey
) -> None:
    signed = _sign(package, keypair, schema_version="20261212001200")
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(
            signed,
            installed_schema_version="20261212001500",
            **_trust(keypair),  # type: ignore[arg-type]
        )
    assert excinfo.value.code == UPDATE_SCHEMA_DOWNGRADE


def test_a_file_path_cannot_escape_the_package(package: Path, keypair: Ed25519PrivateKey) -> None:
    document = json.loads(_sign(package, keypair))
    document["files"][0]["path"] = "../../windows/system32/evil.dll"
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(json.dumps(document), **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_MANIFEST_INVALID
    assert "traversal" in str(excinfo.value.reason)


def test_an_unknown_field_is_refused(package: Path, keypair: Ed25519PrivateKey) -> None:
    document = json.loads(_sign(package, keypair))
    document["skip_verification"] = True
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(json.dumps(document), **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_MANIFEST_INVALID
    assert "unknown_fields" in str(excinfo.value.reason)


def test_a_duplicate_json_key_is_refused(package: Path, keypair: Ed25519PrivateKey) -> None:
    signed = _sign(package, keypair).decode("utf-8")
    forged = signed[:-1] + ', "version": "9.9.9"}'
    with pytest.raises(UpdateVerificationError) as excinfo:
        verify_update_manifest(forged, **_trust(keypair))  # type: ignore[arg-type]
    assert excinfo.value.code == UPDATE_MANIFEST_INVALID


def test_the_signature_is_over_the_validated_fields(
    package: Path, keypair: Ed25519PrivateKey
) -> None:
    """Re-serialising the manifest (pretty printing, key order) must not break it."""
    signed = json.loads(_sign(package, keypair))
    reordered = {key: signed[key] for key in reversed(list(signed))}
    manifest = verify_update_manifest(
        json.dumps(reordered, indent=4), package_dir=package, **_trust(keypair)  # type: ignore[arg-type]
    )
    assert manifest.version == "1.2.0"
    parsed = parse_update_manifest(json.dumps(reordered))
    assert base64.b64decode(signed["signature"]) == parsed.signature


def test_the_cli_refuses_a_tampered_package_and_accepts_a_good_one(
    tmp_path: Path, package: Path, keypair: Ed25519PrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The installer calls this exact path, so it is proven end to end."""
    from pharmaos_api import cli
    from pharmaos_api.licensing import vendor_key

    pem = (
        keypair.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    monkeypatch.setattr(vendor_key, "UPDATE_PUBLIC_KEY_PEM", pem)
    monkeypatch.setattr(vendor_key, "UPDATE_ACCEPTED_KIDS", frozenset({KID}))

    manifest_path = tmp_path / "1.2.0.manifest.json"
    manifest_path.write_bytes(_sign(package, keypair))

    accepted = cli.main(
        [
            "update",
            "verify",
            "--manifest",
            str(manifest_path),
            "--package-dir",
            str(package),
            "--json",
        ]
    )
    assert accepted == 0

    (package / "app.asar").write_bytes(b"not the vendor's bytes")
    refused = cli.main(
        [
            "update",
            "verify",
            "--manifest",
            str(manifest_path),
            "--package-dir",
            str(package),
            "--json",
        ]
    )
    assert refused == 1
