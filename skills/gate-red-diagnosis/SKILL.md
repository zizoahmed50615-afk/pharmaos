---
name: gate-red-diagnosis
description: >-
  Use when the API gate names a red chunk and its first failing test, and the failing file looks
  right, looks wrong, or looks unrelated. Reads the chunk's own output before the test, reproduces
  the gate's exact failure on the gate's own database, narrows the fix to what the test owns, and
  proves it by seeding the failing condition and by inverting before the whole chunk is run in order.
---

# Gate red diagnosis

A red chunk is a claim about the tree that has not been localized yet. The file in the FAILED line is
a suspect, not a verdict.

## Why this exists

On 31 December 2026 one test file cost three reds in a night and no two had the same cause. A fixture
ran `DELETE FROM customers` to start from a known population, which is right alone and wrong in the
gate's shared database where other chunks' invoices reference customers; it passed locally because a
freshly reset QA database has no invoices. A formatter agreed with itself because it was checking a
standard this repository does not use. A fixture rebuilt the columns the migration drops and never
took them away, so the next suite in the same chunk asserted the migration's postcondition against the
leftovers. Reading the test answered none of the three. Reading the chunk's own output answered all
three.

## Read in this order

1. The chunk's own output: the chunk id, the files in the manifest's order, the FAILED line, the
   traceback, the setup error. Two reds on the same file can have nothing to do with each other.
2. What each file in that chunk leaves behind: rows committed, schema changed, rows counted.
3. The test's own body.
4. The world it ran in: the database, the schema, the rows, the migration state.

## Three causes, and only three

- **The test is wrong.** It asserts a sentence, a count or a presence where it meant a behaviour, or it
  depends on a population it did not seed.
- **The world is wrong.** Another chunk's rows, a schema a fixture left changed, a migration applied by
  hand, a prerequisite job that was cancelled before it ran.
- **The instrument is wrong.** The runner, the formatter, the recorder. On 31 Dec a file was "fixed"
  with `ruff format`, which disagreed with black on 153 files because ruff checks ruff's standard and
  this repository's is black, pinned in `apps/api/pyproject.toml`. When the instrument is the cause,
  `skills/instrument-audit/SKILL.md` owns the repair.

## Reproduce the gate's failure, not a cleaner one

- `API_GATE_ONLY_CHUNKS="140" bash apps/api/scripts/gate-api.sh` runs that chunk alone, in the
  manifest's order, on the gate's own cluster and database, and the aggregate refuses to say COMPLETE
  because it is not a full run. This is the command that reproduces a chunk red. Quote its collected
  and passed counts.
- `apps/api/scripts/run-one.sh tests/test_x.py` rebuilds the QA database first. That is right for a
  file that has to run alone and wrong for this job: a fresh database is exactly what hides a
  shared-database failure. If run-one passes and the chunk fails, the difference between the two
  databases is the finding, not a flake.
- `API_GATE_FAST=1 bash apps/api/scripts/gate-api.sh` selects only the chunks covering the source you
  changed, and says so. A green fast run is not a green full run.

## Narrow the fix to what the test owns

A test owns its own rows, its own columns and its own preconditions. It does not own the table.

- Seed what the assertion is about, and assert the starting counts at the top, so a wrong precondition
  reads as "the database is not in the state this chunk expects" instead of as a wrong number.
- Delete the ids you seeded, not the table. A `WHERE` that sweeps a value another suite also seeds is
  the same defect with a smaller blast radius.
- A fixture that changes a schema owes the tree the schema back, in the order the migration would leave
  it, and only where the database allows it: `SET NOT NULL` over a customer an earlier suite created
  turns a teardown into a red of its own.
- If a fixture must neutralise a row it does not own, do it inside a transaction that rolls back.

## Prove it twice

- **Seed the failing condition.** The old fixture must reproduce the gate's exact error, quoted, and
  the new one must pass, with the referenced row still present afterwards.
- **Invert.** Break the thing the test names, watch it go red for the right reason, restore it.
- **Run the whole chunk in its order** and report both counts. "19 collected, 19 passed" against "18
  passed, 1 failed, 2 errored" is a proof. "The file passes" is not.

## What a red does not tell you

- `chunk exited 1 with no FAILED line` is a setup error, not a failing test. Say which one it is, and
  fix the sentence the gate prints.
- A red that reproduces only in the chunk is about the shared database until something proves
  otherwise.
- Do not re-run a red under a cause you already know. On 31 Dec a second design run under a cancelled
  prerequisite would have spent a record to learn what the first one had already said.

## Where the check lives

`apps/api/scripts/check-test-isolation.py` is the mechanical half: it pairs an identifier that reaches
the same column from two tests where at least one commits, and it states its own blind spots, fixture
state and DDL among them. The extension ordered with it on 31 Dec flags DDL outside a transaction-scoped
fixture and unscoped `DELETE`/`UPDATE`/`COUNT` in a test body. A clean run means "no collision this
check can see", not "the suite is isolated", and the residue is what this skill is for.
