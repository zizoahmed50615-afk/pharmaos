# Text guards

Five gates that catch text in the wrong script, in the wrong encoding, or in the
wrong numerals - the class of defect that renders as a value and compares as
something else.

They exist because of one defect, 2026-12-21: a seeded branch name reached the
database as a run of u-hex groups where «صيدلية الرف» belonged. A shell ate the
backslashes, the value looked plausible, and it survived a full 34-route
screenshot run with every exit code zero. Nothing in the tree could see it: the
i18n gate compares keys and tokens, the numeral gate compares numeral systems,
the escape gate reads template literals, and a seeded Arabic column is none of
those subjects.

| Gate                             | Question it answers                                                                                                                                                                                              |
| -------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| G2 `g2-escaped-text.mjs`         | Is there a value that arrived as an escape or as mojibake - a run of u-hex groups with the backslashes gone, a `\uXXXX` in a format that stores it literally, a double escape, or a Latin-1 misreading of UTF-8? |
| G1 `g1-wrong-script.mjs`         | Is a field that is Arabic-facing holding no Arabic, or an English-facing field holding Arabic? Derived from structure: an `ar` dictionary entry, a `*_ar` seed column, a CSV column named `*_en`.                |
| G3 `g3-dictionary-direction.mjs` | Is a translation missing or duplicated - an `ar` entry identical to its `en` entry, an `ar` entry with no Arabic, an `en` entry with Arabic?                                                                     |
| G4 `g4-mixed-word.mjs`           | Does one word hold both scripts, or does a Latin word contain a Cyrillic or Greek lookalike?                                                                                                                     |
| G5 `g5-numerals.mjs`             | Does one seeded or imported value mix Arabic-Indic and Western digits?                                                                                                                                           |

## Running them

```bash
node tools/design-rules/check-text-guards.mjs            # all five, after the self-test
node tools/design-rules/check-text-guards.mjs --no-selftest
node scripts/guards/g1-wrong-script.mjs apps/web          # one gate, one subtree
node scripts/guards/selftest.mjs                          # prove all five both ways
```

Every gate takes paths (default: `--root`, which defaults to the current
directory), `--dict PATH`, `--seed PATH`, `--allowlist PATH`, `--ratchet PATH`,
`--strict`, `--json` and `--quiet`. Each one prints its population on the pass
line - files scanned, keys checked, seed rows, values checked - so a gate that
scanned nothing cannot print PASS. A gate pointed at an empty tree fails with
`scanned nothing`.

`--strict` promotes the advisory findings to failures: Arabic copy that also
carries Latin (a brand, a unit, a code), and a value that uses the non-rule
numeral system at all.

## Allowlist and ratchet

They are not the same thing and they live in separate files.

**`allowlist.json` - values that are correct.** A brand (`PharmaOS`), a keyboard
key label (`(F4)`), a scanner mask (`RX-00000000-0000`), a licence code
(`CC BY 4.0`), an attribution notice a licensor requires verbatim in English.
Each entry names its file, what it matches, and why it is right, in one line. A
gate refuses the whole run when an entry has no reason, and prints how many
findings it skipped.

**`ratchet.json` - real defects, written down.** A pin names one finding; the
gate is green while the findings are exactly the pinned ones, red when a new one
appears, and red when a pin matches nothing any more (the defect is fixed and
the pin would hide the next one). This is the tree's own idiom
(`tools/design-rules/*.ratchet.json`) and the reason the gate can land green
without pretending the tree is clean. The pins on this tree are:

- the `en` dictionary holds Arabic for `common.not_selected` and
  `common.loading_short` - a missing translation, so the English UI prints Arabic;
- four rows of `catalog/import/egyptian-catalogue-seed.csv` carry the Arabic name
  in `commercial_name_en` - a data gap in the supplier workbook.

## The self-test is part of the gate

`selftest.mjs` plants one violation per gate in a copy of `fixtures/clean/` and
requires the exit code **and** the file:line **and** the offending value; then it
requires the same gate to pass the clean tree. It also proves five "scanned
nothing" arms, that an allowlist entry with no reason is refused, that a reasoned
entry skips exactly one finding, that a ratchet pin holds a known defect green,
that a stale pin is red, and four arms that must **not** fire (Arabic copy with a
Latin brand, a single numeral-system drift, legitimate unicode escapes in
TypeScript, an Arabic prefix glued to a Latin term).

29 checks, about a second. The runner runs it first unless `--no-selftest` is
given, because a gate that has never been red is the defect this programme has
found repeatedly.

## What these gates cannot do

- They read text, not pixels: they cannot prove an Arabic value is the _right_
  Arabic, only that it is Arabic.
- They cannot see a value that arrives from the API at runtime.
- "Arabic-facing" and "English-facing" come from the structure - an `ar`
  dictionary entry, a `*_ar` column. A field named `name` that holds Arabic in an
  English column is outside every derivation they have.
- G4 skips `*.csv` and `*.json` data files on purpose: a supplier's drug name may
  legitimately glue a Latin unit onto an Arabic brand token.
- G5 does not re-implement the numeral rule for dictionaries and screens.
  `check:numeral-system` owns those arms, with a ratchet and its own self-test.
  Two gates on one rule produce two reds for one defect.

## Wiring

`apps/web/package.json`:

```json
"check:text-guards": "node ../../tools/design-rules/check-text-guards.mjs",
```

`check:all`, immediately after `check:i18n` (it reads the same dictionaries and
the seeds, so a failure is attributable to the same edit, and it fails fast
before typecheck, build and the test suite):

```bash
npm run check:i18n && npm run check:text-guards && npm run check:dynamic-keys
```

`apps/web/scripts/gate.mjs`: `'check:text-guards'` in `GATES`, and
`'check:text-guards': /text guards: (\d+)\/\d+ gates passed/` in `POPULATION`.
`tools/design-rules/plant-audit.json` carries the proof, and
`node scripts/register-header.mjs --write` regenerated the register header.
