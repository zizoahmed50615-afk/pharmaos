---
name: merge-containment
description: >-
  Use before ordering a merge or closing a PR as superseded, when more than one open PR touches the
  same files. Establishes by per-file blob identity which PR is inside which, lands the superset first
  and alone, closes the rest as superseded with the carrying sha named, and re-measures after every
  push because the verdict has a timestamp.
---

# Merge containment

A queue of open PRs that share files has an order that is a measurement, not a preference.

## Why this exists

On 31 December 2026 three open PRs carried the same ratchet change: #38 with two files, #39 with ten,
#40 with fifty-six. Landing them in the order they were opened costs a conflict cycle: each one after
the first either conflicts on the shared files or, worse, merges clean and takes the other's extra work
back out. The verifier diffed the three rather than inferring from titles or sizes, the order was
decided on that diff (#40 alone first, then #38 and #39 closed as superseded with its sha named), and
no conflict cycle happened.

## The measurement

Per file, byte for byte, against a base you state. Not the title, not the commit count, not the diff
size, not "it looks smaller".

```
base=583a6fe                      # the common ancestor, named in the message
for p in $(git diff --name-only "$base" <refA>); do
  a=$(git rev-parse <refA>:"$p")
  b=$(git rev-parse <refB>:"$p" 2>/dev/null || echo MISSING)
  [ "$a" = "$b" ] || echo "DIFFERS $p"
done
```

No output means A is inside B: every path A changes, B carries byte for byte. B may carry more; that is
what inside means. Run it in both directions before you say which is the superset.

Measured on those three refs, base 583a6fe: #38 inside #39 (its 2 files identical, #39 carries 8 more),
#38 inside #40, and #39 not byte-identical to #40 on three paths.

## The verdict has a timestamp

Re-measure against the head that will actually merge, immediately before you order it, and again after
any push to either branch. The same three PRs at 21:25, after four more commits on #40:
`apps/api/tests/suite-manifest.json`, `apps/api/tests/test_pdpl_subject_backfill.py` and
`apps/web/harness/check-bidi.mjs` now differ, because #40 fixed the chunk-140 fixture in a file that was
identical at 19:11. Containment still holds and the sentence changes with it: carried and amended, not
identical. A merge message that says identical from a two-hour-old measurement is a claim the tree no
longer supports.

## What a merge actually costs, measured

Three facts decide the cost of landing a lane, and they are not the ones a queue's prose implies. All
three were measured on 31 December 2026, on this repository, through the API and the workflow files.

**1. Not every head needs its own gate sweep.** The required check "API gate verdict (a completed
certificate names this commit)" is answered by `tools/design-rules/check-api-gate-fresh.mjs` through
`apps/api/scripts/gate_last_green.py`, and that reader carries a certified ancestor's certificate when
the head's measured tree is byte-identical to it. The measured tree is four paths
(`gate_last_green.py`, the `MEASURED_PATHS` tuple):

    supabase/migrations/   apps/api/   Dockerfile.gate   .github/workflows/gate-image.yml

`gate-image.yml`'s own `pull_request.paths` is the same four, so a head that touches none of them gets
no run at all and still passes. On 31 Dec, #3 (14 files: `apps/web/**`, `docs/**`, `packages/ui/**`,
`tools/design-rules/**`) and #10 (3 files: `packages/ui/**`) were green on that check with **no
certificate of their own anywhere on `api-gate-record`**. A plan that assumes every lane buys a sweep
overprices the queue by an order of magnitude; a plan that assumes none do underprices it.

