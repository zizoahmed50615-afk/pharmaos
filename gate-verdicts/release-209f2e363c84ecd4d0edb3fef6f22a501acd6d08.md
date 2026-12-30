# The release record for `209f2e363c84ecd4d0edb3fef6f22a501acd6d08`

Written by the [release-record run 52805535612](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805535612) at 2026-12-30T17:47:19Z, on `integration`.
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

✓ no file is above its ratchet: 0 bare money render(s) allowed, in no file - every line of this debt is paid; 806 file(s) scanned, 0 bare render(s) found
```

### `check:fixture-money`

```

> @pharmaos/web@1.1.0 check:fixture-money /home/runner/work/pharmaos/pharmaos/apps/web
> node harness/check-fixture-money.mjs

123 fixture file(s) measured; 40 gate file(s) skipped, because a gate's own self-test cases are its subject, not fixture data (harness/check-below-fold.mjs, harness/check-bidi.mjs, harness/check-build-id.mjs, ...)
fixture money OK - no NEW grouped amount in 163 harness files; 7 pinned and routed to their lanes (harness/fixture-money.allow.json)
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

PASS  /home/runner/work/pharmaos/pharmaos/apps/api/src/pharmaos_api/licensing/vendor_key.py: trusts the vendor kid (35a6ff5e), no key we hold, and nothing undeclared
```

### `check:licence-activation`

```
check:licence-activation: 2 activation test(s) passed against a database on port 55446 (non-default), built by the migrations alone
```

## The workflows this sha has, as the API reported them while this file was written

| workflow | run | status | conclusion |
| -------- | --- | ------ | ---------- |
| Till gateway — the acceptance gate on a hosted Windows runner | [52805535673](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805535673) | in_progress | no conclusion yet |
| Design and quality gates | [52805536614](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536614) | completed | cancelled |
| API gate (container) | [52805536249](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536249) | completed | cancelled |
| Release record (the five register rows, recorded by the run) | [52805536374](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536374) | completed | cancelled |
| Till gateway — the acceptance gate on a hosted Windows runner | [52805536271](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536271) | completed | cancelled |
| CI | [52805535601](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805535601) | queued | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52805536529](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536529) | pending | no conclusion yet |
| Release record (the five register rows, recorded by the run) | [52805536359](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536359) | pending | no conclusion yet |
| Design and quality gates | [52805535679](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805535679) | pending | no conclusion yet |
| API gate (container) | [52805536415](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536415) | pending | no conclusion yet |
| CI | [52805536372](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536372) | pending | no conclusion yet |
| CI | [52805536325](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536325) | completed | cancelled |
| Design and quality gates | [52805536416](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536416) | queued | no conclusion yet |
| Queue check | [52805536248](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536248) | queued | no conclusion yet |
| API gate (container) | [52805535727](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805535727) | in_progress | no conclusion yet |
| Release record (the five register rows, recorded by the run) | [52805535612](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805535612) | in_progress | no conclusion yet |
| Queue check | [52805536401](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805536401) | completed | success |
| Queue check | [52805535598](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52805535598) | completed | success |

## How to read this file

A verdict here is about THIS commit and no other. A row that did not run is NOT RUN, never green.
The record is published to the `release-record` ref as `gate-verdicts/release-209f2e363c84ecd4d0edb3fef6f22a501acd6d08.md`, keyed by the
sha it measures, so a later run cannot overwrite it with a verdict about a different tree.
