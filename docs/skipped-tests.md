# Skipped tests, the API gate's own list

Source: the API gate's certificate for `1dcde37d337124f0849d02141f9c58c838bb3e03`, written by run
`52948045159` at `2026-12-31T11:17:34Z` and stored on the `api-gate-record` ref as
`gate-verdicts/1dcde37d….green.txt`. The certificate's own closing line is:

    api gate: COMPLETE - 235 of 235 chunks pass, 15 skipped
    api gate: SKIPPED, NOT MEASURED: 15 test(s) in chunk(s) 2, 5, 72, 76, 207, 216

**THIS DOCUMENT WAS INHERITED UNTIL 31 DECEMBER AND IS NOW MEASURED.** It used to cite the certificate for
`425dc1e33a076ec9fe3bf13fbcfda8b03a430847` - `234 of 234 chunks pass, 15 skipped`, skipping in chunks 2, 5,
72, 76, **206, 215** - with an argument that seven files had not changed since. The baseline cannot rest on
an argument, so it is re-keyed to the baseline sha's own certificate above: `235 of 235`, chunks **207, 216**.

What differs, stated rather than quietly replaced: the totals moved (234 -> 235 chunks) and two chunk
numbers moved (206 -> 207, 215 -> 216), because two chunks were added ahead of them in the sweep. **The
fifteen rows themselves are identical** - the same fifteen file:line pairs, in the same order, with the same
gate reasons - so no row was added, removed or reclassified by the re-keying. That is checked below, where
each row is listed from this sha's own "THE TESTS THAT DID NOT RUN" line.

**Read that second line as the warning it is.** The gate counts a chunk green when it completes, and a
skipped test does not stop a chunk completing. So "234 of 234 chunks pass" is true *and* 15 tests were
not run. A green API gate at this sha does not mean these 15 passed; it means the gate never asked
them.

Why this list is from `425dc1e3` and not the current baseline `c3a1108b`: the `c3a1108b` sweep
(run `52873697330`) was claimed at `2026-12-31T00:50:26+00:00` with a 90-minute ceiling and had not
finished when this file was written, so it has no certificate. `425dc1e3` is `c3a1108b`'s parent.
`c3a1108b` touches 16 files (`git diff --name-only 425dc1e3 c3a1108b`) and **none of them is one of the
seven files that carry these 15 tests**, an argument, not a measurement.
it and record any difference; the command is at the bottom.

The reasons in the table are the gate's own skip messages, verbatim, and the file:line is where the
gate found them. Nothing in the "what it proves" column is a guess: each one is the test's own name
and the assertion read in that file at `c3a1108b`.

