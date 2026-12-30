# Which recurring defect classes have a gate, and which cannot

## The class this register carries first: a check that cannot fail, or a value that means two things

Eleven instances in one day, and it is the most expensive class this programme has because each instance
looks like coverage:

1. `data.hook` was never returned by the probe, so the hook rule could not fire - a state that rendered
   its neighbour passed on a hook nobody evaluated.
2. `PAPER_ONLY` set the receipt's floor to zero, so a blank page reported "paper only, no screen state to
   measure" and the one page a customer keeps was the one page nothing measured.
3. Three pairs of frames were byte-identical and were counted as three states.
4. `check:target-size` chose its own population - the design stage's drawer, never the navigation drawer
   a person taps - so thirty rows at 34.39 were outside the sample that was supposed to contain them.
5. `check-gate-manifest` parsed the runner with a regex and agreed with a list read out of a file that
   throws on load (`SyntaxError` in `gate.mjs`).
6. `license/status` called an unreadable table "no licence".
7. `E-AUTH-001` returned on a login attempt, naming a code rather than a reason.
8. `check:icons` reported "1 page/width row where no pair rendered" on the page that had thrown and
   rendered nothing - the same crash as (2), seen from a second angle, and both named the observation.
9. Height divided by line-height read a 40px `sm:min-h-10` minimum as "two lines of text".
10. A control was measured alone while its label was measured as a separate row, so one field was both a
    defect and a pass; and a label pointing at a **disabled** control was called BROKEN, which is the page
    working.
11. `check:weights` counts how many weights a screen uses and not which, so a label drawn at 400 passed a
    document that says 500.

The rule that covers all eleven: **a check must read the thing, and where it cannot, it must prove the
stand-in before trusting it; and when it cannot name a cause, it must say what it could not measure
rather than what it observed.**

His instruction, 19 Dec 11:26: «اي جزء بيتكرر اعمله حماية» — anything that keeps recurring gets a
guard. This file records, for each class, whether a gate exists, what it measures, and **what it
cannot see**. A class with no gate is here with the reason, because a false gate is worse than no
gate: it takes a line in the report and returns nothing.

| class                                              | gate                                                                            | proved to fail                                                         | what it cannot see                                                                                                                                           |
| -------------------------------------------------- | ------------------------------------------------------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1. a touch target under the floor                  | `check:target-size` (default pages **and** seven interactive states)            | `--plant --plant-state parked`: a 20px button is caught inside a panel | a control whose label is outside its box, where only the union is under the floor (measured separately)                                                      |
| 2. an instrument measuring a different question    | runner `POPULATION` map: ten gates must print a count, and zero refuses the row | `--self-test`, four directions                                         | a gate that prints a _wrong_ count, or one that measures the wrong population confidently                                                                    |
| 4. a component returning `null` on an error branch | `check:null-on-error`                                                           | `--plant` adds a synthetic finding                                     | an error branch that returns null from another function; a guard that merely mentions a variable named "error"                                               |
| 7. a gate naming a file rather than a branch       | `check:ratchet-hygiene`                                                         | `--plant` adds an entry for a missing file                             | whether an entry still has hits — that lives in the owning gate, and the manifest names the five of eleven that do it                                        |
| 8. a test proving something other than what ships  | `check:route-coverage`                                                          | `--plant` adds an uncovered route                                      | a route whose URL is assembled from parts counts as uncovered while covered: the count is a floor, which is why it ratchets at 66 rather than demanding zero |

## Classes with no gate, and why

**3. A guard written to suppress a symptom.** The nearest instrument would flag a conditional whose
only effect is to hide an element, with no test naming the hidden case. `availableFormatted >= 1` and
a legitimate feature flag are the same shape, so the output would be a list of "explain this one"
findings rather than defects — a worse ratio than the adapter gate's eight-in-ten. **Not built**: a
gate that cries wolf teaches the ignore reflex, and then it catches nothing, including the next real
one.

**5. A comment, manifest or checklist row claiming what the tree no longer does.** The manifest half
is solvable by generating rather than writing (the gate list, the plant audit, the checklist rows are
all derivable). The comment half is not: a check that reads prose and the code under it would need to
know what the prose means. **Half solvable, half not**, and this file says so rather than pretending.

**6. Two implementations of one thing — measured, and NOT gateable in either proposed form.**

_Duplicate type by field set._ 500 classes in the API carry three or more annotated fields; **41 field
sets are shared by two or more classes**, and after removing the pairs whose names are the usual
domain/DTO families it is still **30**. Reading the first ten: `Branch`/`UpdateBranchIn`,
`ExpenseCategory`/`ExpenseCategoryPatchIn`, `Supplier`/`SupplierUpdateIn`, `PackagingLevelIn`/
`PackagingLevelBody` — a model and its input shape are _supposed_ to share a field set. A gate here
would fire thirty times and be ignored within a week.

_Duplicate i18n key._ **49 files render the same key more than once**, and the samples are a visible
label beside its `aria-label`, or a heading beside its button: correct code. The POS cart row (a
desktop table and a phone list both rendering the same sale) is statically identical to those.

So the class stays ungated, and the reason is a measurement rather than an opinion. What would catch
it is a review step that asks "is this the second implementation of this fact", which is a question,
not a check.

## Sixth instance of class 5, found by its own author

`6d4d4da4` (the stat row) says the compact tile is "about 66px instead of 120". Measured on the
rebuilt bundle it is **about 100px at its tallest** — the two money labels that carry a basis and a
unit («إجمالي المبيعات (شامل الضريبة) (ج.م)») wrap to four lines in a 170px column at 12px, and the
shortest tile («عدد الفواتير») is about 66. The block-level claim survives: **3 rows of 2 at 390,
chart inside the first screen, where it was five screens of scroll.**

A label experiment followed and was reverted: splitting the basis and unit onto their own smaller
line at phone changed the hierarchy and bought no height, because the name alone already wraps to
two lines. Reverted rather than kept as complexity that does not pay. The qualifier stays: a money
figure without its tax basis is a different number from the one on the tax return.

## Two more classes, designed tonight and deliberately NOT built

Both came from the seats' findings on the r11 pack, and both are written here rather than patched
into a gate at one in the morning.

### A state treatment applied to some of the places that carry it

The finding: the bell's failure state is a wordless red «؟» with no retry, while the three counters
on the same build say «؟ غير معروف» and offer «إعادة المحاولة». Two of three failed reads speak and
the third, which matters most, does not.

Why the existing gate cannot see it: `check:screen-states` asserts that a module rendering a
collection _references_ the loading / error / retry / empty keys in its source. The bell references
an error state and the counters reference an error state, so both pass. **A gate that asks whether a
module mentions a treatment cannot ask whether the treatment speaks.**

The shape a real gate needs, and the two things it must declare before it can measure anything:

1. **A named treatment**, not a convention: one component or one sentence pattern that IS the failure
   treatment (`<ErrorState>` with a message and a retry action, or the key pair `<area>.error` plus
   `<area>.retry`).
2. **A population of carriers**: every module that reads remote state and renders a result. That list
   is derivable (`isError` / `errorText` / `useQuery` in the source) and it is the part that makes the
   gate a gate - the same reason `check:target-size` needed the drawer added to its sample.

Then the rule is one line: every carrier renders the treatment, or is declared exempt with a reason
(a module whose failure is invisible to the user, such as a background prefetch, has no state to
show). The measurement is rendered, not source: open each carrier's failure state through the
harness's fault injection and assert the rendered state carries a message and an action.

Not built tonight because the population is the hard half and a gate built on a guessed population
reports green over the places it forgot - which is the defect it exists to catch.

### An Arabic word that breaks inside itself

The finding: «منتهية الصلاحية» prints as «منتهية» / «الصلاحي» / «ة» at 390, three lines in one pill,
and the three pills end up different heights. A word broken mid-word is worse than a word wrapped:
the reader sees a word that does not exist.

Nothing in the suite measures rendered line breaks. `check:arabic-leading` measures leading,
`check:bidi` measures direction and isolation, `check:raw-keys` measures untranslated keys. All three
read computed style or source; a broken word is a fact about line boxes.

The instrument, which is small and exact:

1. Walk text nodes inside the rendered page.
2. For each, split on whitespace into words and take each word's client rects with
   `document.createRange()` over its character offsets.
3. A word whose rects have more than one distinct `top` has been broken across lines. Report the
   word, the element, the width and the break point.

