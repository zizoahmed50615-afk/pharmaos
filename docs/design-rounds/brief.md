# Reports (التقارير) design review: independent judge brief

You are one judge on a design council. Score the Reports screen of PharmaOS from the evidence in
this directory. Other judges score the same evidence independently; you will never see their
scores and they will never see yours. Judge only what the evidence shows.

This is a review, not an implementation task. Do not create, edit, or delete any file. Do not run
builds or tests. Read files only.

## Product

PharmaOS is a pharmacy management system for Egyptian pharmacies: one branch, one counter, an
offline-first desktop app with a Python API. The Reports screen is where the pharmacist or the
owner reads what the branch sold, what it cost, what is left on the shelf and what expires. A
person comes here to answer one question about one period - "how did we do" - and to act on it:
reorder, chase a supplier, price something differently. Every figure on it is money or a count of
money, so a figure that is right in the database and wrong on the page is the same as a wrong
figure to the person reading it.

The owner's words, quoted, from 17 Dec 2026 3:17am and his correction at 3:20am:

> ٢. مفيش عملة على ولا رقم من الستة. 17615.00 و 215.00 و 82.31 كلهم عريانين. دي شاشة فلوس،
> وده نفس العيب اللي كان في عمود سعر الكتالوج قبل ما يتصلح.

> ١. الفلتر مداه يوم واحد (12/17 لـ 12/17) بس الشارت بيرسم من 2026-12-14 لـ 2026-12-16. يعني
> الأرقام الستة فوق بتاعة اليوم، والخط اللي تحت بتاع تلات أيام تانية، ومفيش حاجة على الشاشة
> بتقول كده.

and his correction of that first point, which is part of the record:

> قلتلك الفلتر والشارت متخالفين. **مش مثبت.** ... الشاشة نفسها مش غلط، الهارنس هو اللي جايب
> الرقم الغلط.

What he asks of any screen he is shown (17 Dec 2026 3:13am):

> عند الانتهاء من الواجهة اعطني صور للواجهات المكتملة والمتاثرة، مش نسخة تطوير ومش نماذج
> مرسومة — بشاشات كاملة مش مقصوصة. ولو شاشة مش جاهزة إني أوريهالك، هقولك إنها مش جاهزة بدل ما
> أبعتها وهي مكسورة.

## Evidence

- `manifest.json` lists every image with its state, language, theme, window size, and what it
  shows. Read it first.
- The images are full screens from the real application shell, one per state and width, Arabic,
  light and dark. They are labelled A, B, C and D: which one is newer is not part of the evidence.
- Open every image. Judge the whole screen, including the top bar and the rail, because a reader
  meets the screen inside that shell.

## Rubric

Seven criteria, each scored on its own. Use whole numbers from 0 to 10 for each and for the
overall. **Every band is defined**, because a rubric whose middle is undefined puts every finding
in the same place and tells the page lane nothing.

| score | what it means                                                                                                                     |
| ----- | --------------------------------------------------------------------------------------------------------------------------------- |
| 10    | You cannot name a concrete defect for this criterion that the evidence shows.                                                     |
| 9     | One cosmetic defect: nothing on the screen means something different because of it.                                               |
| 8     | Two or three cosmetic defects, or one that costs a glance but not a re-read.                                                      |
| 7     | A defect that costs a careful reader a re-read, a scroll or a comparison - but nothing on the screen is wrong.                    |
| 6     | A defect a careful person would hit in normal use and would call a flaw rather than a nit.                                        |
| 5     | A defect that misleads for a moment and is recoverable from the screen itself.                                                    |
| 4     | The criterion's purpose is defeated in a common case: a figure a person would quote is wrong, or two states cannot be told apart. |
| 3     | Defeated in most cases the evidence shows.                                                                                        |
| 2     | Defeated in every case the evidence shows.                                                                                        |
| 1     | The element is absent, or the criterion cannot be assessed from the frames provided.                                              |
| 0     | The screen fails this criterion broadly, and the evidence shows it.                                                               |

