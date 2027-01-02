"""The installer must not package a dataset its own record says is not there.

Covers the NOT_BUNDLED branch of tools/prepare_ddi_runtime.py. The dangerous
case is not "nothing is staged"; it is "nothing is staged and yesterday's
artifact is still in installer/dist/ddi", because electron-builder would package
it and the shipped installer would carry a dataset the spec denies.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = REPO_ROOT / "tools"

# The tool imports its validator by module name from the same directory.
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import ddi_release_gate  # noqa: E402
import prepare_ddi_runtime  # noqa: E402

from pharmaos_api.services.ddi_service import DdiDataset  # noqa: E402


def _spec(path: Path, **overrides: object) -> Path:
    spec = {
        "dataset_id": "pharmaos-free-source-ddi-organized",
        "dataset_version": "0.5.0-approved",
        "release_status": "NOT_BUNDLED",
        "required_runtime_files": [],
    }
    spec.update(overrides)
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def test_not_bundled_stages_nothing_and_needs_no_artifact(tmp_path: Path) -> None:
    """A NOT_BUNDLED spec must not read --source: the artifact may not exist here."""

    destination = tmp_path / "dist" / "ddi"
    report = prepare_ddi_runtime.prepare(
        tmp_path / "no-such-artifact",
        destination,
        _spec(tmp_path / "spec.json"),
    )

    assert report["bundled"] is False
    assert report["release_status"] == "NOT_BUNDLED"
    assert report["dataset_version"] == "0.5.0-approved"
    assert report["files"] == {}
    assert not destination.exists()


def test_not_bundled_removes_a_stale_staged_artifact(tmp_path: Path) -> None:
    """The one way this branch could still ship a dataset: leaving the old one."""

    destination = tmp_path / "dist" / "ddi"
    (destination / "ddi").mkdir(parents=True)
    (destination / "manifest.json").write_text(
        '{"dataset_version": "0.5.0-approved"}', encoding="utf-8"
    )
    (destination / "ddi" / "approved-interactions.jsonl").write_text("{}\n", encoding="utf-8")

    prepare_ddi_runtime.prepare(
        tmp_path / "no-such-artifact",
        destination,
        _spec(tmp_path / "spec.json"),
    )

    assert not destination.exists(), "a stale installer/dist/ddi would be packaged"


def test_not_bundled_still_requires_dataset_identity(tmp_path: Path) -> None:
    spec = _spec(tmp_path / "spec.json")
    payload = json.loads(spec.read_text(encoding="utf-8"))
    payload.pop("dataset_id")
    spec.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="missing dataset identity"):
        prepare_ddi_runtime.prepare(tmp_path, tmp_path / "dist", spec)


def test_approved_spec_still_refuses_a_missing_artifact(tmp_path: Path) -> None:
    """The bundled path is unchanged: no artifact, no staging."""

    spec = _spec(tmp_path / "spec.json", release_status="CLINICALLY_APPROVED")

    with pytest.raises(Exception, match="manifest.json"):
        prepare_ddi_runtime.prepare(tmp_path / "no-such-artifact", tmp_path / "dist", spec)


def test_not_bundled_refuses_to_clear_a_directory_that_is_not_a_staged_runtime(
    tmp_path: Path,
) -> None:
    """--destination is a free-form path; rmtree must not eat an unrelated one."""

    destination = tmp_path / "somebody-elses-data"
    destination.mkdir()
    (destination / "invoices.csv").write_text("x", encoding="utf-8")

    with pytest.raises(ValueError, match="does not look like a staged DDI runtime"):
        prepare_ddi_runtime.prepare(
            tmp_path / "no-such-artifact",
            destination,
            _spec(tmp_path / "spec.json"),
        )

    assert (destination / "invoices.csv").is_file(), "the file must survive"


def test_not_bundled_clears_an_empty_destination(tmp_path: Path) -> None:
    destination = tmp_path / "dist" / "ddi"
    destination.mkdir(parents=True)

    report = prepare_ddi_runtime.prepare(
        tmp_path / "no-such-artifact",
        destination,
        _spec(tmp_path / "spec.json"),
    )

    assert report["bundled"] is False
    assert not destination.exists()


# ---------------------------------------------------------------------------
# The bundled path.
#
# Everything above tests NOT_BUNDLED, where the only risk is leaving a stale
# artifact behind. The bundled path fails more quietly: the release gate passes,
# the installer carries a dataset, and a file the runtime reads is missing from
# the staging list, so the runtime loads nothing from it and says nothing.
# catalog/egyptian-medications.jsonl is exactly that file: ddi_service reads it
# with required=False, so a dataset without it still starts.
# ---------------------------------------------------------------------------

REVIEWER = {
    "user_id": "8d1f9b40-3c1a-4f5e-9a4b-6f2c1d0e7a11",
    "full_name": "Dr. Hoda Mansour",
    "licence_no": "EG-PH-112233",
    "licence_authority": "Egyptian Pharmacists Syndicate",
}

SOURCES = [
    {
        "source_dataset": "EMA SmPC",
        "source_document_id": "ema-smpc-amoxicillin",
        "source_version": "2026-04",
        "source_section": "4.5",
        "source_url": "https://www.ema.europa.eu/en/medicines/human/EPAR/example",
        "retrieved_at": "2026-12-10",
    },
    {
        "source_dataset": "openFDA drug label",
        "source_document_id": "fda-label-clavulanate",
        "source_version": "2026-11-13",
        "source_section": "7",
        "source_url": "https://api.fda.gov/drug/label.json?search=clavulanate",
        "retrieved_at": "2026-12-10",
    },
]

MEDICATION_ID = "egmed_000001"
INGREDIENT_IDS = ("ing_rxcui_723", "ing_rxcui_10607")


def _write_jsonl(path: Path, records: list[dict[str, object]]) -> None:
    path.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records
        ),
        encoding="utf-8",
    )


def _signed_row() -> dict[str, object]:
    return {
        "interaction_id": "ddi_amoxicillin_clavulanate",
        "ingredient_a": INGREDIENT_IDS[0],
        "ingredient_b": INGREDIENT_IDS[1],
        "severity_grade": "X",
        "severity": "contraindicated",
        "clinical_effect": "Example effect for the staging contract.",
        "mechanism": "Example mechanism.",
        "management": "Example management.",
        "runtime_action": "alert_and_require_ack",
        "clinical_review_status": "approved",
        "reviewed_by": REVIEWER["user_id"],
        "reviewed_at": "2026-12-11T09:30:00+02:00",
        "source_dataset": SOURCES[0]["source_dataset"],
        "source_version": SOURCES[0]["source_version"],
        "source_document_id": SOURCES[0]["source_document_id"],
        "source_section": SOURCES[0]["source_section"],
        "source_url": SOURCES[0]["source_url"],
        "sources": [dict(source) for source in SOURCES],
        "review_id": "rv_0001",
    }


def _signed_review(row: dict[str, object]) -> dict[str, object]:
    review = {name: row.get(name) for name in ddi_release_gate.SIGNED_FIELDS}
    review.update(
        {
            "review_id": row["review_id"],
            "decision": "approved",
            "reviewer": dict(REVIEWER),
            "signed_at": "2026-12-11T09:30:00+02:00",
            "notes": "",
            "supersedes_review_id": None,
        }
    )
    review["content_sha256"] = ddi_release_gate.content_sha256(review)
    review["review_sha256"] = ddi_release_gate.review_envelope_sha256(review)
    return review


def _write_bundled_artifact(root: Path) -> Path:
    """An artifact the release gate accepts, carrying a medication map."""

    row = _signed_row()
    (root / "catalog").mkdir(parents=True)
    (root / "ddi").mkdir(parents=True)
    _write_jsonl(
        root / "catalog" / "global-ingredients.jsonl",
        [
            {"ingredient_id": INGREDIENT_IDS[0], "name": "amoxicillin"},
            {"ingredient_id": INGREDIENT_IDS[1], "name": "clavulanic acid"},
        ],
    )
    # The file under test: one medication mapped to the pair above.
    _write_jsonl(
        root / "catalog" / "egyptian-medications.jsonl",
        [{"medication_id": MEDICATION_ID, "ingredient_ids": list(INGREDIENT_IDS)}],
    )
    _write_jsonl(root / "ddi" / "approved-interactions.jsonl", [row])
    _write_jsonl(root / "ddi" / "review-records.jsonl", [_signed_review(row)])
    (root / "ddi" / "source-relations.jsonl").write_text("", encoding="utf-8")
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "dataset_id": "pharmaos-free-source-ddi-organized",
                "dataset_version": "0.5.0-approved",
                "release_status": "CLINICALLY_APPROVED",
                "approved_interactions": 1,
                "pharmacist_reviewer_id": REVIEWER["user_id"],
            }
        ),
        encoding="utf-8",
    )
    (root / "checksums.sha256").write_text(
        "".join(
            f"{prepare_ddi_runtime._sha256(root / name)}  {name}\n"
            for name in prepare_ddi_runtime.REQUIRED_RUNTIME_FILES
        ),
        encoding="utf-8",
    )
    spec = {
        "dataset_id": "pharmaos-free-source-ddi-organized",
        "dataset_version": "0.5.0-approved",
        "release_status": "CLINICALLY_APPROVED",
        "publication_policy": "x_d_only",
        "severity_map": {"X": "contraindicated", "D": "major", "C": "moderate", "M": "moderate"},
        "min_sources": 2,
        "signoff_required": True,
        "fail_on_excluded": False,
        "require_reviewer_uuid": True,
        "required_runtime_files": list(prepare_ddi_runtime.REQUIRED_RUNTIME_FILES),
    }
    spec_path = root.parent / "ddi-runtime-release.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    return spec_path


def test_bundled_dataset_stages_the_medication_map(tmp_path: Path) -> None:
    """A staged dataset must carry the medication map the runtime reads.

    ddi_service reads catalog/egyptian-medications.jsonl with required=False, so
    a staging list that forgets it produces an installer that starts cleanly and
    maps no medication to any ingredient. That is the failure this test exists
    for: not a crash, a silence.
    """

    artifact = tmp_path / "artifact"
    artifact.mkdir()
    spec_path = _write_bundled_artifact(artifact)

    destination = tmp_path / "dist" / "ddi"
    report = prepare_ddi_runtime.prepare(artifact, destination, spec_path)

    assert report["bundled"] is True
    staged_map = destination / "catalog" / "egyptian-medications.jsonl"
    assert staged_map.is_file(), (
        "the staged dataset has no catalog/egyptian-medications.jsonl, so the "
        "runtime would load no medication mappings"
    )
    # Every file the spec claims the installer carries is in the staged tree.
    # The claim in the spec is only worth the file that is actually there.
    declared = json.loads(spec_path.read_text(encoding="utf-8"))["required_runtime_files"]
    missing = [name for name in declared if not (destination / name).is_file()]
    assert missing == [], f"the spec declares files the staged tree does not carry: {missing}"

    loaded = DdiDataset.load(destination)
    assert loaded.medication_ingredients == {MEDICATION_ID: INGREDIENT_IDS}
