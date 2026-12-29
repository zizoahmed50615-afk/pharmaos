# Reading a capture, and measuring one

Six defects in one night came from the same shape: an instrument that could not
see the thing it was asked about, and reported a confident zero. They are
recorded here together because the fix is always the same - make the instrument
able to see it - and never "trust the zero".

## The six

1. A filter for `button` missed every tile that was a `<span>`.
2. A visibility check accepted a 1px `sr-only` box as a visible element.
3. A search for حرِج missed حرج, because the text carried a kasra.
4. A search for `.2xl\:flex` missed the real rule `.\32 xl\:flex`, because CSS
   escapes a leading digit.
5. A probe collected `a, button, [role=button], li, div` and then skipped any
   element containing an `a` or a `button` - which deleted the soon tiles, the
   exact things it was asked to find, and returned zero. **A probe that filters
   by the property it is trying to measure is not a probe.**
6. A human read a 14px TrendingUp glyph as two Arabic letters and reported a
   broken label. The label was right; the icon was the defect.

## What to do instead

- Count from the source of truth when one exists: the tile list is
  `home-tiles.ts`, not the DOM of one screen. The DOM tells you what rendered;
  the file tells you what exists.
- When a count comes back zero, first ask whether the instrument could have seen
  the thing at all - then make it able to, and watch it go non-zero on a case you
  know is there. A gate is not trusted until it has been seen going red for the
  right reason.
- Unescape, normalise and read the same encoding the browser reads before
  comparing strings.

## The checklist item (mechanical, so it can fail)

For every control in a capture, name the destination it leads to **from the
code**. A control whose destination cannot be named is either unwired or being
guessed at, and both are findings rather than a pass.

Worked example: the home screen had 34 tiles; 9 had an `href` whose route existed,
25 had `href: null`. Nobody had written that down, so every review of every
capture passed over 25 controls that lead nowhere. Naming the destination takes
one grep per control and turns "does this look right?" into "what does this do?".

## A tile is wired only when the destination arrives in the state it promises

"The href resolves" and "the screen shows what the tile said" are two different
tests, and only the second is the real one. عرض المبيعات pointed at /reports and
was still a lie, because the reports screen kept its tab in component state and
would have opened on whichever tab happened to be first. The fix was to make the
destination accept the state (?tab=sales), not to declare the tile wired.

So when wiring a control: follow the link, and check that what opens is what the
label promised. If it is not, the destination needs the state as an input before
the control is live.

## A fixture is a claim about the screen

Three of the blind spots tonight had one cause: the fixture was the default and
the default was empty.

- `super_admin` was hardcoded, so no permission state had ever been rendered and
  a whole class of "the tile is missing" defect was invisible.
- The soon tiles were never drawn as anything but the same grey pill, so a dead
  tile and a live one were indistinguishable in every capture.
- The sale screen had only ever been captured with an empty cart, so every review
  of its totals bar, its line columns, its discount row and its insufficient-stock
  state was a review of nothing.

So: every screen that exists to show data gets a populated variant seeded from
the real store - `HARNESS_CART` and `HARNESS_ROLE` are the first two - and every
capture review opens by asking what is on this screen and whether that is the
most it will ever hold.

A screen reviewed empty is a screen that has not been reviewed, and a green check
on an empty screen is the same confident zero as a filter that cannot see the
thing it measures.

### The other half: an invented fixture is worse than an empty one

An empty fixture shows you nothing. A wrong one shows you something that is not
there, and it is believed, because it looks like data.

The catalogue's English trade-name column printed Arabic, and the reading was
"the product is populating `trade_name` from the Arabic field, or the column is
mislabeled". Both were wrong. The shipped catalogue carries `trade_name_en` and no
Arabic name at all, and the fixture written that morning had put Arabic in the
English field for six of eight rows. The capture reported the fixture faithfully.

So a fixture is data the product would plausibly produce: populated, shaped like
the real response, and never invented to fill a column. When there is no real
response to copy, the fixture stays empty and the column does not appear.

And when a capture shows something strange, the first question is not "what is
wrong with the product" but "could the fixture have put that there". Look at the
fixture before the code.

## An instrument that fails toward looking diligent is the worst kind

Every other instrument failure tonight under-reported: the filter that could not see
the spans, the selector that missed the divs, the type read instead of the route.
An under-report at least looks like a gap, so somebody investigates it.

The field-association gate over-reported. Its first version cut each control's
opening tag at the first ">", which is inside an arrow function in `onChange`, so a
control whose `aria-label` came after its handler read as unlabelled. It reported
108 when the real number was 92 - wrong in the direction of looking thorough, which
is the one direction nobody checks, because a bigger number reads as a harder
worker.

So when an instrument reports a number, ask which way it could be wrong before
believing the number. A count that flatters the instrument is the one to re-derive
by hand.

## Before concluding something is absent, name where you looked

"It is not in the standard location" is a statement about the search, not about
the machine. Seven of these have been recorded and the seventh was the most
expensive: an agent looked for a Postgres server in /usr/lib/postgresql, found
only the client tools, and reported that no API test could run in this
environment. There was a Postgres 17 build, a Python 3.12 and a working pytest
sitting in /tmp the whole time. Hours of work were planned around a green light
that did not exist, and then the tests ran in eight minutes.

So when a check comes back "not available", write down the paths you searched and
why that is where the thing would be. If the answer is "the usual place", the
search has not been done.

Two environment notes for the QA database on this machine, because both cost a
run to discover:

- `pg_ctl` needs `-o "-p 55444"`. A bare `-p 55444` is not the port flag and it
  fails with `exec: 55444: Permission denied`.
- A stale `/tmp/pgdata/postmaster.pid` from an earlier session has to be removed
  before the server will start, or pg_ctl reports that it could not start and the
  log shows only the previous shutdown.

And one that is an environment defect rather than a workaround: the system
`pg_dump` is 14.25 while the server is 17.11, so `tests/test_backup.py` fails four
tests with "server version: 17.11; pg_dump version: 14.25". Put
`/tmp/pgb17/bin` first on PATH. Anyone who runs the suite without that PATH gets
four red tests whose reason has nothing to do with backups.

## When a sticky or fixed element appears to leak, find its padding box first

A sticky element's `bottom: 0` resolves against its scroll container's **padding
box**, not the viewport. The shell's scroll container carries `p-6`, so the sale
screen's totals bar stopped exactly 24px short of the viewport edge and the cart
scrolled visibly through that strip - a red insufficient-stock row appearing
under the pay button.

A negative margin does not fix it: a negative margin does not move a stuck
element. The offset has to go negative (`-bottom-6`), and the comment has to name
the padding it cancels, because the two are now coupled: change the shell's
padding and the offset must change with it. The better fix is to take the bottom
padding off the scroll container and give its last child its own spacing, so
there is nothing to keep in sync.

## The stamp is the instrument

A capture is evidence only when its stamp names a clean commit. A stamp reading
`<sha>+dirty` means the pixels came from a tree that was not the commit - so the
picture cannot be used to prove the commit. Commit first, then shoot.

## Reading a capture

Look for whether the thing behind the control exists, not only at how the
control looks. Every capture for weeks showed the home screen's soon tiles as
though they worked, and nobody asked what was behind them, because the review was
reading alignment and colour. A dashed border now says "not built" in the
picture, which is the cheapest possible fix for a reviewer's blind spot: make the
state visible in the artefact being reviewed.

A picture and a report can disagree, and neither is automatically right. The way
to settle it is to measure the thing, not to look harder at it.
