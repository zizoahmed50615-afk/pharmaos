# DATA-01, provenance of every dataset the tree carries

Scope: every data file in the repository at `c3a1108b0c87e976d5f4868598b18c3d285125bd`, whether or not
it is bundled into the installer. Checksums are SHA-256 of the file as committed at that sha, computed
locally on the extracted tree; sizes are bytes.

This is a memo. **No dataset, seed, ratchet pin or installer input was changed to write it.**

## 1. What the installer actually bundles (the fact that reframes the rest)

`installer/pharmaos-api.spec` `datas` (lines 23–40) carries exactly three things: `tzdata`, the
migrations from `supabase/migrations`, and the seeds from `packages/db/seeds`. **There is no `catalog/`
entry in the spec, and no build script in `installer/` copies the catalogue.** The only `catalog`
references in `installer/` are the rehearsal's own CSV and the `catalog/import` API calls in
`installer/launch-rehearsal.ps1`.

So: the Egyptian catalogue is **published in the repository and not shipped in the installer**. What a
pharmacy receives from the installer is the migration set and the RBAC seeds; what it receives from
`catalog/` is only what someone imports through `catalog-import`. This matters because the roadmap's
DATA-02 ("installer and SBOM must not contain an unlicensed seed") is **already true of the installer**
and **not true of the repository**, and because the interaction service reads the catalogue from a
dataset root (`apps/api/src/pharmaos_api/services/ddi_service.py:425` and `:443`), which is why the
DDI runtime reports itself unbundled rather than half-working.

## 2. The datasets

| # | file | what it is | rows / size | sha256 | source and date | licence and attribution | status |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `catalog/egyptian-medications.jsonl` | the runtime identity map: `medication_id`, `trade_name_en`, `ingredient_ids`, `ingredient_mapping {confidence, status, reviewed}` | 27,617 rows / 6,310,643 B | `d5215aec209b32c7b3379612840b7302655502a3699c63603a26dab3fe6e12fb` | built 13 December 2026 from **eg-drugs** (`github.com/mahmoudfalous/eg-drugs`, HEAD `64660b2`, committed 2026-11-02); ingredient identity from **RxNorm** via the RxNav API (`catalog/README.md`, lines 1–40) | eg-drugs **offers CC BY 4.0** for its data; attribution "Egyptian Drug Database (eg-drugs) by Mahmoud Mohamed" linked on the About page (`apps/web/src/app/(app)/about/page.tsx`); NLM acknowledgement for RxNorm. **Chain of title not established**, `docs/egyptian-catalogue-sources.md` §4 | ships in the repository; **rights unproven**; `reviewed: false` on every row |
| 2 | `catalog/global-ingredients.jsonl` | the ingredient spine the ids point at: `ingredient_id`, `rxcui`, `name`, `source`, `source_url`, `captured_at` | 2,293 lines / 447,516 B (see the discrepancy note) | `d839e51707d423f9d37895906327f7be8f857ba6a0b8995e8f47e049ae0e113c` | **RxNorm** `tty=IN` concepts via `rxnav.nlm.nih.gov`; each row carries `captured_at: 2026-12-15` and `source: "RxNorm (RxNav API, tty=IN)"` | RxNorm names and RxCUIs are U.S. government work, public domain, freely redistributable under NLM's terms of service; NLM asks for an acknowledgement, which ships (`catalog/README.md`, "Licence") | **cleared**, with the acknowledgement as its condition |
| 3 | `catalog/import/egyptian-catalogue-seed.csv` | the 7-column CSV `pharmaos-api catalog-import` reads (`commercial_name_en, commercial_name_ar, scientific_name, manufacturer, drug_class, route, price_egp`) | 27,617 data rows + header (27,618 lines) / 4,202,783 B | `9efc37bc9cf803a679fc418a2e0177360a807bab1d7d7551e9649048ffb0f8ef` | same eg-drugs lineage as row 1; field mapping recorded in `docs/egyptian-catalogue-sources.md` §1 (`active`→`scientific_name`, `company`→`manufacturer`, `description`→`drug_class`, no `route` in the source) | same as row 1: CC BY 4.0 claimed, title unproven | ships in the repository; **rights unproven**; carries no barcode column |
| 4 | `catalog/review/drug-variant-decisions.jsonl` | review decisions on ambiguous tokens (e.g. `eucalyptus` refused against `eucalyptol`), `state: proposed`, `reviewed: false` | 678 lines / 204,326 B | not computed (review artefact, not a shipped dataset) | derived from the eg-drugs tokens and RxNorm candidates | same unproven chain as row 1; **no human review has happened** (`reviewed: false` in every row read) | review input only; not imported into a pharmacy |
| 5 | `catalog/review/ingredient-fills-from-workbook.jsonl` | ingredient fills proposed for catalogue rows by matching against **the owner's own 33,374-row pharmacy inventory workbook**; rows carry `workbook_internal_code`, `workbook_scientific_name`, `trade_name_en`, `trade_name_ar` | 139 lines / 96,001 B | not computed | **the owner's workbook** (his data) crossed with eg-drugs and RxNorm | his own data; **removed from the public tree on 31 December 2026, §6 below** | review input only; **also a privacy question, not only a licence one** |
| 6 | `catalog/review/product-name-aliases.jsonl` | Arabic spelling aliases, "canonical: most rows in his workbook; tie broken toward standard orthography" | 46 lines / 23,789 B | not computed | **the owner's workbook** | his own data; **removed from the public tree on 31 December 2026, §6 below** | review input only |
| 7 | `catalog/review/synonym-proposals.jsonl` | proposed INN/Egyptian → RxNorm bridges, `state: proposed`, `reviewed: false` | 396 lines / 227,401 B | not computed | derived from eg-drugs tokens + RxNorm | same unproven chain as row 1 | review input only |
| 8 | `catalog/review/matcher-refusals.jsonl` | refusals where one ingredient id cannot carry two substances (e.g. `omeprazole sodium bicarbonate` → would drop a second active) | 3 lines / 703 B | not computed | written by the matcher, dated 2026-12-16 in the rows | none of its own | review input only |
| 9 | `apps/api/tests/fixtures/ddi_runtime/ddi/approved-interactions.jsonl` + `apps/api/tests/fixtures/ddi_runtime/catalog/global-ingredients.jsonl` | test fixtures for the DDI runtime | 858 B / 219 B | not computed | **not established in this memo** | **not proven** | test-only; never shipped |
| 10 | `installer/rehearsal/catalog-import.csv` (599 B), `tools/dev-seed/demo_catalog_inventory.csv` (1,729 B), `evidence/vm-round-2026-10-29/step6-test-catalog.csv` (452 B), `scripts/guards/fixtures/clean/labels.csv` (120 B) | rehearsal, demo and guard fixtures | as listed | not computed | authored for tests; the demo seed is generated | not a real catalogue | test/dev only |
| 11 | the **DDI dataset** | none |, |, |, |, | **not bundled**: `installer/ddi-runtime-release.json` says `"release_status": "NOT_BUNDLED"`, `"required_runtime_files": []`, `"review_basis": "machine_extracted"`, `"signoff_required": true` |