**2. Sweeps are serialised: one at a time, whoever asks.** The gate's concurrency is `group: api-gate`,
`cancel-in-progress: false` (`gate-image.yml`). This paragraph said the opposite until 2 Jan 2027, when
the group was `gate-image-${{ github.sha }}` and two lanes really did sweep at once. That grouping fixed a
cancellation problem and enforced nothing: the rule is one sweep at a time, and a per-sha group says
nothing about it. Measured that day - two sweeps ran at once, `gate-claims/f10c8ffa...claim.txt` (run
53294051029) and `gate-claims/c49e8dca...claim.txt` (run 53294342643) both live on `api-gate-record`,
because a claim is written per sha and a new head claims for itself while the previous head's sweep is
still in flight.

So a lane's sweep QUEUES behind any sweep already running. What still cannot happen is a sweep being
killed mid-flight; what can is a *pending* run being replaced by a newer one entering the group.

**3. But every lane still pays a branch update, because the required checks are strict.** Main's
protection has `required_status_checks.strict = true` and `enforce_admins = true`. A head whose checks
ran before the base moved cannot merge, and GitHub says so in its own words: `6 of 6 required status
checks are expected.` Measured on #10: all six contexts `success` on `5cdd0b1a`, checks completed
`02:08:45Z`-`02:23:32Z`, base `dec17054`, main since moved twice, merge refused. The fix is a merge of
`origin/main` into the lane's branch - a merge commit, never a rebase - and then the five non-gate
checks re-run on the new head: about fifteen minutes on #10's own timings.

So the cost of a lane is: **15 minutes of CI, plus a 35-49 minute sweep only if it touches one of the
four measured paths - and those sweeps now queue.** Two lanes that do not touch them cost half an hour
between them, not two sweeps; two lanes that do touch them cost the sum, in series, because the second
sweep waits for the first. And no lane is free, which is the correction worth writing down before someone
plans a night around it.

**A green is about a commit, and a commit is not the base.** That is the sentence to carry, not "check
your head". A head that was green yesterday is green about yesterday's base; the moment main moves, the
strict requirement makes that green unusable, and GitHub says it in six words - `6 of 6 required status
checks are expected` - while every one of the six still reads `success` on the head. The green was never
wrong. It is just about a tree that is no longer the one being merged.

Which fixes the shape of a wave, not only its arithmetic:

- **Develop concurrently.** File-disjoint lanes can be written at the same time; nothing about a
  certificate constrains writing.
- **Land serially, cheapest-first.** Each merge moves main, so every other lane must re-update and
  re-run before it can land. Order the wave by what each landing costs: the 15-minute lanes first, then
  the lanes that also need a sweep, then the docs lane, because it describes what the others changed.
- **Never plan "three lanes in parallel and they all land".** What parallelism buys is development time.
  Landing is a queue of one, and each landing costs the others a re-run.

## The order

1. **Superset first, alone**, on the checks its paths need: six contexts for a docs-only head, nine for
   one that touches `apps/api`, and a fresh sweep if it does.
2. **Each subset closed as superseded, unmerged**, naming the superset's merge sha and listing the paths
   that were identical when you measured. Closing with a pointer is reversible. Merging a subset after
   its superset is not.
3. **A path that differs gets read**, not waved through: `git diff <subset> <superset> -- <paths>`. The
   hours of commits on the superset are where a subset's change is silently dropped.
4. **After the superset lands**, check that nothing behind it still carries a file it no longer matches:
   `git diff <merge-sha>..<next-ref> --name-only`, compared with the file list you measured.

## What this is not

- Not a review of the content. Containment says one branch carries another's bytes, not that either is
  correct.
- Not a reason to skip a check. A superseded PR's own red can still be a true finding about the tree: on
  31 Dec #32's first red fired on a failed aggregate rather than a supersession, so the supersession
  half of its claim stayed unproven and was reported as unproven.
- Not for one PR. One open PR has nothing to be contained in.

## Where the check lives

The block above is the check: run it and quote its output in the merge message and the close comment,
with the base sha and the time. Its durable home is a row in the pre-land bucket
(`tools/preflight/pre-land.sh`), because that is where a merge order is decided and a lane cannot skip
it there. Until that row exists, the block is the check.
