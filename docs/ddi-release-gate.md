# DDI release gate and the pharmacist review record

Status: implemented in `tools/ddi_release_gate.py`, called by
`tools/prepare_ddi_runtime.py` when that tool stages a dataset, and enforced again in the database by
`supabase/migrations/20261213000200_ddi_attestation_binding.sql`. Tests:
`tools/tests/test_ddi_release_gate.py` and
`apps/api/tests/test_ddi_attestation_binding.py`.

**What the build actually does, measured 30 December 2026.** This paragraph used to say the gate was
wired into "the step `installer/build-installer.ps1` runs before packaging". It does not run that
step: `build-installer.ps1` stages an empty DDI runtime itself - it deletes `installer/dist/ddi`,
writes a `manifest.json` with `release_status = "NOT_BUNDLED"`, `dataset_version = "none"` and a
written `not_bundled_reason`, and packages that. No `.ps1`, `.yml`, `.yaml`, `.sh` or `.mjs` in the
tree invokes `prepare_ddi_runtime.py` or `ddi_release_gate.py`.

So the gate is not a build-time check today, and it cannot fail a release: with
`release_status = "NOT_BUNDLED"` in `installer/ddi-runtime-release.json`, `prepare_ddi_runtime.py`
stages nothing and returns before `evaluate()` is called (measured: exit 0,
`{"bundled": false, "release_status": "NOT_BUNDLED"}`). Shipping no dataset is the correct state
for this release; `build-installer.ps1` records why none may be redistributed.

**When that changes.** The day `installer/ddi-runtime-release.json` stops saying `NOT_BUNDLED`, the
build has to call `tools/prepare_ddi_runtime.py` and package its output; the empty staging above is
only correct while the spec says nothing ships.

**What the gate refuses, for the record.** Run against an unreviewed artifact on 30 December 2026 (a
manifest that is not `CLINICALLY_APPROVED`, no named pharmacist, a row with no `review_id`, and one
source where the policy requires two), it exits 1 with `E_MANIFEST_STATUS`, `E_MANIFEST_REVIEWER`,
`E_NO_SIGNOFF`, `E_SOURCE_COUNT` and `E_EMPTY_RELEASE`. Failing there is correct: an unreviewed
dataset must not reach a pharmacy.

## 1. What was wrong

Three separate paths could put an "approved" interaction in front of a
pharmacist:

1. **A script signed as a pharmacist.** `tools/review_ddi_source_relations.py`
   wrote `clinical_review_status: approved`, `runtime_action:
alert_and_require_ack`, and `reviewed_by:
codex_clinical_pharmacist_review_20261128` for rows matched by regular
   expressions. The release path accepted it, because `reviewed_by` was only
   checked for being non-empty.
2. **SQL minted the approval.** Migrations `20261128000500` and
   `20261128000700` set `release_status = 'CLINICALLY_APPROVED'` by selecting
   the first user whose role is `pharmacist` or `super_admin` and stamping
   `reviewed_at = NOW()`. A fresh install therefore claims a clinical approval
   that nobody gave, and the counts disagree with each other (7 in 0.4.0, 307
   in 0.5.0, 52 in the tree, 0 in the data package manifest).
3. **The validator only asked for presence.** `validate_ddi_approved_dataset.py`
   checked that fields were non-empty, so a row edited after review, a review
   signed by a machine string, or a single-source pair all passed.

## 2. What the gate does now

For every row in `ddi/approved-interactions.jsonl` the gate decides:
publishable, or refused with a code and the pair name. The build fails if any
row is refused and the spec says `fail_on_excluded: true`.

| Code                                           | Meaning                                                                                                                    |
| ---------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `E_NO_SIGNOFF`                                 | the row has no `review_id`: nobody signed it                                                                               |
| `E_SIGNOFF_UNRESOLVED`                         | `review_id` does not exist in `ddi/review-records.jsonl`                                                                   |
| `E_REVIEW_NOT_APPROVED` / `E_REVIEW_WITHDRAWN` | the review does not authorise shipping                                                                                     |
| `E_REVIEWER_NOT_A_USER`                        | `reviewer.user_id` is not a user UUID                                                                                      |
| `E_REVIEWER_AUTOMATION`                        | the reviewer identity is a machine marker (`codex`, `bot`, `script`, `system`, ...)                                        |
| `E_REVIEWER_INCOMPLETE`                        | no full name or no licence number                                                                                          |
| `E_SIGNED_AT_INVALID` / `E_SIGNED_IN_FUTURE`   | the signature is not a real, past, timezone-aware timestamp                                                                |
| `E_REVIEW_ENVELOPE`                            | the review record changed after signing (reviewer, date or decision)                                                       |
| `E_REVIEW_HASH`                                | the signed clinical content changed after signing                                                                          |
| `E_ROW_EDITED_AFTER_SIGNOFF`                   | the row that would ship is not the row the pharmacist read                                                                 |
| `E_SOURCE_COUNT`                               | fewer distinct source documents than `min_sources`                                                                         |
| `E_SOURCE_FIELD` / `E_SOURCE_URL`              | a source is missing section/version/document id, or its URL is not a citable document                                      |
| `E_SEVERITY_GRADE_MISSING`                     | the row has no source grade (X/D/C/M)                                                                                      |
| `E_SEVERITY_MAP`                               | the runtime severity does not match `severity_map[grade]`                                                                  |
| `E_RUNTIME_REVIEW_STATUS`                      | `clinical_review_status` is not `approved`, so the runtime would ignore the row and the POS would report "no interactions" |
| `E_MANIFEST_COUNT`                             | the manifest's `approved_interactions` disagrees with reality                                                              |
| `E_EXCLUDED_ROWS`                              | rows cannot ship under the declared policy                                                                                 |
| `E_EMPTY_RELEASE`                              | nothing is publishable                                                                                                     |

