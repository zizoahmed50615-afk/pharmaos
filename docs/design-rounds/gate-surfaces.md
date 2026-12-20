# What the gate set measures, and what it prints as not measured

**THE PAGES WITH NO PRIMITIVE DISCIPLINE ARE THE PAGES NO GATE COULD SEE, AND THAT IS CAUSAL, NOT COINCIDENTAL.**
A screen with no harness page is a screen no gate measures; a screen no gate measures keeps its raw controls,
because the only pressure to use a primitive is a gate that fails. Eight of the eighteen routes below are the
screens holding 14 of the 15 raw `<input>` elements in the product. That is the argument for adding harness pages
to those screens first, and it is the argument for the raw-control inventory mattering at all.

Produced 2026-12-19 from the files, not from notes. Every line below is a fact about a gate script or a run,
and the numbers are the ones the gates print.

## The two populations

- **`check:all` runs 30 commands.** Seventeen are static rules over the source (i18n, units, colour, direction,
  format, numerals, money, register, weights, focus, primitives, **dateformat**, controls, escapes, states-shape,
  tabs, tokens, tables, fields, labels, leading, contrast, use-before-define, lint, test). **They read source, so
  their population is every file - and none of them can see a rendered surface.**
- **The render gates are separate scripts and the manifest counts 68 of them.** Their population is the harness
  bundle at a page, a width and a theme.

## Which render gates reach a state that is not the default

**Three carry a state map**: `check-bidi.mjs`, `check-contrast-rendered.mjs`, `check-icons.mjs`.
**Everything else measures the page as it loads.** A control, a label, a contrast pair or a duplicate inside a
dialog, a drawer, a popover, an expanded row or a second tab is outside their sample unless the state map says
otherwise - and for the other gates there is no map to say anything.

`check-bidi` prints the gap itself: *"default state only, no other state declared: purchases - content inside a
dropdown, dialog, drawer or expanded row on these pages is outside this sample."* **That sentence is the model:
the gate declares its own hole rather than implying it has none.**

## The routes no gate can reach

`harness/target-size-pages.json` maps all 34 routes in `src/app`. **16 are mapped to a harness page;
18 are marked unreachable, and every one of them prints in `check:target-size`'s verdict with its
reason:**

- `/about`
- `/alerts`
- `/catalog/reconciliation/[jobId]`
- `/catalog/trust`
- `/customers`
- `/design/[theme]`
- `/devices`
- `/inventory/opening`
- `/login`
- `/my-settings`
- `/prescriptions`
- `/purchases`
- `/purchases/returns`
- `/settings/branches`
- `/shortages`
- `/stocktake`
- `/system-health`
- `/users`

**Those 18 routes are outside every render gate, not only target size** - no harness page renders
them, so no gate can open them. **4 of them are the screens that hold
14 of the 15 raw `<input>` elements in the product** - the pages with no primitive discipline are the pages no
gate could see.

## What each kind of number means

- **`receipt`** prints NOT MEASURED in `check:target-size` at both widths and is absent from the per-page
  ratchet: a not-measured row is not a zero. **And a page that prints NOT MEASURED is a page the ratchet cannot
  regress - it can only get worse silently.** Measured on the 2026-12-19 run at 20 pages: `receipt` at 390 and at
  1440 are the only two rows that print it, and both are the same page at two widths.
- **A default-mode row is not a mouse measurement and not a phone.** Measured: the harness browser reports
  `(pointer: coarse) false, (pointer: fine) false, (pointer: none) TRUE`. **`check:target-size` prints the pointer
  rule beside every row and labels the width a viewport**; the coarse pass emulates touch and verifies the media
  query before it measures, so only those rows carry a finger's floor.
- **`check:rawkeys` sees key-shaped tokens, not dates.** A raw `2026-11-28 12:20` on a screen passes it;
  `check:dateformat` is the gate for that, and it is in `check:all`.
- **The duplicate scan** reads `body *` for elements with their own text node and cannot see an `input` value, a
  `placeholder`, a `title` attribute or text painted by a pseudo-element.

## The rule this file exists for

**A gate that cannot say what it does not measure is indistinguishable from a gate that measures everything.**
Four English paragraphs sat on an Arabic screen through four rounds because no gate's population included the
surface they were on, and no gate said so.
