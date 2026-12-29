"""Fail-closed gate for a DDI runtime release.

The gate answers one question: *which interaction rows in this artifact is a
named pharmacist actually accountable for?*  Everything else is refused, by
name, with a reason, and the release build stops.

Design rules
------------
* A row is publishable only when it resolves to an immutable review record
  signed by a human pharmacist (identity + licence number + timestamp).
* A review record binds to the clinical content it approved through a SHA-256
  hash.  Editing the row (or the review) after signing breaks the binding and
  the build fails naming the pair.  This is what makes "approved" mean the
  text that ships, not the text that existed at review time.
* Publication policy is explicit in the release spec.  Under ``x_d_only`` only
  the avoid / modify-therapy grades may reach a customer; monitor-grade pairs
  are excluded, not downgraded.
* The manifest's own counts must agree with what the gate found.  A release
  that claims 307 approved pairs while carrying 52 cannot be built.

The gate never repairs a dataset.  It reports, refuses, and exits non-zero.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

GATE_VERSION = "1.0.0"

SIGNED_FIELDS = (
    "interaction_id",
    "ingredient_a",
    "ingredient_b",
    "severity_grade",
    "severity",
    "clinical_effect",
    "mechanism",
    "management",
    "runtime_action",
    # clinical_review_status is the field the runtime reads before it will trust
    # a row at all (ddi_service.DdiDataset.load). It is part of what the
    # pharmacist signed, so editing it after signing breaks the binding.
    "clinical_review_status",
    "sources",
)

PUBLISHABLE_GRADES = {
    "x_d_only": ("X", "D"),
    "all_approved": ("X", "D", "C", "M"),
}

# Reviewer identities that are not a person.  The historical pipeline signed
# rows as "codex_clinical_pharmacist_review_20261128"; a machine string must
# never satisfy a sign-off requirement again.
AUTOMATION_REVIEWER_RE = re.compile(
    r"^(?:codex|openai|gpt|llm|bot|auto|automated|script|system|pipeline|ci)"
    r"(?:[_:.-]|$)",
    re.IGNORECASE,
)
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
BAD_URL_RE = re.compile(r"(?:example\.(?:invalid|com)|localhost|127\.0\.0\.1|\.test\b)", re.I)


class GateConfigError(RuntimeError):
    """The release spec does not state a decision the gate needs."""


@dataclass(frozen=True)
class GateConfig:
    publication_policy: str
    publishable_grades: tuple[str, ...]
    severity_map: dict[str, str]
    min_sources: int
    signoff_required: bool
    fail_on_excluded: bool
    require_reviewer_uuid: bool = True


@dataclass(frozen=True)
class Finding:
    code: str
    pair: str
    message: str
    row_index: int | None = None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "pair": self.pair, "message": self.message}
        if self.row_index is not None:
            payload["row_index"] = self.row_index
        return payload


@dataclass
class GateResult:
    ok: bool
    findings: list[Finding] = field(default_factory=list)
    publishable: list[dict[str, Any]] = field(default_factory=list)
    excluded: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "gate_version": GATE_VERSION,
            "ok": self.ok,
            "counts": self.counts,
            "publishable": [
                {
                    "interaction_id": row.get("interaction_id"),
                    "pair": pair_label(row),
                    "severity_grade": row.get("severity_grade"),
                    "severity": row.get("severity"),
                    "review_id": row.get("review_id"),
                }
                for row in self.publishable
            ],
            "excluded": self.excluded,
            "findings": [finding.as_dict() for finding in self.findings],
        }


def pair_label(row: dict[str, Any]) -> str:
    first = row.get("ingredient_a") or "?"
    second = row.get("ingredient_b") or "?"
    interaction_id = row.get("interaction_id")
    label = f"{first}::{second}"
    return f"{label} ({interaction_id})" if interaction_id else label


def canonical_payload(row: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for name in SIGNED_FIELDS:
        value = row.get(name)
        if name == "sources" and isinstance(value, list):
            payload[name] = sorted(
                (
                    {key: str(item.get(key) or "") for key in (
                        "source_dataset",
                        "source_document_id",
                        "source_version",
                        "source_section",
                        "source_url",
                        "retrieved_at",
                    )}
                    for item in value
                    if isinstance(item, dict)
                ),
                key=lambda item: (item["source_document_id"], item["source_section"]),
            )
        else:
            payload[name] = value
    return payload


def content_sha256(row: dict[str, Any]) -> str:
    encoded = json.dumps(
        canonical_payload(row),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


REVIEW_ENVELOPE_FIELDS = (
    "review_id",
    "interaction_id",
    "decision",
    "reviewer",
    "signed_at",
    "content_sha256",
    "notes",
    "supersedes_review_id",
)
REVIEWER_FIELDS = ("user_id", "full_name", "licence_no", "licence_authority")


def review_envelope_sha256(review: dict[str, Any]) -> str:
    """Hash the sign-off envelope, so swapping a reviewer breaks the record."""

    reviewer = review.get("reviewer") if isinstance(review.get("reviewer"), dict) else {}
    payload: dict[str, Any] = {}
    for name in REVIEW_ENVELOPE_FIELDS:
        if name == "reviewer":
            payload[name] = {key: str(reviewer.get(key) or "") for key in REVIEWER_FIELDS}
        else:
            value = review.get(name)
            payload[name] = value if value is None or isinstance(value, str) else str(value)
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise GateConfigError(f"Expected a JSON object: {path}")
    return value


def _read_jsonl(path: Path, *, required: bool) -> list[dict[str, Any]]:
    if not path.is_file():
        if required:
            raise GateConfigError(f"Missing required dataset file: {path}")
        return []
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise GateConfigError(f"Expected a JSON object at {path}:{line_number}")
        rows.append(value)
    return rows


def load_config(spec: dict[str, Any]) -> GateConfig:
    policy = spec.get("publication_policy")
    if policy not in PUBLISHABLE_GRADES:
        raise GateConfigError(
            "Release spec must declare publication_policy as one of "
            f"{sorted(PUBLISHABLE_GRADES)}, got {policy!r}"
        )
    severity_map = spec.get("severity_map")
    if not isinstance(severity_map, dict) or not severity_map:
        raise GateConfigError("Release spec must declare severity_map (grade -> runtime severity)")
    for grade in PUBLISHABLE_GRADES[policy]:
        if not isinstance(severity_map.get(grade), str) or not severity_map.get(grade):
            raise GateConfigError(f"severity_map has no runtime severity for grade {grade!r}")
    min_sources = spec.get("min_sources", 2)
    if not isinstance(min_sources, int) or min_sources < 1:
        raise GateConfigError("min_sources must be a positive integer")
    return GateConfig(
        publication_policy=policy,
        publishable_grades=PUBLISHABLE_GRADES[policy],
        severity_map={str(k): str(v) for k, v in severity_map.items()},
        min_sources=min_sources,
        signoff_required=bool(spec.get("signoff_required", True)),
        fail_on_excluded=bool(spec.get("fail_on_excluded", True)),
        require_reviewer_uuid=bool(spec.get("require_reviewer_uuid", True)),
    )


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _check_sources(
    row: dict[str, Any],
    review: dict[str, Any],
    config: GateConfig,
    label: str,
    findings: list[Finding],
    row_index: int,
) -> None:
    sources = row.get("sources")
    if not isinstance(sources, list) or not sources:
        findings.append(
            Finding("E_SOURCES_MISSING", label, "row carries no sources[] array", row_index)
        )
        return
    documents: set[str] = set()
    for source in sources:
        if not isinstance(source, dict):
            findings.append(
                Finding("E_SOURCE_SHAPE", label, "a sources[] entry is not an object", row_index)
            )
            continue
        for key in ("source_dataset", "source_document_id", "source_version", "source_section"):
            if not str(source.get(key) or "").strip():
                findings.append(
                    Finding(
                        "E_SOURCE_FIELD",
                        label,
                        f"source entry is missing {key}",
                        row_index,
                    )
                )
        url = str(source.get("source_url") or "")
        if not url.lower().startswith(("http://", "https://")) or BAD_URL_RE.search(url):
            findings.append(
                Finding(
                    "E_SOURCE_URL",
                    label,
                    f"source_url is not a citable document URL: {url!r}",
                    row_index,
                )
            )
        documents.add(str(source.get("source_document_id") or ""))
    distinct = {document for document in documents if document}
    if len(distinct) < config.min_sources:
        findings.append(
            Finding(
                "E_SOURCE_COUNT",
                label,
                f"{len(distinct)} distinct source document(s); policy requires {config.min_sources}",
                row_index,
            )
        )
    review_sources = review.get("sources")
    if isinstance(review_sources, list) and len(review_sources) != len(sources):
        findings.append(
            Finding(
                "E_REVIEW_SOURCE_MISMATCH",
                label,
                "review record cites a different number of sources than the row",
                row_index,
            )
        )


def _check_review(
    row: dict[str, Any],
    review: dict[str, Any],
    config: GateConfig,
    label: str,
    findings: list[Finding],
    row_index: int,
    now: datetime,
) -> None:
    decision = review.get("decision")
    if decision == "withdrawn":
        findings.append(
            Finding("E_REVIEW_WITHDRAWN", label, "the review record was withdrawn", row_index)
        )
        return
    if decision != "approved":
        findings.append(
            Finding(
                "E_REVIEW_NOT_APPROVED",
                label,
                f"review decision is {decision!r}, not 'approved'",
                row_index,
            )
        )
        return

    reviewer = review.get("reviewer")
    if not isinstance(reviewer, dict):
        findings.append(
            Finding("E_REVIEWER_MISSING", label, "review record has no reviewer object", row_index)
        )
        return
    user_id = str(reviewer.get("user_id") or "")
    if config.require_reviewer_uuid and not UUID_RE.match(user_id):
        findings.append(
            Finding(
                "E_REVIEWER_NOT_A_USER",
                label,
                f"reviewer.user_id is not a user UUID: {user_id!r}",
                row_index,
            )
        )
    if AUTOMATION_REVIEWER_RE.match(user_id) or AUTOMATION_REVIEWER_RE.match(
        str(reviewer.get("full_name") or "")
    ):
        findings.append(
            Finding(
                "E_REVIEWER_AUTOMATION",
                label,
                f"reviewer identity looks automated, not a person: {user_id!r}",
                row_index,
            )
        )
    for key in ("full_name", "licence_no"):
        if not str(reviewer.get(key) or "").strip():
            findings.append(
                Finding(
                    "E_REVIEWER_INCOMPLETE",
                    label,
                    f"reviewer is missing {key}",
                    row_index,
                )
            )

    signed_at = _parse_timestamp(review.get("signed_at"))
    if signed_at is None:
        findings.append(
            Finding(
                "E_SIGNED_AT_INVALID",
                label,
                f"review signed_at is not a timezone-aware timestamp: {review.get('signed_at')!r}",
                row_index,
            )
        )
    elif signed_at > now + timedelta(minutes=5):
        findings.append(
            Finding("E_SIGNED_IN_FUTURE", label, f"review signed_at is in the future: {signed_at}", row_index)
        )

    if review.get("interaction_id") != row.get("interaction_id"):
        findings.append(
            Finding(
                "E_REVIEW_ID_MISMATCH",
                label,
                "review record belongs to a different interaction_id",
                row_index,
            )
        )

    # Binding 0: the sign-off envelope itself must be intact (reviewer included).
    if review.get("review_sha256") != review_envelope_sha256(review):
        findings.append(
            Finding(
                "E_REVIEW_ENVELOPE",
                label,
                "review record does not match its review_sha256 (reviewer, date or decision "
                "changed after signing)",
                row_index,
            )
        )

    # Binding 1: the clinical content the pharmacist read must be intact.
    if review.get("content_sha256") != content_sha256(review):
        findings.append(
            Finding(
                "E_REVIEW_HASH",
                label,
                "review record content does not match its own content_sha256 (edited after signing)",
                row_index,
            )
        )
    # Binding 2: the row that will ship must be the row that was signed.
    if content_sha256(row) != review.get("content_sha256"):
        findings.append(
            Finding(
                "E_ROW_EDITED_AFTER_SIGNOFF",
                label,
                "the row differs from the content the pharmacist signed; re-review required",
                row_index,
            )
        )


def evaluate(dataset_root: Path, spec_path: Path, *, now: datetime | None = None) -> GateResult:
    dataset_root = dataset_root.resolve()
    spec = _read_json(spec_path.resolve())
    config = load_config(spec)
    now = now or datetime.now(timezone.utc)
    findings: list[Finding] = []
    result = GateResult(ok=False)

    manifest = _read_json(dataset_root / "manifest.json")
    rows = _read_jsonl(dataset_root / "ddi" / "approved-interactions.jsonl", required=True)
    reviews = {
        str(review.get("review_id")): review
        for review in _read_jsonl(dataset_root / "ddi" / "review-records.jsonl", required=False)
        if review.get("review_id")
    }

    if manifest.get("release_status") != "CLINICALLY_APPROVED":
        findings.append(
            Finding(
                "E_MANIFEST_STATUS",
                "manifest",
                f"release_status is {manifest.get('release_status')!r}; only CLINICALLY_APPROVED may ship",
            )
        )
    if not str(manifest.get("pharmacist_reviewer_id") or "").strip():
        findings.append(
            Finding("E_MANIFEST_REVIEWER", "manifest", "manifest has no pharmacist_reviewer_id")
        )
    elif AUTOMATION_REVIEWER_RE.match(str(manifest.get("pharmacist_reviewer_id"))):
        findings.append(
            Finding(
                "E_MANIFEST_REVIEWER_AUTOMATION",
                "manifest",
                "manifest pharmacist_reviewer_id is an automation marker, not a person",
            )
        )

    seen: dict[tuple[str, str], int] = {}
    for index, row in enumerate(rows, 1):
        label = pair_label(row)
        first = row.get("ingredient_a")
        second = row.get("ingredient_b")
        if not isinstance(first, str) or not isinstance(second, str) or not first or not second:
            findings.append(Finding("E_ROW_IDENTITY", label, "ingredient_a/b missing", index))
            result.excluded.append({"pair": label, "reason": "identity"})
            continue
        if first == second:
            findings.append(Finding("E_ROW_SELF_PAIR", label, "ingredient_a equals ingredient_b", index))
            result.excluded.append({"pair": label, "reason": "identity"})
            continue
        pair = tuple(sorted((first, second)))
        if pair in seen:
            findings.append(
                Finding("E_DUPLICATE_PAIR", label, f"duplicate of row {seen[pair]}", index)
            )
            result.excluded.append({"pair": label, "reason": "duplicate"})
            continue
        seen[pair] = index

        before = len(findings)
        grade = str(row.get("severity_grade") or "")
        policy_excluded = False
        if not grade:
            findings.append(
                Finding("E_SEVERITY_GRADE_MISSING", label, "row has no severity_grade (X/D/C/M)", index)
            )
        elif grade not in config.publishable_grades:
            # Policy exclusion, not a defect: monitor-grade rows are simply not
            # part of this release.  They are listed so nobody wonders later.
            result.excluded.append({"pair": label, "reason": f"grade {grade} outside policy"})
            continue
        else:
            expected_severity = config.severity_map.get(grade)
            if row.get("severity") != expected_severity:
                findings.append(
                    Finding(
                        "E_SEVERITY_MAP",
                        label,
                        f"grade {grade} must map to runtime severity {expected_severity!r}, "
                        f"row says {row.get('severity')!r}",
                        index,
                    )
                )

        if row.get("runtime_action") != "alert_and_require_ack":
            findings.append(
                Finding(
                    "E_RUNTIME_ACTION",
                    label,
                    f"runtime_action is {row.get('runtime_action')!r}",
                    index,
                )
            )

        # A signed row the runtime silently ignores is worse than an unsigned
        # one: the POS would report "no interactions" over a pair a pharmacist
        # approved. The runtime only reads clinical_review_status='approved'.
        if row.get("clinical_review_status") != "approved":
            findings.append(
                Finding(
                    "E_RUNTIME_REVIEW_STATUS",
                    label,
                    f"clinical_review_status is {row.get('clinical_review_status')!r}; "
                    "the runtime only reads 'approved' rows",
                    index,
                )
            )

        review_id = row.get("review_id")
        review: dict[str, Any] | None = None
        if config.signoff_required and not review_id:
            findings.append(
                Finding(
                    "E_NO_SIGNOFF",
                    label,
                    "no review_id: the row has never been signed by a pharmacist",
                    index,
                )
            )
        elif review_id:
            review = reviews.get(str(review_id))
            if review is None and config.signoff_required:
                findings.append(
                    Finding(
                        "E_SIGNOFF_UNRESOLVED",
                        label,
                        f"review_id {review_id!r} is not present in review-records.jsonl",
                        index,
                    )
                )

        if review is not None:
            _check_review(row, review, config, label, findings, index, now)
        _check_sources(row, review or {}, config, label, findings, index)

        if len(findings) > before:
            result.excluded.append({"pair": label, "reason": "signoff_or_evidence"})
            continue
        if policy_excluded:
            continue
        result.publishable.append(row)

    declared = manifest.get("approved_interactions")
    if isinstance(declared, int) and declared != len(result.publishable):
        findings.append(
            Finding(
                "E_MANIFEST_COUNT",
                "manifest",
                f"manifest claims {declared} approved interactions; gate found "
                f"{len(result.publishable)} publishable",
            )
        )
    if not result.publishable:
        findings.append(Finding("E_EMPTY_RELEASE", "manifest", "no publishable interaction rows"))

    if config.fail_on_excluded and result.excluded:
        findings.append(
            Finding(
                "E_EXCLUDED_ROWS",
                "manifest",
                f"{len(result.excluded)} row(s) cannot ship under the declared policy; "
                "fix them or set fail_on_excluded=false to ship the reviewed subset",
            )
        )

    result.findings = findings
    result.ok = not findings
    result.counts = {
        "rows": len(rows),
        "publishable": len(result.publishable),
        "excluded": len(result.excluded),
        "review_records": len(reviews),
        "findings": len(findings),
    }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True, help="Unpacked DDI artifact root")
    parser.add_argument(
        "--spec", type=Path, default=Path("installer/ddi-runtime-release.json")
    )
    parser.add_argument("--report", type=Path, help="Write the JSON report here")
    parser.add_argument(
        "--filter-out",
        type=Path,
        help="Write the publishable rows as JSONL to this path (no header, stable order)",
    )
    args = parser.parse_args(argv)

    try:
        result = evaluate(args.dataset, args.spec)
    except GateConfigError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2

    report = json.dumps(result.as_dict(), ensure_ascii=False, indent=2)
    print(report)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report + "\n", encoding="utf-8")
    if args.filter_out:
        args.filter_out.parent.mkdir(parents=True, exist_ok=True)
        args.filter_out.write_text(
            "".join(
                json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                for row in result.publishable
            ),
            encoding="utf-8",
        )
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
