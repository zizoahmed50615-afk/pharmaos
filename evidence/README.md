# evidence/

Pictures and measurements taken from the product, kept because a claim about what a screen looked like
on a given day cannot be reconstructed later.

## What may land here

1. **A capture of something that ran.** A frame from the served-route rig, a receipt file a printer
   actually received, a JSON measurement written by the harness. The test is: could somebody re-take it
   and compare? If not, it is an assertion, and assertions belong in a test.
2. **The measurement beside the picture.** A frame without the `documentHeight`, control count, clipped
   count and the sha it was shot at is a picture, not evidence. Every capture here carries its `.json`
   sibling for that reason.
3. **Named for what it is.** `<route>-<sha8>-<surface>-<theme>.png`, or a directory that names the round
   it belongs to (`vm-round-2026-10-29`, `roles`, `served-route`). A file called `screenshot-2.png`
   is not evidence of anything.
4. **Small.** If it is over a few hundred KB, it is a recording or a dump and belongs with the run that
   produced it, linked from here, not committed. This directory is 1.1 MB across 87 files today, which is
   the size it should stay.

## What may not

- A frame with no sha, no date and no measurement - it cannot be checked, so it can only be believed.
- A screenshot of a page that a gate already renders. The gate is the evidence; a copy of its output is
  a second, staler source.
- Anything containing a credential, a licence key or a real customer's data. Captures come from the
  seeded QA database for exactly this reason.
- Output that a command can regenerate in a minute. Evidence is for what cannot be re-taken.

## Where the rule is enforced

Nowhere yet, and that is stated rather than implied: nothing checks this directory. A person adding a
file reads this page or does not. If that stops being good enough, the check belongs in
`tools/design-rules/` beside the other source scanners, and it should fail on a capture with no `.json`
sibling and no sha in its name.
