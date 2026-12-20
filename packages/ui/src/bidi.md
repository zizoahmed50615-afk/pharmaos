# Bidi: what reverses, what does not, and how to check

Written 2026-12-16 after the same mistake was made twice in one night, in both
directions. Read this before wrapping a value in `<Ltr>` or before deciding a
row "looks fine".

## The rule

A run reverses only when it contains **no strong left-to-right character**.
Digits and neutrals (hyphen, dot, colon, slash, comma, space, parentheses) take
their order from the surrounding paragraph. One Latin letter anchors the whole
run and no primitive is needed.

- `LIC-2026-004417` is safe: the letters anchor it.
- `512-345-678` is not: printed in an Arabic paragraph it came out `678-345-512`.
- `2026-12-16 03:41` is not: it came out `03:41 2026-12-16`.
- `3,000.00` inside a plain Arabic cell is safe: digits and one comma stay one
  number run, and the comma holds its place.
- `#f1f5f9` is not: the hash is neutral and lands on the wrong side.

So the at-risk set is exactly: **values made only of digits and neutrals** -
tax registration numbers, national IDs, batch numbers, barcodes, ISO dates and
times, phone numbers written with spaces or hyphens, invoice sequences without
letters, serial numbers.

## The reading-order test

Isolation is not a licence to make a row look English. A money pair is
`amount` then `unit` in Arabic, and in an RTL paragraph the first logical
element sits at the **right** edge. So the correct printed row has the number
on the right and the currency to its left.

To check a row, read it **aloud from the right edge inward, in Arabic, and write
down what you said**:

- `124.50 ج.م` (number right, unit left) reads "مية وأربعة وعشرين جنيه وخمسين".
  Correct.
- `ج.م 124.50` (unit right, number left) reads "جنيه مية وأربعة وعشرين". Wrong.

An earlier attempt at this wrapped `amount + currency` in one `<Ltr>`, which
forced the pair into English order and made the currency's own two halves
reverse (`م.ج`). Wrapping the pair is the mistake; the pair is not an LTR run.

## Text is clipped at the end of its own direction, not the cell's

`text-overflow: ellipsis` puts the ellipsis at the end of the line, and "end" is
decided by the element's own `direction` - not by the paragraph it sits in. So a
Latin value in an RTL cell loses its **beginning**: the catalogue printed
`…icillin + Clavulanic acid` for `Amoxicillin + Clavulanic acid`, and `…ol +
Pseudoephedrine` for `Paracetamol + Pseudoephedrine`. For a combination drug the
prefix is the identifying part, so the reader is left with the half that names
nothing.

Every element that can clip or ellipsise declares the direction of its content,
not the direction of the table: `dir="auto"` on the truncating element, which
resolves from its first strong character and so stays right for a column that
holds Arabic on one row and Latin on the next. Do not put `dir="ltr"` on a
column that may hold Arabic, and do not rely on the container to decide.

### dir="auto" resolves from the FIRST strong character

`dir="auto"` does not look at how much of each language an element holds; it takes
the direction of its first strong character and applies it to the whole element.
A line holding a Latin ingredient and then an Arabic maker therefore becomes a
Latin paragraph, and the Arabic inside it wraps by Latin rules - which broke
الإسكندرية from للصناعات الدوائية across two lines, where the Arabic reader sees
two unrelated fragments.

So one element holds one language. Where two values of different directions share
a line, give each its own run with its own `dir="auto"` and let the layout wrap
them as units.

The same rule kills the separator between them: a dot between two runs that wrap
independently stays behind at the start of whichever one did not move, so it ends
up labelling nothing. A separator only means something inside a run that wraps as
one.

### How a direction fix is proven

Take the attribute off and measure again. Same page, same rows: with
`dir="auto"` the clipped cells report `direction: ltr` and the ellipsis sits at
the right; with it removed the same cells report `rtl` and the ellipsis moves to
the left. A direction claim that was only ever measured with the fix in place has
not been measured.

## A count against a maximum is one value, and it is isolated

Found 2026-12-18 on the recovery page, in a frame of the page we had just given a
dark theme: the backup-key counter printed «64 / 0 حرف» on an empty field. It
says sixty-four of zero, which is the opposite of true - it reads as full when
nothing has been typed.

The mechanism is the one above, with a detail worth naming. The source said
`0 / 64` with spaces around the slash, and those spaces are what break it: a
slash directly between two numbers (`0/64`) is a common separator and keeps them
one number run, but a space on each side ends the run, so the two numbers are
resolved separately and take the paragraph's direction - and in an Arabic
paragraph that reverses their order. The colon in `02:00`, on the same page, has
no spaces around it and is safe for exactly that reason.

So a counter is not "a number", it is a **pair**, and the pair is the run:

```html
<bdi dir="ltr">0 / 64</bdi> حرف
```

The unit stays outside the isolation, in the paragraph's direction - wrapping
`0 / 64 حرف` whole would force the Arabic word into Latin order, which is the
mistake the money pair already taught us. In React the same shape is
`<Ltr>0 / 64</Ltr> حرف`.

How to check one: type into the field and read the counter at **zero, partway
and full**, and read it in that order. A counter whose numbers swap shows it
best at zero, because zero against a maximum is the state that says something
the opposite of what it means. If the two numbers are equal, the swap is
invisible and the frame proves nothing.

## What to do

- Wrap the value, never the label, and never the value plus its unit.
- Keep `amount` before `unit` in the source. Do not reorder the DOM to get the
  picture you want.
- A pure number (`84.00`) needs no wrapper; a digit-and-neutral code does.
- Print media is where this shows. Capture under
  `Emulation.setEmulatedMedia({ media: 'print' })` and read the image; a DOM
  attribute assertion does not prove what a printer receives.
