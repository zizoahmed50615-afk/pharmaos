# A branch that had only ever been reached by an abstention

**Date:** 2026-12-24
**Files:** `apps/web/scripts/check-register.mjs`

## What changed, and what was missing from the proof

The register stopped at the first red step. On 24 Dec 2026 that was step 36 of `check:all`'s 63, so 27 steps
had never been asked anything on any run, and a reader got one verdict instead of the state of the tree. The
fix records the red step and carries on, prints its own denominator on every run, and closes with the whole
red list:

The closing pair has this shape - the numbers below are placeholders for the form, not a measurement, and the
only output this document reports is the planted run further down:

```
REGISTER  <declared> declared, <ran> ran, <green> green, <failed> failed, <not measured> not measured, <excluded> excluded as aggregates
FAIL  <failed> step(s) red on <sha>: <step> (exit <code>), ...
```

The first version of that change was proven only by the not-measured path: every gate that fails on a Linux
checkout fails as `exit 2` or `exit 78`, which the register already separated, so the carry-on-past-a-red
branch - the entire point of the change - had never executed. A branch that has only ever been reached by an
abstention has not been reached. It got a plant.

## The plant

A step was inserted into `check:all` immediately before `check:state-copy-literals` (step 57), so that steps
would still follow it:

```
check:zz-plant = node -e "console.error('FAIL  planted red: 3 undeclared call site(s), baseline allows 0. 3 new'); process.exit(1)"
```

`node scripts/check-register.mjs --from check:zz-plant --progress /tmp/prog-plant.json`, exit **1**:

```
FAIL  planted red: 3 undeclared call site(s), baseline allows 0. 3 new

FAILED  "check:zz-plant" exited 1 after 114ms - carrying on: the register runs to the end and reports every
        red at once, because a register that stops at the first one never measures the other 7
state copy: 27 state file(s), 1612 literal(s) of 8+ characters: ...
PASS  no new state pins a sentence the product owns (131 whole, 65 fragment(s), 8 composed, 49 regex(es) recorded, none added)
...
NOT MEASURED  "check:cash-movements" exited 78 after 144ms - NOT RUN: the bundle was built from different source than this tree.

REGISTER  64 declared, 8 ran, 5 green, 1 failed, 2 not measured, 0 excluded as aggregates

FAIL  1 step(s) red on da90502d: check:zz-plant (exit 1)
      every step ran, so this is the whole list rather than the first one.
```

Three things, in the order they were asked for: the red step named with its verdict (`FAILED "check:zz-plant"
exited 1 ... carrying on`), the seven steps after it still running (state-copy-literals through
cash-movements, each with its own verdict), and the closing `FAIL 1 step(s) red on da90502d: check:zz-plant
(exit 1)`. `64 declared` is 63 + the planted step; the plant was removed afterwards and `package.json`
restored, and the tree was clean.

## Why the aggregate count reads 0 here and 2 in a full run

This run started at step 57, so the two aggregate steps - `check:register` at 24 and `check:all` at 63 - were
behind the start line and never reached. In a run from step 1 they print `SKIP  check:register - it is the
register itself, not a gate` and count as `2 excluded as aggregates`; `declared` still counts them, because
a step the register declines to run is still a step of the register. A partial run reporting `0 excluded`
means nothing about them, which is why the denominator names them separately rather than folding them into
`ran`.
