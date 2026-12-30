# The release record for `2a3bbbcfd709f4d5e66dca261a72fbce28a23ccc`

Written by the [release-record run 52787627610](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627610) at 2026-12-30T16:08:18Z, on `main`.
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
| Release record (the five register rows, recorded by the run) | [52787627971](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627971) | completed | cancelled |
| Release record (the five register rows, recorded by the run) | [52787628215](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787628215) | pending | no conclusion yet |
| Queue check | [52787628334](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787628334) | queued | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52787628269](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787628269) | pending | no conclusion yet |
| API gate (container) | [52787627938](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627938) | completed | cancelled |
| Design and quality gates | [52787628343](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787628343) | pending | no conclusion yet |
| API gate (container) | [52787628252](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787628252) | pending | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52787627953](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627953) | completed | cancelled |
| CI | [52787628454](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787628454) | pending | no conclusion yet |
| Queue check | [52787627707](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627707) | in_progress | no conclusion yet |
| API gate (container) | [52787627675](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627675) | queued | no conclusion yet |
| Design and quality gates | [52787627863](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627863) | queued | no conclusion yet |
| Till gateway — the acceptance gate on a hosted Windows runner | [52787627628](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627628) | queued | no conclusion yet |
| Queue check | [52787627855](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627855) | queued | no conclusion yet |
| Design and quality gates | [52787627727](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627727) | completed | cancelled |
| CI | [52787627554](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627554) | queued | no conclusion yet |
| CI | [52787627787](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627787) | completed | cancelled |
| Release record (the five register rows, recorded by the run) | [52787627610](https://github.com/zizoahmed50615-afk/pharmaos/actions/runs/52787627610) | in_progress | no conclusion yet |

## How to read this file

A verdict here is about THIS commit and no other. A row that did not run is NOT RUN, never green.
The record is published to the `release-record` ref as `gate-verdicts/release-2a3bbbcfd709f4d5e66dca261a72fbce28a23ccc.md`, keyed by the
sha it measures, so a later run cannot overwrite it with a verdict about a different tree.
