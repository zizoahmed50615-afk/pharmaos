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

## Why the column counts differ, with the arithmetic

The screens in this product hold cards of eight, six and twelve tiles.

- eight tiles: four columns closes (4 + 4); six leaves two empty cells.
- six tiles: six columns closes (6); four leaves two empty cells.
- twelve tiles: six columns closes (6 + 6); four closes too (4 × 3).

No single column count closes all three. Four columns leaves the six-tile card with a hole; six leaves
the eight-tile card with one. So "make them match" is not a layout instruction - it is the instruction
that produces the defect this file exists to prevent. Each card closes on its own count.

## Two rules about what a tile says

- **A count beside an amount is an assertion about that amount.** Derive both from the same rows, and
  treat a disagreement as a failure rather than a display difference: a tile reading «50.00 — 0 حركة»
  says fifty pounds left the drawer and nothing moved.
- **A figure a reader cannot reproduce is a defect.** If a tile states a derived number, its label names
  the numerator («متوسط الفاتورة (من إجمالي المبيعات)»), or the figure is computed from the one the
  card highlights. The drawer rule is the same rule in prose: the sentence that states an identity must
  be generated from the terms the identity is computed from.
