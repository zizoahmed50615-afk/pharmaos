# Point of sale: eight review rounds

**History note.** The repository that held this work was lost on 16 Dec 2026: the
checkout that owned the worktree was deleted during a disk cleanup, taking every
commit made that day with it. The tree survived and was rebuilt as a commit chain
from the per-commit archives in /downloads, in the order the archives were made, one
commit per archive, on branch `feat/ui-plan-replay`. The hashes cited below are the
rebuilt ones, and each reconstructed commit carries its original hash in its message
(`(recovered from archive pharmaos-<old>.zip; original commit <old>)`), so a reader
can follow either. Two consequences to know before checking anything: the commit
`29088b1` named in round 1 predates the archives and has no reconstruction - the
change is in the tree and cannot be verified commit by commit; and four commits made
after the last archive (the atomicity test, the suite manifest and its two follow-ups)
are present in the recovery commit `adf2c95` rather than as individual commits.
Nothing was pushed at any point, so the remote is unaffected.

Lenses are the owner's eight headings, in his order, one per round:

1. basic visual review
2. user experience and usage flow
3. RTL, Arabic and theming
4. spacing, borders, padding and typography
5. responsive and different devices
6. accessibility and performance
7. consistency with the design system
8. final polish and world-class quality

## Method and its limits, stated once here rather than repeated in every round

- Skill: `design-hill-climb`, metadata version 0.1.0, updated 2026-11-05, from
  `jernejk/jkstack` at `skills/design-hill-climb/SKILL.md`. Fetched 2026-12-16,
  because it is not installed in this environment.
- The skill's own round cap is 4 and its stop rule is "bar reached". The owner
  requires 8 rounds per page, so rounds 5 to 8 are past the skill's cap. They run
  because he asked for them, and each says which lens it was.
- The skill requires fresh independent reviewers from a different model family
  than the builder. This environment provides a separate agent with fresh
  context, but the same model family. Every round records that as
  "independent reviewer, separate agent, same model family" rather than claiming
  a cross-family review that did not happen.
- Captures come from a clean commit. The commit is named in each round.
- The builder's own observations are written down BEFORE the reviewer's findings
  arrive, so the two lists can be compared rather than merged.
- Two instrument rules were earned on the same afternoon, one by each side. The builder's:
  a capture instrument that types into a live form is doing what a cashier does, including
  the parts that commit - pressing Enter in the scan box adds a line to the sale. The
  reviewer's: a rect per stop, and a row band before any two stops are compared, because a
  flat list does not know where one row ends.
- A probe that renders is not a probe that typechecks. A fixture change made a seeded
  cart line's packaging level a label instead of a number; the harness build does not
  typecheck, so the probe rendered, measured a populated unit select and reported it, and
  only `check:all` caught the three type errors afterwards. Any change to what the harness
  renders is measured and then gated, in that order, and the gate's verdict is the one
  that counts.

---

## Round 1: basic visual review

**Provenance, read this before any number below.** Every measurement taken before
commit 2957c86 came from a render that was not the render in its capture: a separate
Chrome launch, same page and width, but a different process with no stamp tying it
to a commit. Three of those conclusions have been re-taken in the capture's own tab -
the top-bar intersection table, the icon-order sweep (148 pairs) and the shelf track
and row heights - and all three held. The probe expressions now live in one file,
`harness/probes.mjs`, and the gate, the sweep and the capture pipeline all run that
same copy, so a number and a picture can no longer come from different pages. What to
distrust in this log: any number whose row does not name the commit it was measured
at, because before this paragraph none of them did.

- Commit: 29088b1 (clean) - archive missing, change present in the tree, not individually verifiable
- Captures: `/downloads/pos-round1-1440.png`, `/downloads/pos-round1-390.png`
- Light theme, 1440x1000 and 390x844.
- Harness: `apps/web/harness/entry-pos.tsx` - a real render of
  `apps/web/src/app/(app)/pos/page.tsx` with the POS endpoints answered from a
  fetch shim carrying representative data: Arabic names with strength and pack
  size, one item at zero stock, one with no shelf location.
- Subject sent to the reviewer, one line: the point of sale with three search
  results showing, the cart empty, and the totals bar at zero - the resting state
  a cashier meets between sales.

### Builder's observations (written before the reviewer's findings)

1. At 1440 the results dropdown clips its own last line: "ابحث بالاسم أو
   بالباركود..." is cut at the dropdown's bottom edge, so the hint is unreadable
   exactly while the list is open.
2. The dropdown covers the cart panel and the keyboard-hints card beneath it. A
   dropdown over content is expected; what is not is that the resting 1440 state
   then shows less of the page than the viewport has room for.
3. The keyboard-hints bar at the bottom is small and faint against the page
   background - it is the densest text on the screen and the lowest contrast.
4. The page occupies roughly half the viewport height at 1440; the bottom half is
   empty while the cart is a short panel.

### Reviewer findings

Independent reviewer, separate agent, same model family. Given the two images and
the subject line only - not the builder's observations, not the harness, not the
commit.

1. The pay button's label is close to unreadable at both widths: grey on saturated
   blue, about 1.4:1. The primary action is the least legible text on the page.
2. The out-of-stock product looks exactly like the in-stock ones; the only signal
   is a small muted "0" well to the left of the name.
3. At 1440 the results panel slices the customer field underneath it: the
   placeholder is cut across the tops of the letters and the field's label is not
   visible at all.
4. The results are not in columns: shelf badge and stock count move with the length
   of each name, and the third row has no pill at all, so its name starts further
   left than the other two.
5. The panel is as wide as the search field and mostly empty at 1440 - a blank
   white sheet over the cart area.
6. The totals bar has three anchors and no grouping: count far right, amount
   centred, pay button far left, with roughly 400px of empty bar either side.
7. The customer chip is nowhere near the customer field: top right, alone in its
   row, while the field is in the bottom left card.
8. At 1440 the page background stops in a hard horizontal line at about 59% of the
   capture, everything below is plain white, and the keyboard legend sits in the
   thin strip above that line.
9. The interactions check row reads as two unrelated halves: the note runs almost
   the full width and the button sits about 900px away.
10. "امسح أول صنف" (scan the first item) in the empty cart and "F2 المسح" (clear) in
    the legend use the same word for opposite actions on one screen; and the
    header's "الفرع" label sits bare between two bordered controls, unclear which
    it belongs to.

Taste, not defects, per the reviewer: the branch select is stretched with a gap
between its text and its chevron; the search field has no icon or label, so with
text in it, it reads as content rather than as an input.

### The reviewer's questions, answered from the code and from measurement

- **Is the pay button disabled with a zero total?** Yes, and the styling is what
  fails. Measured on the rendered page: `disabled: true`, `color: rgb(100,116,139)`
  (`--ink-faint`), `background: rgb(29,78,216)` (`--primary-600`), contrast 1.41:1.
  So the button is disabled, its label fades, and its fill does not - the worst
  combination: it looks enabled and reads badly.
- **Why does the fill not change?** Measured, three probes on real `<button disabled>`
  elements: `disabled:bg-surface` alone renders the surface colour (the rule
  exists); `bg-primary-600` alone renders blue; both together render **blue**. The
  plain utility wins over the disabled variant rule. That is a cascade/layer order
  result, not a missing class.
- **Chip string.** It renders "العميل سأل، غير متوفر", which is a search-state
  string ("the customer asked, out of stock"), not a customer state. The reviewer
  is right that it does not parse as one.
- **Is the sliced placeholder an overlap or an overflow?** Finding 3 is the panel
  overlapping the card below it; the field's own text is not overflowing.
- **Does row 1's blue name and row background mean keyboard-active?** Yes - the
  first row is the selected suggestion, and no focus ring is drawn for it, which is
  why nothing on the screen says "this is where the keyboard is".
- **Does "بلا مكان" mean no shelf location or missing data?** No shelf location
  recorded: the field is nullable and the row prints a phrase rather than a dash.