Rows with a monitor grade are not "downgraded": under `x_d_only` they are
excluded and listed, so nobody later wonders where they went.

## 3. The review record a pharmacist signs

One JSON object per pair in `ddi/review-records.jsonl`. Immutable. A
withdrawal is a new record with `decision: "withdrawn"` and
`supersedes_review_id` pointing at the original, so the history survives.

```json
{
  "review_id": "rv_01JGY3K8Q4",
  "interaction_id": "ddi_warfarin_clarithromycin",
  "ingredient_a": "ing_rxcui_11289",
  "ingredient_b": "ing_rxcui_21212",
  "severity_grade": "X",
  "severity": "contraindicated",
  "clinical_effect": "Markedly increased anticoagulant effect and bleeding risk.",
  "mechanism": "CYP3A4 inhibition reduces warfarin clearance.",
  "management": "Avoid the combination; choose a non-macrolide antibiotic.",
  "runtime_action": "alert_and_require_ack",
  "clinical_review_status": "approved",
  "sources": [
    {
      "source_dataset": "EMA SmPC",
      "source_document_id": "ema-smpc-clarithromycin",
      "source_version": "2026-04",
      "source_section": "4.5",
      "source_url": "https://www.ema.europa.eu/...",
      "retrieved_at": "2026-12-10"
    },
    {
      "source_dataset": "openFDA drug label",
      "source_document_id": "fda-label-warfarin",
      "source_version": "2026-11-13",
      "source_section": "7",
      "source_url": "https://api.fda.gov/drug/label.json?...",
      "retrieved_at": "2026-12-10"
    }
  ],
  "reviewer": {
    "user_id": "8d1f9b40-3c1a-4f5e-9a4b-6f2c1d0e7a11",
    "full_name": "Dr. Hoda Mansour",
    "licence_no": "EG-PH-112233",
    "licence_authority": "Egyptian Pharmacists Syndicate"
  },
  "signed_at": "2026-12-11T09:30:00+02:00",
  "decision": "approved",
  "notes": "",
  "supersedes_review_id": null,
  "content_sha256": "<sha256 of the signed clinical fields>",
  "review_sha256": "<sha256 of the envelope, reviewer included>"
}
```

JSON Schema: `docs/ddi-review-record.schema.json`.

Two hashes, because there are two ways to lie. `content_sha256` covers the
clinical fields the pharmacist read; `review_sha256` covers the envelope
(reviewer, licence, timestamp, decision). Editing the row breaks the first;
swapping the reviewer or backdating the signature breaks the second. The gate
recomputes both and refuses the pair by name.

The row in `approved-interactions.jsonl` carries the same clinical fields plus
`review_id`, so the shipped file and the signed record cannot drift apart.

To compute the hashes for a new record:

```python
import ddi_release_gate as gate
record["content_sha256"] = gate.content_sha256(record)
record["review_sha256"] = gate.review_envelope_sha256(record)
```

## 4. How to run it

```powershell
# Judge an artifact without staging it
python tools\ddi_release_gate.py --dataset D:\artifacts\ddi\0.5.0-approved `
    --spec installer\ddi-runtime-release.json --report gate.json

# Stage the runtime package (this is the build step)
$env:DDI_DATASET_DIR = "D:\artifacts\ddi\0.5.0-approved"
python tools\prepare_ddi_runtime.py --source $env:DDI_DATASET_DIR `
    --destination installer\dist\ddi --spec installer\ddi-runtime-release.json
```

`prepare` writes `release-gate.json` into the staged package, rewrites
`manifest.json` so `approved_interactions` matches the shipped file, copies
`ddi/review-records.jsonl` when present, and recomputes `checksums.sha256`
over what it actually wrote.

## 5. The release spec is the policy

`installer/ddi-runtime-release.json`:

- `publication_policy`: `x_d_only` (avoid and modify-therapy only) or
  `all_approved`. No default: a missing value is a configuration error.
