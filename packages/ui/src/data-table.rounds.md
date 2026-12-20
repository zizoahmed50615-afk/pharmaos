# DataTable — the eight rounds, and round one's criteria

Frozen before the first capture. The criteria below were written from the source and the recorded
defects, not from a picture: a criterion chosen after looking at a capture is a description of what
was built, not a test of it. They do not change once round one's captures exist; if a criterion is
wrong it is retired in writing, with the reason, and the round is re-run against the corrected set.

Why this primitive first: a raw `<table>` is still written by hand in 22 files across apps/web (57
elements), and `DataTable` is used in exactly one place. The three defects that opened this programme
are all tables or panels that had no primitive to use - the catalogue collision at 390, the drawer
that ran off the screen, and the POS alternatives panel.

## The rounds

| #   | Round                   | The question it answers                                                                       |
| --- | ----------------------- | --------------------------------------------------------------------------------------------- |
| 1   | Static contract         | Does the primitive render the structure it claims, at both widths, in both themes?            |
| 2   | Long content and 390    | Can a row grow to its content instead of colliding with its neighbour? (the catalogue defect) |
| 3   | Empty, loading, error   | Does a table with nothing to show say so, instead of showing a bare header?                   |
| 4   | Keyboard and focus      | Can every interactive row be reached and used without a mouse, and is a still row still?      |
| 5   | Bidi, numbers, zoom     | Do mixed Arabic/Latin cells and tabular figures survive 200% zoom and RTL?                    |
| 6   | Dark theme and contrast | Does every text/background pair in the table meet the contrast floor in both themes?          |
| 7   | Print                   | Does a printed table keep its header association and stay readable in one pass?               |
| 8   | Adoption                | Does one real page (catalogue) use it, with the raw `<table>` gone and nothing lost?          |

Each round: captures paired (before/after), three independent judges on the brief and the images
only, strict majority to keep, otherwise the round's commits are reverted whole.

## Round one — static contract

Evidence set: `/design` at 1440x1000 and 390x844, light and dark, the DataTable section in frame.
Behaviour checks marked [B] are run by hand and reported as text, because a still image cannot show
them. Everything else is judged from the images plus the DOM/source the report quotes.

**R1.1 One header cell per column, in order.** The header row has exactly one `<th scope="col">` per
declared column, in the declared order, and no header cell spans two columns. [source + DOM]

**R1.2 A caption when one is given.** When `caption` is passed it renders as a `<caption>` that is
present in the DOM and not visible; when it is not passed there is no empty `<caption>` element.
[DOM]

**R1.3 Rows are content-high, never fixed.** No row has a fixed height: the tallest cell in a row
determines that row's height, and a two-line cell makes a two-line row. [DOM measure + 390 capture]

**R1.4 No collision at either width.** At 390 and at 1440 no glyph from one cell overlaps a glyph
from another cell or another row: a pixel diff of the row band against a per-cell bounding box finds
no cell whose content escapes its box. [capture + DOM boxes]

**R1.5 No horizontal overflow.** At 390 the table fits the viewport: `scrollWidth <= clientWidth`
for the table's scroll container, and the page itself does not scroll horizontally. [DOM measure]

**R1.6 Declared widths are honoured, tokens only.** Every column's width comes from the declared
`width` (a fraction or a token class); no column carries a pixel width and no cell carries a literal
`text-[13px]`-style value. The design-system gate's raw-value budget for `packages/ui` does not rise.
[source + gate]

**R1.7 Alignment follows content.** Numeric columns are end-aligned and use tabular figures; text
columns are start-aligned. In RTL the end-aligned column sits on the inline-end edge, which is the
left edge of the table as drawn. [capture + source]

**R1.8 Hidden-on-phone columns are actually hidden.** A column marked `hideOnPhone` renders no header
cell and no body cell at 390, and renders at 1440. [DOM at both widths]

**R1.9 Colour comes from tokens.** No fixed palette class (`bg-white`, `text-slate-500`) and no
literal hex appears in the primitive or in the design page's table section. [source + gate]

**R1.10 A still row is not focusable; an interactive row is.** [B] A row with no handler is not in the
tab order. A row that takes a click handler is reachable by Tab, activates with Enter and Space, and
shows a visible focus ring that is distinguishable from the hover state in both themes. [B]

**R1.11 The header is sticky.** Scrolling the table's container vertically keeps the header row
visible and attached to the body beneath it, at 390 with 30 rows and at 1440. No fallback: a
pharmacy catalogue is hundreds of rows, and a cashier scrolling without a header cannot tell price
from stock from expiry. A primitive that cannot do this fails the round rather than relaxing the
criterion. [B at both widths with 30 rows]

**R1.12 No layout shift when rows arrive.** Loading 30 rows after a skeleton leaves the header at the
same y within 2px, so the page does not jump. [B + DOM measure]

## Round two gets the other half of R1.4

R1.4 is a bounding-box test, and it catches what the catalogue defect was: glyphs from two cells
occupying the same space. It cannot catch a row whose content is legible but in the wrong reading
order. That is a judge's job, and round two carries it as its own line:

**R2.0 Reading order.** In every row, the facts read in the order the column headers promise, in RTL,
with no cell's content needing its neighbour to be understood. A row that passes the box test and
fails this is a fail.

## Criteria added during the rounds, and why they are appended rather than renumbered

The frozen set is R1.1-R1.12 plus R2.0. Four additions came from the council as it read the frames;
each is appended so that no criterion already scored changes meaning under a reader's feet.

- **R1.11a / R1.11b** (round one, at the council's request): R1.11 is two judgements - the header is
  PINNED, and the header is OPAQUE to the rows passing under it. The original wording let a
  see-through header pass the first and fail the second silently.
- **R1.7b** (round two): the header sits on the same edge as the figures it labels.
- **R1.6b** (round two, off the image council in round three): the numeric column's box width
  against the widest figure's ink width. A column's box boundary is invisible in a screenshot - two
  honest readers measured the same frame as 40px and 145px - so this one is a measurement.
- **R1.13** (round four): the boundary between a pinned header and a scrolling body reads as an
  edge, not as debris. In round three the same complaint sat in the worst-thing line with no number
  attached, which is why its first score was 6: a first measurement, not a fall.

## What round one is not

It is not adoption (round eight), it does not judge the catalogue page itself, and it says nothing
about sorting, filtering or pagination - none of which the primitive offers yet. If a judge asks for
one of those, that is a finding for a later round rather than a criterion to add here.