| # | test (file:line) | why it skipped (the gate's words) | what it proves when it runs | can a pharmacy reach it | owner | risk if it stays skipped | review by |
|---:|---|---|---|---|---|---|---|
| 1 | `tests/catalog/test_integration_pipeline.py:56` | `يحتاج PHARMAOS_TEST_DSN و PHARMAOS_TEST_OTC_PDF و PHARMAOS_TEST_INVENTORY` | `test_end_to_end_twice_is_idempotent`: two runs of the catalogue pipeline produce the same product count and a `SHA256SUMS`/`products.jsonl` pair, i.e. the export is repeatable | Yes, this is the catalogue a pharmacy's data is built into | catalogue/data lane | a pipeline that doubles or silently drops rows on a re-run is not caught anywhere else | 2027-01-15 |
| 2 | `tests/catalog/test_integration_pipeline.py:130` | same module-level skip | `test_publish_gate_blocks_pending_permission`: `ref.assert_publishable('pharmaos-catalog','0.1.0')` raises `CheckViolation` while the permission is pending | Yes, it is the control that stops an unlicensed catalogue being published | catalogue/data lane | **the one database-level control behind DATA-01 is itself unmeasured.** If it regressed, nothing in the suite would say so | 2027-01-15 |
| 3 | `tests/catalog/test_integration_pipeline.py:139` | same module-level skip | `test_stock_columns_never_reach_the_catalogue`, the user's decision "export is catalogue, not stock" | Yes | catalogue/data lane | pharmacy stock quantities could leak into a catalogue export and no test would fail | 2027-01-15 |
| 4 | `tests/test_staff_summary.py:308` | `the IAM patch is in this tree` / `the absence case does not apply` (raised inside the test) | that the staff page says "not available" rather than "this person holds nothing" when the IAM backbone is absent | No, it tests the absence of a feature this tree has | Part 0 lane | none today; the risk is that the branch it guards is never exercised, so a future removal of IAM would show a false "no permissions" screen | 2027-01-15 |
| 5 | `tests/test_till_client_certificate_handshake.py:101` | `set CADDY_BIN to a caddy binary to run the handshake` | `test_four_clients_and_a_real_handshake`: a real TLS handshake with valid, expired and foreign client certificates | Yes, the till (cashier device) reaches the API over mTLS | till/licensing lane | the client-certificate rules are only asserted against a stub; an expired certificate being accepted would not be caught | 2027-01-15 |
| 6 | `tests/catalog/test_parse_inventory.py:24` | `يحتاج PHARMAOS_TEST_INVENTORY إلى ملف الصيدلية` | `test_workbook_counts_match_the_fixture`: row counts, scientific-name count, real vs placeholder GTIN, item kinds against a checked-in expectation | Yes, this is the reader for a pharmacy's own inventory workbook, the cutover path | catalogue/data lane | the parser that decides what a pharmacy's sheet means is tested only when someone supplies the file; the checked-in expectation can drift from the code unnoticed | 2027-01-15 |
| 7 | `tests/catalog/test_parse_inventory.py:37` | same | `test_placeholder_gtin_is_never_stored_as_a_barcode`, `12345678` never becomes a barcode | Yes | catalogue/data lane | placeholder barcodes could enter the database and collide at the till | 2027-01-15 |
| 8 | `tests/catalog/test_parse_inventory.py:43` | same | `test_missing_required_column_raises`, a sheet without a required column fails loudly | Yes | catalogue/data lane | a malformed pharmacy sheet could import partially instead of being refused | 2027-01-15 |
| 9 | `tests/catalog/test_review_queue.py:127` | `يحتاج PHARMAOS_TEST_DSN` | `test_queue_only_contains_drugs_and_is_ordered_by_demand` | Yes, it decides what a pharmacist is asked to review first | catalogue/data lane | the review queue could fill with non-drugs and bury the drug rows | 2027-01-15 |
| 10 | `tests/catalog/test_review_queue.py:138` | same | `test_claiming_is_resumable_and_does_not_hand_out_the_same_task_twice` | Yes | catalogue/data lane | two reviewers could be handed the same row, or work could be lost on resume | 2027-01-15 |
| 11 | `tests/catalog/test_review_queue.py:147` | same | `test_decision_writes_the_link_and_moves_coverage` | Yes | catalogue/data lane | a review decision could be recorded without moving the coverage number it claims to move | 2027-01-15 |
| 12 | `tests/catalog/test_review_queue.py:187` | same | the review queue's ordering/coverage assertions (same module, DSN-gated) | Yes | catalogue/data lane | same class as 9–11 | 2027-01-15 |
| 13 | `tests/catalog/test_review_queue.py:229` | same | the review queue's claim/decision assertions (same module, DSN-gated) | Yes | catalogue/data lane | same class as 9–11 | 2027-01-15 |
| 14 | `tests/test_ddi_service.py:223` | `the approved DDI dataset is not in this tree: /app/outputs/ddi-free-source-20261113/normalized-v0.3.0/manifest.json does not exist, so this gate cannot measure the loader against the shipped pairs` | that the interaction loader reads the approved pairs correctly | Not today, `installer/ddi-runtime-release.json` says `"release_status": "NOT_BUNDLED"` and `"required_runtime_files": []` | owner decision (Mostafa), then the pharmacist who signs the pairs | nothing a pharmacy can reach is exposed today; the risk is that the loader is unproven on the day a signed dataset is first shipped | when a pharmacist-signed dataset exists, and not later than Gate 1 |
| 15 | `tests/test_duplicate_definitions_check.py:107` | `this interpreter parses PEP 695 syntax, so it cannot stand in for an old one` | that the duplicate-definition checker behaves under an interpreter older than PEP 695 | No, build tooling | Part 0 lane | the old-interpreter case of a build check is unmeasured; the risk is a false green on the checker itself, not on the product | 2027-01-15 |

