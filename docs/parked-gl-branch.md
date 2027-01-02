# feat/gl-chart-and-journals is parked, deliberately

**Status as of 2 Jan 2027: not merged, and not on the remote until this push.** Before this push the
five commits existed in one sandbox and in no clone anywhere else. That is the state this file exists
to end.

## What it is

Production code for 2.0 Pharmacy ERP Core: the chart of accounts, journals, posting maps, the trial
balance, and two migrations.

```
apps/api/src/pharmaos_api/models/gl.py                                  127 +
apps/api/src/pharmaos_api/services/gl_service.py                        471 +
apps/api/src/pharmaos_api/services/gl_postings.py                       264 +
apps/api/src/pharmaos_api/routers/finance.py                             85 +-
supabase/migrations/..._the_chart_of_accounts_and_the_journal.sql       482 +
supabase/migrations/..._the_chart_of_accounts_and_the_journal_down.sql   33 +
apps/api/tests/test_gl_chart_and_journals.py                            461 +
apps/api/tests/test_gl_posting_map.py                                   145 +
apps/api/tests/suite-manifest.json                                       16 +-
TESTING-STANDARD.md                                                      65 +
11 files, 2148 insertions, 6 deletions
```

## Why it is parked

The governing roadmap (`docs/ERP-MASTER-ROADMAP-v4-ar.md`) says no 2.0 code before Gate 1, except
design that changes no production code. This changes production code and schema, so it waits. The
parking is a decision with a reason, not neglect.

## What the next person needs to know

- **It was 90 commits behind `main` on 2 Jan 2027** (merge base `a60e2ed`, `main` at `f3a009a`).
  It has not been rebased, on purpose: a rebase now would be redone at Gate 1, against a `main`
  that has stopped moving.
- **Check migration ids before the code.** `check-migration-ids` reported "260 number(s) over 266
  migration(s); 3 carried by more than one (3 pinned, 0 new)" on the tree this branch was cut from,
  and this branch adds two more. A rebase that collides on an id is the likely first failure, and it
  is cheap to find: run the check first rather than reading the diff.
- **No PR was opened for it**, also on purpose: a PR would put 2.0 code into a queue the roadmap says
  it must not enter before Gate 1. A pushed branch does not.
- When it does land, it takes its own sweep (it touches `supabase/migrations/**`, a measured path)
  and its own six checks like any other branch.

## What it carries besides the GL

`TESTING-STANDARD.md` gains section 1's plant convention, carried from `8155259` as its own commit
(`00b8c3a`) rather than cherry-picked, so the provenance is in the commit. The document describes the
mechanism the standard wants; the mechanism itself is not built here - of 71 `check-*.mjs` in
`tools/design-rules`, 27 accept `--plant` and 44 carry only a prose recipe a person runs by hand.