- **Is the white band the viewport edge or a background that stops?** The page
  background stops; the capture is 1000px tall and the content ends at about 590px.
  It is finding 8, not a capture artifact.

### Systemic finding A: the contrast gate did not cover the primary button

`scripts/check-contrast.mjs` checks a DECLARED list of ten token pairs. The
primary button's own pair - `--on-primary` on `--primary-600` - is not in that
list, and neither is the disabled combination that actually shipped. So the gate
was green while the primary action measured 1.41:1. The gate's own header says a
pair that is not declared is not checked; that sentence was true and nobody read
it as a risk. Fix: declare the pairs the components actually use, including the
disabled states, and watch the gate go red on the current button before fixing it.

### Systemic finding B: finding 4 is the DataTable lesson again

A list whose columns move with the length of its content cannot be read down a
column - the same reason the barcode column left the catalogue. Rows are columns,
not flowing text. The fix belongs in the POS results list, and the primitive that
makes it hard to get wrong is the DataTable built for exactly this.

### What is deferred, and why

Nothing is deferred yet: the ten findings are accepted, and the fix pass for round
1 is the next commit. Round 1 stays open until each one is either fixed with a
before/after capture or deferred with a reason written here.

### Round status

Findings in. Fix pass in progress.

### Finding: the shelf column did not line up (measured, then fixed)

The results list was restructured into columns in `f8a2fe0`, but the two trailing
tracks were auto-width. Measured from the rendered DOM at 1440
(`getBoundingClientRect` on each cell of all three result rows):

| row            | shelf cell     | stock cell |
| -------------- | -------------- | ---------- |
| 1              | 837-873 (36px) | 797-829    |
| 2              | 837-873 (36px) | 797-829    |
| 3 ("بلا مكان") | 874-914 (40px) | 797-866    |

The third row's shelf cell sat 41px right of the other two: a longer cell widened
its own auto track and pushed its neighbour. "بلا مكان" is longer than "A1", and
"غير متوفر" (69px) is longer than "18" (32px).

Fix in `dd2c950`: both trailing tracks are fixed width (`w-14`, `w-20`) with the
content centred or right-aligned inside, and the no-shelf state renders as a
neutral Badge with the same shape as a shelf code rather than bare text. Measured
after: all three rows share shelf cell 885-941 and stock cell 797-877, and the
name column is 270px on all three rows. The fix is structural: a longer
translation or a wider stock number cannot shift the column again.

### Finding: the shelf column aligned horizontally, then stood taller on one row

With the tracks fixed, the third row still wrapped: "بلا مكان" is longer than the
64px track held, so the badge broke onto two lines. Measured on the committed tree
at both widths, via `getBoundingClientRect` on each row and `Range.getClientRects()`
on each badge:

| row | row height | shelf badge           | badge lines |
| --- | ---------- | --------------------- | ----------- |
| 1   | 39px       | "A1", 36px            | 1           |
| 2   | 39px       | "B4", 36px            | 1           |
| 3   | 58px       | "بلا مكان", 56px tall | 2           |

Same numbers at 1440 and at 390. A column that lines up horizontally with one row
standing 19px taller is the same defect on the other axis.

Fix: the no-shelf badge is `whitespace-nowrap` and the shelf track widened from
`w-14` to `w-16` (56px to 64px), which is what "بلا مكان" needs at the badge font
size (measured one-line width 60px). The copy is unchanged - shortening the marker
would have been a product decision, not a layout one. Measured after: all three
rows 39px, all badges one line, shelf cell 885-949 on every row at 1440 and the
stock cell 797-877.

### Correction to the method: every capture so far was shell-less

The page harnesses mount a page on its own. Every capture in this log, and in
every round before it, therefore showed a screen with no top bar and no sidebar.
That is not a neutral omission: the top bar is exactly where the product owner
found two defects by eye at 1440 - icons on the trailing side of their labels, and
two menu items colliding. Eight rounds per page would have run and reported green
on both, because the instrument could not draw the thing the reviewer was looking
at. A harness that structurally cannot see the defect class is worse than a missing
gate, because it produces a confident log.

From here, every round's captures are the page inside the real shell, at both
widths. The shell entry already existed (`harness/entry.tsx`, with the session and
branch fixtures); what was missing was a build targeting it, which is what
`/tmp/harness/dist` now is.

### Top bar at 1440: measured, no intersecting pair

Header box 0-1440 x 0-64. Twelve items, all on one row (tops 8-55), measured with
`getBoundingClientRect`, pairwise intersection tested:

| item          | left-right |
| ------------- | ---------- |
| PharmaOS      | 1304-1424  |
| الرئيسية      | 1232-1292  |
| الأصناف       | 1153-1228  |
| المبيعات      | 1072-1149  |
| المخازن       | 994-1068   |
| العملاء       | 924-990    |
| المشتريات     | 830-920    |
| الحسابات      | 742-826    |
| التقارير      | 668-738    |
| السجلات       | 585-664    |
| إدارة التطبيق | 365-469    |
| user chip     | 16-186     |

Intersecting pairs: 0. At 390 the bar carries two items (كل القوائم 16-60,
PharmaOS 254-374), also 0. The overlap he saw does not reproduce in the committed
tree. The first attempt at this measurement said the opposite - items stacked at
tops 20/39/58/79 - because that build had no stylesheet: the shell entry does not
import globals.css (it expects app.css beside the page), and the file was missing,
so the header rendered as a 146px block. That number was the instrument, not the
product.

### Icon order: declared side checked against the rendered side, and gated

`harness/check-icons.mjs` already compared a declared icon side with the painted
one, but it ran one page at one width, ignored pairs that declared nothing, and was
not part of any sweep. It now takes pages and widths, keeps a ratchet per page and
width, and fails on either: a declared side that disagrees with the render, or more
undeclared pairs than the ratchet allows.

Measured over home, pos, catalog, settings, design at 1440 and 390: 103 pairs, 0
declared-versus-rendered mismatches, 0 undeclared. One pair was undeclared before
this pass - the chevron at the end of the home alert strip - and it is now declared
`data-icon-slot="end"`, which is where a disclosure chevron belongs.

The gate was proved to fire in both directions, not assumed to:
`ICON_CHECK_PLANT=1` (declares leading, paints trailing) exits 1 with 1 offending
pair; `ICON_CHECK_PLANT=undeclared` (paints a pair with no declared side) exits 1
with "no declared side: 1 (ratchet 0)".

Known gap, stated rather than papered over: inside the shell the POS page renders
one icon-and-label pair, because its body needs fixtures the shell entry does not
supply. So the POS sweep currently covers the shell chrome and not the sale screen.
Its own captures still come from the page harness until those fixtures are added.

### POS inside the shell, with a sale on it

The sale screen now renders inside the real shell and can be captured with a cart,
which is what this round needed and what the last one could not show:
`dist/page.html?page=pos&cart=1`. At 1440 the capture shows the top bar, the icon
rail on the right, the sale with three lines, the totals (316.25), the pay button
and the discount row together. At 390 the same screen inside the same shell.

Correction to something I wrote earlier in this programme: I said the shell entry
had no fixtures for the sale screen. That was wrong. `harness/entry.tsx` already
supplies the POS fixtures and already seeds a populated cart on `?cart=1`; the fault
was in my probe URL, which dropped the `page` parameter and rendered the home screen
while I read the numbers as POS. Measured now: with no cart the sale screen renders
its empty state ("السلة فارغة", 459 characters of main text), and with `cart=1` it
renders three lines and three quantity inputs (813 characters). The fixtures were
never missing.

### What the icon gate covers on the sale screen, and what it does not

After the label measurement moved from "a span child" to "the control's own text
node", the sweep covers 148 pairs across five pages at two widths: 0 pairs whose
declared side disagrees with where the icon painted, 0 undeclared.

On the sale screen the sweep finds 11 pairs, all of them shell chrome and none in
the body - and that is a fact about the page, not a hole in the gate: `pos/page.tsx`
uses zero `<Icon` components, so its controls are text-only and there is no
icon-versus-label pair to order. A screen with no icons cannot have its icons on the
wrong side, and saying so with the count is the honest form of that pass.

