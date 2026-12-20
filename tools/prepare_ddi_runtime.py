"""Validate, gate and stage the minimal offline DDI runtime package.

The clinical dataset is intentionally not stored in Git.  A release job or a
developer supplies its immutable unpacked artifact through ``--source`` (or
``DDI_DATASET_DIR``).  On the bundled path this tool then:

1. checks the artifact identity and every runtime file against ``checksums.sha256``,
2. runs the release gate (``ddi_release_gate``), which decides row by row what a
   named pharmacist actually signed,
3. stages only the publishable rows, the review records they point at, and a
   rewritten manifest whose counts describe the file that ships,
4. writes ``release-gate.json`` next to the runtime files, so the installer
   carries the evidence of what was approved and what was excluded.

A gate failure is a build failure: the process exits non-zero and names every row
that cannot ship.  There is no warning-only path.

A spec whose ``release_status`` is ``NOT_BUNDLED`` describes a release that is
not shipped at all. For it this tool stages nothing and clears the destination,
so a developer running it by hand cannot leave an old artifact behind for
electron-builder to package.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from ddi_release_gate import GateConfigError, evaluate
from validate_ddi_approved_dataset import validate


DEFAULT_SOURCE = Path("outputs/ddi-free-source-20261113/normalized-v0.3.0")
DEFAULT_DESTINATION = Path("installer/dist/ddi")
REQUIRED_RUNTIME_FILES = (
    "manifest.json",
    "catalog/global-ingredients.jsonl",
    # The medication map. ddi_service reads it with required=False, so a dataset
    # staged without it starts cleanly and maps no medication to any ingredient.
    # It belongs on this list precisely because its absence is silent.
    "catalog/egyptian-medications.jsonl",
    "ddi/approved-interactions.jsonl",
    "ddi/source-relations.jsonl",
)
# Shipped when present. The runtime does not read it, but a pharmacist or an
# auditor can rebuild the approval chain behind any warning from it.
OPTIONAL_RUNTIME_FILES = ("ddi/review-records.jsonl",)
# A release that is not shipped. The same word the database record uses (see the
# ddi_dataset_versions release_status CHECK), so the spec, the build manifest and
# the database cannot describe one release in three vocabularies.
NOT_BUNDLED_STATUS = "NOT_BUNDLED"


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def _read_checksums(path: Path) -> dict[str, str]:
    checksums: dict[str, str] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2 or len(parts[0]) != 64:
            raise ValueError(f"Invalid checksum record at {path}:{line_number}")
        checksums[parts[1].lstrip("*")] = parts[0].lower()
    return checksums


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_relative_path(value: str) -> Path:
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Runtime file must be a safe relative path: {value}")
    return relative


def prepare(source: Path, destination: Path, spec_path: Path) -> dict[str, Any]:
    source = source.resolve()
    destination = destination.resolve()
    spec = _read_json(spec_path.resolve())
    expected_id = spec.get("dataset_id")
    expected_version = spec.get("dataset_version")
    expected_status = spec.get("release_status")
    if not all(isinstance(value, str) and value for value in (expected_id, expected_version)):
        raise ValueError(f"DDI release spec is missing dataset identity: {spec_path}")

    if expected_status == NOT_BUNDLED_STATUS:
        # Nothing is bundled: stage nothing, and require no artifact at all
        # (--source is never read on this path).
        #
        # The rmtree is the load-bearing line, not the early return. Without it a
        # developer who stages a real release, then switches the spec to
        # NOT_BUNDLED, leaves yesterday's installer/dist/ddi on disk and
        # electron-builder packages a dataset the record says is not there. An
        # early return only stops this tool from writing; it does not stop the
        # build from shipping what is already written.
        if destination.exists():
            # Refuse to clear anything that is not a staged runtime. The rmtree
            # above is meant for installer/dist/ddi, and --destination is a
            # free-form path; deleting a directory that holds no staged manifest
            # (an empty one is fine) would be this tool reaching outside its job.
            if not destination.is_dir():
                raise ValueError(f"NOT_BUNDLED destination is not a directory: {destination}")
            staged = (destination / "manifest.json").is_file()
            if not staged and any(destination.iterdir()):
                raise ValueError(
                    "Refusing to clear a NOT_BUNDLED destination that does not look like a "
                    f"staged DDI runtime (no manifest.json): {destination}"
                )
            shutil.rmtree(destination)
        return {
            "dataset_id": expected_id,
            "dataset_version": expected_version,
            "release_status": NOT_BUNDLED_STATUS,
            "bundled": False,
            "destination": str(destination),
            "files": {},
        }

    manifest = _read_json(source / "manifest.json")
    for field, expected in (
        ("dataset_id", expected_id),
        ("dataset_version", expected_version),
        ("release_status", expected_status),
    ):
        if manifest.get(field) != expected:
            raise ValueError(
                f"DDI {field} mismatch: expected {expected!r}, got {manifest.get(field)!r}"
            )
    if manifest.get("release_status") != "CLINICALLY_APPROVED":
        raise ValueError("Only a CLINICALLY_APPROVED DDI release may be staged for runtime")
    if manifest.get("clinical_approval_required") is True and not manifest.get(
        "pharmacist_reviewer_id"
    ):
        raise ValueError("Clinically approved DDI release has no pharmacist reviewer")

    # Source artifact integrity first: the gate must judge the bytes we were
    # given, not a file that changed underneath the checksum list.
    checksums_path = source / "checksums.sha256"
    if not checksums_path.is_file():
        raise ValueError(f"DDI artifact is missing checksums.sha256: {checksums_path}")
    checksums = _read_checksums(checksums_path)

    runtime_files = tuple(spec.get("required_runtime_files") or REQUIRED_RUNTIME_FILES)
    if runtime_files != REQUIRED_RUNTIME_FILES:
        raise ValueError("DDI release spec runtime file list does not match the runtime contract")
    for relative_name in runtime_files:
        source_file = source / _safe_relative_path(relative_name)
        if not source_file.is_file():
            raise ValueError(f"DDI runtime file is missing: {source_file}")
        expected_sha = checksums.get(relative_name)
        if expected_sha is None:
            raise ValueError(f"DDI runtime file has no checksum: {relative_name}")
        actual_sha = _sha256(source_file)
        if actual_sha != expected_sha:
            raise ValueError(
                f"DDI checksum mismatch for {relative_name}: expected {expected_sha}, got {actual_sha}"
            )

    # Structural validation of the approved rows (unchanged), then the sign-off
    # gate, which decides what may actually reach a customer.
    validation = validate(source)
    try:
        gate = evaluate(source, spec_path.resolve())
    except GateConfigError as exc:
        raise ValueError(f"DDI release spec is unusable: {exc}") from exc
    gate_report = gate.as_dict()
    if not gate.ok:
        blocked = [finding.as_dict() for finding in gate.findings]
        raise ValueError(
            "DDI release gate refused the artifact: "
            + json.dumps(blocked, ensure_ascii=False, indent=2)
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_path = Path(tempfile.mkdtemp(prefix=f"{destination.name}-", dir=destination.parent))
    written: dict[str, str] = {}
    try:
        # Only the signed rows reach a customer. The staged file is what the
        # dataset attestation has to cover, so its hash is recorded here and in
        # the manifest: the release step signs this exact number.
        approved_path = temp_path / "ddi" / "approved-interactions.jsonl"
        approved_path.parent.mkdir(parents=True, exist_ok=True)
        approved_path.write_text(
            "".join(
                json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                for row in gate.publishable
            ),
            encoding="utf-8",
        )
        written["ddi/approved-interactions.jsonl"] = _sha256(approved_path)
        approved_pairs_sha256 = written["ddi/approved-interactions.jsonl"]

        staged_manifest = dict(manifest)
        staged_manifest["approved_interactions"] = len(gate.publishable)
        staged_manifest["approved_pairs_sha256"] = approved_pairs_sha256
        staged_manifest["release_gate"] = {
            "gate_version": gate_report["gate_version"],
            "publication_policy": spec.get("publication_policy"),
            "publishable": gate.counts["publishable"],
            "excluded": gate.counts["excluded"],
            "review_records": gate.counts["review_records"],
        }
        manifest_path = temp_path / "manifest.json"
        manifest_path.write_text(
            json.dumps(staged_manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        written["manifest.json"] = _sha256(manifest_path)

        for relative_name in runtime_files:
            if relative_name in written:
                continue
            target = temp_path / _safe_relative_path(relative_name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative_name, target)
            written[relative_name] = _sha256(target)

        for relative_name in OPTIONAL_RUNTIME_FILES:
            source_file = source / _safe_relative_path(relative_name)
            if not source_file.is_file():
                continue
            target = temp_path / relative_name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, target)
            written[relative_name] = _sha256(target)

        (temp_path / "release-gate.json").write_text(
            json.dumps(gate_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (temp_path / "checksums.sha256").write_text(
            "".join(f"{digest}  {name}\n" for name, digest in written.items()),
            encoding="utf-8",
        )
        if destination.exists():
            shutil.rmtree(destination)
        temp_path.replace(destination)
    except Exception:
        shutil.rmtree(temp_path, ignore_errors=True)
        raise

    return {
        "dataset_id": expected_id,
        "dataset_version": expected_version,
        "release_status": expected_status,
        "bundled": True,
        "publication_policy": spec.get("publication_policy"),
        "approved_records": len(gate.publishable),
        "excluded_records": gate.counts["excluded"],
        "validated_records": validation["approved_records"],
        "approved_pairs_sha256": approved_pairs_sha256,
        "destination": str(destination),
        "files": written,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--destination", type=Path, default=DEFAULT_DESTINATION)
    parser.add_argument(
        "--spec", type=Path, default=Path("installer/ddi-runtime-release.json")
    )
    args = parser.parse_args(argv)
    try:
        summary = prepare(args.source, args.destination, args.spec)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
