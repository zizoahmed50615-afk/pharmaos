# Skipped tests, the API gate's own list

Source: the API gate's certificate for `4d7e271699a8ff7712aa256cfe5efbd2af4cb897` - the head that became
`main` `501ff9b` - written at `2027-01-02T02:07:31Z` and stored on the `api-gate-record` ref as
`gate-verdicts/4d7e271….txt`. The certificate's own closing lines are:

    api gate: COMPLETE - 237 of 237 chunks pass, 17 skipped
    api gate: SKIPPED, NOT MEASURED: 17 test(s) in chunk(s) 2, 5, 74, 78, 209, 218

**THIS DOCUMENT IS MEASURED, AND IT IS RE-KEYED RATHER THAN AMENDED.** It has been re-keyed three times as
the tree moved: from `425dc1e3`'s certificate (234 of 234, 15 skipped, chunks 2, 5, 72, 76, 206, 215), to
`1dcde37d`'s and then `9422662`'s (235 of 235, 15 skipped, chunks 2, 5, 72, 76, 207, 216), and now to
`4d7e271`'s, which is **237 of 237, 17 skipped, chunks 2, 5, 74, 78, 209, 218**. Each time the list was
taken from the certificate's own "the tests that did not run" lines and compared as a set, not asserted
from the previous file.

What moved with the numbers, stated rather than quietly replaced: the totals went 235 -> 237 chunks because
two chunks were added ahead of the tail, four chunk numbers moved (72 -> 74, 76 -> 78, 207 -> 209, 216 ->
218), and the population went from fifteen to seventeen. The additions are the three
`tests/catalog/test_source_evidence_kind.py` tests, which skip on `PHARMAOS_TEST_DSN`; one of the previous
`test_parse_inventory.py` rows is gone because the test it named now builds its own file and runs. **No row
was dropped to make the count fit.**

**A skipped test is not a passed test.** The gate counts a chunk green when it completes and a skipped test
does not stop a chunk completing, so a green sweep is true while these seventeen were never asked. Row 2 is
the clearest counter-example: the control that is supposed to refuse publishing an unlicensed catalogue is
one of them.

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
## Measured on the tip's own certificate, not inherited

Source: the API gate's certificate for `4d7e271699a8ff7712aa256cfe5efbd2af4cb897`, written by the run that
completed the sweep on it at `2027-01-02T02:07:31Z`, stored on the `api-gate-record` ref as
`gate-verdicts/4d7e271….txt`. Its own lines:

    api gate: COMPLETE - 237 of 237 chunks pass, 17 skipped
    api gate: SKIPPED, NOT MEASURED: 17 test(s) in chunk(s) 2, 5, 74, 78, 209, 218

`4d7e271` is the head that became `main` `501ff9b`; the merge changed no byte of the paths the gate
measures, so the certificate names the tree the tip carries. The previous list here was keyed to
`9422662` and said fifteen; it was measured again rather than amended, and the two populations are not the
same population with two rows added: three tests from `tests/catalog/test_source_evidence_kind.py` skip on
the tip that did not skip before, one of the three `test_parse_inventory.py` rows became a test that builds
its own file, and every line number moved because the files moved under them.

**Read the second line as the warning it is.** The gate counts a chunk green when it completes, and a
skipped test does not stop a chunk completing. "237 of 237 chunks pass" is true AND these seventeen were
never asked. A green API gate at this sha does not mean these seventeen passed.