- `severity_map`: grade to runtime severity. Current assumption:
  X to `contraindicated`, D to `major`, C and M to `moderate`. **Confirm the M
  meaning before enabling `all_approved`.**
- `min_sources`: 2, the evidence standard from the data plan.
- `signoff_required`: true.
- `fail_on_excluded`: false today, so a partially signed artifact still builds
  and ships the signed subset, with the excluded pairs listed in
  `release-gate.json`. Set it to true once the signing workflow is in daily use
  and a build should refuse any unreviewed row.

## 6. What this patch does NOT change

- `tools/review_ddi_source_relations.py` still writes `clinical_review_status:
approved` with `reviewed_by = "codex_clinical_pharmacist_review_20261128"`, and
  still writes `approved-interactions.jsonl`. That is the machine-signing path
  described in section 1, and it is untouched here. The gate refuses its output
  by name: its rows carry no `review_id` (`E_NO_SIGNOFF`), and a record signed by
  an automation marker would fail `E_REVIEWER_AUTOMATION`. Nothing it produces
  can reach a customer. Turning it into a candidate producer is a separate
  change; until that lands, its output is input to a pharmacist's review, not a
  release.
- The dataset itself. This patch adds controls around a frozen pair set; it does
  not read, rewrite or regenerate the data.

## 7. Database control: one attestation per shipped content hash

`supabase/migrations/20261213000200_ddi_attestation_binding.sql`. The schema it
builds on already existed at `20261212002300` (`ref.attestation`,
`ref.dataset`, and the row tables with `review_status` + `attestation_id`); what
was missing was any binding between the three.

What the migration adds:

1. **The signer is a user row.** `ref.attestation.reviewer_user_id` references
   `users(id)`. A BEFORE INSERT trigger refuses an attestation whose reviewer is
   not an active user holding `pharmacist` or `super_admin` **at signing time**,
   and snapshots `roles.code` into `reviewer_role_code` and `users.full_name`
   into `reviewer_name`. A later role change does not invalidate a signature; a
   signature made by a cashier cannot become valid later.
2. **The licence is a snapshot, not a lookup.** `reviewer_licence` must be
   non-empty at insert. There is no users column to refresh it from, so a lapsed
   licence cannot un-sign an old attestation and a missing one cannot be filled
   in afterwards.
3. **Attestations are append-only.** An UPDATE raises. A correction is a new
   attestation (and a new `scope_hash`), which keeps the audit trail honest.
4. **A REVIEWED dataset must be covered by its own attestation.**
   `ref.dataset` is refused unless the attestation it names has the same
   `dataset_id`, the same `version`, and `scope_hash = content_hash`.
5. **A reviewed row must resolve to a covered, signed release.** One trigger on
   all six `ref` row tables (`source`, `ingredient`, `alias`, `product`,
   `product_ingredient`, `interaction`) refuses `review_status = 'reviewed'`
   unless its `attestation_id` points at the attestation of a REVIEWED release
   whose `content_hash` matches that attestation's `scope_hash`, signed by a
   named user.
6. **The pharmacist role record exists.** `roles.code = 'pharmacist'` is
   inserted only if no row with that code exists at all — soft-deleted included —
   so a deliberately retired role is not resurrected by a later migration run.
   With no active pharmacist role, no attestation can be recorded: fail closed.

Deliberately **not** enforced: equality between the signer and any other row's
reviewer column. A signature is a fact about the attestation; a copy of the
signer's id elsewhere is a denormalisation, and requiring the two to match makes
the database refuse a valid signature whenever the copy is written by a
different path. `apps/api/tests/test_ddi_attestation_binding.py` holds the test
that would have caught that bug.

### The query a release runs before it ships

`tools/ddi_attestation_coverage.sql`, run against the pharmacy database with the
values from the staged package:

```bash
psql "$DATABASE_URL" \
    -v dataset_version=0.5.0-approved \
    -v content_sha256="$(sha256sum installer/dist/ddi/ddi/approved-interactions.jsonl | cut -d' ' -f1)" \
    -f tools/ddi_attestation_coverage.sql
```

It prints `COVERED` with the reviewer, licence, role and signing time, or
`REFUSED` with nothing else. One row back is the only pass. The hash it takes is
the staged `approved-interactions.jsonl`, which `prepare_ddi_runtime.py` records
as `approved_pairs_sha256` in the manifest and in its own summary — the pair file
changes when staging filters rows, so the source artifact's hash is the wrong
number to sign.

### Fail closed in the POS

`/pos/ddi-check` compares the hash of the pair file it loaded with the
attestation covering that `dataset_version`. When there is none, the check
returns status `dataset_unattested` with `message_ar`, and the POS renders
`pos.ddi_dataset_unattested` (warning tone): _the check did not run, and this is
not a result_. That status is deliberately distinct from
`completed_no_approved_interactions`; "nothing was checked" and "checked and
nothing found" are different claims, and only the second is a finding.
