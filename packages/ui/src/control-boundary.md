# A control's boundary is a target, a card's is a grouping

The edge of a field, select, date input or secondary button is the only thing that says "this is a box
you type in", and WCAG 1.4.11 puts that at **3:1** against what is behind it. A card outline is a
grouping and may be quiet.

One token, `--border`, served both jobs, so the choice was between invisible fields (1.23:1 in light,
1.71:1 in dark) and heavy cards. Neither is a value problem; it is a token doing two jobs that need
opposite treatment.

## The tokens

| theme | token              | value     | against its panel   |
| ----- | ------------------ | --------- | ------------------- |
| light | `--border-control` | `#82909f` | 3.26:1 on `#ffffff` |
| dark  | `--border-control` | `#5b6b85` | 3.28:1 on `#111827` |

`--border` is unchanged and still carries cards, tables, dividers and the popover ring.

**Why not the lightest value that passes.** 3.08:1 passes in both themes, and a 1px line at the floor is
exactly where anti-aliasing and subpixel rendering decide the measurement: a screenshot can read 2.9 on a
token that says 3.08, and then the gate and the eye disagree and the gate wins. Building a margin above a
threshold is not over-engineering when the threshold is measured on something one pixel wide.

**The counter-example, so nobody unifies the two tokens again:** a card is a grouping, a control is a
target. They need opposite treatment, and sharing a value is what produced the defect.

## Where it is applied

`packages/ui/src/input.tsx`, `select.tsx`, `date-input.tsx`, and the secondary variant of `button.tsx` -
in the primitives, so every screen inherits it. Pages do not decide this.

## Not covered, and named rather than forgotten

Twelve files use a raw `<input type="checkbox" className="size-4">`. There is no Checkbox primitive, so
the boundary there is drawn by the browser and no token change reaches it. That is a primitive that does
not exist yet, and it belongs with the same work that removes the raw uses.