| # | test | its own reason, verbatim | what it would take to run it | can it run in the gate's own database? | who owns the risk | what breaks if it never runs | decide by |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `tests/catalog/test_integration_pipeline.py:66` `test_end_to_end_twice_is_idempotent` | يحتاج PHARMAOS_TEST_DSN: يهاجر قاعدة حقيقية ويشغّل خط الأنابيب مرتين. الملفان من fixtures/ داخل المستودع، فلا يحتاج مسارًا خارجيًا | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. Both input files are fixtures inside the repository. | YES - the gate image already runs PostgreSQL; it needs the variable pointed at it | catalogue (DATA-01) | the import pipeline's idempotency against a real database is unmeasured: a double apply would reach a pharmacy's catalogue | 2027-01-15 |
| 2 | `tests/catalog/test_integration_pipeline.py:140` `test_publish_gate_blocks_pending_permission` | يحتاج PHARMAOS_TEST_DSN: يهاجر قاعدة حقيقية ويشغّل خط الأنابيب مرتين. الملفان من fixtures/ داخل المستودع، فلا يحتاج مسارًا خارجيًا | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES - and it must: this row is not waivable | catalogue (DATA-01) | **the only database-level control behind DATA-01 never runs**: `ref.assert_publishable` refusing a catalogue whose source still says `permission_pending` is asserted nowhere else | 2027-01-15 |
| 3 | `tests/catalog/test_integration_pipeline.py:149` `test_stock_columns_never_reach_the_catalogue` | يحتاج PHARMAOS_TEST_DSN: يهاجر قاعدة حقيقية ويشغّل خط الأنابيب مرتين. الملفان من fixtures/ داخل المستودع، فلا يحتاج مسارًا خارجيًا | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | stock quantities leaking into the catalogue is unmeasured at the database | 2027-01-15 |
| 4 | `tests/test_till_client_certificate_handshake.py:101` `test_four_clients_and_a_real_handshake` | set CADDY_BIN to a caddy binary to run the handshake | Set `CADDY_BIN` to a caddy binary in the gate image. | NO as the image stands - it would need caddy added; the handshake is real TLS, not a stub | till gateway | the mTLS handshake between four till clients and the gateway is unmeasured; a certificate regression reaches a counter | 2027-01-15 |
| 5 | `tests/catalog/test_parse_inventory.py:34` `test_workbook_counts_match_the_fixture` | يثبّت أرقام تصدير الصيدلية الحقيقي من PHARMAOS_TEST_INVENTORY (raw_rows 33374، with_scientific_name 9961، real_gtin 2653، placeholder_gtin 30721)، وملف اصطناعي لا يقيسها؛ الملف الحقيقي لا يدخل المستودع | Set `PHARMAOS_TEST_INVENTORY` to a real pharmacy export. The file must not enter the repository - that is the rights boundary DATA-01 records. | NO - the file is outside the tree by decision, so the gate cannot have it | catalogue (DATA-01) | the parser's pinned counts against a real workbook are unmeasured; a synthetic file cannot measure them | 2027-01-15 |
| 6 | `tests/catalog/test_parse_inventory.py:48` `test_placeholder_gtin_is_never_stored_as_a_barcode` | يثبّت أرقام تصدير الصيدلية الحقيقي من PHARMAOS_TEST_INVENTORY (raw_rows 33374، with_scientific_name 9961، real_gtin 2653، placeholder_gtin 30721)، وملف اصطناعي لا يقيسها؛ الملف الحقيقي لا يدخل المستودع | Set `PHARMAOS_TEST_INVENTORY` to a real pharmacy export. | NO - same rights boundary | catalogue (DATA-01) | a placeholder GTIN stored as a barcode would reach a pharmacy's stock records unmeasured | 2027-01-15 |
| 7 | `tests/catalog/test_review_queue.py:155` `test_queue_only_contains_drugs_and_is_ordered_by_demand` | يحتاج PHARMAOS_TEST_DSN | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | the review queue's population and ordering are unmeasured at the database | 2027-01-15 |
| 8 | `tests/catalog/test_review_queue.py:166` `test_claiming_is_resumable_and_does_not_hand_out_the_same_task_twice` | يحتاج PHARMAOS_TEST_DSN | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | double-claiming a review task is unmeasured; two reviewers could be handed the same record | 2027-01-15 |
| 9 | `tests/catalog/test_review_queue.py:175` `test_decision_writes_the_link_and_moves_coverage` | يحتاج PHARMAOS_TEST_DSN | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | a decision's link and its coverage movement are unmeasured | 2027-01-15 |
| 10 | `tests/catalog/test_review_queue.py:215` `test_decisions_are_append_only_and_keep_who_and_why` | يحتاج PHARMAOS_TEST_DSN | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | append-only review decisions are unmeasured; the audit trail of who decided what is asserted nowhere else | 2027-01-15 |
| 11 | `tests/catalog/test_review_queue.py:257` `test_manual_source_is_registered_and_pending_permission` | يحتاج PHARMAOS_TEST_DSN | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | a manual source's registration as `permission_pending` is unmeasured | 2027-01-15 |
| 12 | `tests/catalog/test_source_evidence_kind.py:28` `test_the_manual_verification_source_exists_after_the_migrations` | يحتاج PHARMAOS_TEST_DSN | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | the migrations' own manual-verification source is unmeasured at the database | 2027-01-15 |
| 13 | `tests/catalog/test_source_evidence_kind.py:46` `test_a_document_source_without_a_sha256_is_refused` | يحتاج PHARMAOS_TEST_DSN | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | a document source with no hash would be accepted unmeasured | 2027-01-15 |
| 14 | `tests/catalog/test_source_evidence_kind.py:59` `test_a_human_verification_source_cannot_carry_a_document_hash` | يحتاج PHARMAOS_TEST_DSN | Set `PHARMAOS_TEST_DSN` to the gate's own PostgreSQL. | YES | catalogue (DATA-01) | a human verification carrying a document hash would be accepted unmeasured | 2027-01-15 |
| 15 | `tests/test_ddi_service.py:223` `test_production_dataset_loads_seven_approved_pairs_and_meets_latency` | the approved DDI dataset is not in this tree: /app/outputs/ddi-free-source-20261113/normalized-v0.3.0/manifest.json does not exist, so this gate cannot measure the loader against the shipped pairs. Build or copy the dataset to run it. | Build or copy the approved DDI dataset to `/app/outputs/ddi-free-source-20261113/normalized-v0.3.0/`. | NO - the dataset is outside the tree and its right to ship is not established | DDI | the loader against the shipped pairs, and its latency, are unmeasured | 2027-01-15 |
| 16 | `tests/test_duplicate_definitions_check.py:113` `test_the_parse_message_names_the_file_the_interpreter_could_not_read` | this interpreter parses PEP 695 syntax, so it cannot stand in for an old one | Run the suite on an interpreter that does not parse PEP 695 (3.11 or older). | NO - the gate image is 3.12 and a second interpreter is a second image | guards | the guard's own message for an unparseable file is unmeasured on an old interpreter | 2027-01-15 |