One pair had to be excluded for a different reason: the brand wordmark is a `<text>`
node inside the logo `<svg>`, so a naive "first text node" reading counts the logo's
own lettering as a label beside the logo. The gate now skips text inside the icon's
own svg, because an icon and a label cannot be the same drawing.

Lint: the harness script grew console output and the warning count moved 53 to 56.
Rather than leave three avoidable warnings in a file this round rewrote, the file
carries a scoped `eslint-disable no-console` with the reason (a command-line gate
reports to stdout, and an invisible report is the failure it exists to stop). The
count is now 46: ten warnings silenced in that one file, none anywhere else, no rule
config changed.

### Provenance of today's measurements, and the two that were re-taken

Every interactive measurement made today came from a separate Chrome launch, not
from the tab that produced a capture: the top-bar intersection table, the icon
sweep, the shelf-track coordinates, the row heights. Same page, same width, same
fixtures - but a different render, with no stamp tying it to a commit, which is the
same fault the reviewer found in the measurement pack one step larger. A conclusion
can be right and its evidence still not stand.

Re-taken in the capture's own tab (`harness/render.mjs` with a named probe, so the
numbers come from the same settle beat, the same viewport and the same run as the
screenshot):

- Top bar, home at 1440 and 390: header 0-1440 x 0-64 at the wide width, twelve
  items on one row, intersecting pairs 0 at both widths. Unchanged from the earlier
  reading.
- Icon order, home, pos, catalog, settings, design at 1440 and 390: 148 pairs, 0
  declared-versus-painted mismatches, 0 undeclared. The same totals the gate
  reported from its own render, now measured in the render each capture came from.
  POS contributes 10 pairs at 1440 and 0 at 390, all chrome; its body still has no
  icon-and-label pair because the page uses no Icon components.

The probe expressions moved into `harness/probes.mjs` as real functions stringified
at import time, so the gate, the sweep and the capture run one copy of the code and
no shell quoting layer sits between them. An earlier attempt passed the expression
through the environment and the page received a syntax error, which the pipeline
reported as "Uncaught" - the instrument failing toward looking empty again.

### The shelf track, re-taken in the capture's tab

The shelf fix was measured with a separate launch, so it was re-taken with the
pipeline's own probe (`HARNESS_PROBE_NAME=shelf`), which types into the sale's scan
box, waits for the debounced search and then reads the rendered rows in the same tab
that takes the screenshot. The shell's search fixture also had to carry the reviewed
state before it could: it now returns the same three rows as the page harness - two
with shelf codes, one with none, one out of stock - including each row's own
available quantity, because without it every row rendered as out of stock and the
re-take would have measured a different screen.

At 1440 and at 390, three rows: every row 39px, every badge one line, and the shelf
cell identical on all three rows (857-921 at 1440, 125-189 at 390) with "بلا مكان"
in the same track as A1 and B4. The conclusion holds. The coordinates differ from
the ones written earlier in this log (885-949) because that measurement was taken in
the page harness, where the results panel sits at a different width than it does
inside the shell - which is exactly the class of difference that made the earlier
number not evidence.

### Round 1 addendum, P1 and P2

P1-1, the pinned totals bar. The reviewer's claim that nothing scrolls was wrong and
is corrected here with numbers: `main` is the scroll container, overflow-y auto,
scrollHeight 1551 against clientHeight 780, and after scrolling to the end the third
line's quantity input sat at 15-47 with the bar at 500-637. What the screen lacked
was room to clear the bar and any sign that it could. Both are now fixed at the
source rather than by nudging: the page carries bottom padding equal to the bar's
height plus one spacing step (pb-36 below sm, pb-28 above), so the last line always
scrolls clear, and the bar carries a 1px top divider plus a short gradient fade
above it, so a line passing under it reads as "there is more below" rather than a
control sliced in half. No nested scroll area, and the pay control keeps its place
in the lower part of a 390 screen.

P1-2, the unit price at 390. It was hidden by a `max-sm:hidden` on the column, which
left one unlabelled number on the line. It now renders at every width and carries its
own label below sm ("سعر الوحدة : 12.50"), because the header row is hidden there.
Measured in the pack: label and value on line 1 at y440, line 2 at y671.

P1-3, the scan hint. One string cannot fit a 342px field: the long sentence was cut
at "ثم اض" and lost the F3 key, which is the instruction. The narrow field now takes
its own string ("امسح… أو اكتب الاسم ثم F3"), chosen by the same useMinWidth hook the
home screen uses, and the whole sentence including F3 is visible at 390.

P2-5, the blocked-sale sentence. rgb(220,38,38) on rgb(254,242,242) at 12px measured
4.41:1, under AA, on the one line that explains why payment is blocked. It and the
banner above it now use the danger ink token: rgb(153,27,27), 7.6:1.

P2-6, the disabled pay control. It had no border, no shadow and a fill 1.05:1 from
the card behind it. Disabled text is exempt from the contrast rule; a disabled
object is not exempt from being visible, so the primary variant's disabled state now
keeps a 1px border (measured: border 1px rgb(226,232,240) on rgb(248,250,252)).

Still open from the addendum, each measured and not yet fixed, owner this task, next
run: P3-7 the interactions card cut at y=905 with the shortcut legend below it; P3-4
red spent on three delete buttons, and those buttons 12x22px with no border; P3-8 one
condition reported twice, the inline sentence and a 40px banner with no line
reference (now against two blocked lines, not one); P3-9 card insets disagreeing
inside one row (13px, 25px, 17px); P3-10 the unexplained tint on line 1; P3-11 the
1x1 nav span that paints nothing; P3-12 the customer chip string "العميل سأل، غير
متوفر". None of them is deferred - they are queued behind P1 and P2 by instruction,
and the next run takes them in that order.

### An English comment rendered as page copy

The 1440 capture that closed P1 shipped with an English paragraph inside the cart
card. Cause: a four-line `//` comment added above the totals-bar element, in JSX
children position, where a `//` line is a text child and not a comment, so React
printed it. Fixed in apps/web/src/app/(app)/pos/page.tsx by using the `{/* ... */}`
form the rest of the file already uses; the file was then swept for the same pattern
and the remaining `//` lines sit in function bodies or inside a JSX opening tag,
neither of which renders.

Captures re-taken at 3e673f6 and verified by reading them, not the class list: the
page between the cart and the totals cards carries product copy only, and the
measurement packs for both widths contain zero elements whose text holds a run of
three or more Latin words.

Gate: `harness/check-page-text.mjs`, `npm run check:text`. It fails on a Latin-script
sentence on a page whose dir is rtl and lang starts with ar, or on any string from a
list of markers that must never appear (TODO, FIXME, lorem ipsum, agent identifiers,
event-record names). The rule that matters is the first one: an Arabic screen with an
English paragraph is a failure whatever the paragraph says, because a gate that only
hunts the sentence someone already saw catches only the defects already seen.
Proved red before green: HARNESS_PLANT_TEXT=1 injects one English paragraph, the gate
exits 1 and names it; the clean sweep is 10 page-width pairs, 0 failures. Two
exceptions are declared with reasons in harness/page-text.allow.json - the
catalogue's scientific drug names, and the /design route, which is the specimen page
rather than a product screen - and anything not listed fails.

### P3-4 revisited: a 44px target that costs the row nothing

Enlarging the delete control to a 44x44 hit area took 32px out of the name column,
and a medicine name that had fitted beside its shelf code wrapped, pushing the shelf
code onto a second line in all three rows and the page down with it. The fix is not a
smaller target:

- the delete cell has a fixed width (`w-14`), so the size of the control cannot take
  width from the name;
- the button is absolutely centred in that cell, so a 44px target cannot set the
  row's height either;
- the name and its badges sit in one row of their own: the name truncates, the badge
  track does not shrink, so a longer name gives way and the shelf code never leaves
  the line.

