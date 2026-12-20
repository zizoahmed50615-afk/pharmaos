"""M0: the interface must never present a machine-extracted release as reviewed.

The release PharmaOS ships today is CLINICALLY_APPROVED and machine_extracted at
the same time. These tests pin the contract that separates the two: what a
release is allowed to do (release_status) is not the same claim as who stands
behind it (review_basis / review_verified).

They also pin that M0 changed NO clinical behaviour: a machine-extracted release
with an approved pair still alerts.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pharmaos_api.services import ddi_service

INGREDIENT_A = "ing_rxcui_6809"  # metformin
INGREDIENT_B = "ing_rxcui_38404"  # topiramate


def _write_dataset(
    root: Path,
    *,
    review_basis: str | None,
    release_status: str = "CLINICALLY_APPROVED",
    with_approved_pair: bool = True,
) -> Path:
    """Build the smallest valid release on disk (the shape DdiDataset.load reads)."""

    (root / "catalog").mkdir(parents=True)
    (root / "ddi").mkdir(parents=True)

    manifest: dict[str, object] = {
        "dataset_id": "test-dataset",
        "dataset_version": "test-1",
        "release_status": release_status,
    }
    if review_basis is not None:
        manifest["review_basis"] = review_basis
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    (root / "catalog" / "global-ingredients.jsonl").write_text(
        "\n".join(
            json.dumps(record)
            for record in (
                {"ingredient_id": INGREDIENT_A, "name": "metformin"},
                {"ingredient_id": INGREDIENT_B, "name": "topiramate"},
            )
        )
        + "\n",
        encoding="utf-8",
    )

    rows = []
    if with_approved_pair:
        rows.append(
            {
                "interaction_id": "pair_1",
                "ingredient_a": INGREDIENT_A,
                "ingredient_b": INGREDIENT_B,
                "severity": "moderate",
                "clinical_effect": "effect",
                "mechanism": "mechanism",
                "management": "monitor",
                "clinical_review_status": "approved",
                "runtime_action": "alert_and_require_ack",
                "source_document_id": "doc",
                "source_section": "7",
                "source_url": "https://example.invalid/doc",
            }
        )
    (root / "ddi" / "approved-interactions.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    return root


@pytest.mark.parametrize(
    ("manifest_basis", "expected_basis", "expected_verified"),
    [
        # The state that ships today: approved status, machine provenance.
        ("machine_extracted", "machine_extracted", False),
        ("human_attested", "human_attested", True),
        # No claim in the manifest is no claim in the interface.
        (None, "unknown", False),
        # An unrecognised value must not be read as a review by accident.
        ("trust_me", "unknown", False),
        ("", "unknown", False),
    ],
)
def test_manifest_review_basis_drives_the_verified_flag(
    tmp_path: Path,
    manifest_basis: str | None,
    expected_basis: str,
    expected_verified: bool,
) -> None:
    dataset = ddi_service.DdiDataset.load(_write_dataset(tmp_path, review_basis=manifest_basis))

    assert dataset.review_basis == expected_basis
    result = dataset.check(ingredient_ids=[INGREDIENT_A, INGREDIENT_B])
    assert result["review_basis"] == expected_basis
    assert result["review_verified"] is expected_verified


def test_check_result_is_never_verified_without_human_attestation(tmp_path: Path) -> None:
    """The guard: review_verified may be True only for human_attested.

    This is the check that fails if the interface ever presents an unverified
    attestation as a verified review.
    """

    for basis in ("machine_extracted", "unknown", "anything_else"):
        dataset = ddi_service.DdiDataset.load(_write_dataset(tmp_path / basis, review_basis=basis))
        result = dataset.check(ingredient_ids=[INGREDIENT_A, INGREDIENT_B])
        assert result["review_verified"] is False, basis
        assert result["review_basis"] != ddi_service.REVIEW_BASIS_HUMAN_ATTESTED, basis


def test_machine_extracted_release_still_alerts(tmp_path: Path) -> None:
    """M0 changes no clinical behaviour: the pairs still fire, only the claim changes."""

    dataset = ddi_service.DdiDataset.load(
        _write_dataset(tmp_path, review_basis="machine_extracted")
    )

    result = dataset.check(ingredient_ids=[INGREDIENT_A, INGREDIENT_B])

    assert result["status"] == "interaction_warning"
    assert len(result["alerts"]) == 1
    assert result["review_verified"] is False


def test_unavailable_dataset_makes_no_review_claim(tmp_path: Path) -> None:
    result = ddi_service.check_basket(tmp_path / "does-not-exist", ingredient_ids=[INGREDIENT_A])

    assert result["status"] == "dataset_unavailable"
    assert result["review_basis"] is None
    assert result["review_verified"] is False


@pytest.mark.parametrize(
    ("mapping_source", "expected_basis"),
    [
        # A pharmacist picked these in the medication editor: a human act.
        ("manual_pharmacist_review", "human_attested"),
        # Written automatically on every catalog save.
        ("catalog_exact_ingredient_sync", "machine_extracted"),
        # Names that claim a human review but were inserted by SQL migrations.
        ("ddi_dataset_v0.4.0_manual_review", "machine_extracted"),
        ("ddi_dataset_v0.4.0_scientific_match", "machine_extracted"),
        ("ddi_dataset_v0.5.0_scientific_match", "machine_extracted"),
        # Nothing we recognise: no claim.
        ("some_future_pipeline", "unknown"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_mapping_source_classification(mapping_source: str | None, expected_basis: str) -> None:
    assert ddi_service.mapping_review_basis(mapping_source) == expected_basis


@pytest.mark.parametrize(
    ("status", "source", "expected_verified"),
    [
        ("reviewed", "manual_pharmacist_review", True),
        # 'reviewed' alone is not a human claim: this is the current write path.
        ("reviewed", "catalog_exact_ingredient_sync", False),
        ("pending_review", "manual_pharmacist_review", False),
        ("reviewed", None, False),
    ],
)
def test_mapping_review_verified_requires_both_status_and_human_source(
    status: str, source: str | None, expected_verified: bool
) -> None:
    assert ddi_service.mapping_review_verified(status, source) is expected_verified
