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
