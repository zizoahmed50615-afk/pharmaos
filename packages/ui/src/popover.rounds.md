# Popover — the eight rounds, and round one's criteria (FROZEN)

**Status: FROZEN before the first line of the primitive is written.** The four open questions were
answered by the programme owner and are recorded below as decisions, not as questions. Per the rule
the programme adopted after Drawer: a frozen criterion is never edited; if one is wrong it is
superseded with the commit and the reason, and a new id carries the corrected text.

## Why this primitive, and what its absence cost

`Popover` exists at `packages/ui/src/popover.tsx`: a trigger button carrying `aria-expanded` and
`aria-controls`, a panel with `role="dialog"`, Escape, and click-away. What it does not have is
anything to do with where the panel goes.

1. **The POS alternatives panel.** Hand-rolled per screen, with no Escape, no click-away and no
   relationship to its trigger: the panel floated near the button, and the only way out was to pick
   something. Escape and click-away are the primitive's now.
2. **The panel clipped by its container.** The design route renders a popover inside a box with
   `overflow-hidden`, and the panel is cut off at the box's edge - an `absolute` panel inside a
   scrolling or clipping ancestor is a panel that disappears.
3. **The panel off the screen edge.** A panel anchored to a control near the viewport's edge has
   nowhere to go and extends past it. At 390 this is not an edge case; it is most of the header.

## The rounds

| #   | Round                   | The question it answers                                                                                     |
| --- | ----------------------- | ----------------------------------------------------------------------------------------------------------- |
| 1   | Static contract         | Does the panel render what it claims, anchored, named, at 1440 and 390, in both themes and both directions? |
| 2   | Placement and collision | Does it stay inside the viewport when its trigger is at an edge, and does it flip rather than overflow?     |
| 3   | Clipping and stacking   | Does an ancestor's `overflow-hidden` cut it, and does it paint above the page and inside a drawer?          |
| 4   | Keyboard                | Escape, Tab order, focus in and out, and the trigger's state announced                                      |
| 5   | Bidi                    | The panel mirrors with the direction, and its content's reading order holds                                 |
| 6   | Dark theme and contrast | Every pair inside the panel meets the floor in both themes, over the page it covers                         |
| 7   | Long content            | A panel with more content than the viewport allows: does it scroll inside, and does it keep its anchor?     |
| 8   | Adoption                | The POS alternatives panel rebuilt on the primitive, and the count of hand-rolled popovers before and after |

## Round one — draft criteria

**R1.1 The trigger states its state.** The trigger is a button whose `aria-expanded` is false when the
panel is closed and true when it is open, and whose `aria-controls` names the open panel's id. [DOM]

**R1.2 The panel is named.** The panel carries a role and an accessible name, and the name is the
trigger's label rather than a second string a screen has to keep in step. [DOM]

**R1.3 The trigger toggles it.** A click on the trigger opens the panel; a second click closes it and
leaves focus on the trigger. [B]

**R1.4 Escape closes it and gives focus back.** Escape closes the panel from anywhere inside it and
returns focus to the trigger, so a keyboard reader is where they started. [B]

**R1.5 A click outside closes it; a click inside does not.** [B]

**R1.6 It is anchored to its trigger.** The panel's box is adjacent to the trigger's box - within a
token's gap on the declared edge - at 1440 and at 390, in both directions. [DOM measure + capture]

**R1.7 It never leaves the viewport, and at 390 it stays anchored.** When the trigger is at the
inline-start edge the panel does not extend past the opposite edge: it flips to the other side, or is
capped to the viewport less the page margin, and its content scrolls inside it when it is taller than
the cap. At 390 it stays a popover - it does not become a sheet. Judged at both widths with the
trigger at an edge. [DOM measure + capture]

**R1.8 An ancestor's clipping does not cut it.** With the trigger inside a container that has
`overflow: hidden`, the panel is fully painted - which means it does not live inside that container's
clipping box. [capture + DOM]

