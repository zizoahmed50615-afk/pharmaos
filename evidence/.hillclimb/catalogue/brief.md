# Catalogue design review: independent judge brief

You are the ONLY reader of this evidence. No other reader will score it, no council exists in this
environment, and your score is one opinion - it will be reported as one opinion, not as several
models agreeing. Judge only what the evidence shows.

This is a review, not an implementation task. Do not create, edit or delete files. Read only.

## Product

PharmaOS is a pharmacy point-of-sale and inventory system for Egyptian pharmacies, Arabic and RTL
first. This screen is the medicine catalogue: the list a pharmacist scans to answer "do we have it,
how many, what does it cost, and is it the strength I need". It is read in a hurry at the counter and
it is also where the item is opened for editing. Everything is judged as a reference tool under time
pressure, not as a dashboard.

## Evidence

- `manifest.json` lists every image with its state, language, theme, window size and what it shows.
  Read it first. Its `measured` block is read from the live DOM of each frame, not typed by hand.
- `shots/` holds sixteen frames: the list at rest, a search with one match, a search with no match,
  and the failed request - each at 1440x1000 and at 390x844, in both themes.

Open every image. Anything you cannot see, say you cannot see.

HOVER, PRESSED, FOCUS AND THE SCANNER ITSELF CANNOT BE SEEN IN A STATIC FRAME. Where a criterion
depends on them, answer NOT MEASURED and do not award or deduct.

## Rubric

Use whole numbers from 0 to 10 for each criterion and overall. Apply these anchors.

- **10**: you cannot name a concrete defect for this criterion that the evidence shows.
- **8-9**: only minor polish defects.
- **5-7**: noticeable defects a careful person would hit in normal use.
- **2-4**: defects that defeat the criterion's purpose in common cases.
- **0-1**: the criterion fails broadly.

Any score below 10 must be justified by at least one finding.

1. **speed_of_the_sale** (retargeted: from a name to the right row). A pharmacist types a name or
   scans a barcode and the row they need is the one they see, carrying what they came for - strength,
   pack, stock, price - without opening anything. Name any element on this screen that does not help
   find a medicine, even if it works and is well made.
2. **numbers_are_fact.** Stock and price are readable as facts: a quantity with its unit of meaning
   (packs of what), money with grouping and currency, a zero that reads as zero and not as "unknown",
   and one format for the whole screen. No figure without its unit; no two places disagreeing.
3. **recovery.** A search that matches nothing, and a request that fails, both tell the reader what
   happened and what to do next, where they are looking, and never lose the search they typed.
4. **small_screen.** At 390 the screen still shows what the pharmacist needs: the medicine's name and
   strength, its stock, its price and the action on it, nothing clipped in a way that changes the
   meaning, nothing that needs a sideways scroll.
5. **targets.** The controls pressed in a hurry - the search field, the sort control, the row action,
   the pager - are large enough to hit with a thumb or a mouse, and their state (enabled, disabled,
   selected, sorted) is legible at a glance.
6. **keyboard_first.** The screen is usable without a mouse: focus starts where a scan would land,
   Enter submits the search, the sort control is reachable and operable, and no step of finding a
   medicine requires a pointer. Name any step that does.

Then give an **overall** score from 0 to 10 for the screen as a whole, as the person using it would
experience it, and a one-sentence **verdict** in plain words.

## Settled decisions

These are deliberate. Do not deduct for them and do not propose reversing them. If the evidence shows
one implemented incorrectly, that is a defect.

- Arabic and RTL first; Latin (trade names, barcodes, prices) keeps its own direction inside it.
- The list is ordered by the Arabic name ascending by default, and the heading states it with
  `aria-sort` and a caret.
- Sorting is four keys - Arabic name, manufacturer, on-hand stock, price - and it is off during a
  search, where results are ordered by match quality. The screen says so in a sentence.
- Stock and price mean THIS branch; the branch is chosen in the toolbar and named there.
- At 390 the manufacturer, ingredient and English-name columns are dropped and their facts move into
  the identity cell, which also carries stock and price. Nothing is lost by the drop.
- A long product name is cut in the middle: the name and the strength with its unit survive, the pack
  form goes. A badge that would otherwise squeeze the name moves to the line below on a phone.
- The table is hand-rolled rather than the shared `DataTable` primitive, because no application page
  uses that primitive yet and this screen will not be the only one that differs.

Anything not listed is open, including whether an element should exist at all.

## Raised before scoring, not invented during it

One question the six do not obviously cover: **is the list a good scan surface** - row density, how
many medicines fit on one screen, whether the eye can run down the name column without the badges and
metadata breaking the rhythm. It sits between `speed_of_the_sale` (the eye finds the row) and
`small_screen` (the facts survive the width). If you judge it is not covered by those two, say so in
the verdict rather than scoring a seventh criterion.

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
