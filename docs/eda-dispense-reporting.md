# EDA dispense reporting (EPTTS) — what is built, and the two answers nobody gave

Status: **built and proved against a simulator. Not wired to EDA, not enabled, and
not claiming acceptance.** No pharmacy is running this.

## What the law requires, as this tree already records it

The requirement is not invented here. It is recorded in the repo in
`docs/phase3b-execution-plan-compliance-launch.md` (13 Nov 2026), whose sources are
EDA's own documents: the EPTTS user guide **EDREX.NP.CIP.006** (16 Mar 2026) and the
Phase-1 technical FAQ **EDREX:NP.CIP.009** (19 Apr 2026), plus **Decision 475/2025**:

- a pharmacy must record a **dispense** event against the pack's **DataMatrix**
  (GTIN + expiry + batch + serial);
- the event is linked to the pharmacy's **location code** (the branch GLN);
- the pharmacy's channel is EDA's **dashboard, mobile app and Desktop Pharmacy
  Agent** — not an API, and not a file upload.

That last point is the one that shapes this lane, and it is also where the earlier
reading in this tree was wrong. `docs/phase3b` said "CSV هو صيغة الإرسال الإلزامية
الآن" (CSV is the mandatory submission format now). It is not, for dispensing:
**EDREX:NP.CIP.004** says the Phase-1 file upload covers commissioning and packing
only and lists dispensing among the event types outside its scope, and its fixed
header has no dispense form. Dispensing is a real-time **EPCIS** event
(GL.CIP/PPMA.001 §11).

So this lane builds **no "EDA dispense CSV"**. What it builds instead is the thing
the same plan document asks for at CMP-M3: *«تقرير مطابقة يومي: أحداث سُجّلت عندك ولم
يُؤكَّد تسجيلها في EPTTS»* — a daily reconciliation of what was recorded here and not
confirmed there. That file is PharmaOS's own record, and its first line says so.

## What is in the tree now

| Piece | Where | What it does |
| --- | --- | --- |
| `settings.eda_location_code` | migration `20261226000100` | The branch's EPTTS location code (GLN, 13 digits), unique per site |
| `tt_dispense_log` | same migration | One row per dispensed line: how much went out, how much carried a scanned serial |
| `tt_service.record_dispense_lines` | `services/compliance/tt_service.py` | Writes those rows inside the sale transaction |
| Flag gate | `process_one` | Reporting is **off by default**; off reports nothing and leaves rows pending |
| Location-code refusal | `process_one` | No code → event stays pending, attempts stay 0, `last_error` says what to do |
| Daily reconciliation | `dispense_reconciliation` + `/compliance/dispense-reconciliation.csv` | One pharmacy day, rows + a stated population |
| Pending visibility | `/compliance/dispense-log`, `operational_health` | `partial` / `unscanned` / `review` lines are counted where "is anything stuck" is answered |

### Why the dispense log exists at all

Before it, `create_sale` enqueued a track-and-trace event only when the cashier
passed serials. A dispense event's identity *is* the pack serial, so a sale that
dispensed a serialized pack without scanning produced **no row anywhere**: nothing
pending, nothing failed, nothing to reconcile. A queue cannot report a gap that
never reached it. That is the failure this table closes, and it is the one test
that is deliberately broken to prove the suite notices (see the branch report).

### The location code: shape only, no check digit

13 digits, stored normalised (spaces and hyphens come off a code copied from a
registration letter). The **GS1 check digit is deliberately not enforced**, because
EDA's own worked example in EDREX.NP.CIP.006 fails it — enforcing it would refuse
the authority's own example. This is a decision with a test, not an oversight.

## The two questions that were never answered

Both were put to the product owner and are still open. Neither is guessed at in
code: each is an explicit default, written down here, reversible without a data
migration.

### (a) Does the target pharmacy have an EPTTS location code?

**Default taken: no — treated as unregistered.**

- What happens: every dispense is recorded locally; every track-and-trace event
  stays `pending` with `last_error` = *"This branch has no EDA location code yet …
  Enter the pharmacy's 13-digit EPTTS location code (GLN) in settings; the event
  stays pending and is reported with that code."* Attempts stay at 0, so nothing
  looks like a rejected submission that was never tried.
- Why: an unregistered pharmacy is the honest starting state — the pilot pharmacy
  does not exist yet, and a location code is issued by EDA to a real site.
- If the answer is "it has one": enter the code in settings and run the drain. The
  backlog reports itself. **No migration, no data fix** — the code is read at
  report time precisely so a pharmacy that registers late heals its gap.
- If the answer is "it never will": nothing changes; the queue stays pending and
  visible. That is the truthful state.

### (b) Does the pharmacy receive serialized packs?

**Default taken: the tree's own evidence decides it, per batch.**

- What happens: a batch is treated as serialized **iff it carries captured pack
  serials** (`pack_serials` rows written by `capture_received`). A line from such a
  batch is `complete` / `partial` / `unscanned`. A line from a batch with no
  captured serials is `not_required` — nothing can be reported, because there is no
  event to report.
- Why: this is the declaration the tree actually has. Inventing a per-medicine
  "requires a serial" flag is a separate, larger change (it changes what a cashier
  is allowed to do at the till), and it is not what this lane was asked to decide.
- If the answer is "it does receive serialized packs": capture pack serials on
  receive — already built — and lines from that moment on become
  `complete`/`unscanned` instead of `not_required`. Rows already written keep the
  verdict they were given, which is why the status is stored rather than recomputed.
- If the answer is "it does not": every line is `not_required`; nothing is pending.

### The question that outranks both

While the **Desktop Pharmacy Agent** is the reporting channel, whether PharmaOS
must report dispenses at all is EDA's question, not ours. This lane does not answer
it. It makes the answer cheap either way: the local record and the reconciliation
exist regardless, and the submission path is one flag and one adapter away.

## Dispense reversal (a return that takes the pack back)

A dispense event is the record of what the patient received. When the pack comes
back, that record is false unless it is undone. A return can now name the pack
serials it takes back:

- each named pack enqueues a `return` event whose `reverses_event_id` points at the
  dispense event it undoes (unique index: one reversal per dispense, so a pack
  cannot be taken back twice), and the pack's status becomes `returned`;
- a return that names **no** serial reverses nothing and records that on the
  dispensed line as `unreversible`, with a reason, because we cannot know which
  physical pack came back. Guessing is the plausible-but-wrong action here;
- a pack that was not dispensed in that sale, or is not `dispensed`, is refused
  with a sentence naming the pack and the invoice;
- a return cannot name more packs of a batch than units it takes back.

All of it runs inside the return transaction, so a return and its reversal are
written or rolled back together.

## What is deliberately not built

- **No dispense CSV in an EDA format.** There is no such format for Phase 1.
- **No real EDA submission.** `HttpEdaTtAdapter` still raises; production still
  refuses the simulator (fail-closed).
- **No reversal of a dispense that was never scanned.** An `unscanned` line has no
  event to reverse; the return records `unreversible` and that is the honest state.
- **No `review`-state UI.** Rows sold below the pack level are logged `review` with a
  reason; nobody is asked to act on them from a screen yet.

## How to see it

```bash
# off by default; a dispense is recorded either way
GET  /api/v1/compliance/dispense-log?branch_id=<id>&date=2026-12-26
GET  /api/v1/compliance/dispense-reconciliation.csv?branch_id=<id>&date=2026-12-26
POST /api/v1/compliance/tt-events/drain          # refuses unless enabled + code + credentials
```

Enable with `EDA_TT_REPORTING_ENABLED=true` and a location code in settings. In
production the simulator is still refused: real credentials or nothing.
