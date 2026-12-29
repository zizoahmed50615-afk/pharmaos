# No state is carried by colour alone

A state carries a **label or an icon**. Colour reinforces it and never informs.

## Why this is the rule and not a palette

A palette cannot do this job, twice over.

1. Five semantic colours pairwise 3:1 apart need a luminance spread of **3^4 = 81**. The WCAG formula
   tops out at 21:1 (black on white), so no palette of five exists - and none of four either
   (3^3 = 27 > 21).
2. These are **inks on a white page**. AA text needs 4.5:1 against white, which caps relative luminance
   at 0.183; inside that band the widest ratio available is 4.66:1, which holds two 3:1 rungs and not
   three. So among states that are readable as text there are at most **two luminance levels for all
   five semantics**.

Measured on the shipped palette: warning/success **1.03**, info/neutral 1.15, danger/success 1.47,
danger/warning 1.52, danger/neutral 1.57, danger/info 1.81, success/neutral 2.30. Under simulated
deuteranopia danger/warning collapses to **1.04** and warning/success rises to 1.72 - the pairs reorder,
so hue alone does not even keep its own ordering.

And the till prints in greyscale, where every one of those pairs is identical by definition.

## What this costs

Nothing visually. **This repaints nothing** - no hue changes, no token changes. It is one change in the
state primitives plus a guard, not a design reset.

## The guard

`tools/design-rules/check-state-shape.mjs` finds a JSX element that carries a state colour
(`text-danger`, `bg-success`, `border-warning`, and their soft variants) and has nothing inside it to say
what the state is. A decorative dot or a filled background on its own is a colour-only state with more
pixels.

An `aria-label` or a `title` counts as a label for a screen reader; it does **not** fix greyscale print,
which is why the guard's ratchet records the sites that still rely on one rather than treating them as
done.

## The inventory, and the false positive that produced it

The first run flagged two sites, both the online/offline dot in `components/topbar.tsx` and in
`app/(app)/page.tsx`. Both were CORRECT: each dot is an `aria-hidden` accent inside a paragraph whose text
already says «متصل» / «غير متصل». A guard that fails on correct code gets switched off, so the detector
changed rather than the code - the question is not "does this element have a child" but "does its parent
say what the state is", and a sibling expression or a run of letters answers it.

With that fix the inventory is **zero**. The product has no colour-only state that a person reads: the
decorative dots sit beside their own words, which is exactly the shape this rule asks for.

## The lesson this check taught about itself

**A detector is the question it asks, and a question narrower than the rule is a detector that will be
argued with rather than obeyed.**

Three guards failed on correct code on 2026-12-18 - the register check on «يعني», the bidi plant on digits,
and this one on two dots that sat beside their own labels. All three asked a question narrower than the rule
they stood for. All three were fixed by changing the question, not the code.

That is why the self-test here is six cases and why four of them must stay CLEAN: a colour-only state with no
label anywhere (the one case that must fire), a dot beside its own label, a dot beside a word, a state with
its text inside, a state with an icon inside, and a state that names itself with an `aria-label`. A guard
that has only been shown to fail has been shown to half of what it needs.

## The boundary is a rendered fact, not a token fact

A token can promise 3:1 and the screen can still paint less. `--border-control` is #5b6b85 in dark,
which is 3.28:1 against the card #111827, and a 1px ring drawn from it measured 2.92:1 at best - and
1.78:1 on the «نفدت» pill in the batches modal - on a 1x screen.

The reason is rasterisation, not the token: a 1px stroke on a box whose edge falls between device pixels
is spread over two columns at ~50% each, so neither column carries the token's value. Measured in Chrome
at device scale 1, five offsets:

| stroke               | best column | what it is                                                               |
| -------------------- | ----------- | ------------------------------------------------------------------------ |
| 1px border           | 2.92:1      | the token diluted by antialiasing                                        |
| 1.5px border         | 2.92:1      | Chrome rounds border widths to whole device pixels, so 1.5 is silently 1 |
| 1px inset box-shadow | 2.92:1      | the same rasterisation as a border                                       |
| 1px inset outline    | 2.92:1      | the same                                                                 |
| 2px border           | 3.28:1      | two full columns at every offset tested                                  |

Any interval of two device pixels contains a whole column at every fractional offset, which is why 2px
is the smallest stroke that is guaranteed to land one. The badge ring is 2px for that reason.

The target is a cheap pharmacy PC at 1x, not a retina laptop: a ring that reads 3:1 at 2x and 1.8:1 at
1x is not fixed. **A boundary is measured at the device scale the screen runs at.** The token-level
contrast gate cannot see this - it compares two colours, and both colours were right.