Re-taken after the geometry changed, because a pass on the old geometry is not a pass:
at 1440 all three rows share identical column x-ranges - 1153-1179, 949-1153,
887-949, 723-887, 667-723, 597-667, 557-597 - so the reviewer's L1.4 result still
holds; the name and the shelf badge sit on one line at y438; the delete target
measures 44x44 and the row it lives in measures 53px, so the target overflows the row
rather than stretching it. At 390 the rows are flex-wrapped, and one cell differs
between rows (the line total, 113-173 against 113-183) because a longer number is
wider - L1.4 was passed at 1440 and is stated as a 1440 result.

### P3-7: the shortcut legend stays where it is

Decision, with the reason: the legend is reference, not a primary action. Moving it
above the interactions card or hiding it behind a disclosure would cost the screen at
rest more than one scroll costs the user. Measured at 1440x900: main scrollHeight 1039
against clientHeight 801, so the card's lower edge and the legend are 138px below the
fold and reachable by scrolling - reachable, not cut, and the log should use the true
word.

### The name is never truncated, and a rule of mine caused that defect

An earlier instruction here said the name should be the thing that gives way and the
column should never move. Applied to a table of medicines that is wrong: the name is
the identity of the thing being dispensed, and a pharmacist reading a line to hand
over must see all of it. The shelf code is a convenience; the name is not. The rule
is now the reverse of what it was:

- the name never ellipsises - it takes the full remaining width and wraps, and the
  row grows with it (measured at 1440: two lines, 45px of name, row 62px for the
  short name and 135px where the line also carries the stock message);
- the badges keep their own non-shrinking track and align to the first line, so the
  shelf code stays beside the start of the name rather than drifting to the middle;
- nothing clips: at both widths every name reports scrollWidth equal to clientWidth.

What made the truncation visible was not another element taking width. The name
column is 130px wide on every row - the column ranges are identical across the three
rows - and row 1's name happened to fit inside 130px while row 2's was two characters
longer. Nothing else squeezed it; the ellipsis was simply the first name that
overflowed.

This is the second time in this round that a rule written in review produced a defect
in the product. It is recorded here with its reason because the next reader will
otherwise reinstate "let the name truncate" as a good idea. A table of codes wants
truncation; a table of medicines does not.

### S4 heavy: the column allocation, and the deferral with a destination

S4 is the state the matrix calls for and round 1 had never seen: twenty lines, the
first carrying a real 64-character trade name. It is now a harness state (?cart=heavy).

The stepper was the constraint, not the header. Setting widths on the header cells
made the row worse - the name cell fell from 183 to 149px and its text box from 111 to
77px, and the 64-character name went from 5 lines to 7 - because the numeric columns
are not sized by their widest value, they are sized by what their controls cannot
shrink below. Measured: the quantity cell was 163px with an intrinsic minimum of 147px
inside it. That attempt was reverted and nothing of it was committed.

The fix was the control: the two step buttons at the control floor and a field wide
enough for three digits. Measured after: the stepper is 112px (was 147), the quantity
cell 128px (was 163), the medicine cell 216px (was 183), the name's text box 144px
(was 111), and the same 64-character name takes 4 lines at 1440 (was 5). At 390 the
name takes 3 lines and the stepper 145px, because the row is flex-wrapped there and
the stepper sits on its own line.

Four lines for the longest name in the catalogue is not the three the round set as its
pass mark, so it is recorded rather than claimed. Deferred to round 2, the flow lens,
with its numbers: at 1440 the fixed columns consume 31 + 62 + 128 + 62 + 67 + 56 =
406px of a 622px table, leaving 216px for the medicine name; the question for round 2
is whether a line at wide widths should put the name on a row of its own with the
numbers beneath it, which changes the line's reading order and is therefore a flow
decision and not a spacing one.

### P3-8, P3-9, P3-10, P3-11

P3-8, one condition said twice. The inline sentence already names the line and the
shortfall; the banner above the totals repeated a generic error with no subject and no
line reference. It now names them: measured, with two blocked lines it reads "لا يمكن
إتمام البيع: 2 صنف بلا رصيد كافٍ (أموكسيسيلين 500 مجم، فيتامين د 5000 وحدة…)". The
inline sentences stay, because they are the ones that say where.

P3-9, insets inside one row. The cart's table sat 25px from its card edge, the
customer card's field 13px from its own, and the pinned bar's control 17px from the
bar. All three now use the card's own content inset: measured 25 and 25 at 1440 and at
390, for the customer card and the cart table, and the pinned bar carries the same
padding so the pay control lines up with the cart's content.

P3-10, the unexplained tint on line 1. It was the active line, tinted with nothing to
say so. The row now carries a 2px outline in the primary colour, which marks it
without moving a column - a border would have shifted the row's content and broken the
field alignment that was just measured. Verified in the render: the first row computes
outline 2px solid rgb(29,78,216) and the other two compute none.

P3-11, the 1x1 span that paints nothing. Not a defect: it is the `sr-only` "قريبًا"
label on a menu item that is not built yet, and 1x1 with clipped overflow is exactly
what a screen-reader-only label is. It is announced, it is not hidden from assistive
technology, and removing it would take the word "soon" away from the only reader who
needs it. Recorded as intended, with the reason, rather than "fixed".

### Notes from the fresh-install proof, for the next reader

The fresh database (pharmaos_qa_freshproof) is built by apps/api/scripts/reset-test-db.sh
from nothing: 120 migration files on disk, 120 applied, 0 already present, with the
script failing if applied plus skipped does not equal the files on disk. It asserts its
own contract by reading it back: encoding UTF8, collate and ctype C.UTF-8, locale
provider i (ICU), locale ar-EG.

Two gaps in what that proof covers, recorded rather than implied:

- role provisioning is skipped in every run on this box, because the keystore read
  fails without an OS keyring ("OS keyring unavailable while reading DB_APP_PASSWORD").
  The database is therefore exercised as the postgres superuser, and the application
  role the installer creates is never exercised by these proofs.
- the ICU cluster now owns port 55444 and the libc cluster was stopped to free it,
  because the suite refuses any database that is not on 55444 or whose name does not
  contain _qa_. That is a state change in this machine, not in the product, and anyone
  looking for the libc databases later should know where they went.

### Round 2 (flow lens): a fuzzy search hit must not look like the medicine

Consequence of the Arabic search-key measurement (commit 1b59af3 and the recall run
after it). The catalogue and POS search now match on an ASCII key with an explicit
similarity threshold of 0.52, chosen because the worst true misspelling scores 0.538
and the best different-name pair scores 0.500 over 33,033 names from his workbook.

What the threshold cannot do is decide how the result is presented, so that is a
flow requirement for this round, on the POS and the catalogue:

- the result is a ranked candidate list, never a single name presented as the answer;
- an exact match sorts first when one exists, and the exact hit is visually distinct
  from a fuzzy one - a pharmacist must be able to tell "this is the pack" from "this
  might be the pack" without opening it;
- an empty result must be unmistakable, because at 0.52 about 1 in 150 two-slip
  queries and 1 in 300 short-name queries return nothing, and the pharmacist has to
  see that rather than wonder whether the screen is still searching.

Measured, so the numbers are on the record: two slips in one name, 368 of 369 found
(99.7%); one slip in a short name, 282 of 284 (99.3%).

The worked example for this rule, measured on the catalog rather than invented:
typing **بنادول** (a dropped alef) against the stored name **بانادول 500 مجم** scores
0.480 on the whole key - below the 0.52 threshold, so the whole-string layer returns
nothing - and 0.800 on the word layer, which is what puts it in the candidate list.
So the reviewer should expect the candidate to look nothing like what was typed: the
query is five letters, the stored name carries a strength and a pack size, and the
match is real. That is precisely the case the presentation rule above exists for, and
it is the example to use when judging the screen, not an abstraction.

### Round 2: S4 resolved - the width was there all along

The round 1 deferral asked whether a line at wide widths should put the medicine name
on a row of its own with the numbers beneath. Measured before answering, at 1440 with
the heavy cart (20 lines, the longest name 76 characters):

