# The release record for `caa3dc0496a2db7b1b0186c069cc8eba31f8f612`

Written by the [release-record run 52742186951](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742186951) at 2026-12-30T11:40:37Z, on `main`.
No line here was typed by a person: every verdict is the exit code of that row's own command in this run,
and every quoted line is the tail of that command's own log.

## The five design-register rows that had no recorded verdict

| row | exit | verdict |
| --- | ---: | ------- |
| `check:money` | 0 | PASS |
| `check:fixture-money` | 0 | PASS |
| `check:receipt-print` | 0 | PASS |
| `check:packaged-trust` | 0 | PASS |
| `check:licence-activation` | 0 | PASS |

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
receipt-print/sale-receipt [print media]: 12 money figures in 9 rows, 417 characters on the sheet, unit token(s) "ج.م" in 9 of 9 rows
  every money row carries exactly one unit ("ج.م"), every figure prints two decimals, and every figure of a thousand or more is grouped
receipt-print/z-report [print media]: 7 money figures in 7 rows, 319 characters on the sheet, unit token(s) "ج.م" in 7 of 7 rows
  every money row carries exactly one unit ("ج.م"), every figure prints two decimals, and every figure of a thousand or more is grouped
receipt-print/credit-note [print media]: 5 money figures in 5 rows, 418 characters on the sheet, unit token(s) "ج.م" in 5 of 5 rows
  every money row carries exactly one unit ("ج.م"), every figure prints two decimals, and every figure of a thousand or more is grouped

receipt-print: 3 sheets, 24 money figures measured under print media, 0 failure(s)
```

### `check:packaged-trust`

```

> @pharmaos/web@1.1.0 check:packaged-trust /home/runner/work/pharmaos/pharmaos/apps/web
> node ../../tools/check-packaged-trust.mjs

PASS  /home/runner/work/pharmaos/pharmaos/apps/api/src/pharmaos_api/licensing/vendor_key.py: trusts the vendor kid (35a6ff5e), and no key we hold
```

### `check:licence-activation`

```
check:licence-activation: 2 activation test(s) passed against a database on port 55446 (non-default), built by the migrations alone
```

## The workflows this sha has, as the API reported them while this file was written

| workflow | run | status | conclusion |
| -------- | --- | ------ | ---------- |
| CI | [52742187282](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187282) | pending | no conclusion yet |
| Design and quality gates | [52742187388](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187388) | pending | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52742187211](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187211) | in_progress | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52742186909](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742186909) | in_progress | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52742187513](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187513) | in_progress | no conclusion yet |
| Design and quality gates | [52742187178](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187178) | completed | cancelled |
| CI | [52742187204](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187204) | completed | cancelled |
| Release record (the five register rows, recorded by the run) | [52742187348](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187348) | pending | no conclusion yet |
| Release record (the five register rows, recorded by the run) | [52742187110](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187110) | completed | cancelled |
| Release record (the five register rows, recorded by the run) | [52742186951](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742186951) | in_progress | no conclusion yet |
| CI | [52742186921](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742186921) | in_progress | no conclusion yet |
| Design and quality gates | [52742187025](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187025) | in_progress | no conclusion yet |
| Queue check | [52742187291](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187291) | completed | success |
| Queue check | [52742187031](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742187031) | completed | success |
| Queue check | [52742186869](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52742186869) | completed | success |

## How to read this file

A verdict here is about THIS commit and no other. A row that did not run is NOT RUN, never green.
The record is published to the `release-record` ref as `gate-verdicts/release-caa3dc0496a2db7b1b0186c069cc8eba31f8f612.md`, keyed by the
sha it measures, so a later run cannot overwrite it with a verdict about a different tree.
