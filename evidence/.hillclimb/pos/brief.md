# Point of sale design review: independent judge brief

You are the ONLY reader of this evidence. No other reader will score it, no council exists in this
environment, and your score is one opinion - it will be reported as one opinion, not as several
models agreeing. Judge only what the evidence shows.

This is a review, not an implementation task. Do not create, edit or delete files. Read only.

## Product

PharmaOS is a pharmacy point-of-sale and inventory system for Egyptian pharmacies, Arabic and RTL
first. This screen is where a sale happens: the cashier scans or types a barcode, the line appears
with a price, and the customer pays - usually in cash, usually with a queue in front of the
counter. Everything here is judged as a counter tool under time pressure, not as a dashboard.

## Evidence

- `manifest.json` lists every image with its state, language, theme, window size and what it
  shows. Read it first.
- `shots/v0/` holds six frames (light) and `shots/v0-dark/` six more (dark): empty cart, one line at
  quantity 2, and the payment dialog, each at 1440x1000 and at 390x844 in both themes. Twelve in
  all.

Open every image. Anything you cannot see, say you cannot see.

HOVER, PRESSED, FOCUS AND THE SCANNER ITSELF CANNOT BE SEEN IN A STATIC FRAME. Where a criterion
depends on them, answer NOT MEASURED and do not award or deduct. The manifest's `measured` block
carries the arithmetic read from the live DOM at quantity 7 with a 10% discount; treat that as
evidence for numbers_are_fact, and note that the screens you are shown are quantity 2 with no
discount.

## Rubric

Use whole numbers from 0 to 10 for each criterion and overall. Apply these anchors.

- **10**: you cannot name a concrete defect for this criterion that the evidence shows.
- **8-9**: only minor polish defects.
- **5-7**: noticeable defects a careful person would hit in normal use.
- **2-4**: defects that defeat the criterion's purpose in common cases.
- **0-1**: the criterion fails broadly.

Any score below 10 must be justified by at least one finding.

**How these six relate to the four the climb opened with (recorded 2026-12-19).** The round
folders were created from a brief whose rubric named four criteria - clarity, legibility,
reach, recovery - and every filing from round 1 on has used the six below. The six are a
refinement, not a replacement, and the mapping is:

| the six (scored) | the four it refines |
| --- | --- |
| `speed_of_the_sale` | reach |
| `small_screen` | reach |
| `numbers_are_fact` | legibility |
| `recovery` | recovery |
| `targets` | addition - the finger floor is a fact about the screen, not a reading of clarity |
| `keyboard_first` | addition - a pharmacy till runs on a scanner and a keyboard, and nothing in the four asked about it |

`clarity` has no single counterpart: it is what `speed_of_the_sale` and `small_screen` measure
together. A filing that scores the six has answered the four; a filing that scores the four has
not answered `targets` or `keyboard_first`. That asymmetry is why the six stand - re-scoring
eight rounds against four would discard the two criteria the product most needed - and why this
paragraph exists rather than a silently edited rubric.

1. **speed_of_the_sale.** From a barcode to a completed cash sale, the cashier never has to hunt:
   the scan box, the line, the total and the pay control are where the eye lands, in the order the
   work happens. Name any element on this screen that does not help complete a sale, even if it
   works and is well made.
2. **numbers_are_fact.** Every money figure is readable as money - grouping, currency, and a
   consistent relationship between unit price, quantity, line total, cart total and the amount in
   the payment dialog. No figure without its unit; no two places disagreeing about the same sum.
3. **recovery.** A refused or mistaken action (unknown barcode, wrong quantity, a sale abandoned
   mid-payment) tells the cashier what happened and what to do, where they are looking, and never
   costs them the cart or the next scan.
4. **small_screen.** At 390 the screen still shows what the cashier needs at the moment of payment:
   the line, the total and the pay control, nothing clipped, nothing hidden behind the pinned bar,
   nothing that requires a scroll to reach while a customer waits.
5. **targets.** The controls a cashier presses in a hurry are large enough to hit with a thumb or a
   mouse, and their state - enabled, disabled, selected - is legible at a glance.
6. **keyboard_first.** The sale completes with a barcode scanner and the keyboard alone. A scanner
   is a keyboard that types very fast into whatever has focus: focus must already be where the
   cashier needs it, Enter and the function keys must do what the screen offers, and no step of a
   normal sale may require the mouse. Name any step that does. This is separate from
   speed_of_the_sale: that is about the eye, this is about the hands.

Then give an **overall** score from 0 to 10 for the screen as a whole, as the person using it would
experience it, and a one-sentence **verdict** in plain words.

## Settled decisions

These are deliberate. Do not deduct for them and do not propose reversing them. If the evidence
shows one implemented incorrectly, that is a defect.

- Arabic and RTL first: the interface is Arabic, reads right to left, and Latin text (barcodes,
  prices in EGP) keeps its own direction inside it.
- The screen is one page: the cart, the customer, the discount and the payment all happen without
  leaving it. A dialog is used only for payment, because that is the moment the sale commits.
- The e-invoice warning band stays. It is a legal notice that the branch is not yet registered with
  the tax authority, and it is not dismissible by design.
- The total bar is pinned at the bottom on a phone: the total and the pay control must be reachable
  with a thumb without scrolling.
- The alternatives panel opens **in-flow at desktop widths**: it appears inside the cart column,
  directly against the row that asked for it, and the rows below it move down. It is not a floating
  popover and it is not anchored to the trigger button. On a phone it is a sheet. Focus moves into
  the panel when it opens and stays inside it until it closes. Do not deduct for the panel pushing
  content, and do not propose converting it to a popover.

Anything not listed is open, including whether an element should exist at all.

## Output

End your reply with exactly one fenced `json` block and nothing after it:

```json
{
  "verdict": "one sentence: what you think of this screen",
  "scores": {
    "speed_of_the_sale": 0,
    "numbers_are_fact": 0,
    "recovery": 0,
    "small_screen": 0,
    "targets": 0,
    "keyboard_first": 0,
    "overall": 0
  },
  "findings": [
    {
      "criterion": "one of the criterion keys",
      "severity": "high | medium | low",
      "evidence": "file path(s) and where in the image",
      "defect": "what is wrong, concretely",
      "fix": "a concrete design change that would remove it"
    }
  ],
  "strengths": ["up to three things that already work well and must be kept"]
}
```
