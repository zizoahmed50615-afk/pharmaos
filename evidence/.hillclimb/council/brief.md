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
