# Numerals in RTL: two numbers need one direction

Written 2026-12-18, from a counter that read as its own opposite.

## The incident

A backup-key field on the desktop recovery page showed `0 / 64` as `64 / 0`. The state that says "you
have typed nothing" looked like the state that says "you are done". A pager printed `26 / 25–1` for
"rows 1 to 25 of 26". A ledger figure of -1 rendered as `1-`.

All three are the Unicode bidi algorithm doing exactly what it is told. A run of digits and neutrals
takes its order from the paragraph, and in an Arabic paragraph the neutrals at the edges of a run land
on the other side. The rules, the at-risk set and the reading-order test are in `bidi.md` beside this
file. This file adds the one part a machine can check.

## The mechanism the check encodes

**The spaces are what break it.** `0/64` is one number run and renders correctly. `0 / 64`, with a space
on each side, ends the run: the two numbers resolve separately and swap. The same page carries `02:00`
with no spaces, and it is safe for exactly that reason.

So the assertion is not "a slash-separated pair". That would flag `0/64`, which is fine, and a guard that
fails on correct code is a guard people switch off. The assertion is: **two numbers separated by
whitespace and punctuation, inside right-to-left text, without isolation.**

## The rule

Wrap the run, never the pair, and never a value plus its unit:

- React: `<Ltr>{typed} / {maxLength}</Ltr>` (the primitive in `ltr.tsx`, which sets `dir="ltr"` and
  `unicode-bidi: isolate`).
- Static pages: `<bdi dir="ltr">0 / 64</bdi>`.
- Anywhere: the LRI/PDI control characters, `U+2066` and `U+2069`, or the `\u2066` and `\u2069`
  escapes that a source file has to write instead of the invisible characters.

`dir="ltr"` alone fixes the run's own order but still lets the Arabic around it reorder; the isolation is
what gives it its own bidi context. That pair is why `Ltr` is a primitive and not a class name.

## What counts

- **spaced pair**: two numeric parts separated by a space and `/`, `–` or `—`. `{typed} / {maxLength}`,
  `${pending} / ${failed}`, `clean.length + ' / 64'`, and the same as literal digits in a static page.
- **range**: two numbers joined by an en or em dash, with or without spaces: `{first}–{last}`. A dash
  range needs two numbers, so `label — value` joined by a dash is prose and is not reported.
- **signed**: a sign built at the call site in front of a number: `-{n}`, `{-n}`, `{d > 0 ? '+' : ''}`,
  `'-' + n`. `formatDeduction` exists for the money case and still needs the run isolated.

## What does not count, and why each one was decided

- **No space.** `0/64`, `02:00`, `2026-12-16`: one number run. This is the distinction the check turns
  on, and it has a case in both directions in `--self-test`.
- **Isolation.** `<Ltr>`, `<bdi dir="ltr">`, `dir="ltr"`, the LRI/PDI characters, and those characters
  written as the `\u2066` / `\u2069` escapes. The answer, not the defect.
- **A key or an id.** `key={...}`, `id=`, `className=`, `data-*`, `href`: a string a person does not read.
- **Words.** `palette-option-${kind}-${id}` is a pair of words. At least one side has to look numeric by
  name, by a digit, by a formatter call or by `Math.`.
- **The formatter module.** `formatMoneyHalfEven` builds its own minus sign, and that is the one place a
  sign belongs: the run it produces is what a screen wraps.

## The guard

```
node tools/design-rules/check-bidi-isolation.mjs                # the rule: fails on any hit
node tools/design-rules/check-bidi-isolation.mjs --inventory    # the survey, grouped by area
node tools/design-rules/check-bidi-isolation.mjs --self-test    # prove the detector, both directions
npm run check:bidi-isolation                                            # what the release gate runs
```

`npm run check:bidi-isolation` is the ratcheted form, `--ratchet tools/design-rules/numeric-isolation.ratchet.json`,
and it is in the runner (`apps/web/scripts/gate.mjs`). It fails on an addition, not on a total. The
ratchet may only fall.

## The test case that makes it assertable

A counter at `0 / N` where N > 0. That is the state that reads as its own opposite. A frame or a test
taken at 64/64 proves nothing, because when the two numbers are equal a swap is invisible. The self-test
carries the zero-of-something case, and so should any capture added for this rule.

## The inventory, on the day it was written

12 unisolated runs in 6 files, none of them fixed:

- **4 spaced pairs**: `system-health` (the ETA and EDA queue pairs, `pending / failed`).
- **3 ranges**: `stocktake` (2: `{page * PAGE + 1}–{Math.min(...)} / {total}`, the pager), and the
  English dictionary's `Showing {from}–{to} of {total}`.
- **5 signed**: `cashier` (2), `pos` (2: `−{formatMoney(...)}`), `catalog-import-modal` (1).

The full list, with the exact line and literal, is `--inventory`.

The recovery page, where the counter was found, is no longer on the list. It was fixed on the colour
branch while this check was being written (`edd89cb`): the pair moved into a `<bdi dir="ltr">` and the
live count is written into that element. The fix taught the check one thing it did not know: a script
that writes into an element carrying its own direction writes an isolated run, so
`$('keyCount').textContent = clean.length + ' / 64'` is allowed by reading the element, not by naming
the file. The self-test carries that case in both directions, because the first run of this check
reported the fixed page as a violation.

## Where it stands

Fixed the same night: the health page's four pairs, the cashier's signed discrepancy, both stocktake
pagers, and the English range message. The ratchet stands at 3: two signed amounts in pos and one in
catalog-import-modal, both waiting on the design lane.

## What this check cannot see

A number whose sign arrives inside a formatted string from the API, and a pair whose separator is a word
(`1 to 25`). It also cannot see the case where the run is isolated but the _pair_ was wrapped, which
forces the currency's own halves to reverse: `bidi.md` records that mistake, and it is caught by reading
a print capture, not by a regex.
