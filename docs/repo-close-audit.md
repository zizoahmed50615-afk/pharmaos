# Closing a repository without losing what only it holds

How the old PharmaOS repository (mi9092921-alt/pharmaos) gets closed, and what has to be measured
before anyone says it is safe to close.

## Method

**A check is only as good as the population it measures, and an object store that has already
absorbed the source answers "present" to everything. Every "everything is across" claim names the
clone it was measured in, and that clone is one that never saw the source.**

Everything below follows from that sentence. It is written first because the first version of this
audit was wrong in exactly that way: launch-audit and feat/design were fetched into the working
clone, and then their blobs were checked for presence *in that same clone* — which had just absorbed
them. It reported 0 missing of 862 and 0 missing of 958. Measured against a fresh `git clone --bare`
that had never seen the old repository, the same check reported 269 missing of 862 and 403 of 958.

## What a repository holds, and the verdict for each

| item | how it is checked | verdict |
| --- | --- | --- |
| tags | pushed, then each resolved by name in the shipping repository and its tag-object sha compared | five across: v1.1.0, v1.1.0-rc3/4/5/6 |
| branches | every blob in the branch's head tree checked against a clone that never saw the old repository | feat/design 403 of 958 unique; launch-audit 269 of 862 unique — neither is disposable |
| paths | branch tree against the union of the shipping repository's branch trees | feat/design: 33 paths on no shipping branch |
| history | not measured | preserved by archiving rather than deleting |
| issues, pull requests, wiki, releases, LFS | not measured | open |
| workflows, secret names, runner labels | not measured | open |

## Ordering

1. Fetch what is wanted and **prove it by sha** in the shipping repository.
2. Make both repositories private.
3. Archive the old one.

Archiving preserves every commit and message and makes the repository read-only; deleting loses them.
That is why the history does not have to be settled first — but "archive" preserves, it does not bring
anything across, so a branch with unique work has to be fetched before the close, not after.
