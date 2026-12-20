# Absence: what a screen says when there is nothing to show

Absence is never a result. "No results", "no customers", "no data" are statements about the
screen, not about the pharmacy's day, and a person who has just been told there is nothing here
needs to know whether that is good news, a filter to undo, or a thing to create. Thirteen empty
states shipped with twelve of them saying only what was missing; this is the rule that replaces
that, because eleven individually-argued decisions is how a product ends up with eleven answers
to one question.

## The four kinds, and the one answer each has

**FILTERED** - a search or a filter produced nothing. Name clearing it. The state is not that the
catalogue is empty, it is that the query matched nothing, so the action is to undo the query. If
the screen also offers "add this drug", that is a second action and it may follow, but clearing
the filter is the first one.

**CREATABLE** - the thing is absent and this screen can create it. Name creating it, and render
the button only if the path exists on that screen. If the path does not exist, say what to do in
words and treat the missing path as its own finding: a button that leads nowhere is worse than a
sentence.

**GOOD NEWS** - the absence IS the desired state. Say it in the language of the good news and
offer nothing. "No receivables for any customer" reads as an empty screen when what it means is
that every debt is settled, which is the best news that screen can carry.

**GENUINELY NOTHING** - nothing to do and nothing to say. A plain statement is correct and
inventing an action makes it worse. "No alerts in this state" and "no coverage data yet" are
facts about the world, not tasks.

## Applying it

The kind is the unit of work, not the string. A commit that changes several empty states says
which kind it fixed - "filtered states now name clearing the filter" - because the kind is what a
reviewer can check. A copy pass over thirteen strings in one commit is not reviewable and hides
which decision was made where.

