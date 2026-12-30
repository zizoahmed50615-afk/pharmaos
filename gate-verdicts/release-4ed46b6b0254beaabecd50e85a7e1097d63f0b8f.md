# The release record for `4ed46b6b0254beaabecd50e85a7e1097d63f0b8f`

Written by the [release-record run 52726730010](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730010) at 2026-12-30T10:04:30Z, on `main`.
No line here was typed by a person: every verdict is the exit code of that row's own command in this run,
and every quoted line is the tail of that command's own log.

## The five design-register rows that had no recorded verdict

| row | exit | verdict |
| --- | ---: | ------- |
| `check:money` | 0 | PASS |
| `check:fixture-money` | 0 | PASS |
| `check:receipt-print` | - | NOT RUN - the step never reached this row |
| `check:packaged-trust` | - | NOT RUN - the step never reached this row |
| `check:licence-activation` | - | NOT RUN - the step never reached this row |

## What each row said, last lines of its own log

### `check:money`

```

> @pharmaos/web@1.1.0 check:money /home/runner/work/pharmaos/pharmaos/apps/web
> node ../../tools/design-rules/check-money-render.mjs --ratchet tools/design-rules/money-render.ratchet.json

✓ no file is above its ratchet: 0 bare money render(s) allowed, in no file - every line of this debt is paid; 800 file(s) scanned, 0 bare render(s) found
```

### `check:fixture-money`

```

> @pharmaos/web@1.1.0 check:fixture-money /home/runner/work/pharmaos/pharmaos/apps/web
> node harness/check-fixture-money.mjs

119 fixture file(s) measured; 39 gate file(s) skipped, because a gate's own self-test cases are its subject, not fixture data (harness/check-below-fold.mjs, harness/check-bidi.mjs, harness/check-build-id.mjs, ...)
fixture money OK - no NEW grouped amount in 158 harness files; 7 pinned and routed to their lanes (harness/fixture-money.allow.json)
```

### `check:receipt-print`

```
receipt-print/sale-receipt: no chrome target - no verdict
receipt-print/z-report [print media]: 7 money figures in 7 rows, 319 characters on the sheet, unit token(s) "ج.م" in 7 of 7 rows
  every money row carries exactly one unit ("ج.م"), every figure prints two decimals, and every figure of a thousand or more is grouped
receipt-print/credit-note [print media]: 5 money figures in 5 rows, 415 characters on the sheet, unit token(s) "ج.م" in 5 of 5 rows
  every money row carries exactly one unit ("ج.م"), every figure prints two decimals, and every figure of a thousand or more is grouped

receipt-print: 3 sheets, 12 money figures measured under print media, 1 failure(s)
 ELIFECYCLE  Command failed with exit code 1.
```

### `check:packaged-trust`

```
no log: the step that runs this row never wrote one
```

### `check:licence-activation`

```
no log: the step that runs this row never wrote one
```

## The workflows this sha has, as the API reported them while this file was written

| workflow | run | status | conclusion |
| -------- | --- | ------ | ---------- |
| Design and quality gates | [52726730099](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730099) | completed | cancelled |
| Design and quality gates | [52726730290](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730290) | pending | no conclusion yet |
| CI | [52726730064](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730064) | completed | cancelled |
| Release record (the five register rows, recorded by the run) | [52726729984](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726729984) | completed | cancelled |
| API gate (container) | [52726730183](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730183) | pending | no conclusion yet |
| CI | [52726730170](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730170) | pending | no conclusion yet |
| API gate (container) | [52726730082](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730082) | completed | cancelled |
| Release record (the five register rows, recorded by the run) | [52726730218](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730218) | pending | no conclusion yet |
| Release record (the five register rows, recorded by the run) | [52726730010](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730010) | in_progress | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52726729988](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726729988) | in_progress | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52726730097](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730097) | in_progress | no conclusion yet |
| CI | [52726729970](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726729970) | in_progress | no conclusion yet |
| Queue check | [52726730101](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730101) | completed | success |
| Till gateway — the acceptance gate on a hosted Windows runner | [52726730006](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730006) | in_progress | no conclusion yet |
| Design and quality gates | [52726730090](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730090) | in_progress | no conclusion yet |
| Queue check | [52726730123](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730123) | completed | success |
| Queue check | [52726730276](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730276) | completed | success |
| API gate (container) | [52726730044](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52726730044) | in_progress | no conclusion yet |

## How to read this file

A verdict here is about THIS commit and no other. A row that did not run is NOT RUN, never green.
The record is published to the `release-record` ref as `gate-verdicts/release-4ed46b6b0254beaabecd50e85a7e1097d63f0b8f.md`, keyed by the
sha it measures, so a later run cannot overwrite it with a verdict about a different tree.
