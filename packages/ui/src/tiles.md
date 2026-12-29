# Tile grids: one rule, and the arithmetic that makes it necessary

A screen may hold several tile cards. They do **not** share a column count, and forcing them to is how
holes appear. What they share is the anatomy of a tile.

## The rule

1. **Every card's own grid closes.** No bordered empty cell at the end of a row: an empty cell beside
   bordered figures reads as a tile that failed to load, not as air.
2. **Tiles are uniform inside a card.** One width, one figure size, one label slot, one baseline. A tile
   that needs more room is a composition problem, not a span.
3. **A span is only sound when all three hold**: exactly two columns wide, starting on a column edge,
   and carried by a tile composed for the width (a figure plus a sub-line, not one figure in the right
   third of a double cell). The branch card's variance tile met those conditions when the card held
   eleven tiles; it stopped meeting them when a twelfth was added, because twelve divides by six.
4. **The anatomy is shared across cards**: same height, same label treatment, same two-line label slot,
   same figure size, same baseline. A reader moving between cards should not have to re-learn the tile.

## One grid, and why the tiles are two sizes

The content width is 1229px with 13px gutters: a **twelve-column grid of 90.5px columns**. Both tile
widths on these screens are whole numbers of those columns.

- 298px = three columns (3 x 90.5 + 2 x 13 = 297.5) - the shift card's tiles.
- 194px = two columns (2 x 90.5 + 13 = 194) - the Z cards' tiles.

Four 298s and six 194s both come to 1229px on the same 82-1311 span, so **one column count closes all
three cards**; nothing needs a third width and nothing needs a span to escape a constraint.

The difference is **hierarchy, not arithmetic**: the shift card is the drawer a cashier reads first, so
its tiles are half again as wide as the Z cards'. An earlier version of this file claimed no single
column count could close all three cards and used that to justify per-card column counts. The
arithmetic above is the correction: the cards differ because one card matters more, and the grid is
shared.

## Two rules about what a tile says

- **A count beside an amount is an assertion about that amount.** Derive both from the same rows, and
  treat a disagreement as a failure rather than a display difference: a tile reading «50.00 — 0 حركة»
  says fifty pounds left the drawer and nothing moved.
- **A figure a reader cannot reproduce is a defect.** If a tile states a derived number, its label names
  the numerator («متوسط الفاتورة (من إجمالي المبيعات)»), or the figure is computed from the one the
  card highlights. The drawer rule is the same rule in prose: the sentence that states an identity must
  be generated from the terms the identity is computed from.
