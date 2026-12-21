# A state must survive greyscale

A colour that marks a state - danger, warning, success, a depleted badge - has to separate from the
neutral ink it sits beside by **luminance**, not only by hue. Checked by
`tools/design-rules/check-state-contrast.mjs` against the tokens in `apps/web/src/app/globals.css`, at a
3:1 floor, in both themes, on the pairs a screen paints.

## The incident

On 2026-12-18 the catalogue lane measured the out-of-stock count against the quiet ink a non-zero count
uses: **1.01:1 in light** - rgb(220,38,38) against rgb(100,116,139) - and 1.53:1 in dark. Two colours
with almost the same luminance. To a reader with deuteranopia, and in greyscale, they separate by
nothing at all.

The page had explicitly decided "out of stock is the one number a pharmacist must see without reading
it", and then implemented that decision in hue alone.

## The rule

For every state token, the luminance contrast against the neutral ink it is used beside is at least
**3:1**, in both themes. 3:1 and not 4.5:1 because these are not body-text pairs: 3:1 is the WCAG floor
for a non-text visual difference, and it is the number that makes the pair survive greyscale.

**The answer to a failure is a shape, not a different red.** Fill, outline and hue - which is what the
catalogue page did with a filled pill. Changing the red to a darker red moves the problem to the next
screen that pairs it with a different neutral.

## What this check is not

It is not the contrast gate. That one measures a foreground against its **background**. This one measures
two **foregrounds** against each other, which neither the contrast walk nor the control-boundary check can
see. A state that only works in colour is a state half the readers do not have.

## What the check measures now (changed 2026-12-21)

The first version of this check paired every state token with every neutral **text** token: 42 pairs,
39 of them below the floor, all recorded in a ratchet. That is ink against ink, and no screen paints
`--danger-ink` on `--text-muted` - the population was the defect, not the palette. It was also
unfixable by moving a colour: in the light theme a colour needs luminance 0.366 to clear 3:1 against
`--text-muted` and 0.300 to stay 3:1 on the white page, and the intersection is empty, so every value
that "passed" would have been a mark nobody can see.

So the check measures the pairs that render, at the same 3:1 floor:

1. every state token against the grounds the app paints on (`--panel`, `--page-bg`);
2. every state ink against its own soft ground (the badge pair);
3. every state mark inside a line of neutral ink, harvested from the sources with the file and line
   named - it passes at 3:1, or by carrying a shape that separates the states with the colour off
   (`apps/web/src/components/state-dot.tsx` declares one shape per state and the check reads it);
4. a state token that nothing paints, a state class the check cannot resolve, or a harvest that finds
   no adjacency at all fails the run. A scan that matches nothing is not a pass.

The ratchet is gone with the population that needed it. The shapes are the reason it could go: a
filled disc, a hollow ring and a filled square stay apart in a greyscale frame, where a green disc and
a red disc at 1.06:1 never did.

## Why it matters here specifically

A pharmacy counter is read fast, at a glance, by someone who has been looking at the same screen for nine
hours. Hue-only state is the first thing that stops working, and it stops working silently - the screen
looks correct to whoever built it.