Where the action is a control that already exists on the screen, the empty state names it in
words rather than duplicating it; where the action exists nowhere on the screen, it gets the
button (returns' history tab: "لا توجد مرتجعات بعد" plus إنشاء مرتجع).

## When a state could be two kinds

The screen decides by the fact that makes it so, and shows one answer. A ledger with nothing in
it because a filter is applied is FILTERED and names clearing the filter; the same ledger with no
filter applied is CREATABLE and names adding the first entry. Showing a person both sentences, or
letting a permission decide which kind the state is, asks them to work out which situation they
are in from a screen that already knows. One state, two branches, one answer each.

## A creatable state puts the control in the box

The act belongs to the state, not above it. A creatable empty state draws the control that
creates the thing **inside the empty box** - not a sentence naming a control that lives in the
page header. If the act is reachable from the page, the box draws it; if the act lives on
another route the page can reach, the box draws the link to that route.

When the box carries the act, **the page chrome does not repeat it**: the header action is
drawn only when there are rows. Two identical buttons a hundred pixels apart do not read as
helpfulness, they read as a bug. The rule, stated so it does not need re-deciding:

> **ONE CONTROL PER ACT PER STATE.**

An empty page has exactly one control; a full page has the usual one. Applies to customers,
prescriptions, inventory and every list that follows them.

## The register follows the screen, not the writer

Which Arabic a string speaks is decided by the screen it renders on and who is standing in front
of it, not by who wrote the sentence or which document it came from:

- **Counter screens speak Egyptian.** The cashier, a patient at the counter, no time.
- **Back-office screens speak MSA.** Stock, purchasing, compliance, reports, settings.
- **Printed documents and anything that is a record speak MSA.**

A sentence dictated for a back-office screen in Egyptian is a straddle, even when the person who
dictated it wrote the rule. Render it in MSA and keep the meaning. The screen is the unit.

## A value never breaks inside itself

A number, a code, a barcode, an invoice id, a drug name with a number in it: anything a person
reads as one thing either fits, or its column widens, or the table scrolls. It does not wrap. Two
lines that read "٥" and "٠" are not a wrapped number, they are two numbers, and the person reading
the report has no way to know they were one.

When a table at a narrow width would break a value, the answer is `whitespace-nowrap` on the cells
and `overflow-x-auto` on the table - the pattern the suppliers table already uses - not a narrower
column that makes the browser choose where to cut.

## A glyph disagreement is settled by the string, not by the zoom

Two readers looking at a 14px frame will disagree about a letter, and both will be sincere. A damma
over a م is a dot at that size; a ن and a ت differ by one; a ج and a ح by one. The next move is the
i18n key and its value - the character codes - and never a larger crop. A larger crop is how a
damma becomes a dot and a correct screen becomes a defect report.

## On a narrow screen, drop the column the screen is not about

Never wrap a value inside itself, never push a column off the card edge, and never keep a column
that is merely available. Availability is not priority: a report about stock levels can live
without its reorder-point column at 390, because on-hand and status are what the tab is for. When a
table does not fit, the question is which column the screen can afford to lose, not how small the
type can get.

## When a table does not fit, the screen gives up a fact, never the act

One rule, two worked examples, because the third screen will hit it next.

Never wrap a value inside itself, never push a column off the card edge, never keep a column that is
merely available. Availability is not priority. When a table is wider than the screen, ask which
fact this screen can afford to lose - and the answer is never the control the screen exists to
offer, and never the value the reader came for.

- REPORTS, stock level at 390: on-hand and status are what the tab is for, so the reorder-point
  column goes. A stock report that shows the count and the state has done its job.
- SHORTAGES at 390: the ask count and the customer go; the substitutes control stays. A shortage
  row whose act is off-screen is a list you can read and cannot use, and the act was the reason
  the list exists. Measured before and after: ac80d80f (act column clipped by the viewport) against
  3cafedfa at the same width.

## A value is formatted for what it is, not for how it is stored

Three decimals is a database representation leaking onto a screen. Trailing zeros carry no
information to a reader; they carry the column type.

A count prints as a count: a shortage of ten packs reads "10", not "10.000", and the same unit
prints the same way on every screen that shows it. A money value prints with its currency's
precision and no more. A quantity that genuinely allows fractions prints its significant digits and
drops the padding - trimmed, never padded.

If a fractional quantity becomes real later (partial-pack dispensing), that is the day the value
becomes a decimal, and even then it prints trimmed.

## A rule that reserves the end of a string assumes the important part is at the end

True of a filename, false of a product name. When a rule protects part of a value, it must know
where that part can be, not merely that it exists.

The clip rule reserved the tail so a strength could not be lost, and it worked for every name that
ends in its strength. Then a real Egyptian name arrived with the strength in the middle - brand,
ingredient, strength, form, indication - and the rule reserved the last word instead: the row read
"أموكسيسيلين… والأطفال", keeping a fragment that identifies nothing and throwing away ٥٠٠ ملغ. The
rule that existed to stop a strength disappearing was the thing hiding it. Now a name carrying a
strength anywhere wraps rather than clips, and the strength is glued so the wrap cannot split it.

The cost is height, and it lands only where the component is used. Measured after the change, at
390: the catalogue's wrapped row is 160px against 112px for a two-line row beside it, and the rows
that do not wrap are unchanged. ClippedText is imported by the catalogue page alone, so the
inventory list and the POS panels do not pay for it.

## Seed the awkward case, not the typical one

This defect hid for as long as it did because every other name either fitted or carried its
strength at the end. The typical case proves nothing precisely because it is typical: a fixture set
of well-behaved rows is a set that cannot fail.

## A label that cannot fit its control is a control that is the wrong shape

Do not wrap the label to fit the control and do not shorten the label to fit the control. Change the
control. Wrapping is how a small problem becomes a large one: three text actions wrapped to two
lines on the inventory row, and every row on the list paid for it.

The answer on a list row at 390 is one primary action plus a menu. The labels stay whole; the menu is
as wide as it needs to be. The primary is chosen by what the state offers, not by permission: an
editor gets the row's settings because that is the write the list supports, a reader gets the
batches because it is the only act they have.

Keep the wrap where the label belongs on the surface and there is width for it - a back-office table
cell, a detail panel. This rule is about a list row on a phone, where width is the scarcest thing on
the screen.

MEASURE THE SAVING RATHER THAN ASSUMING IT. On the inventory row the change took the row from 136px
to 130px, not to the 62px the arithmetic predicted, because the labels that wrapped were two 18px
text lines and the control that replaced them is a 36px button. The gain is real and it is not
height: it is that no label wraps, the row reads as one line, and the menu has room to say each
label in full. A change made for a reason should be measured against that reason, not against the
number that motivated it.

## A shared formatter is named for what it DECIDES, not for what it formats

When a helper's behaviour is a policy rather than a format, the policy belongs at the call site.

The incident: a POS quantity chip formatted with the shared `formatQty` read «0» for a ledger figure
of -1, because `formatQty` clamps at zero. Clamping is correct for availability and a lie for a
record. It is now its own function. That was the second shared helper in one night to be right in
one place and wrong in another; the first was `ClippedText`, which reserved the tail of a string
because a filename ends in its extension and a product name does not.

## A count on a screen is a count of something

A number with no label is a question, and a red number with no label is an alarm whose subject is
missing.

The incident: the compliance status strip printed `total_failed` as a bare red badge beside a
labelled pending count. It was not a duplicate - it was a different population with no subject at
all, and it read as an alarm about nothing.

## A shortcut is printed once, on the control it belongs to

Not in the prose that introduces the control. The done card said «مفيش طابعة حرارية مهيأة. اطبع من
المتصفح (B)» and the button four lines under it said «طباعة من المتصفح (B)» - the same instruction
twice in one card, and a pharmacist stops reading the card by the third sale.

The sentence says what is wrong and what to do. The control says what it does and carries the key.
One place for each.

## A surface placed where it cannot be read does not exist

And its pair, which is the same claim seen from the other side: **a surface that covers what it
needs must restate it**. A thing is correct only where a person actually meets it, so a sheet may
cover the page but must carry the part of the context the user needs to act on it, and an answer
may be drawn anywhere in the DOM but must be drawn where the question was asked.

Two incidents, one night, one screen.

_The sheet._ At 390 the POS alternatives panel is a fixed sheet over the cart, and it covered the
line it was describing - the quantity and the line total the cashier is deciding about. The sheet
is the right shape; covering the facts that make it usable is not. Its header now restates the
drug, the quantity wanted and the line total, read-only.

_The answer below the fold._ The interaction-check control ran the check, got an answer and wrote
the correct sentence - «حزمة بيانات التداخلات غير متاحة» - into a card that mounts after the
sticky totals bar inside the shell's scroll container. Measured at 390: the control at top 625 in
an 844 viewport, the card at top 937, entirely below the fold. Nothing was missing. The screen knew
what to say and said it somewhere nobody stands, and a byte-identical screenshot before and after
the click is exactly how a working control reads as an inert one.

The measurement is the proof and the frame is not: a screenshot shows that nothing VISIBLE changed,
which is consistent with four different defects - the node is not mounted, it is hidden, it has
zero height, or it is mounted and sized and outside the viewport. Only the DOM settles which.

## A control has three outcomes, not two

It succeeds, it fails, or it cannot run - and all three must be visible in the place the control
lives. Silence is not one of the three.

The check above is the worked example: the success path and the refusal were both written, the
failure existed only as a four-second toast, and the cannot-run case (no ingredient mapping, or no
dataset on the device) was drawn correctly in a place nobody could read. A dead-looking control is
usually one of those three, drawn where it cannot be seen or not drawn at all.

## A transient is not a state

Anything a person must be able to act on has to persist somewhere they can return to. A toast is a
notification, not a record.

The incident: the POS interaction check could fail - the request errors, the network drops, the
device is not answering - and the failure existed only as a four-second toast. The person looked at
the row where the check lives, the row said nothing, and the only evidence that anything had
happened had already faded. A control that has been used and has nothing to show for it reads as a
control that does not work.

The fix is not a longer toast. The row holds the failure until the next run, beside the control that
caused it, in the same place the success and the cannot-run states are drawn.

## A specification is evidence too

A scenario entry asserts that the product has a state. If the state does not exist, the entry is a
false claim that will manufacture true evidence for it: the seed is real, the frame is real, and
only the claim is wrong. A bad frame can be seen to be bad; a good frame under a wrong
specification looks like proof.

The incident: the scenario asked for "a completed invoice outside the exchange window" so that
E-EXC-001 could be captured. There is no exchange window. The service raises that code for two
entirely different reasons - the invoice was paid with a store-credit tender, or the returned goods
carry no value to apply to a replacement - and nobody would have known from the frame. Dating an
invoice back would have produced a normal exchange, a clean capture, and a rule the product does not
have.

So before seeding a state, read the code that raises it. The entry is a claim about the product, and
it is checked like one.

## The shell speaks the back-office voice

Register is ruled by the screen, and the shell is not the counter. A counter word in a shell sentence
reads as the product being familiar in the wrong place - the same class of defect as a money cell
with no unit, in language rather than in numbers.

The incident: a shell notice was written «مفتاح الاستعادة مش محفوظ خارج هذا الجهاز» and changed to
«غير محفوظ» before it landed. Nobody would have reported it; it would simply have read wrong to the
one person whose product this is.

## Absence of failure is not evidence of correctness

Three instances in one night, and they share a shape: nothing failed, so nothing was checked.

- a gate that was red for another reason, so the thing it should have caught passed unseen;
- a detector blind to a hand-written unit, so a hand-written unit went through;
- a fixture outside the contract, so a missing key rendered an old sentence and the capture looked
  right while saying the wrong thing.

An empty read is not a proof of a column; a green run is not a proof of the state. The check that
matters is the one that reads the rendered thing, not the one that would have complained.

## A label that names a range must not name a boundary

"Within 60 days" is a boundary. The bucket it sat over held days 31 to 60 - a band. The two are the
same statement only when the buckets are cumulative, and these were proved exclusive: 0..30, 31..60,
61..90, summing exactly to the total. So the label promised a superset and the number delivered a
slice, and a pharmacist reading "within 60: 0" concludes nothing expires in two months when the
truth may be that nothing expires in the second month.

The labels state the band: «بين 1 و30 يومًا», «بين 31 و60 يومًا», «بين 61 و90 يومًا».

## Write a value so bidi cannot reorder it

A dash between two numbers is a coin-toss in an RTL cell: «1–30» may render as «30–1», and a negative
number's sign may move to the end («-45» rendering as «45-», which reads as a range or a stray
hyphen). Neither is a font problem and neither is fixed by a wider column.

Two answers, both already in the system: state the band in words where the words exist, and wrap a
number that must read as written in `Ltr`. The string is what a person is reading; the rendering is
where it can be lost.