Two refusals make it honest: a page that renders no Arabic text is a refusal (not a pass), and a
word broken at a **hyphen or a ZWNJ the author wrote** is not this defect, so the splitter has to say
which characters it treats as breakable rather than discovering them from the result.

Not built tonight: it needs to run over every state the other gates already sweep, and a gate that
sweeps one page would report the one pill and miss the class.

## The shape behind tonight's six: the check reads something other than the thing

Named here because it is the class every other entry in this file belongs to, and because naming it
makes the next one easier to see:

1. **`data.hook` was never returned by the probe.** The state map declared hooks, the caller checked
   `data.hook === false`, and the probe had no `hook` key - so the rule could not fire and a state
   that rendered its neighbour passed on a hook nobody evaluated.
2. **`PAPER_ONLY` set the receipt's floor to zero.** The page was blank (a fixture missing
   `unit_price` threw during render) and the gate wrote "paper only, no screen state to measure" over
   a document that did not exist.
3. **Three pairs of frames were byte-identical** and were counted as three states.
4. **`check:target-size` chose its own population** - the design stage's component drawer, never the
   navigation drawer a person taps - so thirty rows at 34.39 were outside the sample that was
   supposed to contain them.
5. **`check:screen-states` asks whether a module mentions an error state**, so the bell's wordless
   «؟» and the counters' «؟ غير معروف» with a retry both pass.
6. **`check-gate-manifest` parsed the runner with a regex** and agreed with a list read out of a file
   that throws on load.

The rule that covers all six: **a check must read the thing, and where it cannot, it must prove the
stand-in before trusting it.** A regex over source is a stand-in for a program; a floor of zero is a
stand-in for a measurement; a declared selector is a stand-in for a state; a sample is a stand-in for
a population. Each is legitimate only with the proof attached - `node --check` before the regex, a
non-zero floor, a hook the probe actually returns, a population derived rather than chosen.

## A measurement must name its tree

Tonight two lanes reported two numbers for one control - 44 and 34.39 - and both were correct: they
were measuring different commits, and neither could prove which. The frames in one pack carried no
`tEXt` chunks, so even the 44 could not be traced to a commit; the other lane's `render.mjs` writes
`Tree=` into every PNG, which is the only reason the disagreement was resolvable at all.

So: **a number without its tree is not a measurement, it is a rumour with a decimal point.** The
cheapest gate in this whole programme is the one for it, and it is refused at pack time: every frame
carries branch, commit and tree, and a pack with a frame missing any of the three does not get
written. It costs one chunk per image and it settles this class permanently.

## One path, two response types, and the discriminator is a query parameter

`/api/v1/cashier/z-report` answers **two different types**: `getZReport(branchId)` reads `DayZReport`
(`cash_in_session.total`, `total_sales`, `net_total_sales`, …) and `getTillZReport(branchId, tillId)`
reads `TillZReport` (`till`, `day`, `sessions`, `session_count`, …). A client cannot tell from the URL
which it will get; it has to know that adding a `till_id` changes the response type.

The cost, measured on 2026-12-19: the harness fixture is keyed by path, so one fixture answered the
counter's shape to the cashier page, which read `.total` off `cash_in_session` and threw - the page
rendered **0 text nodes at both widths** and the contrast gate caught it against a floor of 5. The
contract guard could not: it declares one entry per path, so a second shape on the same path is
invisible to it (the same reason `todo-01MA6ZEBWDST1DCAH40EF895MF` exists).

What a gate would need, and why it is not built: the route would have to declare its variants
(`{ till_id: TillZReport, otherwise: DayZReport }`) the way `/api/v1/pos/stock` now declares its
map-of-records variants. That is the same machinery, one level up - a path is a discriminator too.

## A pass whose scope changed is not the same pass

`check:contrast-rendered` went from 3,063 text nodes to 3,599 between two runs on the same branch,
and reported a pass in the earlier one and a single failing row in the later one. Both numbers were
true; the **scope** had changed, because a fixture landed that gave rows content they did not have.

The gate prints its node count per row and in the summary, so the number is there for a reader who
compares two runs by hand. Nothing compares them for you. A per-row node-count baseline - the same
ratchet shape as every other gate here - would make a 536-node move visible as a diff rather than as
a number someone has to remember. Not built tonight, named instead.

## A gate that cannot name a cause should say what it could not measure

Three instruments tonight reported an observation in the place where a cause belonged:

- **`check:icons`**: _"1 page/width row where no pair rendered."_ The cause was that the cashier page
  had thrown and rendered nothing at all - the same crash that made `check:contrast-rendered` report a
  row at 0 text nodes. **Two gates, one cause, and both sent the reader to look at the thing they
  measure rather than at the page.**
- **`license/status`** calling an unreadable table "no licence".
- **`E-AUTH-001`** returned on a login attempt, naming a code rather than a reason.

So a red list of ten entries read as ten problems when it was eight. The rule: **name what could not be
measured, not only what was observed.** "No pair rendered" is the observation; _"this page rendered
nothing, so nothing on it can be measured"_ is the cause, and only the second one tells the next reader
where to stand.

## A written rule with no instrument behind it decays first in the primitive everyone uses

`packages/ui/src/type-weight.md` states its table in one line each: **400 body, 500 label, 600 control
and table heading, 700 the one line per screen.** `check:weights` measures how many distinct weights a
screen uses - a real instrument, and it passes a screen that uses 400 and 600 and no label weight at
all, because "how many" is not "which".

So the rule decayed exactly where it was most used: `Stat`, the primitive behind **80 labels across 6
screens**, drew its label at `text-xs` with no weight class - **12px at 400**, the app's meta size at
body weight - beside a value at 24px 600. The written rule said 500 and nothing measured which weight a
label was.

The gap is a one-line rule and it is now writable: **the element that carries `label` in the Stat
primitive is 500**; and, for size, **the word that names a figure is at least 14px**, because 12px is
this app's meta size and 14px is its body size. What the instrument should assert is the pair on the
rendered element, not the class string in the source - a class check would pass a label that a later
parent rule overrode.

The general form: **a rule that names a number (a weight, a size, a floor) needs an instrument that
reads that number off the thing, or the first place it will be broken is the shared component that
saves everyone the most work.**

## Every rule names its instrument, or says it has none

The rules this product states in prose, and what measures each one. A rule with no instrument is a
preference with good formatting, and the table is the honest count of both.

| rule, and where it is written                                                      | instrument                                                                    | does it measure the rule                                                                                            |
| ---------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| touch targets 44 below sm, 32 above (`check:target-size`)                          | rendered box per control                                                      | **yes** - and its population was wrong until the navigation drawer was added                                        |
| contrast 4.5:1, 3:1 for display type (`check:contrast`, `check:contrast-rendered`) | computed colour on the rendered node                                          | **yes**; the print surface needed print media before it could be seen at all                                        |
| no literal colour (`check:colour`)                                                 | source scan against a per-file ratchet                                        | **yes**, for the web app; the 24 that remain are the mobile app                                                     |
| one register, MSA (`check:register`)                                               | source scan against a sentence ratchet                                        | yes                                                                                                                 |
| direction and isolation (`check:direction`, `check:bidi`)                          | source and rendered                                                           | yes                                                                                                                 |
| money carries its unit and its grouping (`check:money`, `check:receipt-print`)     | source, and the rendered sheet under print media                              | **split** - the payload half and the render half cannot see each other                                              |
| at most three content weights per screen (`check:weights`)                         | distinct computed weights per screen                                          | **partly** - it counts HOW MANY, not WHICH, which is how `Stat` drew a label at 400 while `type-weight.md` said 500 |
| a label is 500 (`packages/ui/src/type-weight.md`)                                  | **none** until 2026-12-19; now a rendered measurement, and no gate asserts it | **no**                                                                                                              |
| the word naming a figure is at least 14px (this round)                             | **none**                                                                      | **no** - proposed, not gated                                                                                        |
| one line per screen carries 700, marked `data-shout` (`check:weights`)             | counts the marks and the weight                                               | yes                                                                                                                 |
| a state treatment applies everywhere it is carried                                 | **none**                                                                      | **no** - designed in this file, not built                                                                           |
| an Arabic word does not break inside itself                                        | **none**                                                                      | **no** - designed in this file, not built                                                                           |
| a frame states its own tree                                                        | **none**                                                                      | **no** - the rig writes the chunk, nothing refuses a pack without it                                                |

Two of the seven "no" rows are cheap (the label pair, the frame chunk) and both are the same shape: read
the number off the thing rather than the class or the filename.

## The five prose rules, and what the cheapest instrument for each would cost

