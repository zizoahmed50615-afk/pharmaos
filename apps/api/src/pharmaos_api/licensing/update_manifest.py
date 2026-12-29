"""F-07b — an update package has to prove where it came from before it is applied.

Authenticode on the setup .exe proves the file was signed by someone holding a
Windows certificate. It says nothing about which version the package is, which
schema it will migrate, or whether the other files in the package are the ones
the vendor built, and the rollback path does not check it at all. So an update
ships a manifest, signed with the vendor's Ed25519 key, that names the version,
the channel, the schema it brings, the version it upgrades from, and every file
with its size and SHA-256.

The verifier refuses anything it cannot prove:

* no signature at all -> `update_unsigned`
* a key id this build does not accept -> `update_unknown_key`
* a signature that does not verify -> `update_invalid_signature`
* a manifest edited after signing -> the signature no longer matches, because it
  covers every field (version, hashes, channel, schema)
* a package file whose bytes are not the hash in the manifest -> `update_tampered`
* a package that would migrate the database backwards -> `update_schema_downgrade`
  (going back is a backup restore, not an update)
* no baked update key at all -> `update_key_not_baked` (fail closed)

The signed bytes are rebuilt from the validated fields, never from the parsed
document, so an extra field or a duplicate key cannot ride along inside the
signature.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from pharmaos_api.licensing.canonical import canonical_json_bytes, iso_z, loads_strict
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

MANIFEST_VERSION = 1
PRODUCT = "pharmaos"
CHANNELS = ("stable", "beta")

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SCHEMA_VERSION = re.compile(r"^\d{14}$")
_KID = re.compile(r"^[0-9a-f]{8,64}$")

_FIELDS = (
    "manifest_version",
    "product",
    "version",
    "build",
    "channel",
    "kid",
    "issued_at",
    "min_from_version",
    "schema_version",
    "files",
)


@dataclass(frozen=True)
class UpdateFile:
    path: str
    sha256: str
    size: int


@dataclass(frozen=True)
class UpdateManifestV1:
    version: str
    build: str
    channel: str
    kid: str
    issued_at: str
    min_from_version: str
    schema_version: str
    files: tuple[UpdateFile, ...]
    signature: bytes

    def signed_body(self) -> dict[str, Any]:
        """The exact document the vendor signed, rebuilt from validated fields."""
        return {
            "manifest_version": MANIFEST_VERSION,
            "product": PRODUCT,
            "version": self.version,
            "build": self.build,
            "channel": self.channel,
            "kid": self.kid,
            "issued_at": self.issued_at,
            "min_from_version": self.min_from_version,
            "schema_version": self.schema_version,
            "files": [{"path": f.path, "sha256": f.sha256, "size": f.size} for f in self.files],
        }


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise UpdateVerificationError(UPDATE_MANIFEST_INVALID, reason)


def _safe_relative_path(raw: Any) -> str:
    _require(isinstance(raw, str) and raw != "", "file_path_missing")
    path = str(raw).replace("\\", "/")
    _require(not path.startswith("/"), f"file_path_absolute:{path}")
    _require(not re.match(r"^[A-Za-z]:", path), f"file_path_absolute:{path}")
    parts = [part for part in path.split("/") if part not in ("", ".")]
    _require(".." not in parts, f"file_path_traversal:{path}")
    _require(bool(parts), f"file_path_empty:{path}")
    return "/".join(parts)


def parse_update_manifest(raw: bytes | str) -> UpdateManifestV1:
    """Parse and validate a manifest. Anything unexpected is a refusal, not a default."""
    try:
        document = loads_strict(raw)
    except ValueError as exc:
        raise UpdateVerificationError(UPDATE_MANIFEST_INVALID, f"not_json:{exc}") from exc

    if not isinstance(document, dict):
        raise UpdateVerificationError(UPDATE_MANIFEST_INVALID, "not_an_object")
    signature_raw = document.get("signature")
    if signature_raw is None or signature_raw == "":
        raise UpdateVerificationError(UPDATE_UNSIGNED, "manifest_has_no_signature")
    _require(isinstance(signature_raw, str), "signature_not_a_string")

    unknown = set(document) - set(_FIELDS) - {"signature"}
    _require(not unknown, f"unknown_fields:{','.join(sorted(unknown))}")

    _require(document.get("manifest_version") == MANIFEST_VERSION, "manifest_version_unsupported")
    _require(document.get("product") == PRODUCT, "product_mismatch")

    version = document.get("version")
    _require(
        isinstance(version, str) and version != "" and version.strip() == version, "version_invalid"
    )
    build = document.get("build")
    _require(isinstance(build, str) and build != "", "build_invalid")
    channel = document.get("channel")
    _require(channel in CHANNELS, "channel_invalid")
    kid = document.get("kid")
    _require(isinstance(kid, str) and bool(_KID.match(kid)), "kid_invalid")
    issued_at = document.get("issued_at")
    _require(isinstance(issued_at, str) and issued_at.endswith("Z"), "issued_at_invalid")
    min_from_version = document.get("min_from_version")
    _require(
        isinstance(min_from_version, str) and min_from_version != "", "min_from_version_invalid"
    )
    schema_version = document.get("schema_version")
    _require(
        isinstance(schema_version, str) and bool(_SCHEMA_VERSION.match(schema_version)),
        "schema_version_invalid",
    )

    files_raw = document.get("files")
    if not isinstance(files_raw, list) or not files_raw:
        raise UpdateVerificationError(UPDATE_MANIFEST_INVALID, "files_missing")
    files: list[UpdateFile] = []
    seen: set[str] = set()
    for entry in files_raw:
        if not isinstance(entry, dict):
            raise UpdateVerificationError(UPDATE_MANIFEST_INVALID, "file_entry_not_an_object")
        _require(set(entry) == {"path", "sha256", "size"}, "file_entry_fields")
        path = _safe_relative_path(entry.get("path"))
        _require(path not in seen, f"file_listed_twice:{path}")
        seen.add(path)
        digest = entry.get("sha256")
        _require(
            isinstance(digest, str) and bool(_SHA256.match(digest)), f"file_hash_invalid:{path}"
        )
        size = entry.get("size")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise UpdateVerificationError(UPDATE_MANIFEST_INVALID, f"file_size_invalid:{path}")
        files.append(UpdateFile(path=path, sha256=str(digest), size=size))

    try:
        signature = base64.b64decode(signature_raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UpdateVerificationError(UPDATE_MANIFEST_INVALID, "signature_not_base64") from exc
    _require(len(signature) == 64, "signature_wrong_length")

    return UpdateManifestV1(
        version=str(version),
        build=str(build),
        channel=str(channel),
        kid=str(kid),
        issued_at=str(issued_at),
        min_from_version=str(min_from_version),
        schema_version=str(schema_version),
        files=tuple(files),
        signature=signature,
    )


def sign_update_manifest(
    body: dict[str, Any], *, private_key: Ed25519PrivateKey, kid: str
) -> bytes:
    """Vendor side: produce the signed manifest bytes for a package.

    The caller supplies the fields except `signature`; they are validated by the
    same parser the verifier uses before anything is signed, so a malformed
    manifest cannot be published.
    """
    document = {**body, "signature": base64.b64encode(b"\x00" * 64).decode("ascii")}
    parsed = parse_update_manifest(canonical_json_bytes(document))
    signature = private_key.sign(canonical_json_bytes(parsed.signed_body()))
    signed = {**parsed.signed_body(), "signature": base64.b64encode(signature).decode("ascii")}
    parse_update_manifest(canonical_json_bytes(signed))
    return canonical_json_bytes(signed)


def verify_package_files(manifest: UpdateManifestV1, package_dir: Path) -> None:
    """Every listed file must be present, the listed size, and the listed bytes."""
    root = package_dir.resolve()
    for entry in manifest.files:
        candidate = (root / entry.path).resolve()
        if root not in candidate.parents and candidate != root:
            raise UpdateVerificationError(UPDATE_TAMPERED, f"file_outside_package:{entry.path}")
        if not candidate.is_file():
            raise UpdateVerificationError(UPDATE_TAMPERED, f"file_missing:{entry.path}")
        if candidate.stat().st_size != entry.size:
            raise UpdateVerificationError(UPDATE_TAMPERED, f"file_size_mismatch:{entry.path}")
        digest = hashlib.sha256()
        with candidate.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != entry.sha256:
            raise UpdateVerificationError(UPDATE_TAMPERED, f"file_hash_mismatch:{entry.path}")


def verify_update_manifest(
    raw: bytes | str,
    *,
    public_key: Ed25519PublicKey | None = None,
    accepted_kids: frozenset[str] | None = None,
    package_dir: Path | None = None,
    installed_schema_version: str | None = None,
) -> UpdateManifestV1:
    """Prove a manifest is the vendor's, and (optionally) that the package matches it.

    `public_key`/`accepted_kids` exist for tests and for the release tooling to
    check a package before publishing; the device path passes neither and uses
    the key baked into the build.
    """
    manifest = parse_update_manifest(raw)

    if public_key is None or accepted_kids is None:
        from pharmaos_api.licensing.vendor_key import update_accepted_kids, update_public_key

        if public_key is None:
            public_key = update_public_key()
        if accepted_kids is None:
            accepted_kids = update_accepted_kids()

    if not accepted_kids:
        raise UpdateVerificationError(UPDATE_KEY_NOT_BAKED, "no_accepted_kid")
    if manifest.kid not in accepted_kids:
        raise UpdateVerificationError(UPDATE_UNKNOWN_KEY, f"kid_not_accepted:{manifest.kid}")

    try:
        public_key.verify(manifest.signature, canonical_json_bytes(manifest.signed_body()))
    except InvalidSignature as exc:
        raise UpdateVerificationError(
            UPDATE_INVALID_SIGNATURE, "signature_does_not_match_manifest"
        ) from exc

    if installed_schema_version is not None and manifest.schema_version < installed_schema_version:
        raise UpdateVerificationError(
            UPDATE_SCHEMA_DOWNGRADE,
            f"package_schema_{manifest.schema_version}_below_installed_{installed_schema_version}",
        )

    if package_dir is not None:
        verify_package_files(manifest, package_dir)

    return manifest


def describe_manifest(manifest: UpdateManifestV1) -> dict[str, Any]:
    """The facts the installer prints once a package is accepted."""
    return {
        "version": manifest.version,
        "build": manifest.build,
        "channel": manifest.channel,
        "kid": manifest.kid,
        "issued_at": manifest.issued_at,
        "min_from_version": manifest.min_from_version,
        "schema_version": manifest.schema_version,
        "files": [{"path": f.path, "size": f.size, "sha256": f.sha256} for f in manifest.files],
    }


def build_manifest_body(
    *,
    version: str,
    build: str,
    channel: str,
    kid: str,
    min_from_version: str,
    schema_version: str,
    package_dir: Path,
    files: list[str],
    issued_at: Any = None,
) -> dict[str, Any]:
    """Hash the given files and return the manifest body, ready to be signed."""
    import datetime as dt

    entries: list[dict[str, Any]] = []
    for relative in files:
        path = (package_dir / relative).resolve()
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        entries.append(
            {"path": relative, "sha256": digest.hexdigest(), "size": path.stat().st_size}
        )
    stamp = issued_at or dt.datetime.now(dt.UTC).replace(microsecond=0)
    return {
        "manifest_version": MANIFEST_VERSION,
        "product": PRODUCT,
        "version": version,
        "build": build,
        "channel": channel,
        "kid": kid,
        "issued_at": iso_z(stamp),
        "min_from_version": min_from_version,
        "schema_version": schema_version,
        "files": entries,
    }