Count: **16** entries against the sweep's `17 skipped` - the seventeenth was deleted rather than waived,
see below. The rows are taken from the certificate's own "The tests that did not run, named by the gate
itself" lines rather than from a count. The owner column names a lane, not a
person: the repository does not record who owns these files, and naming a person would be a guess dressed as
a fact. The decide-by date is the date to make a row run or waive it in writing with its reason, its risk and
its expiry - the acceptance criterion BASE-03 sets.

### The seventeenth row was deleted, not waived

`tests/test_staff_summary.py` `test_the_iam_sections_are_declared_absent_rather_than_faked` skipped on
every run: it asserted what the page does when the API has **no** IAM backbone, and then skipped itself the
moment `data["iam"]` was non-empty. The condition it guarded cannot occur in this tree - the API returns the
IAM object for every staff row, and has done since the repository's first commit `aa34d5e` ("feat: PharmaOS,
one commit, no history", 1 Jan 2027). A permanently skipped test is not coverage and it is not a waiver: it
is a number that reads as coverage in every count that includes it. It is deleted in the same commit as this
note. Rewriting it to guard something adjacent would have been inventing a test to keep a row.

### Row 2 is not waivable, and the fix is the gate's, not a row's

The publish gate that refuses a catalogue whose source still says `permission_pending` is the only
database-level control behind DATA-01. It skips for want of `PHARMAOS_TEST_DSN`, and the API gate already
runs against a real PostgreSQL inside its own image, so the honest close is to give that run the variable
and let the test run there - not to record an exception for the one control that stands between an
unproven-rights catalogue and a pharmacy.

### Which rows close by work and which by decision

Eleven of the sixteen can run in the gate's own database today, given `PHARMAOS_TEST_DSN` pointed at the
PostgreSQL the image already starts; that is one change and it closes eleven rows. The other five cannot:
two need the real pharmacy workbook, which is outside the tree by the rights decision DATA-01 records; one
needs the approved DDI dataset, which is outside the tree and whose right to ship is not established; one
needs a caddy binary the image does not carry; one needs an interpreter older than 3.12, which is a second
image rather than a variable. Those five close by a written decision with a risk and an expiry, and that
decision is the owner's, not a lane's.
<!-- /BASE-03:MEASURED -->
