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

- `manifest.json` lists every image with its state, language, theme, width and height, and what it
  shows. Read it first. Its `measured` block is read from the live DOM of each frame, not typed by
  hand, and each frame carries its own commit, page, viewport, font and capture time in PNG `tEXt`
  chunks which the manifest reads back out of the file.
- `shots/` holds **forty frames**, and they cover two screens.

  **The catalogue / كتالوج الأدوية.** At rest at 320, 390, 768, 1024 and 1440, each with a dark pair
  (list-320, -390, -768, -1024, -1440 and their -dark twins). The full document at 390 and at 1440
  (list-full-390, list-full-1440: the viewport was grown to the page's own height, so their pixel
  height is larger than their Viewport chunk by design). A search for «بانادول» with one match at
  320, 390 and 1440 plus a 390 dark pair. A search for «zzzz» that matches nothing at 320, 390 and
  390 dark. The phone's «المزيد» menu open at 320, 390 and 390 dark. The failed request at 320, 390
  and 390 dark. The import dialog with a valid 30-row file at 390, 1440 and 390 dark. The same file
  rejected at 320, 390, 390 dark and 1440. A completed import and the list after it at 1024, light
  and dark.

  **The trust screen / ثقة الكتالوج** - a second screen with its own states, shot on the same
  fixture: its coverage tab (trust-coverage: 47 products, 46 saleable today, 1 that cannot be sold
  yet, the missing-field table and the filter chips with their counts); a gap filter with results
  (trust-coverage-filter: the barcode gap selected, the list narrowed); one product's sources open
  (trust-item-panel: field by field, the state of the recorded value and where it came from); and a
  product that cannot be sold yet with its sources open (trust-unconfirmed: every identity field and
  the price shown as «غير معروف — لم يسجّله أحد»).

  **The catalogue in this pack holds 47 products**: 17 entered by hand and 30 created by the import
  pass, which is what makes the provenance badge visible at all. Each row carries «مستورد» or
  «إدخال يدوي» and a link to the trust screen.

  **The 768 seam, with numbers.** 768 is the width where this table was broken twice: the maker's
  column left the table below `lg` and the name was crushed to a sliver, then the maker's column left
  again and the fact was gone. Both fixes are visible here. Measured on the built tree at 768: the
  table is 640px wide inside a 768 viewport starting at x=23, the name column is **368px**, and no
  column is dropped - the four visible headers are the name (368px), the maker (96), the on-hand
  stock (96) and the price (80). The maker and the substance ride under the name inside that 368px,
  which is why the first rows run 131-163px tall: the header ends at y=533 and the first four rows
  are y533-696, 696-858, 858-989 and 989-1152. `docScrollWidth` equals the viewport, so nothing
  scrolls sideways.

  **Two states of the trust screen are not photographed, and the reason is in the manifest rather
  than hidden here**: a gap filter with no results (every chip on this fixture has a non-zero count,
  so no filter returns nothing, and a search that matches nothing is the catalogue's empty state,
  not this screen's), and the trust screen's error state (the fault proxy in this pack fails the
  medication list, not the coverage endpoint). **What would make the empty gap filter reachable:**
  a fixture where at least one gap code has a zero count - for instance a catalogue where every
  product carries a barcode, so the barcode chip reads 0 and selecting it returns an empty list -
  or a filter combination the screen can express but the data never satisfies. It needs a fixture,
  not a code change, and until this catalogue has one the state is declared rather than faked. The held-rows tab is out by ruling: it lists rows the
  staged pipeline quarantined, and the synchronous workbook import rejects with reasons and writes
  nothing, so a frame of it would be an empty tab pretending to be a state.

  **Three build ids appear, and every frame names its own build in its own bytes**: 32 frames on
  YSpMnga1ZAX9SMZkRpzQ3, the three error frames on 0PLdqOFe_yt-ugGISjfLG (the API rewrite destination
  is baked at build time, so an error frame needs a build pointing at the fault proxy), and 5 on
  mN6xHqMLDRSslFJqzsfpY, which restored that destination. **One pair is split across builds**:
  `search-390` is on the first and `search-390-dark` on the third, so the dark pair of that state
  was not shot on one build. No app file differs between the three.

- The manifest's `state_matrix` names every state as shot or not, and says why for each one that is
  not. Nothing was dropped quietly: a state that left the matrix has a line saying so.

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

1. **catalogue_is_a_fact** - every name, price and stock figure is the API's own number for that
   thing, carries its unit, and a value that was not read says so in words rather than showing a zero
   or a blank.
2. **import_is_safe** - a rejected file says which rows failed and why, and nothing partially
   imported is left looking imported.
3. **search_is_honest** - a search that matches nothing says so, and a search that reorders results
   says that it does.
4. **small_screen** - at 390 and 320 the same facts survive: no truncated drug name, no lost column,
   no sideways scroll.
5. **targets** - every control a pharmacist has to hit is 44px or more at 390.

Then give an **overall** score from 0 to 10 for the screen as a whole, as the person using it would
experience it, and a one-sentence **verdict** in plain words.

**These five replace the six this screen was first reviewed under** (`speed_of_the_sale`,
`numbers_are_fact`, `recovery`, `small_screen`, `targets`, `keyboard_first`). The six are recorded
here so the history is legible, not so they are scored: `keyboard_first` in particular is a behaviour
pass measured by navigating the built app, never a static-frame criterion. Judge the five above and
nothing else.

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
  the identity cell, which also carries stock and price. Nothing is lost by the drop. The ingredient
  and the maker share one line there when they fit and stack when they do not.
- **No drug name is truncated anywhere.** A name that does not fit wraps, with its strength and unit
  glued so a line break cannot separate them. A row grows rather than a name being cut.
- The stock heading carries its unit («المتوفر (عبوة)») and the price heading its currency; the cells
  carry the figure alone. The count line uses a counted Arabic noun, not a hand-written one.
- The table is hand-rolled rather than the shared `DataTable` primitive, because no application page
  uses that primitive yet and this screen will not be the only one that differs.

Anything not listed is open, including whether an element should exist at all.

## Raised before scoring, not invented during it

Two things the five do not obviously cover. Say so in the verdict rather than scoring a sixth
criterion:

1. **Is the list a good scan surface** - row density, how many medicines fit on one screen, whether
   the eye can run down the name column without the badges and metadata breaking the rhythm. It sits
   between `catalogue_is_a_fact` (the facts are there) and `small_screen` (the facts survive the
   width).
2. **A row that grows to hold a long name** costs the rows under it. The pack shows one row at 230px
   among seventeen. Judge whether that price is worth paying for never cutting a name - it is a
   deliberate trade, declared here rather than hidden.

## Output

End your reply with exactly one fenced `json` block and nothing after it:

```json
{
  "verdict": "one sentence: what you think of this screen",
  "scores": {
    "catalogue_is_a_fact": 0,
    "import_is_safe": 0,
    "search_is_honest": 0,
    "small_screen": 0,
    "targets": 0,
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
