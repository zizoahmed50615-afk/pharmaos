# Drawer — the eight rounds, and round one's criteria

Frozen before the first capture, written from the source and the panels that failed rather than from
a picture. A criterion chosen after looking at a capture describes what was built; it does not test
it. If a criterion is wrong it is retired in writing, with the reason, and the round is re-run
against the corrected set.

## The standing rule for the rest of the programme

**A frozen criterion is never edited.** If it is wrong it is SUPERSEDED: the original stays in the
file exactly as frozen, marked superseded with the commit and the reason, and a new id (R1.9a) carries
the corrected text. A reader must be able to see that a criterion changed, when, and why, without
reading a commit message.

**The freeze lands when the build starts.** Write the criteria, settle them, freeze, then build
against the frozen text. A criterion that turns out to be unbuildable or wrong is a supersede, not an
edit - and if that happens more than once on one primitive, the primitive was not ready to be built.

This exists because Drawer's R1.9 was edited in place after it was frozen and before the build. The
edit was honest and approved, and it still made the record say the build had been judged against a
criterion it never saw.

## Why this primitive, and what its absence cost

`Drawer` exists at `packages/ui/src/drawer.tsx` and is used in exactly one place (the design route).
Everything else that needs a sheet builds one by hand. The three failures:

1. **The panel that ran off the screen at 390.** A hand-rolled panel with a fixed width and no
   `max-w-full` extended past the viewport, so the close control and the last list item were
   unreachable. This is the failure that put the primitive on the list.
2. **The scrim that was there on some screens and not others.** Two screens with a panel, two
   behaviours: one closed on a backdrop click, one did not, and neither said which it meant.
3. **The current page that was never marked.** A drawer listing screens could not tell a reader
   which screen they were on, so a navigation sheet was a list rather than a map. `aria-current`
   fixes the accessible half; the visual half is a token, not a colour chosen per screen.

And one that is not a defect yet, because nothing has built it: **at 390 the POS shell's compact chip
names only the open tab**, so there is no way to move between screens that are already open. A sheet
listing open screens is what this primitive is for, so it falls out of the primitive rather than
being invented beside it.

## The rounds

| #   | Round                   | The question it answers                                                                                                    |
| --- | ----------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| 1   | Static contract         | Does the panel render what it claims, at 1440 and 390, in both themes, on both sides?                                      |
| 2   | Phone form              | At 390 is the panel inside the viewport in both axes, with its content scrolling inside it rather than the page behind it? |
| 3   | Empty and long content  | A drawer with no items, and one with forty: does it stay a panel?                                                          |
| 4   | Keyboard and focus      | Focus enters on open, is trapped while open, returns to the trigger on close, and nothing behind is reachable              |
| 5   | Bidi and placement      | Does the panel mirror with the direction, and does the close control sit where the reader expects?                         |
| 6   | Dark theme and contrast | Every text/scrim/panel pair meets the floor in both themes, over the page it covers                                        |
| 7   | Print                   | A drawer open when a receipt prints does not print into it                                                                 |
| 8   | Adoption                | The open-screens sheet at 390, and the count of ad-hoc panels in apps/web before and after                                 |

Each round: captures paired (before/after), three independent judges on the brief and the images
only, strict majority to keep, otherwise the round's commits are reverted whole. The keep rule and
the noise measurement are the same as DataTable's and are stated in the evidence pack.

## Round one — static contract

Evidence set: `/design` at 1440x1000 and 390x844, light and dark, the Drawer section in frame, each
side rendered. Behaviour checks marked [B] are run by hand or by test and reported as text, because a
still image cannot show them.

**R1.1 One panel, one scrim.** When `open` is true the DOM contains exactly one element with
`role="dialog"` and exactly one scrim; when false it contains neither, and nothing is left mounted.
[DOM]

**R1.2 The panel is named.** `aria-label` carries the title, and the visible heading says the same
words. A panel with no name is a panel a screen reader announces as "dialog". [DOM]

**R1.3 The panel never exceeds the viewport.** At 390 the panel's box is inside the viewport in both
axes: no part of it, including its shadow's box, extends past `innerWidth` or `innerHeight`, and the
close control is fully visible. [DOM measure + capture]

**R1.4 Content scrolls inside the panel, not behind it.** With content taller than the panel, the
panel's body scrolls and the page behind does not move. [DOM measure: the body's `scrollTop` stays 0
while the panel body's rises]

**R1.5 The scrim covers the page and closes the drawer.** Clicking anywhere on the scrim closes it,
and the scrim is present in both themes and readable as a scrim rather than a tint. [B + capture]

**R1.6 Escape closes it.** Escape closes the drawer from anywhere inside it, and does not close
anything else behind it. [B]

**R1.7 A destructive drawer does not close on a backdrop click.** When the drawer is confirming a
destructive action, a scrim click does nothing and the scrim says so; only the cancel control and
Escape dismiss it. A cashier's palm should not dismiss a delete. [B]

**R1.8 Side is logical, never left or right, and the close control follows it.** `side="start"`
places the panel on the inline-start edge in both directions, and `side="end"` on the inline-end
edge; no physical class decides it. The close control sits at the panel's inline-end corner in both
directions, so a reader's hand reaches the same relative place whichever side the sheet came from.
[source + capture in both directions]

**R1.9 (SUPERSEDED at 332d75f) Width is a token.** The panel's width comes from a token and a declared
prop, not a literal `w-72`; at 390 the phone form is a full-width sheet with the app's own margin. No
literal pixel width in the primitive. [source + gate]

> Superseded before the build, at 332d75f, with the reason: "a full-width sheet" describes a panel
> flush to the edges, and a panel flush to all four edges reads as a page rather than as something you
> can dismiss - it kills the scrim, which is the only affordance that says "tap here to close". The
> criterion was written badly; the build was made against R1.9a instead.

**R1.9a One primitive, two placements, and a width that is a token.** At 390 the panel is a BOTTOM
SHEET: inset from the inline edges by the app's page margin, flush to the bottom, top corners rounded,
capped at about 85vh so the scrim stays visible above it. From md up it is a side panel whose width
comes from a `width` prop, because a confirm, a filter panel and a navigation sheet are three widths
and one value for all of them is the same mistake as the single hard-coded 320 that put the panel off
the screen. The placement is chosen by WIDTH, not by the caller: a caller that had to pick would get
it wrong on one of the two screens. [source + capture at both widths]

**R1.10 The current item is marked for everyone.** An item marked `current` carries
`aria-current="page"` and is visually distinguishable in both themes without relying on colour alone.
[DOM + capture]

**R1.11 Focus moves in, stays in, and comes back.** [B] On open, focus lands inside the panel; Tab
and Shift+Tab cycle within it and never reach the page behind; on close, focus returns to the element
that opened it. [B]

**R1.12 The page behind is inert while open.** [B] Body scroll is locked, and nothing behind the
scrim is reachable by keyboard or by a screen reader's virtual cursor while the drawer is open.
[B]

## Criteria this round does not cover, stated so nobody assumes they are met

- **Reduced motion.** There is no transition in the primitive yet; if one is added, it must respect
  `prefers-reduced-motion` and that becomes a criterion rather than a courtesy.
- **Nested drawers.** A drawer opening a second drawer is not a case this round judges. If a screen
  needs it, it is a round of its own, because the focus trap and the scrim both have to answer for it.
- **Print** is round seven's, not round one's.