### Two discrepancies this memo found and did not fix

- **`global-ingredients.jsonl` row count.** `catalog/README.md` says 2,168 rows; the file has 2,293
  lines and 2,293 objects were read for `ingredient_id`. One of the two numbers is stale. This memo
  reports the file's own count and does not edit either.
- **The barcode figure.** `catalog/README.md` records that the coverage table once claimed 10,900
  barcodes (39.5%) and that no file in the repository can produce that number, and that the shipped
  files carry **0** barcodes. That correction is already in the tree and is consistent with the seed's
  seven columns, none of which is a barcode.

## 3. Where the rights chain breaks

Stated plainly, and only from what the repository's own evidence says:

- eg-drugs **claims** CC BY 4.0 for its data, and that claim is what every row's provenance records.
- The claim is **not sufficient**, because the rows are not established as eg-drugs' to license:
  `docs/egyptian-catalogue-sources.md` §4 records that nine eg-drugs ids sampled across the full range
  resolve to the same product on **dwaprices.com**, which sells its catalogue and states all rights
  reserved; that the eg-drugs commit of 2026-10-30 14:02 removed the columns that showed where the rows
  came from (`source = "search"`, `availability`, `fetched_at` clustered on 2026-10-27); and that the
  CC BY claim was added later the same day.
- EDA holds the field the catalogue needs (the per-product **Generics** field) and publishes **no reuse
  terms**; its search sits behind an image CAPTCHA (`docs/egyptian-catalogue-sources.md` §3).
- Therefore: **the chain of title from the compiler of these rows to PharmaOS is undocumented.** This is
  the memo's central finding, and it is not new, it is what the repository already says. What is new
  here is the per-file accounting above and the register entry below.

