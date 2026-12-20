# The target-size baseline: the row key, and what a missing row does

Specification, 2026-12-20. Written after reading `apps/web/harness/target-size.baseline.json` and
`apps/web/harness/check-target-size.mjs` on main `f28c1f4e`. **No code is changed by this document.**

**The gate currently catches a swap between two pages and misses a swap within one page.**

## What the row key must become, and why

The baseline stores `per_page` keyed by the page name alone. Every width and every pointer mode is summed into
that one number, so the file cannot answer the question it exists to answer: a control a thumb cannot hit at 390
on a cheap touchscreen. A page whose 390 coarse arm gains four offenders while its 1440 fine arm loses four
compares equal, and the run is green. The headline `under_floor` is worse: one integer over all 248 rows, so a
regression on one page can be cancelled by a fix on another before `per_page` is even consulted. The row key must
become `page@width@pointer` - `pos@390@coarse` - and each row must carry the five populations the run already
counts, separately:

    "pos@390@coarse": { "presses": 0, "labels": 3, "clipped": 0, "reachable": 2, "hidden": 1 }

Five populations, not one, because they already have five different meanings and tonight produced three separate
defects from adding them together. A row is a fact about one screen at one width with one input method; anything
wider is an average of things a person experiences one at a time.

## What happens to the existing 248 rows

**Regenerated, not migrated, in the same commit that changes the key.** The current file records per-page sums
across four widths and two pointers. That information cannot be decomposed: the widths and pointers were never
recorded per row, so a migration would have to invent a distribution - a number nobody measured, in a file whose
whole purpose is to be measured.

- The regenerating run: `node harness/check-target-size.mjs --widths 390,768,1024,1440 --pointers default,coarse
  --write-baseline`, one process, on the commit that lands the new key, over the same population the current file
  names: **31 pages x 4 widths x 2 pointer modes = 248 rows**. If the page population has changed by then, the new
  file says so and names what left and why (see the exclusion list below).
- The old file is replaced in that same commit, not kept alongside: two baseline files with two key shapes is the
  two-implementations-of-one-fact defect, and a reader would have to know which one a given run compared against.
- The commit message carries the sha, the population and the row count, because the number means nothing without
  the tree it was measured on. This is the rule the file already states for itself and it survives the change.

## What a missing row does

Today `unmeasured` is counted, printed, and then forgotten: `measured_rows` is recorded in the baseline (248) and
never compared, so a sweep in which thirty rows stop rendering still passes on a zero. A count that is recorded
and not checked is worse than one that is not recorded, because it looks like the question was asked.

Two cases, two behaviours:

- **A row that was measured and is now not rendering FAILS the run**, naming the row:
  `FAIL: pos@390@coarse was measured in the baseline and rendered nothing in this run. A row that stops
  rendering is not a row that passes.`
- **A row that left the population on purpose is an entry in the baseline, not an absence.** The file gains
  `excluded: [{ row: "receipt@390@coarse", reason: "print-only: the receipt is display:none on a display; render.mjs
  measures it under print emulation" }]`. The gate compares the two lists: a baseline row missing from the run and
  absent from `excluded` fails; a row in `excluded` that the run does measure warns, because the file is then
  describing a population that no longer exists.

This is the case that made `receipt` visible: it stopped being swept at `685d3f82` (31 pages, not 33) and the only
trace was that two rows vanished. Under this rule the change appears in the diff as two `excluded` entries with a
reason, which is exactly the change a reviewer should have to read.

New rows - a page that gains a width, a pointer mode added to the sweep - are a warning with their count, not a
failure: the run is measuring more than the baseline knows, and the fix is a new baseline in the same commit as
the change that widened the population.

## The failure messages, in the words a red build needs

    FAIL: pos@390@coarse went UP: baseline 0, measured 4.
      The total did not move because another arm went down. The ratchet is per row, not per page.

    FAIL: 3 row(s) in the baseline were not measured in this run and are not listed as excluded:
      pos@390@coarse, catalog@1024@default, reports@768@coarse
      A row that stops rendering is not a row that passes. Fix the page, or add the row to `excluded` with a
      reason and the commit that removed it.

    WARN: 2 row(s) were measured that the baseline does not have: ...
      The run covers more than the baseline knows. Re-measure the baseline in the same commit as the change.

Each names the rows. A count without the list is a claim; the list is the record.

## What this does not change

The floors (36 for a non-coarse pointer, 44 for coarse), the five populations and their meanings, the print-only
exclusion, the plant, and the rule that a baseline may only go down. This document changes the key a number is
stored under, and what happens when a number is missing - nothing about how a number is measured.