Named, not built, so the next person choosing what to gate has a list rather than a feeling.

| rule                                                   | cheapest instrument                                                                                                                                            | cost                                                                                                                                                                                              |
| ------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **a label is 500**                                     | `check:weights` already walks every painted node and reads its computed weight; add "the node whose class carries the Stat label role is 500" to the same walk | **small** - the walker exists, the assertion is one comparison per node, and it rides the sweep that already runs                                                                                 |
| **the word naming a figure is at least 14px**          | the same walk, one more comparison on `fontSize`                                                                                                               | **small** - same instrument, same pass                                                                                                                                                            |
| **an Arabic word does not break inside itself**        | the contrast walk already visits every text node in every swept state; add a `Range` over the node and count distinct rect tops per word                       | **small to medium** - the walker exists; the work is the word splitter and the two refusals (no Arabic on the page is a refusal, a break at a hyphen or ZWNJ the author wrote is not this defect) |
| **a state treatment applies everywhere it is carried** | a declared treatment plus a derived population of carriers, measured rendered                                                                                  | **large** - the population is the hard half, and each carrier needs its failure state reachable in the harness. Fault injection exists for one page today                                         |
| **a frame states its own tree**                        | a pack-time check that every PNG carries branch, commit and tree in its `tEXt` chunks, refusing the pack if any is missing                                     | **small, but only where the rig writes chunks** - the release queue's `render.mjs` does; the home lane's shoot rig does not yet, so the first cost is porting that                                |

