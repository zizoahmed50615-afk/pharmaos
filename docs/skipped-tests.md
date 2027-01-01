# Skipped tests, the API gate's own list

Source: the API gate's certificate for `9422662572c3a4196912fc8628ac6f009064fdad`, written by run
`53025063044` (job `164187441738`) at `2026-12-31T20:14:20Z` and stored on the `api-gate-record` ref as
`gate-verdicts/9422662….green.txt`. The certificate's own closing line is:

    api gate: COMPLETE - 235 of 235 chunks pass, 15 skipped
    api gate: SKIPPED, NOT MEASURED: 15 test(s) in chunk(s) 2, 5, 72, 76, 207, 216

**THIS DOCUMENT WAS INHERITED UNTIL 31 DECEMBER AND IS NOW MEASURED.** It used to cite the certificate for
`425dc1e33a076ec9fe3bf13fbcfda8b03a430847` - `234 of 234 chunks pass, 15 skipped`, skipping in chunks 2, 5,
72, 76, **206, 215** - with an argument that seven files had not changed since. The baseline cannot rest on
an argument, so it is re-keyed to the baseline sha's own certificate above: `235 of 235`, chunks **207, 216**.

**RE-KEYED AGAIN ON 31 DECEMBER, FROM `1dcde37d` TO `9422662`, WITH ONLY THE SOURCE MOVING.** The
certificate for `9422662` was written at `2026-12-31T20:14:20Z` by run `53025063044`, and it says what
`1dcde37d`'s said: `235 of 235 chunks pass, 15 skipped`, skipping in the same chunks **2, 5, 72, 76, 207,
216**. The fifteen rows were compared as sets rather than asserted: the file:line pairs extracted from
both certificates are 15 and 15 and equal, and the table below is those fifteen. No row was added,
removed or reclassified; the sha this inventory cites is now the sha the launch work is certified at.

What differs, stated rather than quietly replaced: the totals moved (234 -> 235 chunks) and two chunk
numbers moved (206 -> 207, 215 -> 216), because two chunks were added ahead of them in the sweep. **The
fifteen rows themselves are identical** - the same fifteen file:line pairs, in the same order, with the same
gate reasons - so no row was added, removed or reclassified by the re-keying. That is checked below, where
each row is listed from this sha's own "THE TESTS THAT DID NOT RUN" line.

**Read that second line as the warning it is.** The gate counts a chunk green when it completes, and a
skipped test does not stop a chunk completing. So "235 of 235 chunks pass" is true *and* 15 tests were
not run. A green API gate at this sha does not mean these 15 passed; it means the gate never asked
them.

Why this list is the baseline sha's and not `425dc1e3`'s: it was inherited from that certificate with an
argument that seven files had not changed, and an argument is not a measurement. It is now the
baseline sha's own list, and the differences are named above.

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

Source: the API gate sweep on `9422662572c3a4196912fc8628ac6f009064fdad`, run **53025063044**. Its own line, verbatim:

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