Any score below 10 must be justified by at least one finding, and a finding must name what the
frame shows rather than what it might be. If a criterion cannot be assessed from the frames you
were given, score it 1 and say so - that is a fact about the evidence, not about the screen.

1. **Period agreement.** Success: the window the screen says it is showing is the window every
   part of it describes - the tiles, the chart, the tables and the empty or failed sentence all
   name or describe the same days, and the axis buckets fall inside them.
2. **Arithmetic that is visible between figures.** Success: the sums a reader can check on the
   screen add up - net plus tax against gross, refunds against the return line, the parts of a
   split against its total, the average against the count it divides by. What the query summed is
   evidence for this criterion, not part of its score.
3. **Unit labelling.** Success: every figure says what it is measured in, once - the currency on
   the column or the tile and never on both the header and the cell, quantities and percentages
   named, and no figure left for the reader to guess the unit of.
4. **Number notation.** Success: money and counts read the same way everywhere on the screen -
   grouped thousands, consistent decimals, the same treatment on axes and in tooltips as in the
   cells, and dates written the way the market writes them.
5. **Reach and reading order.** Success: at 1440 and at 390 nothing is clipped and no horizontal
   scroll is needed to find it, the report's first figure is above the fold, every tab can be
   reached, and the visual, DOM and tab order agree with the order a person uses them in.
6. **States that tell the truth.** Success: loading, empty and failed are three visibly different
   treatments, each saying what actually happened; the empty one names the period it is empty for
   and cannot be mistaken for a branch that sold nothing; the failed one offers a way to try
   again; and none of the three is advice the reader cannot follow on the device they are holding.
7. **Legibility of the figures.** Success: the numbers are the steadiest thing on the screen -
   captions may wrap but figures stay on one baseline, columns align, contrast holds in both
   themes for the figures and for the text that says what they mean, and no caption is long enough
   to move the figure under it.

A screen that shows any of the decorative anti-patterns in `docs/design-contract.md` item 13 - ornament rules, invented marks, eyebrows, card trios, badges, glow, preset purple or neon, multi-colour icons - cannot score 10 on criterion 7, and a finding that names one is a finding like any other.

Then give an **overall** score from 0 to 10 for the screen as a whole, as the person using it would
experience it, and a one-sentence **verdict** in plain words.

## Settled decisions

These are deliberate. Do not deduct for them and do not propose reversing them. If the evidence
shows one implemented incorrectly, that is a defect.

- **The currency sits in the label, not beside the number.** "إجمالي المبيعات (ج.م)" above a bare
  figure, once per column header or tile. At six tiles across, an inline symbol wraps to its own
  line under the figure and reads as a second figure; and a header plus a per-cell symbol is the
  same unit twice.
- **A period filter governs the whole screen.** One range, one story: the tiles, the chart and the
  tables all describe the same days. The screen opens on the last 30 days, with the period visible
  on the filter, because a single-day default draws one bucket and reads as a dot.
- **Dates are DD/MM in a controlled field.** The display is the product's, not the browser's, and
  the field also accepts a pasted ISO date. The chart's x axis carries short dd/mm dates and the
  tooltip carries the full date: an axis tick is a position, not a record.
- **The report tabs scroll at narrow widths** rather than wrapping, and the selected tab is kept
  in view. Five tabs are a set of equals; wrapping orphans one and a select demotes four.
- **The chart is a left-to-right coordinate space inside an RTL page.** Axis text is read, so it
  follows the chart's own token rather than a library default.
- **The Arabic-first layout**: the page is RTL, figures are Latin digits, and the direction of the
  page is not a defect to be corrected.

Anything not listed is open, including whether an element should exist at all.

## Output

End your reply with exactly one fenced `json` block and nothing after it:

