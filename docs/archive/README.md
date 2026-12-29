# Archive

Work log, not documentation. Everything here was written for one moment - a landing, a release, a
status report - and was still sitting in the repository root as though it described how the product
works today. It is kept because the record is worth having, and moved because a reader opening the
root should find the documents that are true now.

Moved here on 2026-12-27, with the reason each one is a log rather than a guide:

| file | why it is a log |
| --- | --- |
| `LANDING.md` | the plan and record of one landing, in the past tense, superseded by the register and by git history |
| `LANDING-copy-literals.md` | the same landing, one class of defect at a time; its subject is now a gate (`check:copy-register`) |
| `RELEASE_REPORT.md` | a report on one release; the release it describes is not the release that ships |
| `STATUS.md` | a status snapshot with a date on it, which is what git log is for |
| `pharmaos.md` | the original product note from the import, kept for provenance; the living documents are `README.md`, `CONTRACT.md` and `docs/design-contract.md` |
| `backup-restore-guide-ar.md` | the stale half of a pair - see below |

`CLAUDE.md` did NOT move: it is read from the repository root by the tool that consumes it, and a
moved copy would be a file that looks present and is never read.

## The two backup documents, and which one is stale

`docs/backup-restore-ar.md` is the live one. `docs/archive/backup-restore-guide-ar.md` is the stale one.
The evidence is the code, not the titles:

- The live document covers `backup restore-drill`, `backup create --no-cloud`, and the 36-hour backup-age
  warning (`backup_max_age_hours = 36.0` in `apps/api/src/pharmaos_api/config.py`). The guide covers none
  of the three - all three exist in `apps/api/src/pharmaos_api/cli.py` and `config.py` today.
- The guide says the backup is "uploaded automatically at setup". The code uploads only when
  `SUPABASE_URL`, an anon key and a bucket are all set (`cli.py`, the cloud arm of `backup create`), so on
  a device with no cloud configured nothing is uploaded - which is what the live document says.
- History agrees: `backup-restore-ar.md` was last edited on 2026-12-21 (`f9cf8d3f`), the guide has not
  changed since the initial import on 2026-12-20.

Nothing was deleted. If the guide's plainer register is worth keeping for non-technical readers, it is
worth rewriting against the current CLI - and that rewrite should replace the archived copy rather than
sit beside it, because two backup guides is how the wrong one gets read.

## Prose references still name the old paths

Several documents mention these files by their old root paths (`RELEASE_REPORT.md` in the wave-0
documents and the launch rehearsal, `pharmaos.md` in the phase-3 and phase-4 plans, `STATUS.md` in
`docs/repo-sync-ledger.md`). Those mentions were left as written: they are a record of what a reader was
pointed at when the sentence was written, and rewriting them would make old notes claim a path that did
not exist then. This table is the map for anyone following one of them.