## 4. The risk-register entry

For the register section of the report, in the roadmap's own four-column shape (V3-13):

| القرار/الخطر | المالك | الدليل المطلوب | متى يغلق |
| --- | --- | --- | --- |

(the four columns, verbatim from V3-13: the decision or risk | the owner | the evidence required | when it closes)
| **DATA-01 / RISK-01: الكتالوج المصري المضمّن يعمل بلا سلسلة حقوق مثبتة**, 27,617 rows built on eg-drugs, whose CC BY 4.0 offer cannot be relied on because the rows match a commercial catalogue that reserves all rights; the dataset is published in the public repository (`catalog/egyptian-medications.jsonl`, `catalog/global-ingredients.jsonl`, `catalog/import/egyptian-catalogue-seed.csv`) and imported into a pharmacy only through `catalog-import` | **Mostafa** (owner of the rights decision), he has decided the catalogue **stays for 1.0** | a written licence from the data holder, **or** an EDA permission for the Generics field, **or** a rebuild from primary documents with a per-row source; in every case the licence, attribution and checksum recorded per dataset as in §2 | when one of the three routes is chosen and recorded; until then every claim about the catalogue carries "rights unproven" |

And the sentence for the register's notes column, in one line:

> The owner has decided the Egyptian catalogue stays for release 1.0; the decision to keep it does not
> establish its licence, so the entry stays open with him as its owner until one of the three routes in
> §3 is taken.

## 5. What this memo cannot prove

- It cannot prove eg-drugs **does not** hold title. It proves the chain is undocumented, which is what
  the repository already asserts and what a lawyer, not this file, resolves.
- It does not compute checksums for the review artefacts or fixtures (rows 4–10): they are not shipped
  datasets, and checksumming them would imply they are.
- It does not establish the provenance of the two DDI test fixtures (row 9).
- It does not reconcile the 2,168 / 2,293 ingredient count.
- It says nothing about whether the catalogue is *accurate*, only where it came from and on what
  terms. Accuracy is the pharmacist's review, which the tree records as `reviewed: false` on every row.

## 6. Rows 5 and 6: removed from the public tree, 31 December 2026

This memo was written at `c3a1108b` and describes the tree as it stood there. Rows 5 and 6 of the table
above have since been deleted from the repository. The removal is recorded here so that the table and the
tree agree, and so that the deletion is a decision a reader can check rather than a gap nobody explains.

| file | rows | sha256 at the commit before removal |
| --- | ---: | --- |
| `catalog/review/ingredient-fills-from-workbook.jsonl` | 139 | `01b3c36536fc0c1e88e6c4c0b46d6a0d144f7607dfab9d0003221ba78c7e67da` |
| `catalog/review/product-name-aliases.jsonl` | 46 | `cbb97c8014a6f0c7f73200f310bdec51db0df965341b25a7f6afebaed40ba070` |

**Why these two and not the others.** They are the only two files in `catalog/review/` built from the
owner's own inventory workbook rather than from public sources. The first carries, per row, the
workbook's `workbook_internal_code` and `workbook_scientific_name` beside the English and Arabic trade
names it was matched to; the second carries the canonical Arabic name and the aliases seen in that
workbook. The other five review files derive from eg-drugs, RxNorm and the matcher, and stay.

**What the removal costs.** Nothing in the tree reads either file. A search of the whole repository for
both filenames returns no reference, no gate ratchets them, and the installer does not carry `catalog/`
(its `datas` are `tzdata`, `supabase/migrations` and `packages/db/seeds`). Removing them removes an
exposure that had no functional purpose.

**How the decision was made.** The owner was shown the exposure on 31 December 2026 and first answered
«سيبها غير مهمة» [leave them, they are not important]. He was asked again and delegated the choice,
«اعمل الافضل» [do what is best], and the decision taken on his behalf was removal. Both answers are
recorded because the first one is the owner's own judgement of the exposure and the second is what
changed it.

**Where the record survives.** A copy of both files is kept outside the repository in the writer's
evidence directory, same names, same sha256 values as above. The trail exists; the public tree does not
carry it.

**What this does not change.** The catalogue seed (`catalog/import/egyptian-catalogue-seed.csv`) stays,
with its ratchet pins in `scripts/guards/ratchet.json` untouched, and the rights chain in §3 above is
unaffected by the deletion: it is about the seed, not about these two files.
