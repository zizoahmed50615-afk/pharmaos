# Subject rights: erasure, access, consent, retention (PDPL)

Status: implemented by migration `20261220000400_pdpl_subject_rights.sql`.
Written 20 December 2026, against main `fcb175d1`.

## What this answers

A patient walks into the pharmacy and says: forget me. Today the product cannot
answer. `delete_customer` sets `is_deleted`, `is_active` and `updated_by` and
nothing else, so the name, the phone and every prescription stay; prescriptions
have no delete route; and there is no consent record, no notice version, no
retention clock and no record of an erasure ever having happened.

A pharmacy cannot delete a dispensing record. The sale happened, the batch left
the shelf, the tax authority may ask about it. So erasure here means
**anonymisation**: the person stops being identifiable, and the record that the
sale happened survives, attached to a reference that no longer resolves to a
person.

## What is decided, and what is not

Decided (this document, and the code that implements it):

- Erasure is anonymisation, not deletion.
- Identifiers live on the subject, and transactions reference the subject by id.
- Every erasure writes an event that says when, by whom, on what request, what
  was scrubbed, what was retained, and on what basis.
- Consent and notice are rows, not prose.
- The retention clock runs on boot and on demand, and refuses to invent a period
  it has not been given.

Not decided, and deliberately left as data rather than code:

1. **Is a dispensing record sensitive personal data?**
2. **Does tax law or dispensing-record law give a basis independent of consent?**

Both are open with the lawyer. They are recorded in
`privacy_retention_rules.legal_question` on the three mandated classes, with
`basis` and `retention_days` NULL. An erasure event copies whatever the rules
say at the moment it runs, so when the lawyer answers, the answer changes the
retention period and the legal basis written into future erasure events. No code
changes. Nothing in this feature assumes either answer.

## The model

```
data_subjects            the person. Every direct identifier lives here.
  └── customers          the pharmacy's account: loyalty, credit, branches.
        ├── invoices            customer_id → customers.id
        ├── returns             customer_id → customers.id
        ├── prescriptions       customer_id → customers.id
        ├── parked_sales        customer_id → customers.id
        └── customer_branches

subject_consents         which notice version, which purpose, accepted when, by whom
privacy_notices          the notice text itself, versioned
subject_erasure_requests the request as received (channel, when, reference)
subject_erasure_events   the append-only proof of what was done about it
subject_access_exports   who exported what, when, how big
privacy_retention_rules  per data class: retention, basis, or the question it waits on
privacy_retention_runs   every sweep that ran, with what it purged
```

`customers.subject_id` is NOT NULL and UNIQUE: one account row per subject. The
migration backfills one subject per existing customer and copies the identifiers
across before dropping them from `customers`, so there is exactly one home for a
name, a phone, an address, a national ID and a free-text note.

Why the identifiers had to move rather than stay: an erasure that only sets a
flag on the row the invoice points at leaves the name on that row, and every
screen, export, backup and report that reads the row still sees it. Severance
only means something when the identifiers are somewhere the transaction is not.

## Tables

### `data_subjects`