**R1.8a The panel is never silently clipped, and the primitive says so.** Added after the freeze, at
29e2f2e, before round one was dispatched: the settlement said "portal", and the build uses
`position: fixed`, which is the same guarantee for every ancestor except one that creates a containing
block for fixed positioning. In development the primitive walks up from its trigger to the document
root and throws a named error when it finds `transform`, `filter`, `perspective`, `backdrop-filter`,
`contain: paint|layout`, or a `will-change` naming any of those, and the message names the element.
A portal would have left this silent again the moment someone wrapped a card in an animation; a
runtime walk makes it impossible to ship. [behaviour, dev only]

**R1.9 Its width is a token or a prop.** The panel's width comes from the primitive, not from a literal
in a screen, and its content wraps inside it rather than widening it past the viewport. [source + gate]

**R1.10 It stacks where it belongs.** A popover inside a drawer paints above the drawer's panel; a
popover on the page paints below an open drawer's scrim. Neither ends up behind the thing that opened
it. [capture + DOM z-order]

**R1.11 Choosing an item closes it.** When the panel's content is a list of choices, choosing one
closes the panel and returns focus to the trigger, and the chosen item is the one the screen acts on.
[B]

**R1.12 The panel's content meets the contrast floor in both themes**, measured against the panel's own
surface rather than the page's. [rendered contrast sweep, panel-open state]

**R1.13 The panel never detaches from its trigger.** If the page scrolls or the layout shifts while the
panel is open, the panel closes; it never stays where the trigger used to be. [B + capture]

**R2.0 Reading order.** Inside the panel, the facts read in the order the layout promises, in RTL, with
no cell or item needing its neighbour. [image]

## The decisions that settled the draft

**Never modal.** A popover is non-modal by definition and stays that way: no focus trap, no
`aria-modal`, no scrim. A screen that needs a modal panel uses the Drawer. This sentence is here so
the next person does not add a trap "for safety".

**The role follows the content, and the primitive takes it rather than guessing.** `menu` when the
panel is a list of choices, `dialog` when it holds a form or a panel of facts. Default `dialog`,
because a caller who forgets gets the more permissive one and a menu with the wrong role is a worse
failure than a dialog with a slightly wrong one.

**Focus moves into the panel on open**, so a keyboard user lands in it rather than behind it. Tab
leaving the panel closes it and continues to the next element after the trigger - the APG behaviour
for a non-modal dialog, and what stops a panel hanging open over a page the reader has walked away
from.

**At 390 it stays anchored and caps.** A popover that becomes a sheet at 390 is a Drawer wearing a
different name, and then the programme has two primitives that are one. Cap to the viewport less the
page margin, scroll inside when the content is taller, and flip to the other side of the trigger when
there is no room on the declared edge - all three as criteria rather than as a judgement per screen.

**The role decides the selection behaviour, not the call site.** `menu` closes on selection and
returns focus to the trigger; `dialog` does not close on an interaction inside it, because a form that
closes when you touch a field is not a form. A call site that wants the other behaviour changes the
role, and then gets the keyboard model that goes with it.

**It portals, and stacking is a named scale rather than z-index numbers.** The panel portals to the
document root so no ancestor's overflow can clip it - safe now because the isolated stage means a
portal lands in a one-theme document. The Drawer provides its layer through context; a popover reads
the nearest layer and takes the next one above it. A page popover with no drawer ancestor takes the
page layer, which is below an open drawer's scrim. One rule applied once, rather than two special
cases a screen could get wrong. The scale lives in the tokens, and R1.10 checks the computed layer
rather than the paint, because paint order is the last place you find out.

**R1.13: the panel never detaches from its trigger.** If the page scrolls or the layout shifts while
the panel is open, the panel either follows its trigger or closes. It never stays where the trigger
used to be. **The chosen behaviour is CLOSE**, because following on every scroll frame is a repaint
cost on a cheap till machine for no gain - and an absolutely-positioned panel that was computed once
on open floats over unrelated content the moment a cashier scrolls a long sale, which is worse than a
panel that closes because it looks like it belongs to whatever it is now sitting over.

## What this round will not cover, stated so nobody assumes it is met

- **Nested popovers** (a menu opening a submenu). Own round if a screen needs it.
- **Reduced motion.** There is no transition today; when one is added it becomes a criterion.
- **Print.** Round seven of the page programme, not this primitive's.
