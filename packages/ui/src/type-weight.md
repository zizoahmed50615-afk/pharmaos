# Four text weights, three per screen

The product ships **400, 500, 600, 700** - and a screen's content may use at most **three** of them.

| weight | job                                 |
| ------ | ----------------------------------- |
| 400    | body                                |
| 500    | label                               |
| 600    | control, and a table heading        |
| 700    | the one line per screen that shouts |

**Banned outright:** 300 (light), 800 (extrabold), 900 (black). Enforced by the
`no-banned-font-weight` rule in `tools/eslint-rules/design-values.mjs` - a finding, no ratchet, because
there should be none.

## Two boundary cases, because a rule without them fails good work

1. **The page title is not a weight decision.** It is 700 on every screen, a product invariant. It does
   not count against the per-screen limit. Without this, a screen that uses 400 body, 500 label and 600
   for names is already at three and its title pushes it to four - a rule that fails every well-built
   screen.
   **AND THE EXCLUSION IS AN ASSERTION, NOT AN ALLOWANCE** (2026-12-19): `check:weights` measures headings
   into their own bucket and asserts the convention instead of skipping them - an `h1` is 700, an `h2` to
   `h6` is 600, on every row. A title at 600 or a section heading at 700 is a finding. The first run of
   that assertion found the convention already in place on home, settings, design and cashier, which is
   why it is written here: a convention that lives only inside a gate is one nobody can design against.
   The title must also BE an `h1` - the pos page carried its title in a `<span>`, so the rule could not
   see it as a title at all and counted it as content.
2. **A table heading is content, not a title, and it is 600.** The browser's default `th` weight is 700,
   so a table with eleven columns shouted eleven times and the page counted four weights. The DataTable's
   `th` now carries `font-semibold`, in the primitive, so every table inherits it.

The wordmark does not count: it is artwork, not a weight decision.

## The criterion, stated so it can be tested

**One line per screen may carry 700, and it is the line the screen exists to make you read. Everything
else, figures included, gets its emphasis from size.**

A KPI figure is 2xl or lg at 600 with tabular numerals - unmistakably a figure, without taking the weight
that is reserved for the one line. If every card's number were 700 then none of them would stand out and
the weight would stop meaning anything.

### The one line is marked, and the mark is counted

The line that shouts carries `data-shout` on its element. The POS cart total is the example
(`div.text-3xl.font-bold`, «الإجمالي»): it is the line the cashier reconciles against and reads to the
customer, so on that screen it IS the one line. It is marked rather than named in a list, so a second
screen can have its own one line without an edit here.

**The marking is counted, not trusted.** The check measures how many elements carry it and fails above
one, because a page that marks every figure `data-shout` would otherwise be exempt from the weight
count entirely and still be called three. That hole was found on 2026-12-18 and is now one of the two
plants the check proves itself with (a 300-weight node raises the count; two marked lines raise the
marked-line count).

## Why four and not three

The reasoning for three was that each weight is a font file the installer ships. The app ships **no font
file for Arabic at all** since 19 Dec: `--font-arabic` is a named system stack (`'Segoe UI', Tahoma,
'Noto Naskh Arabic', Arial, sans-serif`) because the bundled Cairo could not draw the language
(`docs/design-rounds/font-defect.md`). A system face supplies whatever weights the OS has, so weight
count multiplies no files here either, and that reason does not hold. What is left is hierarchy: a fifth
weight is a hierarchy nobody can name.

## The measurement that produced the rule

`font-extrabold` appeared 6 times in three files (the app layout's wordmark twice, a receipt title and a
receipt total row in pos, and one more in returns), and `font-medium` 139 times in the app. The 139 are
the label weight and they stay; the six are the ones outside the scale, and they are now `font-bold`.

The per-screen count is the check that matters: a screen using four weights is the finding, not a token
being used 139 times.

## The four-weight report of 2026-12-18, and why the standard did not move

The reports lane measured four weights on its page from a round-5 build: 400 body and money cells, 500
record names and form labels, 600 tab labels and card headings, 700 figures and column headers. The same
page, measured in this tree at 1440 tonight, is three: `400(24) 500(8) 600(24)`.

Both measurements are right, and the difference is the base stylesheet. `h2, h3, th` are pinned to 600
there, so a raw `<th>` stops taking the browser's default 700. The reports page writes 48 raw `<th>` and
they are recorded as debt in `tools/design-rules/primitives.ratchet.json`; in a build without the base
rule those 48 headings are the fourth voice. So the extra weight was the browser's default on a table
heading, not a role the page needed.

The lane's hierarchy argument is answered inside the standard rather than against it:

- **A record name against its own money cell** is 500 against 400. That is the label weight and it is in
  the scale; nothing about three drops it.
- **A heading against the figures it introduces** is 600 against 600, and the separation is size: a
  section heading at 14px and a figure at 24px are not confusable, and if they were, the size step would
  be the defect. A figure at 700 takes the weight reserved for the one line, and the moment two lines
  claim it neither is the one line.

Eleven pages were fine on three because none of them needed a second 700: their emphasis came from size,
and the one page that genuinely shouts marks its line `data-shout`.