## What this inventory does not settle

- **14 and 15 are genuinely not applicable to a pharmacy**, but for different reasons and with
  different lifetimes: 14 is waiting on a dataset that does not exist, 15 on an interpreter the
  build no longer uses. Neither is a shrug; both are stated above with what would close them.
- **Nothing here says a skipped test is unimportant.** Row 2 is the clearest counter-example: the
  control that is supposed to refuse publishing an unlicensed catalogue is one of the 15.
- **The owner column is a lane, not a named person.** The repository does not record who owns these
  files; the lanes are the ones the plan's part structure uses. Naming a person would be a guess
  dressed as a fact.
- **The review date is a date to decide, not a date to fix.** On 2027-01-15 each row is either made
  to run (supply the environment variable, add the file to the gate image) or is waived in writing
  with its reason, its risk and its expiry, the acceptance criterion the roadmap sets for BASE-03.

## The command that replaces this list with the baseline's own

    git fetch origin +refs/heads/api-gate-record:refs/heads/api-gate-record
    git show api-gate-record:gate-verdicts/c3a1108b0c87e976d5f4868598b18c3d285125bd.green.txt

A red sweep lands as `.txt` without `.green`, and its failing chunks are on their own lines.

<!-- BASE-03:MEASURED -->
## Measured on the baseline sha, from that sweep's own line

Source: the API gate sweep on `1dcde37d337124f0849d02141f9c58c838bb3e03`, run **52948045159**. Its own line, verbatim:

    api gate: THE TESTS THAT DID NOT RUN: tests/catalog/test_integration_pipeline.py:56: يحتاج PHARMAOS_TEST_DSN و PHARMAOS_TEST_OTC_PDF و PHARMAOS_TEST_INVENTORY; tests/catalog/test_integration_pipeline.py:130: يحتاج PHARMAOS_TEST_DSN و PHARMAOS_TEST_OTC_PDF و PHARMAOS_TEST_INVENTORY; tests/catalog/test_integration_pipeline.py:139: يحتاج PHARMAOS_TEST_DSN و PHARMAOS_TEST_OTC_PDF و PHARMAOS_TEST_INVENTORY; tests/test_staff_summary.py:308: the IAM patch is in this tree; the absence case does not apply; tests/test_till_client_certificate_handshake.py:101: set CADDY_BIN to a caddy binary to run the handshake; tests/catalog/test_parse_inventory.py:24: يحتاج PHARMAOS_TEST_INVENTORY إلى ملف الصيدلية; tests/catalog/test_parse_inventory.py:37: يحتاج PHARMAOS_TEST_INVENTORY إلى ملف الصيدلية; tests/catalog/test_parse_inventory.py:43: يحتاج PHARMAOS_TEST_INVENTORY إلى ملف الصيدلية; tests/catalog/test_review_queue.py:127: يحتاج PHARMAOS_TEST_DSN; tests/catalog/test_review_queue.py:138: يحتاج PHARMAOS_TEST_DSN; tests/catalog/test_review_queue.py:147: يحتاج PHARMAOS_TEST_DSN; tests/catalog/test_review_queue.py:187: يحتاج PHARMAOS_TEST_DSN; tests/catalog/test_review_queue.py:229: يحتاج PHARMAOS_TEST_DSN; tests/test_ddi_service.py:223: the approved DDI dataset is not in this tree: /app/outputs/ddi-free-source-20261113/normalized-v0.3.0/manifest.json does not exist, so this gate cannot measure the loader against the shipped pairs. Build or copy the dataset to run it.; tests/test_duplicate_definitions_check.py:107: this interpreter parses PEP 695 syntax, so it cannot stand in for an old one

The owners, risks and review dates live in the waiver table above; this section is the same fifteen, re-measured on the baseline sha rather than inherited, so the two lists are one list read twice.

