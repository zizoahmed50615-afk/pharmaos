# A direction is logical, never physical

Written 2026-12-18, after the RTL pass and before the next screen repeated it.

## The incident

The app is Arabic-first. The document direction is `rtl`, the sidebars are on the right, and every
margin, border, radius and text alignment in the product has a side that is decided by the reader's
direction rather than by the screen's left edge.

A physical property defeats that. `margin-left: 8px` is the same eight pixels on the left in both
directions, so the same file reads correctly in an English preview and puts the gap on the wrong side
of the Arabic page. That pair of readings is what makes it expensive: the reviewer sees the good one.
The design gate counted Tailwind direction utilities with a ceiling of zero, which is why the class
strings are clean; a `margin-left` in a stylesheet, a `marginLeft` in a style object and a
`text-align: left` inside a print rule were all invisible to it.

## The rule

A direction is written logically, so it mirrors with the document:

| physical                         | logical                                       |
| -------------------------------- | --------------------------------------------- |
| `margin-left` / `margin-right`   | `margin-inline-start` / `margin-inline-end`   |
| `padding-left` / `padding-right` | `padding-inline-start` / `padding-inline-end` |
| `border-left` / `border-right`   | `border-inline-start` / `border-inline-end`   |
| `border-top-left-radius`         | `border-start-start-radius`                   |
| `left` / `right` (positioning)   | `inset-inline-start` / `inset-inline-end`     |
| `text-align: left` / `right`     | `text-align: start` / `end`                   |
| `float: left` / `right`          | `float: inline-start` / `inline-end`          |
| `ml-*` / `mr-*`                  | `ms-*` / `me-*`                               |
| `pl-*` / `pr-*`                  | `ps-*` / `pe-*`                               |
| `left-*` / `right-*`             | `start-*` / `end-*`                           |
| `border-l` / `border-r`          | `border-s` / `border-e`                       |
| `rounded-l-*` / `rounded-r-*`    | `rounded-s-*` / `rounded-e-*`                 |
| `rounded-tl-*` / `rounded-tr-*`  | `rounded-ss-*` / `rounded-se-*`               |
| `text-left` / `text-right`       | `text-start` / `text-end`                     |
| `float-left` / `float-right`     | `float-start` / `float-end`                   |

In a style object the same table holds with camel case: `marginLeft` becomes `marginInlineStart`,
`left` becomes `insetInlineStart`, `textAlign: 'right'` becomes `textAlign: 'end'`.

## What does not count, and why each one was decided

- **The logical form.** `ms-2`, `margin-inline-start`, `text-start`, `start-0`, `border-s`: the answer,
  not the defect.
- **A comment.** "the mark is on the left" is a sentence. The detector strips comments before it reads
  anything, because a guard that reports prose is a guard people switch off. The first run of this check
  found `right-to-left` inside an explanatory comment and `rounded-lg` read as `rounded-l`; both were
  fixed in the detector, and the 18 hits that remain are properties.
- **A symmetric value.** `inset-x-0`, `left-0 right-0` on a full-width overlay, `inset: 0`: a box that
  covers both sides reads the same in either direction.
- **A measured coordinate.** `getBoundingClientRect` reports a viewport x, which is physical by
  definition and has no logical reading. The popover is the one place that needs it, and it is named in
  the check's exception list with that reason rather than left to an inline comment.
- **A left-to-right island.** A block that declares `direction: ltr` (the date input in `globals.css`,
  the `pre` and `.mono` blocks on the recovery page) is left-aligned on purpose. The check allows
  `text-align: left` inside such a block by reading the block, not by keeping a list, so a new island is
  covered the day it is written.
- **A transform on one axis and a deliberate shadow direction.** `translateX(-50%)` and a box-shadow
  with a light direction are the two shapes that are genuinely physical and cannot mirror.
- **React Native's `textAlign`.** React Native accepts `'left'` and `'right'` and nothing else: there is
  no `'start'` or `'end'` to write instead. The mobile app forces RTL at its root
  (`I18nManager.allowRTL(true)` and `forceRTL(true)` in `apps/mobile/app/_layout.tsx`), so `'right'` is
  that app's correct value, and eleven correct values counted as defects is how a check teaches people
  to ignore it. `textAlign: 'left'` in that app is still a finding, under its own rule, because it is
  the value the other direction uses. `marginLeft`, `paddingRight` and the rest still count, because
  React Native does have `marginStart`, `paddingEnd` and friends.
  **The exemption rests on `forceRTL` being unconditional.** If it ever becomes a condition - a
  bilingual build, a per-locale setting - the exemption is wrong, `'right'` is a finding again, and the
  branch in the guard is the thing to delete.

## The guard

```
node tools/design-rules/check-logical-direction.mjs                # the rule: fails on any hit
node tools/design-rules/check-logical-direction.mjs --inventory    # the survey, grouped by area
node tools/design-rules/check-logical-direction.mjs --self-test    # prove the detector, both directions
npm run check:direction                                           # what the release gate runs
```

`npm run check:direction` is the ratcheted form, `--ratchet tools/design-rules/logical-direction.ratchet.json`,
and it is in the runner (`apps/web/scripts/gate.mjs`). It fails on an addition, not on a total: a file
that gains a hit fails even when another file loses one. The ratchet may only fall, and it is
regenerated with `--write-ratchet` in the commit that removes a hit.

The design gate's `physical-direction` ceiling of zero is gone. It counted Tailwind utilities in
`apps/web/src` and `packages/ui/src`; this guard reads the same utilities plus CSS and style objects
across the whole tree, so keeping both would be two rules measuring one shape and two numbers to
reconcile. The zero it held is this guard's ratchet, the same way the colour ceiling became the colour
guard's ratchet.

## The inventory, on the day it was written

18 hits in 5 files, none of them fixed (the count and the locations are the deliverable, not a fix):

- `apps/desktop/resources/splash.html`, 6: the decorative glows (`right: -48px`, `left: -48px`) and the
  indeterminate progress animation (`left: -38%` to `left: 100%`). The animation is the real one: a
  progress bar that fills left-to-right runs backwards on an Arabic page.
- `apps/desktop/resources/recovery.html`, 1: `margin-right: auto` on the backup metadata.
- `apps/mobile`, 11: `textAlign: 'right'` in the three mobile screens. Mobile is deferred by decision,
  the same way its 24 colour literals are: it is tracked here so it is not a surprise later.
- `apps/web/src/app/(app)/settings/page.tsx`: none. The one hit this guard found there was
  `rounded-lg`, and it was the detector's mistake, not the screen's.

## Where it stands

Fixed the same night this was written: the splash progress bar (it animates from the start edge now),
the splash's two decorative glows and version tag, and the recovery page's backup metadata margin. Then
the desktop pages, the states work and the last eleven: those eleven were all `textAlign: 'right'` in
`apps/mobile`, which is the correct value in an app that forces RTL at its root, so the detector was
wrong and the count was noise. **The ratchet is empty: nothing in shipped source is above zero.**

## What this check cannot see

A direction that is correct in CSS and wrong in the layout: an absolutely positioned panel that a
`start` property now places on the other side of its container, a flex row whose visual order was
chosen for LTR. Those are found by looking at the page in Arabic, and the harness captures for
`check:bidi` are where that happens.