current table 622px name cell 216px 17 rows 2 lines, 3 rows 5 lines table 1,289px
two columns hidden table 622px name cell 303px 17 rows 2 lines, 3 rows 3-4 lines table 1,206px
content cap 1280 table 878px name cell 454px 17 rows 2 lines, 3 rows 3 lines table 1,151px

The third row is the finding, and it is not about the line layout at all. The shell
caps its content at 1024px inside a 1384px main, so at 1440 there are 360px of empty
margin and the cart card gets 672px of it. The name cell is 216px because the page is
narrower than the screen, not because the columns are greedy. Raising the cap to 1280
at this width gives the name 454px, takes the three longest names from five lines to
three - the round's pass mark - and shortens the table by 138px, 11%.

Recommendation: raise the content cap at xl rather than change the line layout. It
satisfies the pass mark, shortens the table, keeps the one-row reading order a
cashier scans down, and costs no information: nothing is hidden and no column moves.
The two-row layout would buy a similar line count for the longest names while adding
roughly a numbers row to all seventeen short ones, and it changes the reading order of
every line - a real cost for a problem the width already solves.

Fallback if the cap cannot move: hide the row-number and unit columns at lg and above.
Measured, that gives the name 303px, takes the longest names to three or four lines and
shortens the table by 83px - but it hides the pack unit, which the counter uses, so it
is the second choice rather than the first.

At 390 nothing here changes: the row is already flex-wrapped, the name takes 4 lines on
the longest three and 2 on the rest, and the table is 3,389px for twenty lines because
every line stacks. That is the narrow screen's own problem and the round should judge
it separately.

### Round 2: the content cap as a token, and the sweep at 1280

The cap is now `--content-max` in globals.css beside the radius scale: 64rem below
xl, 80rem at xl, 88rem at 2xl, exposed as `max-w-content`. Nine pages that had each
written `max-w-5xl` themselves now use the token, so the next page inherits the rule
instead of rediscovering it.

Measured after, POS with the heavy cart, one render per width:

viewport wrapper cart table name cell line counts (of 20) table height
1440 1280px 878px 454px 17 at 2 lines, 3 at 3 1,151px
1920 1408px 1006px 554px 18 at 2 lines, 2 at 3 1,123px

Both meet the round's three-line pass mark, and neither overflows horizontally.

The sweep at 1440 in both themes, six harness pages, measuring document overflow and
every element whose content is wider than its clipped box:

page wrapper overflow clipped elements
pos 1280 none 0
catalog 1280 none 2 - `block truncate` spans, 5px and 32px over
home 1336 none 0
settings 768 none 0
returns 896 none 0
design 1152 none 1 - a `caption.sr-only`, which is the sr-only pattern

