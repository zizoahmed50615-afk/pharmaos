"""Tests for the fail-closed DDI release gate and the staging step.

Run from the repository root::

    python -m unittest discover -s tools/tests -v

No database and no network: the gate is a pure function over an unpacked
artifact, so every refusal it can produce is testable here.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS_DIR))

import ddi_release_gate as gate  # noqa: E402
import prepare_ddi_runtime as prepare  # noqa: E402

REVIEWER = {
    "user_id": "8d1f9b40-3c1a-4f5e-9a4b-6f2c1d0e7a11",
    "full_name": "Dr. Hoda Mansour",
    "licence_no": "EG-PH-112233",
    "licence_authority": "Egyptian Pharmacists Syndicate",
}
SOURCES = [
    {
        "source_dataset": "EMA SmPC",
        "source_document_id": "ema-smpc-clarithromycin",
        "source_version": "2026-04",
        "source_section": "4.5",
        "source_url": "https://www.ema.europa.eu/en/medicines/human/EPAR/example",
        "retrieved_at": "2026-12-10",
    },
    {
        "source_dataset": "openFDA drug label",
        "source_document_id": "fda-label-warfarin",
        "source_version": "2026-11-13",
        "source_section": "7",
        "source_url": "https://api.fda.gov/drug/label.json?search=warfarin",
        "retrieved_at": "2026-12-10",
    },
]

SPEC = {
    "dataset_id": "pharmaos-free-source-ddi-organized",
    "dataset_version": "0.5.0-approved",
    "release_status": "CLINICALLY_APPROVED",
    "publication_policy": "x_d_only",
    "severity_map": {"X": "contraindicated", "D": "major", "C": "moderate", "M": "moderate"},
    "min_sources": 2,
    "signoff_required": True,
    "fail_on_excluded": False,
    "require_reviewer_uuid": True,
    "required_runtime_files": list(prepare.REQUIRED_RUNTIME_FILES),
}


def make_row(
    *,
    interaction_id: str = "ddi_warfarin_clarithromycin",
    grade: str = "X",
    severity: str = "contraindicated",
    management: str = "Avoid the combination; choose a non-macrolide antibiotic.",
    review_id: str | None = "rv_0001",
    ingredient_a: str = "ing_rxcui_11289",
    ingredient_b: str = "ing_rxcui_21212",
) -> dict:
    return {
        "interaction_id": interaction_id,
        "ingredient_a": ingredient_a,
        "ingredient_b": ingredient_b,
        "severity_grade": grade,
        "severity": severity,
        "clinical_effect": "Markedly increased anticoagulant effect and bleeding risk.",
        "mechanism": "CYP3A4 inhibition reduces warfarin clearance.",
        "management": management,
        "runtime_action": "alert_and_require_ack",
        # The runtime contract the row also has to satisfy to be read at all.
        "clinical_review_status": "approved",
        "reviewed_by": REVIEWER["user_id"],
        "reviewed_at": "2026-12-11T09:30:00+02:00",
        "source_dataset": SOURCES[0]["source_dataset"],
        "source_version": SOURCES[0]["source_version"],
        "source_document_id": SOURCES[0]["source_document_id"],
        "source_section": SOURCES[0]["source_section"],
        "source_url": SOURCES[0]["source_url"],
        "sources": [dict(source) for source in SOURCES],
        "review_id": review_id,
    }


def make_review(row: dict, *, decision: str = "approved", reviewer: dict | None = None) -> dict:
    review = {name: row.get(name) for name in gate.SIGNED_FIELDS}
    review["review_id"] = row.get("review_id") or "rv_0001"
    review["decision"] = decision
    review["reviewer"] = dict(reviewer or REVIEWER)
    review["signed_at"] = "2026-12-11T09:30:00+02:00"
    review["notes"] = ""
    review["supersedes_review_id"] = None
    review["content_sha256"] = gate.content_sha256(review)
    review["review_sha256"] = gate.review_envelope_sha256(review)
    return review


def write_dataset(
    root: Path,
    *,
    rows: list[dict],
    reviews: list[dict],
    spec: dict | None = None,
    manifest_overrides: dict | None = None,
) -> Path:
    (root / "ddi").mkdir(parents=True, exist_ok=True)
    (root / "catalog").mkdir(parents=True, exist_ok=True)
    (root / "catalog" / "global-ingredients.jsonl").write_text("", encoding="utf-8")
    (root / "catalog" / "egyptian-medications.jsonl").write_text("", encoding="utf-8")
    (root / "ddi" / "source-relations.jsonl").write_text("", encoding="utf-8")
    (root / "ddi" / "approved-interactions.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    (root / "ddi" / "review-records.jsonl").write_text(
        "".join(json.dumps(review, ensure_ascii=False, sort_keys=True) + "\n" for review in reviews),
        encoding="utf-8",
    )
    expected_approved = sum(
        1 for row in rows if row.get("severity_grade") in ("X", "D") and row.get("review_id")
    )
    manifest = {
        "dataset_id": SPEC["dataset_id"],
        "dataset_version": SPEC["dataset_version"],
        "release_status": SPEC["release_status"],
        "approved_interactions": expected_approved,
        "pharmacist_reviewer_id": REVIEWER["user_id"],
    }
    manifest.update(manifest_overrides or {})
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    spec_path = root.parent / "ddi-runtime-release.json"
    spec_path.write_text(json.dumps(spec or SPEC, indent=2), encoding="utf-8")
    checksums = []
    for name in prepare.REQUIRED_RUNTIME_FILES:
        checksums.append(f"{prepare._sha256(root / name)}  {name}")
    (root / "checksums.sha256").write_text("\n".join(checksums) + "\n", encoding="utf-8")
    return spec_path


class GateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "artifact"
        self.root.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _codes(self, result: gate.GateResult) -> set[str]:
        return {finding.code for finding in result.findings}

    def test_fully_signed_row_passes_and_is_publishable(self) -> None:
        row = make_row()
        spec_path = write_dataset(self.root, rows=[row], reviews=[make_review(row)])
        result = gate.evaluate(self.root, spec_path)
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        self.assertEqual(result.counts["publishable"], 1)
        self.assertEqual(result.counts["excluded"], 0)

    def test_unsigned_row_fails_and_names_the_pair(self) -> None:
        row = make_row(review_id=None)
        spec_path = write_dataset(self.root, rows=[row], reviews=[])
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_NO_SIGNOFF", self._codes(result))
        finding = next(f for f in result.findings if f.code == "E_NO_SIGNOFF")
        self.assertIn("ing_rxcui_11289::ing_rxcui_21212", finding.pair)
        self.assertIn("ddi_warfarin_clarithromycin", finding.pair)
        self.assertEqual(result.counts["publishable"], 0)

    def test_row_edited_after_signoff_fails(self) -> None:
        row = make_row()
        review = make_review(row)
        row["management"] = "Use with caution and monitor INR."  # edited after signing
        spec_path = write_dataset(self.root, rows=[row], reviews=[review])
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_ROW_EDITED_AFTER_SIGNOFF", self._codes(result))

    def test_review_edited_after_signoff_fails(self) -> None:
        row = make_row()
        review = make_review(row)
        review["reviewer"]["licence_no"] = "EG-PH-999999"
        spec_path = write_dataset(self.root, rows=[row], reviews=[review])
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_REVIEW_ENVELOPE", self._codes(result))

    def test_monitor_grade_is_excluded_not_published(self) -> None:
        publishable = make_row()
        monitor = make_row(
            interaction_id="ddi_ramipril_aspirin",
            grade="M",
            severity="moderate",
            review_id="rv_0002",
            ingredient_a="ing_rxcui_4610",
            ingredient_b="ing_rxcui_1191",
        )
        spec_path = write_dataset(
            self.root,
            rows=[publishable, monitor],
            reviews=[make_review(publishable), make_review(monitor)],
        )
        result = gate.evaluate(self.root, spec_path)
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        self.assertEqual(result.counts["publishable"], 1)
        self.assertEqual(result.counts["excluded"], 1)
        self.assertEqual(result.excluded[0]["reason"], "grade M outside policy")

    def test_automation_reviewer_is_rejected(self) -> None:
        row = make_row()
        machine = {
            "user_id": "codex_clinical_pharmacist_review_20261128",
            "full_name": "codex_clinical_pharmacist_review_20261128",
            "licence_no": "n/a",
        }
        spec_path = write_dataset(
            self.root, rows=[row], reviews=[make_review(row, reviewer=machine)]
        )
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_REVIEWER_NOT_A_USER", self._codes(result))
        self.assertIn("E_REVIEWER_AUTOMATION", self._codes(result))

    def test_single_source_fails_evidence_standard(self) -> None:
        row = make_row()
        row["sources"] = [dict(SOURCES[0])]
        review = make_review(row)
        spec_path = write_dataset(self.root, rows=[row], reviews=[review])
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_SOURCE_COUNT", self._codes(result))

    def test_placeholder_source_url_fails(self) -> None:
        row = make_row()
        row["sources"] = [dict(SOURCES[0]), dict(SOURCES[1], source_url="https://example.invalid/x")]
        review = make_review(row)
        spec_path = write_dataset(self.root, rows=[row], reviews=[review])
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_SOURCE_URL", self._codes(result))

    def test_manifest_count_must_match_reality(self) -> None:
        row = make_row()
        spec_path = write_dataset(
            self.root,
            rows=[row],
            reviews=[make_review(row)],
            manifest_overrides={"approved_interactions": 307},
        )
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_MANIFEST_COUNT", self._codes(result))

    def test_future_signed_at_fails(self) -> None:
        row = make_row()
        review = make_review(row)
        review["signed_at"] = "2099-01-01T00:00:00+00:00"
        review["content_sha256"] = gate.content_sha256(review)
        review["review_sha256"] = gate.review_envelope_sha256(review)
        spec_path = write_dataset(self.root, rows=[row], reviews=[review])
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_SIGNED_IN_FUTURE", self._codes(result))

    def test_signed_row_the_runtime_would_ignore_is_refused(self) -> None:
        """A row the runtime silently skips would show up as "no interactions".

        The POS only reads rows whose clinical_review_status is 'approved'
        (ddi_service.DdiDataset.load). A signed row with any other value is a
        pair a pharmacist approved that never reaches the counter, so the gate
        refuses it rather than shipping a green screen over it.
        """

        row = make_row()
        row["clinical_review_status"] = "test_authorized_warning_only"
        review = make_review(row)
        spec_path = write_dataset(self.root, rows=[row], reviews=[review])
        result = gate.evaluate(self.root, spec_path)
        self.assertFalse(result.ok)
        self.assertIn("E_RUNTIME_REVIEW_STATUS", self._codes(result))

    def test_spec_without_policy_is_refused(self) -> None:
        spec = {key: value for key, value in SPEC.items() if key != "publication_policy"}
        row = make_row()
        spec_path = write_dataset(self.root, rows=[row], reviews=[make_review(row)], spec=spec)
        with self.assertRaises(gate.GateConfigError):
            gate.evaluate(self.root, spec_path)


class PrepareTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root = base / "artifact"
        self.root.mkdir()
        self.destination = base / "dist" / "ddi"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_prepare_ships_only_signed_rows_and_records_the_gate(self) -> None:
        signed = make_row()
        monitor = make_row(
            interaction_id="ddi_ramipril_aspirin",
            grade="M",
            severity="moderate",
            review_id="rv_0002",
            ingredient_a="ing_rxcui_4610",
            ingredient_b="ing_rxcui_1191",
        )
        spec_path = write_dataset(
            self.root,
            rows=[signed, monitor],
            reviews=[make_review(signed), make_review(monitor)],
        )
        summary = prepare.prepare(self.root, self.destination, spec_path)

        shipped = [
            json.loads(line)
            for line in (self.destination / "ddi" / "approved-interactions.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        self.assertEqual(len(shipped), 1)
        self.assertEqual(shipped[0]["interaction_id"], "ddi_warfarin_clarithromycin")
        self.assertEqual(summary["approved_records"], 1)
        self.assertEqual(summary["excluded_records"], 1)

        manifest = json.loads((self.destination / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["approved_interactions"], 1)
        self.assertEqual(manifest["release_gate"]["publishable"], 1)

        self.assertTrue((self.destination / "release-gate.json").is_file())
        self.assertTrue((self.destination / "ddi" / "review-records.jsonl").is_file())

        checksums = prepare._read_checksums(self.destination / "checksums.sha256")
        for name, digest in checksums.items():
            self.assertEqual(prepare._sha256(self.destination / name), digest, name)

    def test_prepare_records_the_hash_the_attestation_must_cover(self) -> None:
        """The staged pair file is what a dataset attestation signs.

        Staging rewrites approved-interactions.jsonl to the publishable rows, so
        its hash is not the source artifact's hash. The summary and the manifest
        both have to name the staged file's hash, or a pharmacist would attest
        one set of bytes while the installer carried another.
        """

        row = make_row()
        spec_path = write_dataset(self.root, rows=[row], reviews=[make_review(row)])
        summary = prepare.prepare(self.root, self.destination, spec_path)

        staged = self.destination / "ddi" / "approved-interactions.jsonl"
        digest = prepare._sha256(staged)
        self.assertEqual(summary["approved_pairs_sha256"], digest)
        manifest = json.loads((self.destination / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["approved_pairs_sha256"], digest)
        self.assertEqual(manifest["release_gate"]["publishable"], 1)

    def test_prepare_refuses_an_unsigned_row_when_policy_forbids_exclusion(self) -> None:
        row = make_row(review_id=None)
        strict = dict(SPEC, fail_on_excluded=True)
        spec_path = write_dataset(self.root, rows=[row], reviews=[], spec=strict)
        with self.assertRaises(ValueError) as caught:
            prepare.prepare(self.root, self.destination, spec_path)
        message = str(caught.exception)
        self.assertIn("E_NO_SIGNOFF", message)
        self.assertIn("ing_rxcui_11289::ing_rxcui_21212", message)
        self.assertFalse(self.destination.exists())

    def test_prepare_rejects_a_tampered_source_file(self) -> None:
        row = make_row()
        spec_path = write_dataset(self.root, rows=[row], reviews=[make_review(row)])
        target = self.root / "ddi" / "source-relations.jsonl"
        target.write_text('{"tampered": true}\n', encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            prepare.prepare(self.root, self.destination, spec_path)
        self.assertIn("checksum mismatch", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
