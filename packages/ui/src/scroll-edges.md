# The fade at the edge of a scrollable surface

Any surface that caps its height and scrolls inside it has to say that it continues.
A fade at the clipped edge says it without a scrollbar, which is invisible on a touch
screen until it is touched and is noise on a 230px desktop panel.

## The rule

- **A fade may dim only content the container has already clipped.** Its depth is the
  height of the partial row at that edge, not a band chosen in advance.
- **It stops at the first complete row.** A row that is wholly visible is text someone
  is meant to read, so the mask never reaches it.
- **No clipped row, no fade.** At the start of the list the top edge is bare; at the end
  the bottom edge is bare. A fade where nothing is cut is a claim about content that does
  not exist.
- **The band is a cap, not a size.** `FADE_BAND` in `popover.tsx` is the tallest a fade may
  be. A row clipped by four pixels is faded by four pixels.

## Why it is worth a rule rather than a judgement each time

The Popover shipped a fixed 32px band over a scroll container whose rows are taller than
that. When a row was clipped by a few pixels the band covered the whole of it and part of
the next, and a rendered sentence sat at about 1.9:1 - faint enough to read as a smudge
rather than as "there is more above", and heavy enough to look like a text colour that had
gone wrong. Nothing in the criterion list caught it, because every criterion asked whether
the panel could be read, and this was a state nobody had scrolled to.

The measured contrast floor applies to fully-visible rows. A row cut by the container's own
boundary is a cue, not a line of text, and the sweep cannot tell a mask from a lighter text
colour - so this is a rule about geometry, which the instrument can see, rather than a
contrast number it cannot.

## Where it applies

Every capped scroll region in the system: the Popover's list, the Drawer's body, a table
inside a card, a select with a long option list. One implementation to read
(`measureEdges` in `popover.tsx`), one place to change it.
