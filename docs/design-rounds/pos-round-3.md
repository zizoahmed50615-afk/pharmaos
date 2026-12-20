# POS, design review round 3

## The programme this sits in

The charter now names a subject for each of the eight rounds. Rounds 1 and 2 were general
passes run before that taxonomy existed, and they are recorded where their evidence belongs
rather than relabelled as if they had been run to it:

1. Basic visual review - closed at `6d28cc8`, evidence in `pos-round-1.md`.
2. UX flow and responsiveness - closed at `d7a93ad` with the reviewer's table over 44 frames.
   This is the round that produced the three 390 defects: the undo bar above the viewport,
   the failure reason lost to the scroll, and the parked dialog clipped as a table.
3. **RTL, Arabic and theming** - this round.
4. Spacing, borders, padding and typography.
5. Responsiveness as a dedicated sweep at 390, 768, 1024 and 1440, rather than the incidental
   390 findings that round 2 happened to produce.
6. Accessibility and performance - the top-menus measurement loop, reduced-motion behaviour
   and focus-ring contrast get their own pass here instead of surfacing by accident.
7. Consistency with the design system.
8. Final polish.

A round that finds nothing writes zero and the reason. A round that manufactures findings to
justify itself makes all eight worthless.

## Carried in from round 2, closed first

These close before round 3's own subject, so nothing sits suspended between rounds.

- **S6 at 390 declares no scroll.** The frame is captured at a scroll position the pack does
  not state, so it cannot be scored as a first-screen view. Fix: record `scrollY` and the
  document height in every pack, and capture S6 at rest.
- **No frame renders the multi-unit shortage sentence.** The guard test asserts 29 قرص and 2.9
  strips as figures; whether the page leads with the dispensible unit is unverified, and that
  is the number a pharmacist acts on. Needs its own capture.
- **The harness watermark is painted inside the capture** at 390, bottom right. It hides no
  control in the frames checked, but an instrument that can hide one is not an instrument.
  Either move it or assert that nothing under it is interactive.
- **S12's toast no longer carries the rule.** The totals line carries it below `sm`. A message
  with no reader is a leftover: decide and write the decision.
- **The duplicate-rendering detector, proved both ways** (`9529773`). Quiet run: pack written,
  no duplicate, `chromeAtStart 0` and `chromeAtEnd 0`. Planted run: it fires and names the text,
  both paths and both rects. Two things the first attempts got wrong and the code now says:
  a clone dropped into `body` can have a zero box and be filtered out of the scan, so the control
  plants something with a real box; and a killed chrome whose parent never waited becomes a
  zombie that nothing here can reap, so the count is live processes only.
- **The totals-surface exemption is real, measured.** At 390 the probe walks every scroll
  position from 0 to the document height in 25px steps: `max 516`, `21` steps,
  `bothVisibleCount 0`. The narrow header total is on screen for 18 of the 21 positions and the
  bar total for 3, and never both at once. So the two surfaces are one value shown in one place
  at a time, the exemption is legitimate rather than convenient, and the markers stay.

## Round 3's own subject: RTL, Arabic and theming

What this round is for, stated before anything is measured, so a pass means something:

- Every Arabic sentence that contains a Latin run (a code, a phone number, a price with a
  currency suffix, an EGS code with an `EG-` prefix) reads in the right order on screen, and
  the pack says which strings were checked.
- No component relies on a physical direction. Logical properties only, and the icon slot
  keeps directional icons mirrored and object icons not.
- Light and dark resolve through tokens only, and the contrast of every token pair used on
  this screen is measured in both themes at both widths rather than asserted.
- Arabic counted nouns keep their four bands wherever a count is rendered on this screen, and
  a paraphrase of a template is not the template.

The instruments this round needs, none of which are new work: the bidi pack check for rendered
Arabic-with-Latin text (designed, not built), the tab-walk and pack machinery already in place,
and the duplicate detector from the carry-over list.

## Item for the flow lens: the parked sale survives a screen switch, and a dirty tab cannot be evicted

Nothing has verified either behaviour in a running app. What exists is source and unit tests:
`tabs-store.ts` refuses a new tab when every other tab is dirty (and protects the POS tab),
`tab-bar.tsx` gates a dirty close behind a confirm, `pos-cart-store.test.ts` proves the dirty flag
is exactly a non-empty cart, and `tab-bar.test.tsx` proves a dirty tab is _drawn_ dirty. A tabbable
count is not this behaviour, and the harness has no scenario for it — S11 is the parked panel's
pending state, not a half-rung sale leaving the screen.

Two captures, and the round does not close without them:

1. Two lines rung up, navigate to the prescription screen, come back: both lines still in the cart
   and the tab still dirty.
2. The tab bar filled to its limit with every other tab holding work: the refusal captured.

The second is the more important of the two. Surviving a screen switch is the easy half — a cart
store that never unmounts passes it by accident. The refusal is the half that fails silently: if
that branch is unreachable in the running app, a pharmacist loses a sale and nobody sees an error.
If only one of the two can be captured this round, capture the refusal.