One finding from the sweep, for the catalogue's own round rather than this one: the two
truncated spans carry no `title`, so the full ingredient name ("Paracetamol +
Pseudoephedrine") is unreachable when it ellipsises. Truncation without a way to read
the whole value is a small version of the same defect as a clipped column.

Two gaps stated rather than hidden: inventory and reports have no harness page at all,
so they were not swept - they are the two charter pages this evidence does not cover.
And the 390 measurement stands on its own: twenty lines at 3,389px on a phone is a
narrow-screen item with its own answer.

### Round 2: the flow lens (L2) on the POS, measured

Heavy cart (20 lines), one render per width, both themes for the sweeps but these
numbers are light theme:

check 1440 390 verdict
L2.1 entry in the first viewport scan box top 183/1000 top 192/844 pass
L2.8 reach at the counter pay top 923/1000 top 771/844 pass - lower 40% at both (390 needs > 506)
L2.7 honest availability disabled rgb(100,116,139) cursor default, bg rgb(248,250,252) vs enabled rgb(15,23,42) cursor pointer, transparent bg - three properties differ, not one
L2.2 reading order = DOM = tab order the first ten focusables agree in DOM order and RTL visual order (top, then rightmost first) at 390: PharmaOS, كل القوائم, ملء الشاشة, الفرع, the scan box, تسجيل طلب عميل, تعليق البيع, المبيعات المعلّقة, the first stepper minus, its input.

L2.2 is recorded as measured for the first ten and **not** as passed for the whole page.
A whole-list comparison flagged a divergence deeper down at 390 involving "بدائل متاحة"
and the pay control, and that comparison cannot tell a tab-order defect from a
`position: fixed` element being sorted among in-flow ones - the pinned pay bar overlaps
the page by design. Judging it needs the tab key walked in a real browser, not a rect
sort, and that is the next step for this check rather than a finding now.

L2.3 state distinctness was **not** measured. The probe read the last cell of each row
and found one colour for all three rows, which means the probe did not find the stock
cell rather than that the states are identical: round 1 already marked out-of-stock rows
with a badge and a muted name. Re-measuring it needs the stock cell selected by its own
hook, and until then this check has no result.

L2.5 is covered by the earlier flow evidence rather than by this probe: closing a tab
that holds work arms تأكيد الإغلاق with data-confirming="true" and the tab stays open.

L2.4 and L2.6 need a judgement pass rather than a rect: L2.4 by performing each primary
action and naming the region that changes, L2.6 by listing the verbs the screen uses and
their objects.

### Round 2 close-out: the flow lens, every check accounted for

The round's real result, and it is not a check result: three separate places were
dropping data the screen needed. The match kind was dropped by the API client's type and
again by the POS mapping, so every row looked exact. The stock cell was missed by a probe
that read the last cell of the row, so a state check found one colour for three different
states. The tab order was inferred from a rect sort that cannot tell a `position: fixed`
element from an in-flow one, so it reported a divergence that was not there. The same
finding three times: a screen cannot show what nothing passes to it.

L2.1 Entry in the first viewport - **PASS**. Scan box top 183 of 1000 at 1440, 192 of 844
at 390.

L2.2 Reading order equals use order - **PASS**, walked rather than inferred. 40 real Tab
key events through CDP, reading `document.activeElement` after each: the top bar's items
right to left, the user menu, the icon rail top to bottom on the right edge, the tab
strip, fullscreen, the branch picker, the scan box, the top actions, then each cart row's
unit select, minus, quantity, plus, delete and the alternatives control - which sits on
its own line below the row and is therefore last within it, matching the eye. The earlier
"divergence" was the comparison's fault, not the page's.

L2.3 State distinctness - **PASS**, re-measured with the stock cell selected by its own
grid position and the row count asserted first (three rows or the probe returns an
error). In stock reads "12" in primary blue on no background; out of stock reads
"غير متوفر" in ink on danger-soft rgb(254,242,242); no shelf reads "بلا مكان" rather than
an empty cell. Three states, three treatments, differing by words, colour and fill - none
of them a numeral.

L2.4 Effect in sight - **deferred to round 3 with a reason**: it needs each primary action
performed and the changed region named, which is a sequence of renders rather than one
capture, and round 3 is the interaction lens that already requires that setup.

L2.5 Irreversible actions are guarded - **PASS**, from the router harness: a tab holding
work arms تأكيد الإغلاق with data-confirming="true" on the first tap, stays open, and
keeps its cart line.

L2.6 One verb, one meaning - **deferred to the copy pass with a reason**: it is a reading
task over every label on the screen, not a measurement, and it belongs with the Arabic
copy review rather than being asserted from a probe.

L2.7 Honest availability - **PASS**. Disabled controls differ from enabled ones in three
computed properties, not one: colour rgb(100,116,139) against rgb(15,23,42), cursor
default against pointer, background rgb(248,250,252) against transparent.

L2.8 Reach at the counter - **PASS**. The pay control's top is 923 of 1000 at 1440 and 771
of 844 at 390; the lower-40% line is 600 and 506, so both clear it.

Captures and packs for this round come from one render at both widths in both themes,
with the measurement pack written beside each capture from the same tab.

### Round 2, the reviewer's verdict: the round does not close

The round was reviewed on one resting state and five of its eight checks came back with a
problem. This section records the verdict, the numbers behind it, and the four claims of
mine it overturns. The round re-runs after the fixes, on the states the lens names.

#### The evidence set was wrong for the lens

L2 needs S1, S2, S3, S5, S6 and S8 at both widths. This round delivered S4 (heavy, 20
lines) at 1440 and 390 in both themes, with blocked lines inside it: in-stock against
out-of-stock and nothing else. No empty cart, no results open, no customer attached, no
error state. Two checks could not be answered for that reason alone.

Rule from here: a round's evidence set is the states its lens names, or the round does
not open.

#### L2.4 Effect in sight - FAIL, and it is not a deferral

The blocked-sale banner is the only thing on the page that says which lines stop the sale.
Measured, both widths:

width banner rect viewport below the fold
1440 429,1532 878x40 1000 532px
390 49,3778 292x85 844 2934px

It is painted in none of the four captures, and the reviewer checked the pixels at that
row and found zero. Re-measured here in the same render path (delete probe, 63e508b): the
banner is in the DOM with `role="alert"` at y 1532 and y 3778, and outside the viewport at
both widths.

In round 1, with three lines, it was in sight. The flow did not change. The data did. The
scan field sits at y 183 at 1440 and y 192 at 390; the last cart row ends at 1519 and 3766.
A scan adds its line at the end of a list whose bottom is 519px past the desktop viewport
and 2,922px past the narrow one, while the control that caused it is at the top of the
page. The only in-sight effect of a scan is the total and the count in the sticky bar.

Recorded as FAIL. The three candidate shapes and their costs are in the fix set below.

#### L2.2 Reading order equals use order - FAIL, my pass withdrawn

The reviewer walked it at both widths. Inside a row the tab order is unit select at x 768,
minus 720, quantity 676, plus 640, delete 435, and only then بدائل متاحة at 943 - painted
inside the drug-name cell, above and to the right of the quantity controls it is reached
after. The recovery action for a blocked line is the last stop in the row, after the
destructive one, and reaching it crosses the whole row and back. Both blocked rows, both
widths.

Chrome: the tab order descends the right rail from y 60 to y 584, then jumps back up to
the tab strip at y 75. The left column's customer, discount and serial fields are stops
131, 132 and 133, after 120 row controls, although they sit at the same height as row 1 on
screen.

Why my check passed it: the walk compared the tab order to the DOM order, and a row's tab
order is exactly its DOM order, so the comparison could not fail. The lens asks for three
lists - visual RTL order, DOM order, tab order - and I measured two and reported three. A
check that compares a thing to itself is not a check.

#### L2.3 State distinctness - pass withdrawn to partial, and the defect inside it

Verified: in-stock against out-of-stock, properly. Pink row, #991b1b text and #dc2626
input border in light; #111827 against an oklab dark red with #fca5a5 at 9.4:1 in dark.
The other five named states need the states the round did not capture.

Inside it, a finding that does not need those states: no shelf location has no treatment
in the cart row. The row renders the shelf badge only when the value is present
(`pos/page.tsx`, the cart row: `{l.shelfLocation && (<Badge ...>)}`), so a null renders
nothing at all. Exactly 1 row of 20 carries the A-3 badge; the other 19 render an empty
slot where a chip belongs, and "no location recorded" is indistinguishable from "not
looked up".

Correction to my own close-out: I wrote that "no shelf reads بلا مكان rather than an empty
cell". That is true of the search overlay's result rows, which do render the fallback
badge (`pos/page.tsx:1102`), and false of the cart row, which has no fallback. I measured
the overlay and reported it as the cart.

#### L2.5 Irreversible actions are guarded - FAIL in sight, measured by pressing it

What one press of a line's delete actually does, measured in the loaded tab before and
after the press (harness probe `deleteundo`, one render per combination, at 63e508b,
heavy cart, 20 lines):

width theme rows undo bar rect below the fold bar text contrast
1440 light 20 -> 19 404,1544 928x62 544px 7.31:1
1440 dark 20 -> 19 404,1544 928x62 544px 1.74:1
390 light 20 -> 19 24,3710 342x115 2866px 7.31:1
390 dark 20 -> 19 24,3710 342x115 2866px 1.74:1

No dialog and no alertdialog appears, and nothing is asked before the line goes: the
delete is immediate on one press. The page then renders an undo bar with `role="status"`
that names the deleted line, with a 141x44 button reading تراجع (Ctrl+Z). Pressing it
restores the line (19 -> 20), and the button then disables and the bar says the undo is
done. Focus returns to the scan box. Ctrl+Z runs the same undo.

So the action is guarded in mechanism and unguarded in sight. At 1440 the recovery is
544px below the fold; at 390 it is 2,866px below it. The destructive control that started
it was in view at both (435,432 and 55,533). A sighted cashier gets no signal that the
line can come back except the total changing; a screen-reader user gets the polite
announcement and a sighted one gets nothing.

Second finding, theming: the bar's panel is `bg-amber-50` and `border-amber-200` as
literals rather than theme tokens, so in dark it stays a cream panel (255,251,235) while
its text uses ink-muted, which resolves to rgb(182,194,209) in dark: 1.74:1. In light the
same text is rgb(71,85,105) on the same panel, 7.31:1. The undo bar is unreadable in dark.

My earlier PASS for this check came from the tab-close evidence (تأكيد الإغلاق on a dirty
tab). That answered a different question: closing a tab, not deleting a line. The check
asks for every irreversible action, and the line delete is the one that matters mid-sale.

#### L2.7 Honest availability - PASS at the floor

The pay control is disabled in both focus orders at both widths, which is enough to pass.
In dark the disabled state is carried by the label alone: #94a3b8 at 6.99:1 against
#e5e7eb at 14.3:1, on an identical #111827 fill and an identical #334155 border, and the
control's own boundary is a 1.76:1 hairline against its fill. In light the fill difference
is 1.05:1, imperceptible. Logged as passing and as the floor.

#### The container, 1024 to 1280: the commit, the reason, and what moved with it

Commit `5bd7db1`, "feat(layout): one content cap with breakpoints, and the pages that had
their own", 16 Dec 14:41. It replaced `max-w-5xl` (64rem, 1024px) written separately into
nine pages with one token: `--content-max` in `globals.css` beside the radius scale, 64rem
below xl, 80rem (1280) at xl, 88rem (1408) at 2xl, exposed as `max-w-content`. At 1440 the
xl rule applies, which is why the wrapper measured 1280 rather than 1024.

The reason is in this log already, in "Round 2: the content cap as a token": the cap, not
the column widths, was what held the name cell at 216px with 360px of empty margin beside
it. Raising it gives the name 454px and takes the three longest names from five lines to
three - S4's pass mark - without changing the line layout or hiding a column.

What moved with it: the nine page wrappers (cashier, catalog, compliance, customers,
finance, pos, prescriptions, receivables, users) and `globals.css`. Nothing else moved: no
column width, no spacing step, no row layout changed in that commit. The cart card
672 -> 928 and the table 622 -> 878 are the wrapper's consequence, not separate decisions.

Why it was not in the close-out: it is written in the log as its own section with its own
measurements, but the close-out named only the harness delta, and the S4 section above
still quotes the pre-change pair as if it were current. Two sections of one log disagree
and nothing reconciled them. That is the defect the reviewer found, and it is a defect of
the close-out, not of the change.

The pair now: 424px of fixed columns against an 878px table, which is the reviewer's
number and is right for this commit. The fixed total is not declared anywhere - the cart
table is auto layout with `p-2` cells - so 424 is what the row's own content needs at this
width; it moved from 406 with the row content (the shelf badge and the alternatives
control), not with the container. S4's "406 against 622" describes the round 1 commit.

Rule added: a round's close-out names every layout dimension that moved since the previous
round, including the ones that moved for a good reason.

#### What the re-run needs

The states the lens names, at both widths and both themes, each capture with its pack from
the same render: S1 empty cart, S2 results open, S3 three lines, S5 blocked lines, S6
customer attached, S8 a validation error. S4 heavy stays in the set because L2.4's numbers
come from it.

#### Claims of mine this verdict overturns

L2.2 pass -> fail. The check compared the tab order to itself.
L2.3 pass -> partial. The "no shelf" treatment I cited belongs to the
search overlay, not the cart row, and the cart row has none.
L2.4 deferred -> fail, with the numbers above.
L2.5 pass -> fail for sight. The evidence answered a tab close, not a line
delete, and the undo it does render lands 544px and 2,866px
below the fold, at 1.74:1 in dark.
round 2 delta -> one harness file, and a 256px container change that the
close-out did not name.

The fix set for L2.2, L2.4, the shelf-location treatment and the delete guard is proposed
to the release agent and not applied: none of it is in this tree yet.

#### Harness changes that the page can see, declared before the re-run

The 2fe6018 to 421378b delta was safe to declare as one file because both changes were in
the Node driver and the line the page receives was untouched context. That argument does
not hold for the harness changes made since. Declared file by file from 421378b:

render.mjs driver only. The tab walk writes its own file and refuses a count
mismatch or a shifted first stop. The page never sees it.
probes.mjs driver only. A delete probe that presses a control and reads the result.
entry.tsx page-visible, three changes, each of which changes what a control renders: - `cart=payable`: two lines whose fixture stock is above the quantity, so
the pay control has an enabled state at all. Before this, every seeded
cart was blocked and pay was disabled in every capture. - `cart=heavy`, `cart=1` and `cart=payable` now carry one packaging level
per line, where every line before carried `levels: []` and the unit
select rendered 81px wide with no options at all. One level is what the
import actually produces (`catalog_pipeline/release.py` creates level 1
only), so the re-run shows the control a pharmacy really gets: measured
at 1440, a select with the single option علبة, 71px wide. The earlier
two-level version of this fixture was richer than production and was
corrected for that reason. - `cart=rxmissing` seeds a line that requires a prescription with none
linked, which renders the inline danger sentence under the sale and
disables pay. Page-visible: it is the persistent S8 state. - the held sale: a fixture for `/api/v1/pos/parked` with one waiting cart
and a customer attached, plus `?open=parked`. Page-visible: the parked
count badge reads 1 and the list opens with that row. - the shim can now answer a fixture with a status other than 200, and
`?error=scan` makes the scan endpoint answer 500. Page-visible: the
failure path renders its toast, where before it could not be reached. - `cart=multiunit` renders a line with two levels (علبة, شريط, 83px). It is
not round evidence: it is the state in which the fix that replaces a
one-option select with a static label is proved, and production imported
data does not reach it. - the same lines keep their own prices and shelf codes, so no other
measured number moves.

A reader comparing the re-run's captures to round 2's should expect the unit column to
look different, and that difference is a harness change, not a product change.

#### How the gate was run, stated so it can be repeated

`npm run check:all` runs eleven scripts in a fixed order. The single command needs more
than the 120-second window this environment gives one call, and a detached process is
killed when the call returns, so the gate was run as those eleven scripts, in that order,
each with its own exit code, at commit b320d1f on a clean tree:

typecheck 0, check:i18n 0, check:design 0, check:tokens 0, check:tables 0,
check:fields 0, check:labels 0, check:leading 0, check:contrast 0, lint 0
(0 errors, 46 warnings), test 0 (73 files, 465 tests).

That is the same list the command runs, not a subset chosen to pass. A green tick nobody
can reproduce is worth less than a list of eleven exit codes.

#### S8: the error surface, measured, and it is worse than "a toast"

A failed scan or a failed search has no persistent error state. Both paths end in
`toast.error(...)` and nothing else (`pos/page.tsx`, `scanMut.onError` and the `catch` in
`runSearch`), and every toast self-dismisses after 3,000 ms (`lib/toast-store.ts`). The
only persistent `role="alert"` on the sale screen is the insufficient-stock banner, which
is S5 and is the subject of the L2.4 fail above.

The toast's placement, measured in the same render as the sticky totals-and-pay bar, a
500 from the scan endpoint (`?error=scan`) and a barcode typed into the scan box:

width toast rect z sticky bar rect pay button rect overlap
1440 899,944 525x40 50 52,755 1280x105 inside the bar 0 px2
390 0,765 374x63 50 24,683 342x161 49,771 292x48 21,546 px2

At 390 the toast is painted over the sticky bar, not behind it, and `elementFromPoint` at
the pay button's own centre returns the toast's span: while the error is on screen the pay
control cannot be hit at all, and the totals it sits under are covered. So on the device a
counter uses, the only error surface on the screen is drawn on top of the control the
cashier was about to press. At 1440 the two do not intersect.

This is recorded as the S8 finding and is not fixed: the fix is a persistent error line
under the scan box, which belongs with the other page fixes after the re-run.

The screen does have one persistent validation state, and the harness can now produce it:
a line that requires a prescription with none linked renders an inline danger sentence
under the sale at y 978 in a 1000 viewport, in sight, and pay is disabled
(`?cart=rxmissing`). That is a real S8 state with a before worth having, alongside the
toast.

#### A capture proves the pipeline ran, not that the state is in the picture

The first six-state shoot came back with twenty-four captures, twenty-four packs, one
commit, no dirty flag - and two of the six states were not in their pictures. S2's capture
is the empty-cart sale with an empty scan box, and S6's pack contains neither the customer's
name nor her phone. Both are interaction-driven states whose hooks fired at 1,600 ms while
the harness read its probe at about 1,500 ms and opened the shutter immediately after. The
four data-seeded states were unaffected: nothing has to happen at runtime for them.

The sentence to keep, in the words it was first written in: four captures and four packs
with the right stamp is proof the pipeline ran, not proof the state is in the picture.

So a state is no longer something a run can be told to shoot by environment variables
alone. `harness/states.mjs` declares, for each state, the page parameters that produce it
and an assertion that it is that state:

S1 no cart rows and the empty placeholder on the page
S2 the results panel exists with a row count above zero
S3 exactly three cart rows
S5 twenty cart rows and the blocked-sale banner present
S6 the attached customer's name on the page
S8 the missing-prescription sentence present and the pay control disabled

The run evaluates that assertion in the page after the settle and before the shutter,
stamps what it measured, and throws instead of writing a pack when it does not hold. A run
that names a state with no declaration is refused outright. The settle now waits for the
hooks when one was asked for, which is the timing fault that produced the two bad captures.

Proved biting, twice over: with the settle put back to 1,500 ms, S2's run threw
`state S2 failed its own assertion at wide/light: {"ok":false,"rows":0,"panel":false} -
nothing was written` and wrote zero packs; and with the settle in place the same state
stamps `{"ok":true,"rows":4,"panel":true}` before the capture.

That is the third refusal in this round built out of the same lesson as the other two: the
dirty-tree gate and the tab walk's stop count both exist because a file that looks complete
was not. Every one of the four instrument faults found today was found by a person looking,
which is the least reliable detector available, so each one becomes a check that fails
loudly instead.

### Round 2, the verdict on the re-shoot: the set stands, three checks still fail

The reviewer accepted the evidence set as evidence - one render, one commit, one viewport
per state, packs and pictures and assertions agreeing, states present rather than assumed -
and found what the states were for.

L2.1 PASS. L2.6 PASS. L2.8 PASS. L2.7 PASS and no longer at the floor: the enabled pay
control is #1d4ed8 on white at 6.67:1 in light and #3b82f6 on #0b1220 at 5.09:1 in dark,
three properties different from disabled rather than one.
L2.2 FAIL. L2.3 FAIL on the no-shelf pair. L2.4 FAIL, and worse than the last verdict.
L2.5 COULD NOT VERIFY, because the delete still has no picture.

L2.4 is worse than recorded: at 390 the banner is out of sight in both states - 49,985 in
S3, which is 141px below an 844 viewport, and 3778 in S5 - so the sentence naming the
blocking lines is never in the first viewport even with three lines. S8 repeats the shape:
the hint explaining why pay is disabled sits at 24,1346, 502px below the fold, while the
disabled pay button is in sight at 49,771.

L2.2 at this commit: in S3 the focus order is 29 unit select, 30 minus, 31 quantity, 32
plus, 33 حذف, 34 بدائل متاحة, with the chip painted at 945,493 above and right of the
controls it is reached after. In S5 the last row control is stop 130 and the customer,
discount and serial inputs are 131, 132, 133, pay 134. And the right rail is 12 items from
y 60 to y 588 of which 8 are links: four icons look like controls and are spans outside the
tab order.

L2.3 fails on the pair the fix is meant to cure: the results panel says بلا مكان at 985,426
in S2, and the cart row says nothing, 19 of 20 rows rendering an empty slot.

Found in passing: the results panel's caution note sits between results, at 885,377, with
the third result below it at 426, so the warning about the whole list is printed inside the
list; the panel is anchored 48px below its field with the customer chip in the gap; and S1's
left column drops the discount and serial cards that every other state carries.

#### Fix batch, part one: the three that are pure gain

- No shelf location now says so in the cart row, with the same words the results panel uses.
  Measured on the heavy cart: 20 of 20 rows carry a shelf treatment, was 1 of 20.
- A line with one packaging level states its unit instead of offering a select with one
  option in it. Measured: the unit cell is a static label reading علبة, was a 71px select.
  A line with two or more levels keeps the select, and the select now carries the column's
  own name as its accessible label.
- The L2.4 notice: one line under the scan field, derived from cart state, carrying the
  blocked-sale sentence and the names of the blocking lines when the sale is blocked and
  the name of the last line added when it is not. Measured at 390: the notice sits at 244,
  38px tall, in the viewport, while the banner it repeats sits at 3778. At 1440 it is at
  235, 19px tall.

What that notice costs, stated rather than discovered later: the cart's first row moves
from 404 to 446 at 1440 and the number of fully visible rows goes from 10 to 9, because the
shelf badge also made rows taller (55px to 62px). At 390 the like-for-like comparison is
deferred to the after-set, which measures the same state at the closing commit.

Still to come in this batch, unapplied: the chip's DOM order, the pinned undo bar with a
dark-variant token pair, the panel's note position and anchor, the F1 route to the customer
column, the four rail icons that look like controls, and S1's missing cards.

#### Fix batch, part two: the recovery, the panel, and the route to the customer

- The undo bar moved inside the sticky totals bar, anchored just above it. Measured on the
  heavy cart, one press of a line's delete: the bar is at 826 of 1000 at 1440 and 561 of 844
  at 390, in the viewport at both, 0px below the fold, where before it was 544px and
  2,866px below it. Its panel now uses the warning token pair instead of `amber-50` and
  `amber-200` literals, so it themes: 17.22:1 in light and 12.97:1 in dark, where the dark
  reading used to be 1.74:1.
- The results panel anchors to its own field at 52px, which is 4px under a 48px input,
  instead of 48px below it with the shortage button in the gap. The fuzzy group divider is
  now `role="heading" aria-level={3}`, so the boundary between exact and approximate hits is
  announced rather than only painted.
- F1 focuses the customer search field, and the discount and serial inputs follow it in the
  column. Measured: from the scan box, F1 lands on the customer field. The legend now reads
  F1 العميل · F2 المسح · F3 بحث بالاسم … in both dictionaries.

#### L2.2's chip finding does not hold, and the check that settles it is the walk

The verdict read the pack's flat `focusOrder`: stop 29 unit select, 30 minus, 31 quantity,
32 plus, 33 حذف, 34 بدائل متاحة, and concluded that the recovery chip is the last stop in
the row, after the destructive control. Both a real Tab walk and a per-row DOM query say
otherwise.

Within a blocked row the chip sits in the medicine-name cell, which is the second cell in
document order, so the row's own order is: chip, stepper (− qty +), then حذف. A flat list
reads across rows, which is why the chip appears to follow a delete: stop 33 is one row's
delete and stop 34 is the next row's chip. The walk at 97a7702, cart=1 at 1440, shows it
plainly - 29 −, 30 quantity, 31 +, 32 حذف, 33 بدائل متاحة, 34 − - where 33's chip belongs
to the row whose stepper is 34, so it comes first in its own row. Per row: the chip's cell
is index 1, and `compareDocumentPosition` puts it before the delete button.

Nothing was changed for it. This is the same class of error as round 1's rect-sort
"divergence": an ordering claim made from a flat list that does not know where one row ends.

The other two halves of L2.2 stand: 120 row controls between the scan box and the customer
column (now routed with F1), and the rail's four non-link icons.

#### The rail's four icons: accepted with a reason

The right rail draws 12 slots, 8 of them links. The four that are not are deliberate
coming-soon slots: `aria-disabled="true"`, `data-rail-soon`, a title reading "… — قريباً",
60% opacity and faint ink (components/icon-rail.tsx). They are not controls pretending to
work; they are marked unavailable in three ways at once. The gap the reviewer found is real
but different: "soon" is carried by a hover title, so on a touch device the four slots look
like the eight that work. A visible marker is a change to the rail on every page, so it goes
with the shell round rather than this one, with that reason written here.

Still outstanding from the verdict: S1's left column dropping the discount and serial cards
that every other state carries.

#### S1's shorter left column: intended, with the reason

The discount and serial cards render only once the sale has a line, because both act on a
line: a discount percentage with nothing to discount and a serial number with nothing to
attach to are controls that cannot do anything. The column therefore grows at the moment
the first line lands, which is the start of the sale rather than a shift inside it.

The alternative is to render both cards on the empty screen, disabled, so the column never
changes height. That trades a one-off growth at the start of a sale for three dead controls
on the screen a cashier sees most often. If the reviewer prefers the stable column, it is a
two-line change to the two conditions at pos/page.tsx (`cart.length > 0`), and it is
recorded here so the choice is visible rather than implied.

#### Findings raised and withdrawn, with the reason

A record that keeps only the findings that held cannot be audited. Three of this round's
findings were withdrawn by the reviewer after re-checking, and they are the most
instructive entries in it.

1. **"The alternatives chip is the last tab stop in the row, after the delete."** Withdrawn.
   The claim was read from the pack's flat `focusOrder`: stop 33 حذف, stop 34 بدائل متاحة.
   A flat list does not know where one row ends. Grouped into rows by rect, row 2 reads 34
   chip, 35 select, 36 minus, 37 quantity, 38 plus, 39 delete, with x descending 945 to 435,
   so the chip is first in its own row exactly where it is painted. Two other methods agree:
   a real Tab walk at 97a7702 shows the chip before that row's stepper, and per row the
   chip's cell is index 1 with `compareDocumentPosition` putting it before the delete.
2. **"The results panel prints its whole-list warning inside the list."** Withdrawn. The
   element at 885,377 is the divider between exact and approximate hits, added deliberately
   so a fuzzy hit is never mixed into the exact list. Its semantics were missing, not its
   position: it is a `role="heading"` now.
3. **"S1's left column drops cards the other states carry."** Withdrawn as a defect; kept
   as a decision with a reason, written below.

What all three have in common: they were claims about what a list _means_ rather than what
it _says_. The reviewer has written itself the rule that follows, and it belongs here beside
mine: **a rect per stop, and a row band before any two stops are compared.**

#### Deferred to the shell round: the tab strip after the rail

One L2.2 divergence survives and it is chrome rather than the sale: the tab strip's tab and
close button are stops 21 and 22 at y 75, after the rail's last link at stop 20, y 540 - a
513px upward jump. The fix is to put the strip before the rail in the shell DOM. It is
deferred to the shell round rather than this batch, for two reasons written down rather
than assumed: the shell is shared by every page, so every page's tab order re-renders and
the icon-order and topbar gates have to be re-run with it, and this batch's after-set is
about the sale screen's states - putting an unproven chrome change in the same commit would
make the six before/after pairs carry a change none of the fixes needed.