```json
{
  "verdict": "one sentence: what you think of this screen",
  "scores": {
    "truthfulness": 0,
    "money-notation": 0,
    "reach": 0,
    "states": 0,
    "legibility": 0,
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

Use these keys for the criteria, spelled exactly: `truthfulness`, `money-notation`, `reach`,
`states`, `legibility`.

## Round 9 brief: what changed, and what this rig cannot see

Round 8 closed with one high still standing and five criterion movements proved by frame. Round 9
adds one criterion, adds the evidence that criterion needs, and names the rig's blind spots so that a
judge's silence on them means something.

### The new criterion: keyboard

**The strip is one tab stop, and the current tab is always in sight.** Written this way because the
first draft of this criterion described the defect. Score it on these four measurables, each
observable in a frame plus its manifest row:

1. **Tab-stop count.** The whole strip is ONE tab stop. A walk that presses Tab once must leave the
   strip entirely; five Tab presses inside a navigation strip is the defect, not the criterion.
2. **Landing.** The tab you land on is the selected one, and it is wholly inside the strip.
3. **Arrow walk, as a count.** Arrow keys move between tabs with selection following focus, and the
   arrows are direction-aware: in this RTL strip the next tab is to the left. Home and End go to the
   ends. Report it as a number, not a sentence: **arrow presses that changed focus and selection, out
   of four** (ArrowLeft, ArrowLeft, ArrowRight, then End or Home). Before the fix that count is 0 of 4;
   after it, 4 of 4. A count that moves from zero to four is harder to argue with than "arrows now
   work".
4. **Sight throughout.** At every step of the walk the current tab stays wholly inside the strip -
   measured as boxes (the active tab's rect against the tablist's rect), never as an impression.

Why it exists: the active-tab defect found on 18 Dec 2026 passed every settled-state frame the lane
shot. The strip put its active tab at x=350 against a tablist at x=24 width 272 the moment anything
focused another tab, and no criterion asked whether a keyboard user could still see where they were.
The lane's own reproduction was right about the symptom and wrong about the mechanism: the strip was
a row of buttons wearing `role="tab"`, with every tab individually tabbable and no arrow keys, so a
keyboard user pressed Tab five times to cross a navigation strip. That is why the criterion counts
tab stops rather than asking whether the tabs can be reached at all - they always could.

### Evidence round 9 must carry

- The full screen set as before: 1440 and 390 in both themes, plus 320, 768 and 1024, production
  build, full screens, uncropped, neutral manifest (state, language, theme, viewport only).
- **A focus walk per width**, captured as a numbered sequence: the frame after each Tab press, with
  the focused element named in the manifest beside its frame. The strip's scroll position and the
  active tab's box are recorded with each frame, so "stays wholly inside" is a measurement and not
  an impression.
- Any layout fixture (a state whose data exists only to exercise a case, such as the seven-figure
  row) is labelled as a layout fixture in the manifest and is never read as the product's figures.

### Instrument limits, stated in the brief

A judge is told these before scoring, because a blind spot nobody names is either missed or
invented:

- **Hover and active declarations are invisible to this rig.** The headless renderer reports
  `matchMedia('(hover: hover)')` false, so a `hover:` declaration cannot apply. A pointer can be
  moved to an element's centre and `:hover` will match it, yet no hover style takes effect. Absence
  of hover evidence is not a hover defect.
- **Anything that exists only during interaction** - drag, long-press, in-flight transitions, the
  first paint before an effect runs - is not in a settled-state frame. Where such a moment matters,
  the lane measures it and reports the numbers; the judge should treat a missing frame there as
  unmeasured, not as passing.
- **A disabled state with no subject is absent, not passing.** The reports page has no disabled
  control in its populated state, so that state cannot be captured on this screen.

### Keep or revert

Unchanged, and it is the criterion branch: every criterion equal-or-better than the baseline, and
every high from the baseline shown gone by the frame. One judge, named as one - no council exists on
this machine and no seat is filled by the lane. Noise is the largest absolute movement in the
scorer's own double baseline, minimum one.
