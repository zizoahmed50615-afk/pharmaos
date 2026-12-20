# The API gate record

## pos-r1-3174093a, certified 2026-12-19

Tag: `pos-r1-3174093a`, annotated object `2973b7805a87e1e117c72778de459c9c6d7ed571`.
Commit: `dd4ffa6242c6cbbe5a2fff23e7efcda848a106ca` ("docs: a script that proves a component works is not a script that runs the product").
Subtrees the run measured: `apps/api` = `45b65e9a00947d30312448bc615379b1c7ec6351`, `packages/shared` = `f6a84e0409f5b438f8a9628500814ea9c8e2689a`.

Command: `PYTHON=/tmp/env312/bin/python PGBIN=/tmp/pgb17/bin bash apps/api/scripts/gate-api.sh`
Database: the gate's own scratch cluster on port 55444, migrated from this tree.

### The five numbers, verbatim from the run

```
api gate: 157 green, 1 red, 0 retryable, 158 of 158 chunks with a result, 1 chunk(s) needed more than one attempt, 159 attempts total: chunk(s) 68 - a retry is a repair, not a proof
api gate: chunk 68 re-run against the record this run wrote: green
api gate: COMPLETE - 158 of 158 chunks pass
```

- green at the end: 158 of 158
- red at the end: 0
- could not run: 0
- chunks with a result: 158 of 158
- needed more than one attempt: 1, chunk 68 only; 159 attempts in total

### Why chunk 68 is red on a first run, and why that is not a defect

`tests/test_gate_last_green.py::test_the_gate_has_a_full_green_run_on_this_commit` asserts that the commit under test is named in `apps/api/scripts/gate-api-last-green.txt`. On the first run after a new tip that file still names the previous commit, so the test fails:

```
E   AssertionError: this commit has never had a full green pass: the last one was bdb1fd32e72c at 2026-12-18T22:13:20+02:00. HEAD is dd4ffa6242c6.
```

A single-attempt failure on chunk 68 is therefore expected on any first run after a new tip. It is not a product defect and it is not a gate defect. The gate writes the new commit into the record after the sweep, then re-runs that one test against the file it has just written, and it goes green. Do not "fix" it, and do not pre-seed the record file to make it pass: a record written before the run that certifies it is a record of nothing.

### The record lands one commit after the tag, and that is not an off-by-one

The tag stays at `dd4ffa62`, because that is the commit the run certified. The record file cannot retroactively join the commit it names, so it arrives in a follow-up commit on the branch, and the first line inside it names `dd4ffa62`. A reader who finds the record's commit one step ahead of the commit it names is looking at the intended shape, not a mistake. Do not "fix" it by moving the tag or by rewriting the sha.

The reason the file has to be committed at all: a record that exists in one worktree on one machine is not a record. If that box dies, the only proof that `dd4ffa62` ever had a full green pass dies with it, and the next run looks at a tag nobody can vouch for. The artefact existing is not the same as the artefact being carried.

### The record is written by the run it certifies

`apps/api/scripts/gate-api-last-green.txt` now begins:

```
dd4ffa6242c6cbbe5a2fff23e7efcda848a106ca
# Recorded by the run that certified this commit, at 2026-12-19T01:18:36Z.
# Every other chunk was green in that run, and this record test was re-run against this file immediately after it was written - so the record is written BY the run it certifies, not before it.
```

A record that a later run has to correct is a record nobody can trust, which is why the re-run exists rather than a manual edit.

### Attempts matter as much as outcomes

On the pre-pass at `652c29a5` three chunks needed more than one attempt (55, 68, 147). On this tag only chunk 68 did, and it did so by design. That difference is the evidence that the suite is not chronically flaky: the flakiness was two missing model columns and an unordered timestamp tiebreak, both fixed before this tag.

## Also measured on this tag, outside the 158 chunks

- `node tools/design-rules/check-models-match-migrations.mjs` exit 0: 78 modelled tables, 1242 columns mapped, 6 generated and 149 trigger-maintained columns exempt by kind, every other column agrees with the migrations. Its plant fires in both directions (a column missing from the model, a column created by no migration).
- `node apps/web/scripts/check-i18n.mjs` exit 0: 2843 keys in both dictionaries, tokens aligned, 2025 static and 134 template-built keys resolve, 41 server-supplied key sources declared, 27 alert rules carry text both ways.
- The running product, which no chunk covers: `PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 python scripts/dev_server.py --port 8123` against a database migrated from this tree, then `GET /api/v1/license/status` returned HTTP 200 with `{"status":"key_lost","needs_activation":true,...}`, not `license_evaluation_failed`. A gate suite that never starts the product will always pass a product that cannot start; this check exists because `pos-r1-36679f08` passed every gate line asked of it and could not activate a licence.
- Migrations from zero on this tag: `applied 151, skipped 0, on disk 151`, 112 tables, second run `applied 0, skipped 151`.

## Open, known, and not closed by this record

A fresh database on a Linux box with no keyring returns `tamper` with `rollback_detected:chain:8` on activation, because the licence clock HMAC key is regenerated per process. A key that cannot be resolved is not a tamper verdict.

The gate cannot catch that defect. It can only check that the licence status is not `license_evaluation_failed`, which is to say it can catch the product failing to name a state, not the product naming the wrong one. A green gate therefore does not mean the licence works; on this tag it means the product started, served, and said `key_lost` with `needs_activation: true`. Read the running-process check above as the licence evidence, and this section as what is still wrong with it. The fix (keyring, then a durable key file in the data dir created once and never regenerated, then refuse with the named state `clock_key_unavailable`) lands on top of this tag, and the gate must be re-run on the new tip with the licence chunk proving it rather than inheriting this green.
