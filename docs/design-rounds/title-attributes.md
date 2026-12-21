# Every `title=` in apps/web and packages/ui, and whether the same fact is visible

2026-12-20, from main `f28c1f4e`. **A list for one human review, not a gate.** A `title` attribute is a hover
affordance, and hover does not exist on a touch screen at any width. A `title` that repeats something visible is
harmless; one that carries the only copy of a fact is that fact, gone, on a till.

## The counts

| what                                                                                                                            | count       |
| ------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| `title=` in `.tsx` under apps/web/src and packages/ui/src, test files excluded                                                  | **160**     |
| on a **component** (`<ConfirmDialog title=...>`) - a prop the component renders as its visible heading, **not a hover tooltip** | 132         |
| on a **DOM element** (`<span title=...>`) - the real class                                                                      | **28**      |
| of those: i18n keys / literal strings / expressions                                                                             | 13 / 0 / 15 |

(`data-notif-title=""` and its family are not in the count: an attribute named `*-title` is not `title`. The first
pass over this matched them and produced two false rows.)

**The mechanical pass has one more error mode, and it produced one false positive.** The subtree window ends a few
lines after the attribute, so a fact rendered just below that window reads as missing. `top-menus:446` was reported
as a hover-only fact when the word is drawn in a visible span four lines down; it is withdrawn above. Any future
run of this pass must state its window, or it will over-report in exactly this direction.

## The 13 DOM attributes with an i18n key, read one by one

| file:line                   | element               | key                            | what I found                                                                                                               |
| --------------------------- | --------------------- | ------------------------------ | -------------------------------------------------------------------------------------------------------------------------- |
| `pos-search-row.tsx:80`     | span                  | `pos.unit_price`               | the price is visible, what it IS is hover-only                                                                             |
| `oversell-variances.tsx:77` | span                  | `variances.cost_none_hint`     | visible text is `variances.cost_none`; the explanation is hover-only                                                       |
| `icon-rail.tsx:185`         | span (aria-hidden)    | `notifications.unread_unknown` | badge reads «؟»; the tooltip is the only explanation and aria-hidden hides it from a screen reader too                     |
| `top-menus.tsx:446`         | span (aria-disabled)  | `dashboard.coming_soon`        | **withdrawn - already correct**: the word renders as a visible span beside the label                                       |
| `top-menus.tsx:532`         | span (aria-disabled)  | `dashboard.coming_soon`        | the same shape, second menu                                                                                                |
| `top-menus.tsx:859`         | span                  | `notifications.unread_unknown` | mobile unread badge; `sr-only` beside it, so the sighted touch user gets «؟» alone                                         |
| `pos/page.tsx:3235`         | span                  | `pos.stock_assumed_hint`       | chip says `pos.stock_assumed`; the hint is hover-only                                                                      |
| `pos/page.tsx:3269`         | span                  | `pos.unit`                     | shows the unit name; the word for what that name is is hover-only                                                          |
| `pos/page.tsx:3678`         | span                  | `pos.ledger_negative_hint`     | a negative-balance chip whose explanation is hover-only                                                                    |
| `pos/page.tsx:4235`         | div (`max-sm:hidden`) | `pos.ddi_hint`                 | the sentence was removed from the div and left in `title` only; the div is hidden on phones, so the hint exists on neither |
| `counter-badge.tsx:86`      | span                  | `home.counter_unreadable`      | repeats its own `aria-label` - not a lost fact                                                                             |
| `strip-controls.tsx:65`     | button                | `shell.refresh`                | repeats its own `aria-label` - not a lost fact                                                                             |

**Nine of the twelve carry a fact that is only on hover.** None of them is the expiry chip the todo started from:
that one duplicates the shortage sentence and is harmless by luck.

## The 15 expressions, for a human

Thirteen are a template of `t(key)` plus a value - a label and a value in one string - and the value is usually
visible beside it:

`shelf-import-modal.tsx:209`, `topbar.tsx:191`, `tab-bar.tsx:380`, `tab-bar.tsx:617`, `icon-rail.tsx:129`,
`strip-controls.tsx:75`, `clipped-text.tsx:77`, `catalog-import-modal.tsx:252`, `design/page.tsx:522`,
`pos/page.tsx:3086`, `3692`, `3920`, `4307`, `4347`, `4871`.

`clipped-text.tsx:77` is the one that matters most: a tooltip that shows the full text of something the layout
clipped. On a touch screen the clipped text has no route to the whole - that is the todo in one line.

## What this list is not

The 132 component props are out of the class but not out of the question: a component that renders its `title`
prop into a hover-only place is the same defect wearing a capital letter. The gate, when it is built, walks the 28

- and it must not stop at a count: the row that started this was harmless, and the next one will look identical.

## What changed on 2026-12-20, and what is held

| finding                                                        | what happened                                                                                                                                                                                                                                                                                                                                                                   |
| -------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pos:4235` the DDI div                                         | **deleted.** It was `max-sm:hidden` so a phone never drew it, and the paragraph further down the card carries the same words plus the reason at every width. The div's only remaining job was holding a `title`.                                                                                                                                                                |
| `pos:3269` the unit span                                       | **title deleted.** The span already reads the unit's name; the tooltip named the column.                                                                                                                                                                                                                                                                                        |
| `pos-search-row:80` the price                                  | **title deleted.** Same reason: a price does not need a sentence.                                                                                                                                                                                                                                                                                                               |
| `pos:3235`, `pos:3678` the two chips                           | **titles deleted, hints moved into the alternatives sheet's line facts** - the row's expandable detail, where a cashier already is when they ask why. The cart row keeps its height.                                                                                                                                                                                            |
| `top-menus:532` the second menu                                | **the `sr-only` span is now the visible span the first menu already had.** One word, both audiences.                                                                                                                                                                                                                                                                            |
| `icon-rail:185`, `top-menus:692` and `:856` the unknown badges | **the badge renders nothing when there is no count.** A «؟» in a 16px pill was a riddle for a sighted touch user and, being `aria-hidden`, silence for a screen reader. The reason a count could not be read is now a sentence in the notifications screen's own header, visible at every width.                                                                                |
| `oversell:77` the cost-none hint                               | **HELD, not forgotten.** The oversell confirmation has never been photographed and cannot be until a settle selector lands in `render.mjs` - the POS harness driver clicks and asserts in the same tick while the dialog opens a round-trip later. Changing the words first would destroy the only before-frame that will ever exist. It changes when the harness can shoot it. |