**These tests never run in the gate.** The reasons below are the gate's own words, copied from that line, not a summary of them. A chunk counts green when it completes, and a skipped test does not stop a chunk completing - so a green sweep is true and these fifteen were never asked.

| # | test | its own reason, verbatim | what it is the only control for |
| --- | --- | --- | --- |
| 1 | `tests/catalog/test_integration_pipeline.py:56` `test_end_to_end_twice_is_idempotent` | يحتاج PHARMAOS_TEST_DSN و PHARMAOS_TEST_OTC_PDF و PHARMAOS_TEST_INVENTORY |  |
| 2 | `tests/catalog/test_integration_pipeline.py:130` `test_publish_gate_blocks_pending_permission` | يحتاج PHARMAOS_TEST_DSN و PHARMAOS_TEST_OTC_PDF و PHARMAOS_TEST_INVENTORY | **the only database-level control behind DATA-01**: `ref.assert_publishable` refusing to publish a catalogue whose source still says `permission_pending`. If this test never runs, the control it exercises is never exercised. |
| 3 | `tests/catalog/test_integration_pipeline.py:139` `test_stock_columns_never_reach_the_catalogue` | يحتاج PHARMAOS_TEST_DSN و PHARMAOS_TEST_OTC_PDF و PHARMAOS_TEST_INVENTORY |  |
| 4 | `tests/test_staff_summary.py:308` `test_the_iam_sections_are_declared_absent_rather_than_faked` | the IAM patch is in this tree; the absence case does not apply |  |
| 5 | `tests/test_till_client_certificate_handshake.py:101` `test_four_clients_and_a_real_handshake` | set CADDY_BIN to a caddy binary to run the handshake |  |
| 6 | `tests/catalog/test_parse_inventory.py:24` `test_workbook_counts_match_the_fixture` | يحتاج PHARMAOS_TEST_INVENTORY إلى ملف الصيدلية |  |
| 7 | `tests/catalog/test_parse_inventory.py:37` `test_placeholder_gtin_is_never_stored_as_a_barcode` | يحتاج PHARMAOS_TEST_INVENTORY إلى ملف الصيدلية |  |
| 8 | `tests/catalog/test_parse_inventory.py:43` `test_missing_required_column_raises` | يحتاج PHARMAOS_TEST_INVENTORY إلى ملف الصيدلية |  |
| 9 | `tests/catalog/test_review_queue.py:127` `test_queue_only_contains_drugs_and_is_ordered_by_demand` | يحتاج PHARMAOS_TEST_DSN |  |
| 10 | `tests/catalog/test_review_queue.py:138` `test_claiming_is_resumable_and_does_not_hand_out_the_same_task_twice` | يحتاج PHARMAOS_TEST_DSN |  |
| 11 | `tests/catalog/test_review_queue.py:147` `test_decision_writes_the_link_and_moves_coverage` | يحتاج PHARMAOS_TEST_DSN |  |
| 12 | `tests/catalog/test_review_queue.py:187` `test_decisions_are_append_only_and_keep_who_and_why` | يحتاج PHARMAOS_TEST_DSN |  |
| 13 | `tests/catalog/test_review_queue.py:229` `test_manual_source_is_registered_and_pending_permission` | يحتاج PHARMAOS_TEST_DSN |  |
| 14 | `tests/test_ddi_service.py:223` `test_production_dataset_loads_seven_approved_pairs_and_meets_latency` | the approved DDI dataset is not in this tree: /app/outputs/ddi-free-source-20261113/normalized-v0.3.0/manifest.json does not exist, so this gate cannot measure the loader against the shipped pairs. Build or copy the dataset to run it. |  |
| 15 | `tests/test_duplicate_definitions_check.py:107` `test_the_parse_message_names_the_file_the_interpreter_could_not_read` | this interpreter parses PEP 695 syntax, so it cannot stand in for an old one |  |

Count: **15** entries, matching the sweep's `15 skipped`. The list is taken from the sweep's own line rather than inherited from an earlier certificate, and the sha it was measured on is named above.
<!-- /BASE-03:MEASURED -->