Two of the five are the same instrument (`check:weights`' node walk) and cost one comparison each. That
is the cheapest real coverage available in this suite, and it is the pair that the `Stat` defect sat
underneath for as long as it did.

## The money rule is split, and both halves can pass a wrong currency

`check:money` reads the source: a value handed to a component that formats it is right, and the rule
cannot see inside the component. `check:receipt-print` reads the rendered sheet: every figure carries
the sheet's own currency token and its grouping. **Neither can see the other's half.**

The consequence is not hypothetical. The sale receipt and the Z report print «ج.م»; the credit note
prints «EGP»; **the same customer, the same money, two spellings** - and both gates pass, because «EGP»
IS a currency token and the sheet carries it in every row. The render half asks "does this figure carry
the sheet's unit", which is the right question for one sheet and the wrong question for a product.

So this row is a **known blind spot, not a measured rule**. Closing it needs a decision about which
token the product prints (a symbol everywhere, or a code everywhere) and then one instrument that reads
that token from a single place - the branch's currency, rendered - rather than from each sheet's own
majority vote.

## Surfaces are not text, and nothing measures them

`check:contrast-rendered` measures TEXT NODES: for every node with a glyph, the computed colour against the
first opaque background behind it, at 4.5:1 (3:1 for display type). Its own header says the limit out loud -
it cannot see a surface that no token pair describes, and if a surface ever carries text the question moves to
a screenshot. The worst numbers on this product are exactly those surfaces: **a dark dialog edge at 2.06:1** and
band fills at 6.8:1. WCAG 1.4.11 asks for 3:1 on UI components and graphical objects, so the dialog edge is a
real defect that nothing in this programme would report.

Meanwhile the opposite failure is also live: a disabled label at 4.57:1 passes the text rule while still reading
as the quietest control on its dialog. The gate is satisfied and the screen is not.

**What the check has to be, when it is built.** Not a token comparison - the measured pairs above are rendered
pixels, and a token rule would answer a different question and pass. A rendered boundary sample, in the shape
`check-current-marker` and `check-drawer-theme` already use:

1. Open the surface. The states exist: `S7tamperModal` (the clearance dialog, both fields empty, submit disabled,
   focus already inside), the drawer at `&drawer=long`, the popover at `&popover=edge`, and the toast.
2. For each boundary the reader has to perceive - the dialog's edge against its backdrop, a control's boundary
   against its fill, a status band's fill against the text on it - take a short pixel run ACROSS the edge and
   find the two colours on either side.
3. Assert 3:1 between them, and print the two colours, the edge, and the ratio, so a failure is a line to fix.

**Its population is its own**, named in the row: N boundaries over M surfaces at both themes, not inherited from
the text sweep. And its plant is a surface whose edge is painted the backdrop colour, which must report 0:1.

**Until then this row is a known blind spot**, like the money row above, and it is written down here so that a
green `check:contrast-rendered` is never read as "the surfaces are fine".

## A difference that cannot show the change it is asked about

A difference used to prove something about a control's size must be able to show that control's border. Any
minimum-size filter applied to a diff is a filter on the answer: a connected-component pass with a 40 px floor
cannot see a one-pixel border line, so it discards the only pixels that carry a control growing and leaves the
residue looking like the whole difference.

Three instruments built or used tonight failed the same way - each one could not have returned the answer it was
asked for:

- a gate that printed 44 while applying 32 (`check:target-size`: `openPage` hardcoded the default floor, so every
  coarse row carried a floor it never measured, and a 32x32 control read "0 under 44" with `min=32 ok=true`);
- a badge that could never render, because a wrong generic type hid a wrong read;
- a diff that could not show a control growing, because its minimum-size filter removed the border line that was
  the whole change.

The third has a worked case, measured at 1440: «ملء الشاشة» is 36 px tall in the fine frame (borders at y125 and
y160, x199..286) and 44 px in the coarse frame (y121 and y164), while the branch select beside it is 44 in both -
a floor applied to the control below it and nothing else moved. The first pass reported the two frames as
pixel-identical.

## A field an instrument produces must carry what its name says

An instrument's own output is read as evidence, so a field that is named one thing and holds another is worse
than a missing field: the judge trusts the name. Three instances, all read as authoritative and all wrong about
what they were named:

- a pack field named `bodyText` was silently truncated at 1200 characters - a prefix wearing the name of the
  whole body;
- a field named `pixel_sha256` held an IDAT digest, which is a hash of the compressed image stream and not of
  the pixels, so two identical pictures could hash differently and two different pictures could hash alike;
- the same night, a count printed by a gate described a different population than its label (the 44-vs-32 floor
  above).

The rule: **a field an instrument produces must carry what its name says, or declare in the field itself that
it is a prefix, a sample, or a different formula.** A prefix is `bodyTextPrefix`; a sample is `bodyTextSample`
with its length; a different formula is `pixel_sha256OfPngStream`. The declaration belongs where the value is
produced, not in a comment three files away.

## A check with a closed population reports green about everything outside it

`check:arabic-units` held a fixed noun list of seven UNITS (علبة، شريط، قرص، أنبوبة، زجاجة، كيس، أمبول). «فرق»
was not in it, so «5 فرقًا» and «4 فرقًا» shipped while the check ran and passed - the check was correct about
its population and the defect was outside it. The list now carries the counted nouns this product prints, and
the scan reads JSX text nodes and template literals as well as the dictionary, because a noun written by hand
at a call site is the same defect in a place a dictionary-only check cannot reach.

The same shape sits in every gate whose population is a list: `check:icons` counted only pairs the page
declares, `check:target-size` chose default pages until the interactive states were added, and a dead-key rule
built on a template that credits a whole namespace can see no key inside it. When a gate's population is
closed, the population belongs in its output, with a count - not in the reader's assumption.

## A check that cannot return the answer it was asked for looks exactly like a check that passes

The dead-key rule could not have seen the key it was written for, twice over, and both times the gate was
green:

- `t(`pos.${m}`)` in `app/(app)/pos/page.tsx` has the literal prefix `pos.`, so the template rule credited
  every `pos.*` key to a regex and could never call one unreachable;
- the dynamic-key registry declared `namespace: 'pos'` for a helper that returns six `pos.ddi_short_*` keys,
  so every `pos.*` key counted as reached.

`pos.insufficient_stock_banner` sat in both dictionaries, referenced by nothing, behind both of them. The rule
was correct, the population was wrong, and nothing about the output said so. The repair is in the commit; the
lesson is the one this file is for: **a check that cannot return the answer it was asked for looks exactly like
a check that passes.**

The standard for the other direction is `check:conflict-markers`: it found a harness file that did not parse
after a merge and printed the file, the reason and the consequence in words a person could act on - _"contains a
merge-conflict marker - the file does not parse, and every measurement on this tree is suspect"_. That is what a
gate's output should look like when it fires.

## A rule whose population was typed by a person is a rule whose population nobody checked

`check:arabic-units` held a hand-typed list of seven unit nouns. «فرق» was not in it, so «5 فرقًا» was outside
the check's population and the check reported green - correctly, about something smaller than its name. The
lesson is not "type a longer list". It is that a population typed by one person at one moment is a decision
nobody re-reads, and the gate cannot tell the difference between "clean" and "not in the sample".

Where a population can be derived instead, derive it: the money-basis rule takes its surface vocabulary from
`NAV_ITEMS` in `apps/web/src/lib/nav.ts`, so a label citing a name that is not a destination is a finding
rather than a gap. Where it cannot be derived, print it: every gate whose sample is a list should print the
list's size and what it excludes, the way `check:surface-contrast` prints "6 boundaries over 3 surfaces" and
the dead-key rule prints the five whole-namespace claims with their key counts.

## A branch cut from an ancestor of the shipping tip is a gate that runs green on code nobody ships

Two lanes tonight measured on branches that were correct when they were cut and behind by the time the numbers
were reported: `guards/dead-keys` on `a36445bf` against a tip at `aff7f257`, and the render-runner lane on
`579e90ca5`. Both gates were green. Both were green about code that was not shipping.

A count, a pass or a measurement is only about the tree it ran on, so the tree belongs in the sentence: the
branch, the commit, and - where it differs - the commit the tip had moved to. The register entry for
`check:target-size` now carries the worked example, because three different numbers were quoted as "the"
number all night and each was true on exactly one tree.

## A rule that names its own hole is worth more than a rule that hides one, but a rule that closes its hole is worth more than both

The date-render rule shipped with two known gaps named in its commit and in the report that delivered it: a
date inside a template literal, and an ISO date put into a note rather than printed. Naming them was right and
it is what let the next pass close the first one within the hour - but until it was closed, the rule's green
meant less than a reader would take it to mean, and the commit message was the only thing that said so.

The order of merit is therefore: close the hole; failing that, name it where the green is read; never neither.

## The two rules added on 19 Dec, and how to work with them

Written here rather than left in a message, because a fact that lives in a conversation is lost the moment the
lane changes hands.

**The date-render rule** (`check:dateformat`, population recorded in `tools/design-rules/date-render.ratchet.json`).
It fails in three ways, and all three are the point: a new raw date in a text position exceeds the ratchet and
is named with its file and line; a fixed one falls below it and fails as a stale ratchet until the commit that
fixes it lowers it with `--write-ratchet`; and `--plant` proves both directions - a text render fires and the
same value passed as a prop does not. Lower the ratchet in the same commit that fixes a site, never on its own.
A date inside a template literal counts when the template is in a text position; a date put into a note that is
sent to the API does not, and is a different defect.

**The counted-noun rule** (`check:arabic-units`). It has two halves - the dictionary shapes and a source scan -
and its exemptions live in `tools/design-rules/arabic-units.exempt.json`, keyed `file::text` with a reason per
entry. The file starts empty and may only fall: an entry whose finding disappears fails the gate. A false
positive goes there with its reason, never by widening the noun list to make the gate quiet. The rule covers
templates; the forms `counted()` produces are covered by `arabic-count.test.ts` and the sentences by
`arabic-count-sites.test.ts`; the join character is covered by neither yet.

## The instrument states its rule correctly and then measures something narrower

Four instances on 19 Dec, and this is the sharpest form of the class because the comment makes the gap
invisible: a reader who checks the gate against its own documentation finds agreement.

1. `check:arabic-units` excludes the helper the counted nouns moved into. Every counted noun is built at
   runtime by `counted()`, so the numeral and the noun are never adjacent in a template - the rule is green
   about a population the defect has left.
2. `UNITS.many` was «وحدة», word for word the zero form. A guard that exists to catch "zero rendered with the
   11+ form" could not fire, because both bands were the same string: it certified the defect it exists to
   catch. It is «وحدةً» now, matching `DIFFS`'s «فرقًا».
3. `check:target-size`'s baseline was 112 fixes stale: the fixes landed and the number never moved, so the gate
   reported a stale ratchet instead of measuring the tree. A ratchet nobody lowers stops being a measurement.
4. `check:target-size.mjs:155` says _"a label bound to a control is a target too: tapping the word focuses the
   field, and a 22px-tall label is a 22px target whatever the input under it measures"_, and line 157 selects
   `label[for]`. A **wrapping** `<label>` - the commoner form - is outside the population, so the gate saw only
   the 13x13 input inside it. The label measures 122.9 x 22.4 at both widths and a click 12px in from its edge
   toggles the box: the target is the label, and it is 22.4px tall under a 44 thumb floor and a 32 pointer
   floor. The comment stated the rule; the selector implemented a narrower one.

**The requirement this earns, for every gate that measures a population:**

- it prints its population size and the forms it included, in its own output;
- it has one self-test case per form - `label[for]` and a wrapping `label` are two forms, and both get a case;
- a case that stops being reachable fails the self-test rather than disappearing.

A gate whose stated rule and measured population differ by more than a typo then fails its own self-test
instead of passing quietly. Until that is mechanical, the rule is: **if the comment states a rule, the selector
must implement that rule or say in the same breath which form it leaves out.**

## The mirror: a ratchet that is too low fails on code that is fixed

Four instrument defects tonight were ratchets and populations that could not see the defect. This one is the
other direction, and it is the direction that is safe: `check:states` failed on the shipping tip with
_"inventory/page.tsx has a ratchet of 1 and no finding left - delete the line"_. The code was clean and the
allowance was stale. The gate caught it by itself, and the part worth copying is the message: it names the
fix ("delete the line") rather than only failing.

So a ratchet has two failure modes and both belong in its output: too high hides a real finding, too low
fails on code that is fixed. A gate that only prints "FAIL" leaves the reader to work out which one they are
looking at.

## The instrument that edits its own input

Six instances, and the first is the hardest to find by reading the rule, because the rule is correct, the
population is correct, and the corruption happens between them.

1. **A normaliser inside the instrument destroyed the property being measured.** The variance lane's harness
   built its caveat text with `.replace(/\s+/g, ' ')`, and JavaScript's `\s` includes U+00A0 - so the
   normaliser rewrote the non-breaking space into an ordinary one and the assertion then measured a string the
   product never rendered. It did it identically on every state that asserts text, which is why the corrected
   caveat still read as uncounted after the noun itself was fixed.
2. `check:arabic-units` excluded the helper the counted nouns moved into.
3. `UNITS.many` was the same string as the zero form, so the guard against "zero in the 11+ form" could not fire.
4. `check:target-size`'s baseline was measured over one population and could be invoked with another, so a
   narrowed run reported a staleness verdict about the whole tip.
5. `check:target-size.mjs:155` states that a label bound to a control is a target and line 157 selects
   `label[for]`: the wrapping form its own comment describes was outside the population.
6. `check:capture-mode`'s case D is labelled "document fits" and never asserts it.

Three of the six contain a correct statement of their own rule and then measure something narrower; the first
contains a correct rule and then corrupts the evidence. Both are worse than a rule with no stated rule,
because a reader who checks the gate against its documentation finds agreement.

## A rebase reports success and does not tell you what it discarded

The same lane had a commit `cb7d9422` that was a rebase and had quietly lost its ten fixture states: the
branch looked rebased and the states were gone. It was replaced with a real three-way merge.

So a rebase is not evidence that a branch still contains what it contained. After rebasing a long-lived branch,
diff the result against what you expected - a count of commits is not a count of states, and the command's
exit code says nothing about either.

## A harness reports a location it never navigated to

`shooter.mjs`'s `cart-two-lines` state started by scanning, on the assumption that the previous state had left a
loaded page. Shot alone - `SHOOT_STATES=cart-two-lines`, which is the normal way to re-shoot one frame - it
scanned `about:blank` and the guard printed:

    WRONG_PAGE cart-two-lines 390 light blank

in 1.3 seconds. That is a message designed to be trusted: it names the state, the width and the theme, and it
arrived immediately after a one-line change to that screen. It reads like the change broke the page, and the
first thing anyone does is suspect the commit.

It is not a product failure. It is a harness state that assumed a precondition it never checked, and the guard
reported the location it found (`blank`) rather than the one it should have loaded. The contrast that settles
it is between states rather than inside the message: `empty` and `pay` shoot fine alone because `pay` loads its
own page, and the failing state does not.

Two lessons, and the second is the general one:

1. A state that needs a loaded page loads it. One navigation is cheaper than an hour of suspicion.
2. **A guard's message is evidence about the guard's inputs, not about the product.** "WRONG_PAGE ... blank"
   said exactly what it knew - the location was blank - and the reader supplied the rest.

## A lease proves nobody pushed in between. It does not prove your push is a descendant.

2026-12-19, on the shipping branch, in nine seconds and by luck of a `+`.

A lane had a commit built on `d657ddce`. The remote had moved to `94b5155b` - four commits from other
lanes, including the round-2 and round-3 frames, which cannot be rebuilt. The guard it ran was "is my
commit's parent the merge base", which was true, so it pushed. `--force-with-lease` was pinned to
`94b5155b`, which was current, so the lease passed too. The push output read
`+ 94b5155b...9210475f (forced update)` and the branch lost four commits. They were restored nine seconds
later by rebasing onto `94b5155b` and pushing back, and nothing was lost - but only because the `+` was
read.

**Two rules, and neither is optional.**

1. **The question is `git merge-base --is-ancestor <remote-tip> HEAD`.** If it exits non-zero, rebase onto
   the remote tip and push the result. "Is my commit's parent the merge base" is true whenever the remote
   moved ahead _without touching my parent_ - which is the ordinary case, and therefore the case the guard
   must not wave through. A guard that holds in every situation except the one it exists for is worse than
   no guard, because it produces confidence.
2. **`--force-with-lease` answers "did anyone else push since I looked", not "is my history a superset".**
   It is the right tool for a rewrite you have decided to make; it is not a test for whether a rewrite is
   happening. The only reliable test is the ancestry check above, and the only reliable signal afterwards
   is the `+` in the push output - **a fast-forward prints `old..new`, a rewrite prints `+ old...new`.**
   Read that line every time; it is one character wide and it is the whole difference.

## A comparison that only knows the text cannot tell a coincidence from a defect.

Three instruments on 2026-12-19, one sentence.

- The three-state gate compares the **Arabic sentence each key resolves to**, not the key name, because two
  different keys can carry the same words - «لا يوجد فرع» as the empty copy and as the error copy is the
  reports defect exactly. A key-name comparison would have missed the thing the gate was built for.
- A first version of the same gate used `\bnone\b` for "the empty branch". It matched `fill="none"` and
  `outline-none` and produced three findings in components with no data surface at all - **a pattern that
  matched the representation instead of the thing.**
- The duplicate-text checker groups every identical rendered string. In a heavy cart, nineteen different
  medications at 12.50 each, quantity one, are nineteen correct lines that all read «12.50 ج.م» - and a unit
  price equal to a line total on a quantity of one is the arithmetic being right.

**The rule: key the comparison on the semantic slot and the value, not on the string.** Identical text is a
finding when **two different values render as the same text**, or when **a value appears in a slot that must
be unique** - never when two slots legitimately carry the same number. A checker that stops reporting
duplicates is worse than one that over-reports, because nobody notices its silence, so the replacement has
to keep firing on the real case and has to be planted.

## A gate behind a failing state is a gate nobody is running.

2026-12-19. The duplicate scan in the capture rig runs after a state passes its own assertion. The heavy
cart, S5, fails that assertion, so the scan never ran - and the only thing that made it visible was the
error message saying **"nothing was written"**. A green tick over an empty set would have read exactly like
a pass.

Two consequences, both worth carrying:

- **Order the checks so a failure upstream cannot hide a check downstream, and when it must, say so.** "No
  capture was written" is the sentence that keeps a downstream check from being counted as satisfied.
- **When a state assertion fails, split the fact before calling it a product defect.** S5 reported
  `shortVisible: 0` at 390 and `1` at 1440 on the same tree, which reads as a missing sentence and is
  arithmetic: a 20-row cart cannot show four rows at once. The count merged two facts - does the sentence
  EXIST for every row that has one, and is it on screen - and only the first is a product question. Split,
  it read `shortPresent: 4` (the product is right, the assertion was measuring scroll) and
  `rollupPresent: 0` at both widths (a heading that scroll cannot explain, so a real defect).

## A label is not a press. The field it labels is the press.

2026-12-20. The target-size gate counted 14 of its 23 under-floor rows as `label` elements: «نقطة البيع»
220x22, «من تاريخ» and «إلى تاريخ» 313x19, «الدواء» 256x19, «العميل (اختياري)» 286x19. They were printed in
the same list, under the same word, as the 9 real presses - a 123x22 filter row, a 124x22 link, a 90x40 export
link - so the number said "23 controls a pharmacy cannot press" when 14 of them were words beside a field.

**The acceptance, and it is the whole of it:** a label bound to a field is not a press. The field it labels is
the press, and that field's box is what must clear the floor.

It is an acceptance about a specific thing, so it has conditions, and the gate checks them per label rather
than assuming them:

- **The field exists and is enabled.** A label pointing at a control that is gone or disabled is the only way
  left to reach nothing, and it is not a press either - but it is not a pass, so it does not get the word.
- **The field's own box clears the floor.** If the field is 19px tall, the label's word is the largest part of
  the control a person can hit and the label is the press in everything but name. Measured, not inferred: the
  gate takes the field's rect and compares it to the floor in force for that width and pointer. A label whose
  field fails is counted as a press, in the press line, with no acceptance attached.
- **The label does not act.** Tapping a label moves focus. Nothing is committed, so a miss costs a second tap.
  If a label ever becomes the trigger for something (submit, delete, open), it stops being a label for this
  purpose and the rule does not reach it.

That is why the acceptance still holds if the screen around it changes: it is a statement about what the
element does and what the field measures, not about the page it sits on.

**What the gate must do with it.** Three kinds, three words, and the ratchet keeps comparing like with like:
`small` (a press under the floor), `label` (accepted above, printed as `LABEL` with its own count and its own
line), `clipped` (cut by a viewport edge). Decomposing a number is not shrinking it: the baseline was measured
when labels and presses were one list, so the ratchet still counts presses and accepted labels together until
that baseline is re-measured. An acceptance that quietly lowered the number would be the same defect as the
one this section replaces, wearing a reason.

## The number you print is the number you compared.

2026-12-20, twice in one night in two different gates.

The target-size gate compared a control's raw rect against the floor and printed `Math.round(rect)`, so a 43.5px
control was reported as `UNDER 44x44`: a row whose own numbers say it passed. The contrast gate compared the raw
ratio against 4.5 and printed it to two decimals, so a pair at 4.496 failed and printed `4.5:1`. Both findings
are unactionable for the same reason: the two numbers on the line cannot both be true, and the reader has no way
to tell which half is wrong. A person who checks the box and finds it 44px wide learns to distrust the gate, and
a gate people distrust is worse than no gate.

**The rule: where a measurement is both compared against a threshold and printed, the printed value and the
compared value are the same value.** Round once, at the declaration or the assignment, and use that number for
both. Two decimals for a contrast ratio is not a compromise - it is the precision the measurement has, since the
ratio is derived from integer sRGB values.

Four instances were found on the tree and fixed the same way: `check-target-size.mjs` (min), `check-page-text.mjs`
(arabicRatio, compared as a ratio and printed as a whole percent), `check-contrast-rendered.mjs` (the ratio, and
the opacity chain that printed 1.00 for a dimmed control), `check-surface-contrast.mjs` (rEdge).

`tools/design-rules/check-printed-equals-compared.mjs` walks every check file for the shape: an identifier
printed through a rounding call, compared against a threshold, and not rounded where it is declared or assigned.
It scans 77 files and finds 0 now; on `828b9050`, before these fixes, it found 4 - including the target-size one
that started this. Its own first run produced two false positives (a fixture string in a test table read as code,
and a property `r.over` read as the identifier `over`), which is the third reminder in this file that a check's
first run is a test of the check.

**What it cannot see:** it reads text, so it cannot follow a value through a helper function or a property chain,
and it does not judge whether the rounding is the right precision - only that the print and the verdict agree.

## A page is not a state, and "clean" is a claim about a sample.

2026-12-20, found by two lanes disagreeing and both being right.

The reports lane measured three controls at 36px on its R1 frame at 768 with a coarse pointer. This lane's
target-size gate measured zero on the same page. The predicate was fine - `input` and `select` are both in it,
and the three controls are an `input.bidi-date-input` and a `select`. The fixture was fine. The STATE was wrong:
`--pages reports` opens `?page=reports`, which renders the inventory tab, and R1 is `tab: 'sales'`. The gate was
measuring a different tab of the same page and reporting the page clean.

Reproduced to the control with `--suffix '&tab=sales' --widths 768 --pointers coarse`: 32 targets, 3 under 44,
the two date inputs at 313x36 and the granularity select at 148x36 - the same population and the same three
controls as the frame's `hitAreas.count 32, underFloor 3`.

**Until a gate walks the declared states, "reports is clean" means "reports' opening tab is clean".** That is
not a fact about reports. It is a fact about every gate in the register: twelve render gates, three carry a state
map, and the other nine measure an opening state and call it a page. A gate that reports clean over a state it
never rendered is the same defect as an assertion that returns `ok:false` for a state it did not measure, and the
same as a check that examined zero tokens.

**And the number to keep beside it:** the fifty was the sum across sixteen states; the defect is three controls
per report tab. A number that shrinks for a correct reason needs saying as loudly as one that grows, or the next
reader will think the defect was overstated. Mine was the narrower number, in the instrument built to catch
exactly that.

## An affordance that exists only on hover does not exist on the till.

2026-12-20, from the fourth `<summary>` in the tree.

The home page's diagnostics disclosure (`(app)/page.tsx:261`, «التفاصيل الفنية») carried `list-none` and
`hover:underline` and nothing else. No marker, no border, no background, no icon: on a mouse, the underline
appears and the line reads as a control. On a finger it reads as a line of muted text, and nothing says it opens.
It sits inside a `hidden md:block` wrapper, so it is visible at 768 and up, which is exactly where a pharmacy till
lives and where hover never fires. Fixed at `7e59de5b` by restoring the marker and lifting the row to `min-h-11`.

**The class, and the grep that bounded it.** Every `className` containing `hover:` or `group-hover:` on an element
that is not a `button`/`a`/`input`/`select`/`textarea`/`summary` and that carries no border, background, shadow,
ring, rounding or icon of its own. Four raw hits across `apps/web/src` and `packages/ui/src`, and reading them
leaves one: three are `<Link>`s whose affordance is their colour and their place in the sentence, where
underline-on-hover is confirmation rather than the only cue. `group-hover:` appears three times in the whole tree,
all on one line and its two tests: the tab close chip at `components/tab-bar.tsx:574`, already
`pointer-coarse:opacity-100`, with the reason in a comment at `:569` that `group-hover` compiles inside
`@media (hover: hover)`. `opacity-0` appears nowhere else, so no second control waits for a mouse to arrive.
`hidden md:block`/`hidden lg:block` wrappers: one in `apps/web` (`(app)/returns/page.tsx:671`, whose only control
is a real `Button`) and none in `packages/ui`. `packages/ui` has no hover-only candidate at all.

**The rule.** A borderless control inside a tappable row is acceptable only when it carries a non-hover cue of its
own: an icon, a colour distinct from the row's body text, or an underline. Hover may confirm a control; it may not
be the only thing that announces one.

**The one known case, with its decision deferred rather than taken.** `(app)/pos/page.tsx:3126`, the per-line
serial marker, is a real `<button type="button">` with `text-ink-faint hover:text-ink`, no border, no background,
no icon, at 44x44. It is a button, so keyboard and a screen reader reach it, and it sits inside a cart line that is
itself tappable. It is not fixed by giving it a border: two controls in one row that do different things is the
same mis-tap class this lane already fixed on the home row, and it would be the sweep inventing a second button
where the design has one row. The fix is an icon that reads as an action, or moving the marker out of the row's
tap target, and that is a composition question on the POS. It belongs to the POS lane, and it is written here so
the next reader finds a decision instead of a gap.

**What the instrument is, and is not.** Not a gate. A `className` string cannot tell a border from a rounded
corner or an icon from a decorative glyph, so a check over it would fire on correct code and teach the ignore
reflex. The honest instrument is the grep run once at the register, which cost four hits and a reading, plus the
frame at a coarse pointer that would have shown the muted line for what it was. **What it cannot see:** a class
composed through `cn()` across files, and a `pointer-coarse:` guard it takes on trust from the source rather than
measuring.

## A target-size sweep lifts a minimum size. It does not change how an element renders.

2026-12-20, same commit's neighbourhood, and the reason `--shot` is in the target-size gate.

Reaching the floor on a `<summary>` by making it `flex min-h-11 items-center` deletes its `::marker`: a native
affordance the browser gave for free, removed by a commit whose message was about a size. Three of the four
summaries in the tree were reached this way before anyone looked at a picture, and a fourth
(`(app)/catalog/page.tsx:760`) is `flex ... list-none` on purpose because it is a bordered «المزيد» button and the
button shape is the affordance. `appearance-none` appears zero times in `src`, so no native select arrow,
checkbox or radio appearance has been deleted; `list-none` appears four times, the two summaries above and two
`<ol>`s in `layout.tsx` whose steps are ordered in prose rather than by a marker.

The rule: the floor is a minimum size, and an element reaches it by growing its box, not by changing its display
mode. A sweep that does the second is editing the design. The cheap check is the frame: a summary with no marker
looks like a paragraph, and that is visible in one screenshot and in no DOM assertion.

## The plant must be as carefully built as the gate.

2026-12-20, found by extending a plant and watching it fail for a reason that had nothing to do with the arm.

The target-size plant put a 20px button and its 44px twin at the same `top` and the same inline-start. The twin
is appended second, so it painted over the small one; the probe's centre test found the twin covering it and
classified it COVERED rather than under the floor; the plant reported "too-small flagged 0" and refused its own
verdict. A plant with a layout bug tests the layout.

Measured rather than dated: with the day's change stashed, the plant fails at `9071aedc` (too-small 0, want 1)
and passes at `152ff53b` after the two controls were moved to separate corners. When it broke is not something
that run can say, and the report says so instead of guessing.

**The rule.** A plant that places two elements in one container separates them on both axes. And when a gate
behaves oddly, the plant's own verdict is the first thing to check, not the last: it is the only thing that
proves the gate measures anything, and until tonight it was the only thing nobody had re-checked.

## A re-check that can only excuse is worse than one that can only miss.

2026-12-20, the clipped arm, same day.

The clipped arm counted seven controls on the coarse arms, every one at or above the floor, and could not tell a
control across the fold at rest from one stuck behind a fixed bar - the case the arm exists for. The fix
re-measures each one after scrolling to it: fully visible afterwards means reachable and not a defect, still cut
means the real thing. That turns seven "clipped" into seven "reachable", which is the right answer here and would
also be the right answer for a control that is genuinely unreachable, because the re-check is the same test in
both directions.

So the arm carries two plants, and they are the point: `clip-wider` is fixed and wider than the viewport, so no
scroll can ever make it whole and it must stay CLIPPED; `clip-fold` straddles the fold in the document flow and
must come back REACHABLE. Both pass at 390 and 1440.

**The rule.** A re-check that can only excuse is worse than one that can only miss, because the miss is visible
and the excuse is not. Every arm whose job is to clear a population carries a control that must not be cleared.

## Seven more of the same class, 30 December 2026: an instrument asserting something about a state it cannot observe

Every row below was found on 30 December 2026, and until this section every one of them was written only in a
conversation, a commit message or a code comment. That is the same defect one level up: a register whose rows
live in a chat is a register that will be lost. Each row carries the four things this class needs - the question
the instrument was asked, what it answered in its own words, the proof in both directions with the file and the
test that carries it, and a verdict of measured, half measured or not measured with the reason. Two of the seven
say plainly that nothing measures them, because a row that overstates itself is the defect this register exists
to catch.

| row                                                                    | verdict                                                                  |
| ---------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| 1. the menu gate                                                       | **not measured** - no gate asks whether a menu works                     |
| 2. the composition gate must judge its own subject                     | **half measured** - the refusal is code, no test carries it              |
| 3. a check must not declare a run impossible                           | **measured** in `977143a` - and the self-test had pinned the false claim |
| 4. a certificate is inherited only from a tree the gate measured       | **measured** - by tests, not by a plant in a record                      |
| 5. the unbounded-subprocess rule cannot see shell, and reads a keyword | **half measured** - the Python half is pinned, the shell half is not     |
| 6. the Arabic detector's word list was narrower than the language      | **measured** - by the self-test, both directions                         |
| 7. the reader that stopped at a `+`                                    | **measured** - both directions reproduced on this tree                   |

### 1. The menu gate

**The question the instrument was asked.** None was asked, because there is no instrument: this row records the
question the register owes one. It is whether every item in every menu opens from its trigger, whether each one
is reachable, whether pressing it changes the page, whether the menu closes on Escape and on an outside click
and returns focus to its trigger, and whether the item's accessible name agrees with the panel it opens - at
390, 768, 1024 and 1440 in both pointer modes.

**What it actually answered.** Nothing, in no words: no gate prints anything about a menu. The product carries
seven `role="menu"` containers holding eleven `role="menuitem"` items across four files - `topbar.tsx:278` (1
item), `inventory/page.tsx:1218,3239` (2), `pos/page.tsx:2257,2721,3023` (4), `users/page.tsx:266` (4) - and no
harness state opens one. The one state that mentions a menu asserts that it is shut: `states/pos.mjs:321-330`
records `menuOpen: Boolean(findRendered('[role="menu"]'))` under the sentence "The parked count is drawn on the
resting screen, with no menu open." The only gate that renders a menu panel at all is `check-contrast-rendered`'s
own `menu` state (`hook: '[data-pos-menu-parked]'`), and it measures colour pairs, not reachability or effect.
`[role="menuitem"]` does appear in the selectors of `check-target-size`, `check-painted` and
`check-nested-interactive` - all three measure what is painted, and a closed menu paints nothing.

**The proof, both directions.** There is none to have: no instrument exists, so there is nothing to revert to a
red. What would make the row measured is the plant it is owed - an item that opens nothing, and an item whose
name disagrees with its panel, each watched to turn the gate red - and the sizing is already known: eleven items
over four widths and two pointer modes is at most 88 two-step states through the harness's existing
`HARNESS_CLICKS` machinery, which already fails loudly when a trigger or a panel never appears.

**The verdict: not measured.** Reason: no capture reaches a menu, so a menu item that is missing, unreachable at
a width, or says the wrong thing passes every visual guard this programme has. Every 9/10 awarded to a POS
screen was awarded to a screenshot of a page whose menus were never opened.

### 2. The composition gate must judge its own subject

**The question.** "Does the tab's joined label equal the record's own display name?" - asked of every frame of
every capture, because the label is built from three spans and that is where a name comes out wrong while every
part fits its own box (`render.mjs:1495-1528`; «Ahmed Mohamed» printed «MohamedAhmed» for three rounds).

**What it answered.** "compose 0 mismatched, 0 chip(s) carrying a record name" - on every frame, because no state
in the tree rendered a page that published a record name. The entry arm for the customer profile existed with a
comment saying so and nothing invoked it, so the zero was a statement about an empty population.

**The proof, both directions.** The refusal is `render.mjs:2565-2580`: when `composeNamedFrames === 0` the run
throws "no frame in this run had a record name in a tab, so the composition gate has no subject: N frame(s)
judged, none named. Shoot a state whose page publishes a record name (see CtabRecord in
harness/states/customers.mjs) or this gate has proved nothing" - unless the state declares `nameless` with its
reason, which is how the erased-identity states pass without giving an erased person a name back
(`states/privacy.mjs:76,144,202,232,260`; the selector list that made a named state reachable at
`render.mjs:152-170`). The other direction is the tree's own history, recorded in the comment at
`render.mjs:2560-2564`: before the check, the same run printed "0 mismatched across N frames, 0 of which carried
a record name" and exited 0. **No test carries it.** `check:harness-parses` parses the modules; the proof is the
gate's own refusal path, exercised only when a capture runs.

**The verdict: half measured.** Reason: the refusal is real code and the states now publish a name, but neither
direction is asserted by a test, so the only record that this gate once passed on an empty population is a
comment.

### 3. A check must not declare a run impossible

**The question.** "Is this commit's API code certified, and if not, is its run late?" - the register row
`check:api-gate-fresh`, reading `apps/api/scripts/gate_last_green.py`.

**What it answered.** On `bfa27df`, at 07:42:53Z: "NOT TRIGGERED NO VERDICT IS POSSIBLE FOR THIS SHA: it changes
no path the API gate measures (supabase/migrations/, apps/api/, Dockerfile.gate,
.github/workflows/gate-image.yml), so no run of its own will ever exist - this is not a run that is late. And no
ancestor could be named: 8 ancestor(s) within 400 commits carry the same apps/api tree and none of them has a
record on the ref. That is red and not a pass: the API code this commit carries has no certificate of its own,
and a tree nobody certified is not a green tree." It was false within a minute: run 52705239677, "API gate
(container)", event `push`, was created for that same sha at 07:42:40Z - read from GitHub's API while writing
this row (completed, conclusion failure: it ran). The cause is a distinction the check does not draw: a sha's
own diff is not the push's file list, and GitHub decides on the whole push.

**The proof, both directions.** None at `b71ccc4`. `gate_last_green.py:447-453` carried the sentence, and no
test asserted that a run which exists is never called impossible. The only evidence was the observation above:
the run's own record from the API, against the reader's sentence.

**AND A SECOND INSTRUMENT IN THE SAME ROW WAS GUARDING THE DEFECT.** The reader's own `--self-test` had an arm
that required `"will ever exist" in sentence_t` - so the proof did not merely fail to catch the false claim, it
DEMANDED it, and a correct fix would have failed the self-test. A test that requires the wrong words is worse
than no test, because it makes the defect look verified. `git log -S "NO VERDICT IS POSSIBLE FOR THIS SHA"` on
`gate_last_green.py` returns exactly one commit, the initial import `aa34d5e`: no fix was ever written and lost,
which is why the sentence and its guard agreed with each other for as long as they did.

**The verdict: measured, in `977143a` (the row-3 commit of 30 Dec 2026).** The sentence now says "NO VERDICT
FOUND YET: no certificate on the record ref names this sha, and its own diff changes none of the paths the API
gate measures (...), so a sweep of its own is not guaranteed. A push can still sweep it, because GitHub decides
on the whole push rather than on this commit's diff. <what it looked for>. WHAT TO DO: ... wait for that run; if
there is none, dispatch gate-image.yml for the ref this commit is on, or land a commit that touches a measured
path." And the self-test arm was inverted with it: it now requires "NO VERDICT FOUND YET", the statement of what
was looked for, "WHAT TO DO", and the ABSENCE of "will ever exist" - both directions, on the sentence that is
this row's whole subject. Self-test: 14 PASS, exit 0.

_Landed as `d94e46e`; `977143a` was the same commit before the rebase onto the register row. The verdict text above is the one written against the fix and is not edited to match a push._

### 4. A certificate is inherited only from a tree the gate measured

**The question.** "May this commit carry an ancestor's certificate?" - `certified_ancestor_with_same_api`, reading
the record on the `api-gate-record` ref.

**What it answered.** "certified at <sha> on api-gate-record (...green.txt), and the apps/api tree is UNCHANGED
since <sha> - both resolve to <tree>, compared as trees rather than inferred from which paths a commit touched."
One tree compared, while `gate-image.yml` measures four - `supabase/migrations/**`, `apps/api/**`,
`Dockerfile.gate` and its own workflow file - and a test inside the image walks the migrations. So a commit
touching only `supabase/migrations` inherited a certificate for a migrations tree that certificate had never
seen: no diff, no annotation, no red. Migrations are the thing that can destroy a pharmacy's data.

**The proof, both directions.** `_measured_tree_ids` resolves the id of every entry in `MEASURED_PATHS` and the
walk compares the tuple (`gate_last_green.py:198-231`), a path that does not resolve counting as "cannot answer"
rather than as a match. `apps/api/tests/test_gate_carry_rule.py` asserts both directions on a real git repository
built in a temp directory: a web-only commit leaves every measured tree identical, so it still inherits
(`test_a_web_only_commit_carries_the_same_measured_trees`); a migrations-only commit differs, so it does not
(`test_a_migrations_only_commit_does_not`); the workflow file alone differs, so it does not
(`test_the_workflow_file_alone_also_breaks_the_carry`). The hole itself is reproduced in `21a5094`'s own record:
with `MEASURED_PATHS` cut back to `("apps/api/",)` the migrations-only commit matches again.
`apps/api/tests/test_api_gate_measured_paths.py` holds the reader's list equal to `gate-image.yml`'s push
trigger paths, and `a9757a9` fixed the self-test's own fixture, which had built one of the four paths and gone
red once the other three could not be compared.

**The verdict: measured - by tests, not by a plant in a record.** Reason: a test asserts both directions; no
release record has been seen to go red on this rule. That is a weaker claim than the five rows the release
record carries, and it is written here rather than left to be inferred.

### 5. The unbounded-subprocess rule cannot see shell, and reads a keyword rather than a deadline

**The question.** "No subprocess in the API may run without a deadline" (`apps/api/tests/test_no_unbounded_subprocess.py`),
asked of `apps/api/src` and `apps/api/tests` by AST.

**What it answered.** "harness subprocess calls with no timeout: 0 [] (exempt by name: [...])", beside the
constant's own note: "the harness carried 16 on 24 Dec 2026; all 16 are bounded now". Both are true about Python
files under `apps/api` and both read as claims about the harness. Measured on this tree: 17 spawn calls in
`apps/api/src` (16 with a `timeout` keyword, the seventeenth the exempt detached `pg_ctl start`), 71 in
`apps/api/tests` (69 with a keyword, two exempt `Popen`s bounded at `child.wait`).

**What it cannot see.** Two things, and neither is hypothetical. **Shell:** the population is two Python trees, so
`tools/preflight/ci-local.sh`, `tools/preflight/qa-cluster.sh`, `tools/rehearsal-up.sh`, the drill scripts and the
rig are outside it - and chunk 128 went red for the Python half of this rule on the same day five Windows runs
hung on the shell half. **The keyword, not the deadline:** `_has_timeout` asks whether the call carries a keyword
named `timeout`, so `subprocess.run(cmd, **opts)` with `opts = {'timeout': 60}` answers unbounded (measured:
`_has_timeout` False), and `subprocess.run(cmd, timeout=None)` answers bounded (measured: True) while being no
deadline at all. Today the tree carries no `**kwargs` spread and no `timeout=None` in a spawn call, so both are
holes rather than defects.

**The proof, both directions.** For the keyword form only: `test_the_scan_sees_a_timeout_far_below_the_call` (a
`timeout` eighteen lines below the call is still the call's) and `test_the_scan_sees_an_unbounded_call` (no
keyword means unbounded), plus the harness arm `test_unbounded_subprocesses_in_the_harness_only_fall` with
`RECORDED_UNBOUNDED_IN_TESTS = 0`. Nothing tests the `**kwargs` form, nothing tests `timeout=None`, and nothing in
this file reaches a shell script.

**The verdict: half measured.** Reason: the Python half is measured and its two keyword forms are pinned in both
directions; the shell half is not measured at all, and the two forms above are uncovered inside the half that is.

### 6. The Arabic detector's word list was narrower than the language it judges

**The question.** "Does this sentence use a form that cannot appear in correct MSA?" - `findRegisterHits` in
`tools/design-rules/register.mjs`, over `apps/web/src/lib/i18n.ts`.

**What it answered.** `[]` for «كل عملية مسجّلة: مين عملها، وإمتى، وعلى إيه، وبكام.» - four Egyptian forms in one
sentence and no finding, because `WORD_MARKERS` carried the particles and the verb prefixes and none of the
interrogatives. The gate printed "register: 30 sentence(s), all recorded" over a screen that asks its questions
in Egyptian.

**The proof, both directions - measured on this tree today.** With `['مين', ...]` removed from `WORD_MARKERS`,
`check-register.mjs --self-test` prints "FAIL want=مين got=إيه / كل عملية مسجّلة: مين عملها، وإمتى، وعلى إيه،
وبكام." and "self-test: 1 failing", exit 1; restored, "self-test: 21/21 pass", exit 0. The gate itself, with its
ratchet, prints "register: 30 sentence(s), all recorded (30 in tools/design-rules/register.ratchet.json)". The
widening added six markers - مين, إمتى, إيه, بكام, ليه, حاجة - each anchored on an Arabic letter class rather than
`\b`, with the original sentence as a case that must fire and the MSA rewrites as cases that must not
(`register.mjs:19-50,153-175`). Four sentences were rewritten and the ratchet did not move: 30 before, 30 after.

**The verdict: measured.** Reason: the widened list is pinned in both directions by the self-test, and the proof
lives in the same file as the list, so the list cannot silently narrow again.

### 7. The reader that stopped at a `+`

**The question.** "Is the Arabic value of this key in the MSA register?" - `arabicStrings` in
`tools/design-rules/check-register.mjs`, one literal at a time.

**What it answered.** Nothing for `audit.chain_seals_missing_desc`, which is written as two concatenated literals:
the reader matched the first and stopped, so the Egyptian second half («... فالأختام ما اتحققتش. ده مش «صفر
مشاكل»، ده فحص ما اتعملش.») was outside its sample. The gate printed "register: 30 sentence(s), all recorded" over
a sentence half of which was colloquial. The copy register (`check-copy-register.mjs`) caught it, because it reads
the rendered string; the MSA gate could not, because it read the source.

**The proof, both directions - reproduced on this tree today.** With the joined literal split back into two and
the second half Egyptian, the gate prints "register: NEW sentences in a non-MSA register (1) /
apps/web/src/lib/i18n.ts:123 audit.chain_seals_missing_desc / markers: ده, مش" and exits 1. With the same split
and the continuation loop removed - the reader as it was - it prints "register: 30 sentence(s), all recorded" and
exits 0: the blindness, reproduced. With the sentence joined in MSA it exits 0. The reader now follows `+` into
the next literal and advances `lastIndex` past it, so a value split across lines is read as one sentence and its
key cannot be counted twice (`check-register.mjs:53-80`); the sentence is one MSA literal at `i18n.ts:121-123`,
and the copy register's own ratchet was lowered from 62 to 21 in the same commit rather than raised.

**The verdict: measured.** Reason: both directions were reproduced on this tree while writing this row, and the
second lens - a gate that reads the rendered string - is what makes the first one's blindness visible at all.

### What was already written elsewhere, and is not repeated here

Row 4's proofs are `apps/api/tests/test_gate_carry_rule.py` and `test_api_gate_measured_paths.py`; row 5's note is
the docstring, comment and constant in `test_no_unbounded_subprocess.py`; row 6's is the comment in `register.mjs`
beside the six markers plus its twenty-one self-test cases; row 7's is the commit message of `2d9f729`. Rows 1, 2
and 3 had nothing anywhere: no document, no comment and no test named them. None of the seven was a row in this
register before this commit.

## A held-out case the builder can read

Twelfth instance of the class this file opens with, and the first one that is not a gate defect but a
measurement defect: the cases that judge every screen were in this tree, at
`skills/design-hillclimb/evals`, so the agent that changed a screen could open the test it was about
to be judged by. A 9/10 measured that way was not evidence of improvement; it was evidence that the
builder read the answer. The class is the register's own subject one level up - a number that looks
like coverage over a population the thing being measured chose.

| class                                       | gate                                                       | proved to fail                                                                                                                              | what it cannot see                                                                                                                                                              |
| ------------------------------------------- | ---------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 12. a holdout case the builder can read     | `check:holdout` (rules in `tools/design-rules/holdout-paths.json`) | `--plant`: a case put back under the namespace exits 1, removed exits 0; `--self-test` runs five trees including a renamed copy and a burned name filed elsewhere | a case copied to a path that is neither the namespace nor named after a burned case; and the shared token, which no path rule can address                                         |

**The gate is one of three legs, not the separation itself.** The other two are a private repository
(`docs/design-rounds/holdout.md`) and a judge that is a different agent. One shared GitHub token means
permissions cannot separate the builder from the cases, and no document here should describe it as if
they could.

**Verdict: measured.** Both directions were reproduced on this tree while writing the row, and the
self-test's fifth arm - a clean path whose *content* names a case, exit 0 - is what makes the rule a
path rule rather than a word rule.

Thirteenth instance, and the first whose subject is the instruction files themselves: `skills/` held 23
`SKILL.md` files telling a lane to run `scripts/x.mjs` or read `references/y.md`, and no row of the
register read them. A renamed script, a path that was never committed, or a frontmatter that lost its
name is a lane following a sentence into an empty directory, and it fails the way a missing tool always
fails - quietly, with the agent improvising around it and reporting success. The class is this file's
own subject one level up again: coverage that looks like coverage because the population was never
named.

| class | gate | proved to fail | what it cannot see |
| ----- | ---- | -------------- | ------------------ |
| 13. a skill file that names a file it does not have | `check:skills` (`tools/design-rules/check-skills.mjs`) | three plants inside the real subject, each reverted: an orphan script under `skills/delegate-setup/scripts/` (exit 1, "nothing in its skill names this script"), a reference to `references/does-not-exist.md` in `skills/design-hillclimb/SKILL.md` (exit 1 at line 58), and the same file with its frontmatter `name` removed (exit 1); `--self-test` runs six trees and passes 6 of 6 | a script that exists and does the wrong thing; a path assembled at run time; a `description` that never triggers its skill; and whether the command inside a reachable script works at all |

**Verdict: measured.** Every arm above was run on this tree on 30 Dec 2026, and the clean run prints its
population - 23 skill files, 363 path references resolved, 26 scripts reachable - so a green here is a
count and not a silence.
