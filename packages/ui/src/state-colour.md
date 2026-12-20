# A state must survive greyscale

A colour that marks a state - danger, warning, success, a depleted badge - has to separate from the
neutral ink it sits beside by **luminance**, not only by hue. Checked by
`tools/design-rules/check-state-contrast.mjs` against the tokens in `apps/web/src/app/globals.css`, at a
3:1 floor, in both themes.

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

## The inventory it found

42 pairs measured across the two themes, **39 below 3:1**. Every state token in the product is within
3:1 of every neutral ink by luminance - so hue is carrying the whole distinction everywhere, not only on
the catalogue. The ratchet records the 39, so a new pair is a finding and the backlog is named.

The specific pair that started this - `--danger` against `--text-faint`, 1.01:1 in light - is in the
table above, and it is worth keeping as the worked example: it is the pair that reads as identical in a
screenshot converted to greyscale.

## Why it matters here specifically

A pharmacy counter is read fast, at a glance, by someone who has been looking at the same screen for nine
hours. Hue-only state is the first thing that stops working, and it stops working silently - the screen
looks correct to whoever built it.