| column                                                | notes                                                                                                 |
| ----------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `id`                                                  | uuid pk                                                                                               |
| `subject_token`                                       | 32 hex, unique, generated. The reference that survives erasure and is what a later request is quoted. |
| `full_name`, `phone`, `address_line`                  | direct identifiers, plaintext (they are the pharmacy's search keys, as `customers.name` was)          |
| `national_id_encrypted`, `insurance_number_encrypted` | AES-256-GCM at rest, same contexts as before (`customers.national_id`, `customers.insurance_number`)  |
| `notes`                                               | free text; scrubbed on erasure because a note is where a pharmacist writes "ابنة الجيران"             |
| `status`                                              | `active` \| `anonymised`                                                                              |
| `anonymised_at`                                       | set iff anonymised                                                                                    |

Three CHECK constraints carry the promise, so a bug in a service cannot quietly
break it:

- `data_subjects_anonymised_is_empty`: an `anonymised` row may hold **no**
  identifier at all, and no name.
- `data_subjects_anonymised_stamp`: `status = 'anonymised'` iff
  `anonymised_at IS NOT NULL`.
- `data_subjects_active_has_name`: an `active` row must have a non-blank name.

### `customers`

Adds `subject_id` (NOT NULL, UNIQUE, FK). Drops `name`, `phone`,
`national_id_encrypted`, `insurance_number_encrypted`, `notes`.

The response shape of the customer endpoints does not change: `name` and `phone`
are still in the JSON, read from the subject. The web app needs no change to keep
working.

### `privacy_notices`

`code`, `version`, `body_ar`, `body_en`, `effective_from`, `summary`. Unique on
`(code, version)`. Version 1 of `pharmacy_privacy_notice` is seeded with the
notice text in both languages. The text is the record: a consent row points at
`(code, version)`, so the exact words the patient accepted can be reproduced
years later without trusting a file path or a hash.

### `subject_consents`

`subject_id`, `notice_code` + `notice_version` (FK to `privacy_notices`),
`purpose` (`processing` \| `marketing`), `granted_at`, `granted_via`
(`counter` \| `phone` \| `written` \| `app`), `recorded_by`, `evidence_ref`,
`withdrawn_at`, `withdrawn_by`, `withdrawal_reason`.

- One live consent per `(subject, purpose)`: partial unique index.
- Withdrawal is a pair of columns, not a delete: the consent that was withdrawn
  is part of the record.
- A withdrawal without a reason is refused by CHECK. "He asked us to stop" is a
  fact worth having; "withdrawn" alone is not.

### `subject_erasure_requests`

`subject_id`, `received_at`, `channel` (`in_person` \| `phone` \| `written` \|
`email` \| `app`), `reference`, `note`, `recorded_by`, `status`
(`pending` \| `completed`), `completed_at`.

### `subject_erasure_events` (append-only)

`request_id` (unique), `subject_id`, `subject_token` (copied in, so the proof
survives even if the subject row is ever removed), `performed_at`,
`performed_by`, `identifiers_scrubbed` (jsonb: what was cleared and how many
rows), `retained` (jsonb: per class, row count, basis, retention_until,
legal_question), `legal_basis`, `legal_question`, `retention_until`, `note`.

No `updated_at`, no `is_deleted`, no `sync_version` — same shape as
`controlled_substance_log` and `audit_logs`. A trigger refuses UPDATE and DELETE
for every role, and `app_user` loses the privilege too.

### `privacy_retention_rules`

`code`, `data_class`, `description`, `retention_days` (NULL = no end date set),
`basis` (NULL = not decided), `legal_question` (non-null exactly when the basis
is undecided), `enforced`, `enforced_by` (`blank_columns` \| `delete_rows`),
`decided_at`, `decided_by`.

Seeded:

| code                          | retention | basis                                                             | enforced            |
| ----------------------------- | --------- | ----------------------------------------------------------------- | ------------------- |
| `dispensing_record`           | —         | open question                                                     | no                  |
| `prescription_record`         | —         | open question                                                     | no                  |
| `controlled_substance_record` | —         | open question                                                     | no                  |
| `shortage_contact_details`    | 90 days   | `operational_need` (product default; the pharmacy may shorten it) | yes, blanks columns |
| `access_export_log`           | 730 days  | `accountability`                                                  | yes, deletes rows   |
| `consent_evidence`            | —         | `accountability`                                                  | no                  |

A CHECK requires every rule to carry either a basis or the question it is
waiting on, and an enforced rule to carry a period. A rule cannot be enforced
without a period, so the sweep can never invent one.

### `privacy_retention_runs`

`rule_code`, `ran_at`, `trigger` (`boot` \| `manual`), `rows_purged`, `detail`,
`actor_user_id`. One row per rule per sweep, including the sweeps that purged
nothing: "we looked and found nothing" is a different fact from "we never
looked", and only one of them is provable.

### `subject_access_exports`

`subject_id`, `format`, `produced_at`, `produced_by`, `row_counts`, `byte_size`.
The export body is **not** stored — a copy of everything we hold about a person,
kept on the device, is a second copy to protect. The row records that the copy
was made, by whom, and how much of it there was.

## Routes

All under `/api/v1`, CSRF on every mutation, permission tiers from
`packages/shared/src/permissions.ts`.

| method | path                                                    | permission          | what it does                                                                                                                                                                                                     |
| ------ | ------------------------------------------------------- | ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| POST   | `/subjects/{subject_id}/erasure`                        | `privacy.erase`     | Records the request as received (channel, reference, note), anonymises the subject in the same transaction, writes the erasure event, audits it. Returns what was scrubbed and what was retained with the basis. |
| GET    | `/subjects/{subject_id}/erasure`                        | `privacy.view`      | The requests and events for this subject, newest first.                                                                                                                                                          |
| GET    | `/subjects/{subject_id}/access-export?format=json\|csv` | `privacy.view`      | Everything the pharmacy holds about the person, in one document. Records an export row and audits it.                                                                                                            |
| GET    | `/subjects/{subject_id}/consents`                       | `privacy.view`      | Live and withdrawn consents with notice version and dates.                                                                                                                                                       |
| POST   | `/subjects/{subject_id}/consents`                       | `privacy.consent`   | Records a consent against a notice version, with purpose, channel and evidence reference.                                                                                                                        |
| POST   | `/subjects/{subject_id}/consents/{purpose}/withdraw`    | `privacy.consent`   | Withdraws the live consent for that purpose, with a reason.                                                                                                                                                      |
| GET    | `/privacy/notices`                                      | `privacy.view`      | The notice versions this device knows, newest first.                                                                                                                                                             |
| GET    | `/privacy/retention`                                    | `privacy.view`      | Every rule, what is due now, and the last sweep.                                                                                                                                                                 |
| POST   | `/privacy/retention/run`                                | `privacy.retention` | Runs the sweep now and returns per-rule counts.                                                                                                                                                                  |

The customer endpoints gain `subject_id` and `is_anonymised` on the detail and
list rows; nothing else about them changes.

Error codes (append-only registry): `E-PRV-001` subject not found, `E-PRV-002`
already erased, `E-PRV-003` consent already recorded for that purpose, `E-PRV-004`
no live consent to withdraw, `E-PRV-005` unknown notice version.

## What a pharmacist sees

Customers screen → open a customer → a **الخصوصية** panel under the details.

- **State.** «الهوية محفوظة» or, after an erasure, «الهوية مُخفاة — ٢٠ ديسمبر ٢٠٢٦»
  with the token, so a later request can be matched without a name.
- **Consents.** One row per purpose: what was accepted, the notice version, the
  date, who recorded it. Buttons «تسجيل الموافقة» (notice version + purpose +
  channel) and «سحب الموافقة» (reason required).
- **Everything we hold.** «تنزيل كل ما لدينا عنه» — the access export, JSON or
  CSV, downloaded to the pharmacist's machine.
- **Forget this person.** «إخفاء الهوية (حق النسيان)», behind a confirm dialog
  that lists, before anything happens: the fields that will be cleared, the
  records that will be kept (invoices, returns, prescriptions, the controlled
  register), and, for each, the basis and end date **as the rules currently say
  them** — including the honest «قيد المراجعة القانونية» where no basis has been
  decided. The pharmacist picks the channel the request arrived by and can add a
  reference. Requires `privacy.erase`.
- **After.** The panel shows the erasure event: when, by whom, what was cleared,
  what was kept, on what basis.

Settings → **الخصوصية** lists the notice versions, every retention rule, and, for
the three mandated classes, the open legal question in plain Arabic, so the owner
can see what is undecided rather than assume it was decided.

## What the migration does to a database that already has customers

`20261220000400_pdpl_subject_rights.sql` runs in one transaction, the way every migration in
this repo does (`psql -1`, or the device runner, which wraps each file the same way). There is
no half-migrated state: a failure anywhere rolls the whole file back, including the backfill.

**The backfill, row by row.** One temp table is built from `customers` - every row, soft-deleted
ones included - carrying a freshly generated subject id. Those rows are inserted into
`data_subjects` with the five identifiers copied verbatim (the two ciphertexts are copied as
bytes; they are encrypted under the same field contexts, so they decrypt unchanged).
`customers.subject_id` is then filled from the same temp table, `SET NOT NULL` runs only after
every row has a value, the unique index goes on, and only then are the five columns dropped.

**A customer row that cannot become a subject is a refusal, not a guess.** `customers.name` is
NOT NULL but not non-blank, and `data_subjects_active_has_name` refuses an active subject whose
name is empty or spaces. So the migration counts those rows first and raises with the number:
_"pdpl backfill refused: N customer row(s) have a blank name. Give them a name, or delete them,
then re-run. Nothing has been changed."_ The alternatives - inventing a name, or marking a live
customer as anonymised - would put a lie in the record, and the second would make somebody
unfindable at the counter.

**Reversible in shape, not in data.** `packages/db/downs/20261220000400_pdpl_subject_rights_down.sql`
re-adds the five columns, copies them back from `data_subjects`, restores the trigram and phone
indexes, drops `subject_id`, and drops the new tables. A subject erased in the meantime comes
back as an unnamed customer row (`''`): the identifiers are gone on purpose, and restoring a
person we were asked to forget is the one thing the rollback must not do.

## Two sweeps at once, and what the sweep can touch while a pharmacist works

**Concurrent sweeps.** `run_retention_sweep` takes a transaction-scoped advisory lock
(`pg_try_advisory_xact_lock(hashtext('pharmaos.privacy.retention'))`) before it reads a rule.
Boot and a manual run can overlap on a device that is starting while somebody presses the
button; the second caller returns `skipped: true` with the reason instead of queueing, because a
sweep waiting behind another sweep has nothing to add. The lock is released when the transaction
commits or rolls back, so a crash cannot leave it held.

**Live reads.** Every statement in the sweep is a single `UPDATE` or `DELETE` with its own
predicate; PostgreSQL's MVCC means a request already reading those rows sees its own snapshot,
and a request that reads afterwards sees the purged state. Nothing is deleted that a response is
half-way through composing: the rows the sweep removes are metadata rows (`subject_access_exports`)
and the columns it blanks are contact details on restock requests.

**A pharmacist editing the same row.** The restock purge only touches rows whose `updated_at` is
also older than the period, not just `created_at`. A pharmacist who re-enters a phone number on
an old restock request this morning keeps it: the sweep is clearing abandoned contact details,
not racing the counter. An erasure does blank those rows immediately and regardless of age -
that is the person asking, not a period expiring.

## The retention clock

`privacy_service.run_retention_sweep` runs on boot (`_boot_retention_sweep`, the
same background path as the DDI sync and inventory healing) and on demand from
`POST /privacy/retention/run`. Per enforced rule it blanks or deletes rows older
than the rule's period and writes a run row with the count. A sweep that purges
nothing still writes its run rows.

It cannot purge what it has no period for. The three mandated classes have no
period, so the sweep reports them as «لا تاريخ انتهاء — سؤال قانوني مفتوح» and
does nothing to them.

## What this does not do, and why

- **It does not delete dispensing records.** That is the design, not a gap.
- **It does not scrub identifier copies inside JSONB payloads** (a parked cart's
  `cart`, audit metadata). Those are named in the spec as a follow-up because
  their shapes are owned by the till and the audit trail respectively; scrubbing
  them by string match would corrupt live carts.
- **It does not touch the rehearsal database or demo data.** The migration is
  additive; nothing in it deletes a row.
- **It does not decide the two legal questions.** They are data.

## The three questions this build had to answer

1. **Where do identifiers live?** On the subject, not on the row the invoice
   points at. Chosen because an erasure that only flags the transaction-facing
   row leaves the name readable by every existing screen and export, which is the
   defect the standards map found in December. Cost: `customers.name` and
   `customers.phone` stop existing, so search, the reporting SQL, the pilot
   import matcher and the backup spot-check now join `data_subjects`.
2. **What does "retained" mean in an erasure event?** A row count per class,
   computed at the moment of erasure from `privacy_retention_rules`, not a
   sentence. A sentence is a claim; a count against a named rule is evidence.
3. **What happens to the account row after erasure?** It stays, inactive, with
   its loyalty balance frozen and its credit limit cleared, because invoices,
   returns and prescriptions point at it and a dangling reference would be worse
   than an anonymous one. The person is gone; the account is a closed shell.
