# The release record for `01a9ec245c4d1c4c1eb10554d92c2ee8b8ebdc30`

Written by the [release-record run 52776983894](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776983894) at 2026-12-30T15:11:44Z, on `integration`.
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

✓ no file is above its ratchet: 0 bare money render(s) allowed, in no file - every line of this debt is paid; 805 file(s) scanned, 0 bare render(s) found
```

### `check:fixture-money`

```

> @pharmaos/web@1.1.0 check:fixture-money /home/runner/work/pharmaos/pharmaos/apps/web
> node harness/check-fixture-money.mjs

123 fixture file(s) measured; 39 gate file(s) skipped, because a gate's own self-test cases are its subject, not fixture data (harness/check-below-fold.mjs, harness/check-bidi.mjs, harness/check-build-id.mjs, ...)
fixture money OK - no NEW grouped amount in 162 harness files; 7 pinned and routed to their lanes (harness/fixture-money.allow.json)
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
| Queue check | [52776984585](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984585) | queued | no conclusion yet |
| API gate (container) | [52776984602](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984602) | pending | no conclusion yet |
| Release record (the five register rows, recorded by the run) | [52776984207](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984207) | completed | cancelled |
| API gate (container) | [52776984180](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984180) | completed | cancelled |
| Release record (the five register rows, recorded by the run) | [52776984639](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984639) | pending | no conclusion yet |
| CI | [52776983825](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776983825) | queued | no conclusion yet |
| Design and quality gates | [52776984714](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984714) | pending | no conclusion yet |
| CI | [52776984664](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984664) | pending | no conclusion yet |
| CI | [52776984137](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984137) | completed | cancelled |
| Till gateway — the acceptance gate on a hosted Windows runner | [52776984593](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984593) | pending | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52776984224](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984224) | completed | cancelled |
| Design and quality gates | [52776984234](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984234) | completed | cancelled |
| API gate (container) | [52776983932](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776983932) | in_progress | no conclusion yet |
| Design and quality gates | [52776983931](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776983931) | queued | no conclusion yet |
| Queue check | [52776983999](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776983999) | completed | failure |
| Release record (the five register rows, recorded by the run) | [52776983894](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776983894) | in_progress | no conclusion yet |
| Queue check | [52776984055](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776984055) | completed | failure |
| Till gateway — the acceptance gate on a hosted Windows runner | [52776983929](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52776983929) | in_progress | no conclusion yet |

## How to read this file

A verdict here is about THIS commit and no other. A row that did not run is NOT RUN, never green.
The record is published to the `release-record` ref as `gate-verdicts/release-01a9ec245c4d1c4c1eb10554d92c2ee8b8ebdc30.md`, keyed by the
sha it measures, so a later run cannot overwrite it with a verdict about a different tree.
